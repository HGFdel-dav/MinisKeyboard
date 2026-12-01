import Foundation
#if canImport(Darwin)
import Darwin
#else
import Glibc
#endif

public enum RimeDataRole: String, Codable, CaseIterable {
  case sandboxSupport, sandboxUser, sharedSupport, sharedUser
}

public struct RimeDataReplacement {
  public let role: RimeDataRole
  public let source: URL
  public init(_ role: RimeDataRole, from source: URL) {
    self.role = role
    self.source = source
  }
}

public enum RimeDataTransactionError: Error, LocalizedError {
  case unsafe(String)
  case io(String, Int32)
  case recoveryRequired(String)
  case rollbackFailed(operation: String, rollback: String)

  public var errorDescription: String? {
    switch self {
    case let .unsafe(message): return "Rime 数据安全检查失败：\(message)"
    case let .io(operation, code): return "Rime 文件事务失败：\(operation) (errno \(code))"
    case let .recoveryRequired(message): return "Rime 数据尚待恢复，已禁止启动：\(message)"
    case let .rollbackFailed(operation, rollback):
      return "Rime 操作失败（\(operation)），回滚未完成（\(rollback)）；请在原应用中重试恢复。"
    }
  }
}

/// Filesystem transaction, NOT a lock. Every production entry must be called
/// under the SAME exclusive RimeDataLease, after all owned engines finalize.
/// Journal paths are never destinations: only compiled role -> expected roots
/// are used. Root strings in the journal are equality guards, NOT URL inputs.
///
/// Before the durable commit decision, recovery always rolls back ALL roles.
/// After it, recovery only finishes cleanup. No old tree is deleted pre-commit.
/// Atomic journal rename + fsync provide process-termination recovery; device
/// power-loss / APFS persistence has NOT been validated on a device.
final class RimeDataTransaction {
  enum Phase: String, Codable { case installing, rollingBack, rolledBack, committed }
  struct Entry: Codable {
    let role: RimeDataRole
    let hadOriginal: Bool
    let expectedRoot: String
  }
  struct Journal: Codable {
    let version: Int
    let id: String
    var phase: Phase
    let entries: [Entry]
  }

  private let fm = FileManager.default
  private let roots: [RimeDataRole: URL]
  private let journalRoot: URL
  // Instance-local fault seam; never environment-controlled or enabled by logs.
  private let checkpoint: ((String) throws -> Void)?
  private var logURL: URL { journalRoot.appendingPathComponent("active.json") }

  init(roots: [RimeDataRole: URL], journalRoot: URL,
       checkpoint: ((String) throws -> Void)? = nil) {
    self.roots = roots.mapValues { $0.standardizedFileURL }
    self.journalRoot = journalRoot.standardizedFileURL
    self.checkpoint = checkpoint
  }

  static func exists(_ url: URL) throws -> Bool {
    do {
      _ = try FileManager.default.attributesOfItem(atPath: url.path)
      return true
    } catch {
      let e = error as NSError
      if e.domain == NSCocoaErrorDomain &&
        (e.code == CocoaError.Code.fileNoSuchFile.rawValue || e.code == CocoaError.Code.fileReadNoSuchFile.rawValue) {
        return false
      }
      throw error
    }
  }

  private func target(_ role: RimeDataRole) throws -> URL {
    guard let root = roots[role], root.path != "/" else {
      throw RimeDataTransactionError.unsafe("未知目标角色")
    }
    return root
  }

  private func artifact(_ entry: Entry, id: String, suffix: String) throws -> URL {
    try target(entry.role).deletingLastPathComponent()
      .appendingPathComponent(".minis-rime-\(id)-\(entry.role.rawValue)-\(suffix)", isDirectory: true)
  }

  private func validateRegistry() throws {
    try FileManager.validateRimeCopyAncestors(journalRoot)
    if try Self.exists(journalRoot) { try FileManager.validateRimeCopyTree(journalRoot) }
    let paths = roots.values.map { $0.standardizedFileURL.path }
    guard Set(paths).count == paths.count else { throw RimeDataTransactionError.unsafe("重复目标") }
    for a in paths {
      guard a != "/", !journalRoot.path.hasPrefix(a + "/"), a != journalRoot.path else {
        throw RimeDataTransactionError.unsafe("日志与目标重叠")
      }
      for b in paths where a != b {
        guard !a.hasPrefix(b + "/") else { throw RimeDataTransactionError.unsafe("目标相互嵌套") }
      }
    }
  }

  private func validate(_ journal: Journal) throws {
    guard journal.version == 1,
          let id = UUID(uuidString: journal.id), id.uuidString == journal.id,
          !journal.entries.isEmpty, journal.entries.count <= RimeDataRole.allCases.count,
          Set(journal.entries.map(\.role)).count == journal.entries.count else {
      throw RimeDataTransactionError.unsafe("事务日志格式异常")
    }
    // Do this for ALL entries before touching even one role. An extension's
    // Documents directory differs from the main app's: fail closed and ask the
    // owning app to recover, never redirect its sandbox to this extension.
    for entry in journal.entries {
      guard try target(entry.role).path == entry.expectedRoot else {
        throw RimeDataTransactionError.recoveryRequired("事务属于另一沙盒，请打开原应用完成恢复")
      }
      let root = try target(entry.role)
      try FileManager.validateRimeCopyAncestors(root)
      if try Self.exists(root) { try FileManager.validateRimeCopyTree(root) }
      for suffix in ["stage", "previous"] {
        let item = try artifact(entry, id: journal.id, suffix: suffix)
        try FileManager.validateRimeCopyAncestors(item)
        if try Self.exists(item) { try FileManager.validateRimeCopyTree(item) }
      }
    }
  }

  static func syncURL(_ url: URL, directory: Bool) throws {
    let flags = O_RDONLY | O_NOFOLLOW | (directory ? O_DIRECTORY : 0)
    let fd = open(url.path, flags)
    guard fd >= 0 else { throw RimeDataTransactionError.io("open/fsync", errno) }
    defer { _ = close(fd) }
    guard fsync(fd) == 0 else { throw RimeDataTransactionError.io("fsync", errno) }
  }

  private func syncTree(_ root: URL) throws {
    try FileManager.validateRimeCopyTree(root)
    var directories = [root]
    var failure: Error?
    guard let items = fm.enumerator(at: root, includingPropertiesForKeys: nil,
      errorHandler: { _, error in failure = error; return false }) else {
      throw RimeDataTransactionError.unsafe("暂存目录不可读")
    }
    while let item = items.nextObject() as? URL {
      let attributes = try fm.attributesOfItem(atPath: item.path)
      if attributes[.type] as? FileAttributeType == .typeDirectory { directories.append(item) }
      else { try Self.syncURL(item, directory: false) }
    }
    if let failure { throw failure }
    for item in directories.reversed() { try Self.syncURL(item, directory: true) }
  }

  private func renameItem(_ source: URL, _ destination: URL) throws {
    guard !(try Self.exists(destination)) else { throw RimeDataTransactionError.unsafe("rename 目标已存在") }
    try FileManager.validateRimeCopyAncestors(source)
    try FileManager.validateRimeCopyAncestors(destination)
    // POSIX rename only; never FileManager's possible cross-volume copy fallback.
    guard rename(source.path, destination.path) == 0 else {
      throw RimeDataTransactionError.io("rename", errno)
    }
    try Self.syncURL(destination.deletingLastPathComponent(), directory: true)
  }

  private func write(_ journal: Journal) throws {
    let data = try JSONEncoder().encode(journal)
    let temporary = journalRoot.appendingPathComponent("journal-\(UUID().uuidString).tmp")
    let fd = open(temporary.path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, mode_t(0o600))
    guard fd >= 0 else { throw RimeDataTransactionError.io("create journal", errno) }
    var openDescriptor = true
    defer { if openDescriptor { _ = close(fd) } }
    try data.withUnsafeBytes { bytes in
      var offset = 0
      while offset < bytes.count {
        #if canImport(Darwin)
        let count = Darwin.write(fd, bytes.baseAddress!.advanced(by: offset), bytes.count - offset)
        #else
        let count = Glibc.write(fd, bytes.baseAddress!.advanced(by: offset), bytes.count - offset)
        #endif
        if count < 0 && errno == EINTR { continue }
        guard count > 0 else { throw RimeDataTransactionError.io("write journal", errno) }
        offset += count
      }
    }
    guard fsync(fd) == 0 else { throw RimeDataTransactionError.io("fsync journal", errno) }
    _ = close(fd)
    openDescriptor = false
    guard rename(temporary.path, logURL.path) == 0 else {
      throw RimeDataTransactionError.io("publish journal", errno)
    }
    try Self.syncURL(journalRoot, directory: true)
  }

  private func read() throws -> Journal? {
    guard try Self.exists(logURL) else { return nil }
    let attributes = try fm.attributesOfItem(atPath: logURL.path)
    guard attributes[.type] as? FileAttributeType == .typeRegular,
          ((attributes[.size] as? NSNumber)?.uint64Value ?? UInt64.max) <= 64 * 1024 else {
      throw RimeDataTransactionError.unsafe("事务日志类型或大小异常")
    }
    let journal = try JSONDecoder().decode(Journal.self, from: Data(contentsOf: logURL))
    try validate(journal)
    return journal
  }

  private func checkRollbackStates(_ journal: Journal) throws {
    for entry in journal.entries {
      let s = try Self.exists(artifact(entry, id: journal.id, suffix: "stage"))
      let p = try Self.exists(artifact(entry, id: journal.id, suffix: "previous"))
      let t = try Self.exists(target(entry.role))
      let valid = entry.hadOriginal
        ? ((s && !p && t) || (s && p && !t) || (!s && p && t))
        : (!p && ((s && !t) || (!s && t)))
      guard valid else { throw RimeDataTransactionError.recoveryRequired("事务树状态不一致，保留证据且停止") }
    }
  }

  private func rollback(_ input: Journal) throws {
    var journal = input
    try checkRollbackStates(journal)
    if journal.phase != .rollingBack {
      journal.phase = .rollingBack
      try write(journal)
    }
    for entry in journal.entries.reversed() {
      let root = try target(entry.role)
      let stage = try artifact(entry, id: journal.id, suffix: "stage")
      let previous = try artifact(entry, id: journal.id, suffix: "previous")
      if entry.hadOriginal {
        if try Self.exists(previous) {
          if try Self.exists(root) {
            try renameItem(root, stage)
            try checkpoint?("rollbackNewMoved:\(entry.role.rawValue)")
          }
          try renameItem(previous, root)
          try checkpoint?("rollbackOldRestored:\(entry.role.rawValue)")
        }
      } else if try Self.exists(root) {
        try renameItem(root, stage)
        try checkpoint?("rollbackNewMoved:\(entry.role.rawValue)")
      }
    }
    journal.phase = .rolledBack
    try write(journal)
    try checkpoint?("rolledBack")
    try cleanup(journal)
  }

  private func cleanup(_ journal: Journal) throws {
    // Validate EVERY terminal role before deleting even one retained tree.
    for entry in journal.entries {
      let t = try Self.exists(target(entry.role))
      let s = try Self.exists(artifact(entry, id: journal.id, suffix: "stage"))
      let p = try Self.exists(artifact(entry, id: journal.id, suffix: "previous"))
      if journal.phase == .committed {
        guard t, !s else { throw RimeDataTransactionError.recoveryRequired("已提交树缺失") }
      } else {
        guard journal.phase == .rolledBack, t == entry.hadOriginal, !p else {
          throw RimeDataTransactionError.recoveryRequired("回滚树未恢复完整")
        }
      }
    }
    for entry in journal.entries {
      for suffix in ["stage", "previous"] {
        let item = try artifact(entry, id: journal.id, suffix: suffix)
        if try Self.exists(item) {
          try fm.removeItem(at: item)
          try Self.syncURL(item.deletingLastPathComponent(), directory: true)
        }
      }
    }
    try checkpoint?("beforeJournalRemoval")
    try fm.removeItem(at: logURL)
    try Self.syncURL(journalRoot, directory: true)
  }

  @discardableResult
  func recover() throws -> RimeDataRecoveryDecision {
    try validateRegistry()
    guard let journal = try read() else { return .none }
    switch journal.phase {
    case .installing, .rollingBack:
      try rollback(journal)
      return .rolledBack
    case .rolledBack:
      try cleanup(journal)
      return .rolledBack
    case .committed:
      try cleanup(journal)
      return .committed
    }
  }

  @discardableResult
  func replace(_ replacements: [RimeDataReplacement]) throws -> RimeDataTransactionReceipt {
    try recover()
    guard !replacements.isEmpty,
          Set(replacements.map(\.role)).count == replacements.count else {
      throw RimeDataTransactionError.unsafe("空事务或重复角色")
    }
    // No writes, including stage directories, before all inputs are validated.
    for replacement in replacements {
      let root = try target(replacement.role)
      try FileManager.validateRimeCopyTree(replacement.source)
      try FileManager.validateRimeCopyAncestors(root)
      if try Self.exists(root) { try FileManager.validateRimeCopyTree(root) }
      let a = replacement.source.resolvingSymlinksInPath().standardizedFileURL.path
      let b = root.resolvingSymlinksInPath().standardizedFileURL.path
      guard a != b, !a.hasPrefix(b + "/"), !b.hasPrefix(a + "/") else {
        throw RimeDataTransactionError.unsafe("源与目标重叠")
      }
    }
    let id = UUID().uuidString
    let entries = try replacements.map {
      Entry(role: $0.role, hadOriginal: try Self.exists(target($0.role)), expectedRoot: try target($0.role).path)
    }
    var journal = Journal(version: 1, id: id, phase: .installing, entries: entries)
    try fm.createDirectory(at: journalRoot, withIntermediateDirectories: true)
    try Self.syncURL(journalRoot.deletingLastPathComponent(), directory: true)
    do {
      for (index, entry) in entries.enumerated() {
        let root = try target(entry.role)
        try fm.createDirectory(at: root.deletingLastPathComponent(), withIntermediateDirectories: true)
        let stage = try artifact(entry, id: id, suffix: "stage")
        guard !(try Self.exists(stage)), !(try Self.exists(artifact(entry, id: id, suffix: "previous"))) else {
          throw RimeDataTransactionError.unsafe("UUID 暂存碰撞")
        }
        try checkpoint?("beforeStage:\(entry.role.rawValue)")
        try fm.copyItem(at: replacements[index].source, to: stage)
        try syncTree(stage)
        try Self.syncURL(stage.deletingLastPathComponent(), directory: true)
        try checkpoint?("afterStage:\(entry.role.rawValue)")
      }
      try write(journal)
      try checkpoint?("journalPrepared")
      for entry in entries {
        let root = try target(entry.role)
        if entry.hadOriginal {
          try renameItem(root, artifact(entry, id: id, suffix: "previous"))
          try checkpoint?("oldMoved:\(entry.role.rawValue)")
        }
        try renameItem(artifact(entry, id: id, suffix: "stage"), root)
        try checkpoint?("newMoved:\(entry.role.rawValue)")
      }
      try checkpoint?("beforeCommit")
      journal.phase = .committed
      try write(journal)
    } catch {
      let operationError = error
      // A journal rename may succeed before fsync reports a failure. Inspect
      // the decision actually present; NEVER roll back a committed generation.
      do {
        if let persisted = try read() {
          if persisted.phase == .committed {
            return try finishCommit(persisted, warning: operationError.localizedDescription)
          }
          try rollback(persisted)
        } else {
          // Pre-log staging failure: live roots are untouched. Explicit cleanup
          // failure is not hidden and never reported as a successful operation.
          for entry in entries {
            let stage = try artifact(entry, id: id, suffix: "stage")
            if try Self.exists(stage) { try fm.removeItem(at: stage) }
          }
        }
      } catch {
        throw RimeDataTransactionError.rollbackFailed(operation: operationError.localizedDescription,
                                                      rollback: error.localizedDescription)
      }
      throw operationError
    }
    return try finishCommit(journal)
  }

  private func finishCommit(_ journal: Journal, warning: String? = nil) throws -> RimeDataTransactionReceipt {
    do {
      try checkpoint?("committed")
      try cleanup(journal)
      return RimeDataTransactionReceipt(id: journal.id, cleanupPending: false, warning: warning)
    } catch {
      // The explicit commit decision is irreversible. Retain log + old trees
      // and expose the cleanup warning instead of claiming a failed rollback.
      return RimeDataTransactionReceipt(id: journal.id, cleanupPending: true,
                                        warning: error.localizedDescription)
    }
  }
}

public enum RimeDataRecoveryDecision: String { case none, rolledBack, committed }
public struct RimeDataTransactionReceipt {
  public let id: String
  public let cleanupPending: Bool
  public let warning: String?
}

#if !MINIS_WORD_HOST_FIXTURE
public extension FileManager {
  /// Must be called AFTER acquiring the common exclusive lease, BEFORE any
  /// Rime start/deploy/sync/reset, backup, restore, Finder or import operation.
  /// Propagate failure: never start an engine on failed/foreign-owner recovery.
  @discardableResult
  static func recoverRimeDataTransactions() throws -> RimeDataRecoveryDecision {
    try productionRimeTransaction().recover()
  }

  @discardableResult
  static func replaceRimeDataTrees(_ replacements: [RimeDataReplacement]) throws -> RimeDataTransactionReceipt {
    try productionRimeTransaction().replace(replacements)
  }

  internal static var rimeTransactionRoots: [RimeDataRole: URL] {
    [.sandboxSupport: sandboxSharedSupportDirectory, .sandboxUser: sandboxUserDataDirectory,
     .sharedSupport: appGroupSharedSupportDirectoryURL, .sharedUser: appGroupUserDataDirectoryURL]
  }
  private static func productionRimeTransaction() -> RimeDataTransaction {
    RimeDataTransaction(roots: rimeTransactionRoots,
      journalRoot: shareURL.deletingLastPathComponent().appendingPathComponent(".minis-rime-transactions", isDirectory: true))
  }
}
#endif

extension RimeDataTransaction {
  static func recoverBeforeReading(_ destination: URL) throws {
    #if !MINIS_WORD_HOST_FIXTURE
    if FileManager.rimeTransactionRoots.values.contains(where: {
      $0.standardizedFileURL.path == destination.standardizedFileURL.path
    }) {
      try FileManager.recoverRimeDataTransactions()
      return
    }
    #endif
    let log = destination.deletingLastPathComponent()
      .appendingPathComponent(".\(destination.lastPathComponent).minis-rime-transaction", isDirectory: true)
    try RimeDataTransaction(roots: [.sandboxUser: destination], journalRoot: log).recover()
  }

  /// Existing generic filesystem API: production Rime roots always use the
  /// global role registry. Only scratch/non-Rime destinations use a journal
  /// bound to the caller's exact destination, never paths read from that log.
  @discardableResult
  static func replaceTree(from source: URL, to destination: URL) throws -> RimeDataTransactionReceipt {
    #if !MINIS_WORD_HOST_FIXTURE
    let path = destination.standardizedFileURL.path
    if let role = FileManager.rimeTransactionRoots.first(where: { $0.value.standardizedFileURL.path == path })?.key {
      return try FileManager.replaceRimeDataTrees([.init(role, from: source)])
    }
    for root in FileManager.rimeTransactionRoots.values {
      let protected = root.standardizedFileURL.path
      guard !path.hasPrefix(protected + "/"), !protected.hasPrefix(path + "/") else {
        throw RimeDataTransactionError.unsafe("禁止绕过整树事务修改 Rime 子目录或祖先")
      }
    }
    #endif
    let log = destination.deletingLastPathComponent()
      .appendingPathComponent(".\(destination.lastPathComponent).minis-rime-transaction", isDirectory: true)
    let transaction = RimeDataTransaction(roots: [.sandboxUser: destination], journalRoot: log)
    return try transaction.replace([.init(.sandboxUser, from: source)])
  }
}

// MARK: - Portable ZIP preflight (actual ZIPFoundation extraction is in FileManager+)

public struct RimeArchiveLimits {
  public let entries: Int
  public let archiveBytes: UInt64
  public let expandedBytes: UInt64
  public let fileBytes: UInt64
  public init(entries: Int = 100_000, archiveBytes: UInt64 = 512 * 1024 * 1024,
              expandedBytes: UInt64 = 2 * 1024 * 1024 * 1024,
              fileBytes: UInt64 = 512 * 1024 * 1024) {
    self.entries = entries; self.archiveBytes = archiveBytes
    self.expandedBytes = expandedBytes; self.fileBytes = fileBytes
  }
}

struct RimeZIPRecord {
  let name: Data
  let utf8: Bool
  let directory: Bool
  let expandedBytes: UInt64
  let checksum: UInt32
}

struct RimeArchivePathRegistry {
  private var types: [String: Bool] = [:]
  private var spellings: [String: String] = [:]
  private var explicit = Set<String>()

  mutating func register(_ path: String, directory: Bool) throws -> String {
    guard !path.isEmpty, !path.hasPrefix("/"), !path.contains("\\"),
          !path.contains(":"), path.utf8.count <= 4096,
          !path.unicodeScalars.contains(where: { $0.value < 32 || $0.value == 127 }) else {
      throw RimeDataTransactionError.unsafe("ZIP 路径非法")
    }
    var parts = path.split(separator: "/", omittingEmptySubsequences: false).map(String.init)
    if directory && parts.last == "" { parts.removeLast() }
    guard !parts.isEmpty, parts.count <= 64,
          parts.allSatisfy({ !$0.isEmpty && $0 != "." && $0 != ".." && $0.utf8.count <= 255 &&
            !$0.lowercased().hasPrefix(".minis-") }) else {
      throw RimeDataTransactionError.unsafe("ZIP 路径越界或使用保留名")
    }
    let relative = parts.joined(separator: "/")
    let keys = parts.map { $0.precomposedStringWithCanonicalMapping.lowercased() }
    for index in keys.indices {
      let key = keys[0...index].joined(separator: "/")
      let spelling = parts[0...index].joined(separator: "/")
      if let previous = spellings[key], previous != spelling {
        throw RimeDataTransactionError.unsafe("ZIP 路径层级存在大小写或 Unicode 别名")
      }
      spellings[key] = spelling
      let isDirectory = index < keys.count - 1 || directory
      if let existing = types[key], existing != isDirectory {
        throw RimeDataTransactionError.unsafe("ZIP 文件与父目录冲突")
      }
      if index == keys.count - 1 {
        guard explicit.insert(key).inserted else { throw RimeDataTransactionError.unsafe("ZIP 重复或大小写别名路径") }
      }
      types[key] = isDirectory
    }
    return relative
  }
}

/// Read-only central-directory validation. ZIPFoundation 0.9.16 maps FIFO,
/// device, socket and unknown Unix modes to `.file`; inspect the raw type bits
/// before using its public Entry API. ZIP64/multivolume/encrypted archives are
/// intentionally rejected rather than guessed. No decompressor is reimplemented.
enum RimeZIPPreflight {
  static func records(_ data: Data, limits: RimeArchiveLimits) throws -> [RimeZIPRecord] {
    func reject() -> RimeDataTransactionError { .unsafe("ZIP 结构、类型或解压配额异常") }
    guard limits.entries > 0, data.count >= 22, UInt64(data.count) <= limits.archiveBytes else { throw reject() }
    func u16(_ index: Int) throws -> UInt16 {
      guard index >= 0, index <= data.count - 2 else { throw reject() }
      return UInt16(data[index]) | UInt16(data[index + 1]) << 8
    }
    func u32(_ index: Int) throws -> UInt32 {
      UInt32(try u16(index)) | UInt32(try u16(index + 2)) << 16
    }
    var end: Int?
    for offset in stride(from: data.count - 22, through: max(0, data.count - 65_557), by: -1) {
      if try u32(offset) == 0x06054b50,
         offset + 22 + Int(try u16(offset + 20)) == data.count { end = offset; break }
    }
    guard let end else { throw reject() }
    let disk = try u16(end + 4), startDisk = try u16(end + 6)
    let countOnDisk = try u16(end + 8), count = try u16(end + 10)
    let size = try u32(end + 12), start = try u32(end + 16)
    guard disk == 0, startDisk == 0, countOnDisk == count, count != .max,
          Int(count) <= limits.entries, size != .max, start != .max,
          UInt64(start) + UInt64(size) == UInt64(end) else { throw reject() }
    var cursor = Int(start)
    var records: [RimeZIPRecord] = []
    var expanded: UInt64 = 0
    for _ in 0..<Int(count) {
      guard cursor >= 0, cursor <= end - 46, try u32(cursor) == 0x02014b50 else { throw reject() }
      let osType = try u16(cursor + 4) >> 8
      let flags = try u16(cursor + 8), method = try u16(cursor + 10)
      let checksum = try u32(cursor + 16), compressed = try u32(cursor + 20), bytes = try u32(cursor + 24)
      let nameLength = Int(try u16(cursor + 28)), extraLength = Int(try u16(cursor + 30))
      let commentLength = Int(try u16(cursor + 32)), entryDisk = try u16(cursor + 34)
      let external = try u32(cursor + 38), localOffset = try u32(cursor + 42)
      let next = cursor + 46 + nameLength + extraLength + commentLength
      guard next <= end, nameLength > 0, flags & 0x2041 == 0, method == 0 || method == 8,
            entryDisk == 0, localOffset != .max, compressed != .max, bytes != .max,
            UInt64(localOffset) + 30 <= UInt64(start), UInt64(bytes) <= limits.fileBytes else { throw reject() }
      // Raw Unix type bits must be absent, regular, or directory. This also
      // rejects a symlink disguised by a trailing slash and unsupported OS types.
      guard osType == 0 || osType == 3 || osType == 19 else { throw reject() }
      let mode = (external >> 16) & 0xf000
      guard mode == 0 || mode == 0x8000 || mode == 0x4000 else { throw reject() }
      let name = data.subdata(in: (cursor + 46)..<(cursor + 46 + nameLength))
      guard !name.contains(0) else { throw reject() }
      let slash = name.last == 47
      let directory = mode == 0x4000 || (mode == 0 && (slash || (osType == 0 && external & 0x10 != 0)))
      guard !(mode == 0x8000 && slash), !directory || (bytes == 0 && compressed == 0 && checksum == 0),
            UInt64(bytes) <= limits.expandedBytes,
            expanded <= limits.expandedBytes - UInt64(bytes) else { throw reject() }
      expanded += UInt64(bytes)
      let utf8 = flags & 0x800 != 0
      if utf8, String(data: name, encoding: .utf8) == nil { throw reject() }
      records.append(RimeZIPRecord(name: name, utf8: utf8, directory: directory,
                                   expandedBytes: UInt64(bytes), checksum: checksum))
      cursor = next
    }
    guard cursor == end else { throw reject() }
    return records
  }
}
