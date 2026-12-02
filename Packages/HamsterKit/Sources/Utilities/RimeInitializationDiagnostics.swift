import Foundation

/// Local, bounded startup diagnostics only. Never stores paths, YAML, dictionary
/// contents, localized error text, NSError.userInfo, or configuration values.
/// A `returned` event means only that the Swift operation returned, not that
/// Rime, UserDefaults, cross-process delivery, or visible input was verified.
public final class RimeInitializationDiagnostics {
  public enum Stage: String, Codable {
    case load, bootstrapLease, supportInitialization, defaultConfiguration
    case launchLease, launchRecovery, restoredConfiguration, migrationConfiguration
    case firstRunLease, userInitialization, backupDirectory
    case archiveSource, archiveWorkspace, archiveCopy, archivePreflight
    case archiveEntries, archiveExtraction, archiveTree, archiveCleanup
    case supportPublication, userStage, userPublication
    case deploymentLease, deploymentRecovery, deploymentRestore
    case deploymentCloud, deploymentDictionaries, deploymentDirectories
    case deploymentEngine, deploymentConfiguration, deploymentSupport, deploymentUser

    var title: String {
      switch self {
      case .load: return "启动准备"
      case .bootstrapLease, .launchLease, .firstRunLease, .deploymentLease: return "取得词库使用权"
      case .supportInitialization: return "准备内置基础资源"
      case .defaultConfiguration: return "读取或保存默认设置"
      case .launchRecovery, .deploymentRecovery: return "恢复未完成的数据事务"
      case .restoredConfiguration, .deploymentRestore: return "发布待恢复的设置"
      case .migrationConfiguration: return "合并旧版设置"
      case .userInitialization: return "准备内置输入方案"
      case .backupDirectory: return "准备备份目录"
      case .archiveSource: return "检查压缩包和上级目录"
      case .archiveWorkspace: return "创建解压临时目录"
      case .archiveCopy: return "读取压缩包"
      case .archivePreflight: return "检查压缩包结构"
      case .archiveEntries: return "检查压缩包文件名和类型"
      case .archiveExtraction: return "解压并校验压缩包"
      case .archiveTree: return "检查解压后的目录"
      case .archiveCleanup: return "清理解压临时目录"
      case .supportPublication: return "提交基础资源"
      case .userStage: return "暂存方案并保留已有词库"
      case .userPublication: return "提交输入方案"
      case .deploymentCloud: return "读取云端方案"
      case .deploymentDictionaries: return "保留已有键盘词库"
      case .deploymentDirectories: return "准备编译目录"
      case .deploymentEngine: return "编译输入方案"
      case .deploymentConfiguration: return "合并部署设置"
      case .deploymentSupport: return "发布键盘基础资源"
      case .deploymentUser: return "发布键盘方案和词库"
      }
    }
  }

  public enum Resource: String, Codable {
    case none, sharedSupport, userData
    var title: String {
      switch self {
      case .none: return ""
      case .sharedSupport: return "（内置基础资源）"
      case .userData: return "（内置输入方案）"
      }
    }
  }

  struct Failure: Codable {
    let domain: String
    let code: Int
    let posixCode: Int32?

    init(_ error: Error) {
      // These enums contain free-form strings: never serialize those strings.
      if let lease = error as? RimeDataLeaseError {
        domain = "RimeDataLeaseError"
        switch lease {
        case .appGroupUnavailable: code = 1; posixCode = nil
        case let .openFailed(value): code = 2; posixCode = value
        case .busy: code = 3; posixCode = nil
        case let .lockFailed(value): code = 4; posixCode = value
        case .cancelled: code = 5; posixCode = nil
        }
      } else if let transaction = error as? RimeDataTransactionError {
        domain = "RimeDataTransactionError"
        switch transaction {
        case .unsafe: code = 1; posixCode = nil
        case let .io(_, value): code = 2; posixCode = value
        case .recoveryRequired: code = 3; posixCode = nil
        case .rollbackFailed: code = 4; posixCode = nil
        }
      } else {
        let failure = error as NSError
        // Domains are identifiers, not arbitrary user-supplied descriptions.
        let known = [NSCocoaErrorDomain, NSPOSIXErrorDomain, NSURLErrorDomain,
                     "Swift.CancellationError", "ZIPFoundation.Archive.ArchiveError"]
        domain = known.contains(failure.domain) ? failure.domain : "OtherErrorDomain"
        code = failure.code
        posixCode = (failure.userInfo[NSUnderlyingErrorKey] as? NSError).flatMap {
          $0.domain == NSPOSIXErrorDomain ? Int32(exactly: $0.code) : nil
        }
      }
    }
  }

  enum Outcome: String, Codable { case started, returned, failed }
  struct Record: Codable {
    let run: String
    let time: TimeInterval
    let stage: Stage
    let resource: Resource
    let outcome: Outcome
    let failure: Failure?
    let resources: [String: Bool]?
  }

  public static let disabled = RimeInitializationDiagnostics(store: nil, snapshot: { [:] })
  private let identity = UUID().uuidString
  private let store: RimeInitializationDiagnosticStore?
  private let snapshot: () -> [String: Bool]
  private let stateLock = NSLock()
  private var firstFailure: (Stage, Resource)?
  private var logWriteFailed = false

  public convenience init() {
    self.init(store: RimeInitializationDiagnosticStore.production, snapshot: Self.resourceSnapshot)
  }

  init(store: RimeInitializationDiagnosticStore?, snapshot: @escaping () -> [String: Bool]) {
    self.store = store
    self.snapshot = snapshot
  }

  public func perform<T>(_ stage: Stage, resource: Resource = .none,
                         _ operation: () throws -> T) rethrows -> T {
    begin(stage, resource: resource)
    do {
      let result = try operation()
      returned(stage, resource: resource)
      return result
    } catch {
      failed(error, at: stage, resource: resource)
      throw error // Never wrap, suppress, retry, or reclassify the real error.
    }
  }

  public func begin(_ stage: Stage, resource: Resource = .none) {
    record(stage, resource, .started, nil)
  }

  public func returned(_ stage: Stage, resource: Resource = .none) {
    record(stage, resource, .returned, nil)
  }

  public func failed(_ error: Error, at stage: Stage, resource: Resource = .none) {
    guard store != nil else { return }
    stateLock.lock()
    if firstFailure == nil { firstFailure = (stage, resource) }
    stateLock.unlock()
    record(stage, resource, .failed, Failure(error))
  }

  public func failureMessage(for error: Error) -> String {
    stateLock.lock()
    let site = firstFailure ?? (.load, .none)
    let missingLog = logWriteFailed
    stateLock.unlock()
    let reason: String
    if error is CancellationError {
      reason = "本次操作已取消。"
    } else if let lease = error as? RimeDataLeaseError {
      switch lease {
      case .busy: reason = "词库仍在使用，已停止本次导入。"
      case .appGroupUnavailable: reason = "共享目录暂不可用。"
      case .cancelled: reason = "本次操作已取消。"
      default: reason = "无法取得词库使用权。"
      }
    } else if let transaction = error as? RimeDataTransactionError {
      switch transaction {
      case .unsafe: reason = "安全检查未通过，已停止以保护词库。"
      case .recoveryRequired: reason = "数据恢复尚未完成，已停止以保护词库。"
      case .rollbackFailed: reason = "回滚尚未完成，已停止以保护词库。"
      case .io: reason = "文件读写未完成。"
      }
    } else {
      reason = "该步骤未完成，请保留本机诊断记录。"
    }
    return "导入未完成：\(site.0.title)\(site.1.title)。\(reason)" +
      (missingLog ? "本机诊断日志未能完整保存。" : "")
  }

  private func record(_ stage: Stage, _ resource: Resource, _ outcome: Outcome, _ failure: Failure?) {
    guard let store else { return }
    let flags = failure != nil || stage == .load || stage == .bootstrapLease ? snapshot() : nil
    let event = Record(run: identity, time: Date().timeIntervalSince1970, stage: stage,
      resource: resource, outcome: outcome, failure: failure, resources: flags)
    if !store.append(event) {
      stateLock.lock(); logWriteFailed = true; stateLock.unlock()
    }
  }

  private static func resourceSnapshot() -> [String: Bool] {
    let fm = FileManager.default
    let bundle = Bundle.main.bundleURL.appendingPathComponent(HamsterConstants.rimeSharedSupportPathName)
    let documents = fm.urls(for: .documentDirectory, in: .userDomainMask).first
    let group = fm.containerURL(forSecurityApplicationGroupIdentifier: HamsterConstants.appGroupName)
    func exists(_ base: URL?, _ path: String) -> Bool {
      guard let base else { return false }
      return fm.fileExists(atPath: base.appendingPathComponent(path).path)
    }
    return ["supportZIP": exists(bundle, HamsterConstants.inputSchemaZipFile),
      "userZIP": exists(bundle, HamsterConstants.userDataZipFile),
      "sandboxSupport": exists(documents, HamsterConstants.rimeSharedSupportPathName),
      "sandboxUser": exists(documents, HamsterConstants.rimeUserPathName),
      "supportConfiguration": exists(documents, HamsterConstants.rimeSharedSupportPathName + "/hamster.yaml"),
      "restoredConfigurationPending": exists(documents, HamsterConstants.rimeUserPathName + "/.minis-restored-app-configuration.pending"),
      "appGroupAvailable": group != nil,
      "sharedSupport": exists(group, "InputSchema/" + HamsterConstants.rimeSharedSupportPathName),
      "sharedUser": exists(group, "InputSchema/" + HamsterConstants.rimeUserPathName),
      "transactionJournal": exists(group, ".minis-rime-transactions/active.json")]
  }
}

/// One process's private sandbox log. This lock protects the log ONLY; it is not
/// a substitute for RimeDataLease. Diagnostics never writes a Rime/AppGroup tree.
final class RimeInitializationDiagnosticStore {
  static let production = RimeInitializationDiagnosticStore(directory:
    FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first?
      .appendingPathComponent("ImportDiagnostics", isDirectory: true))
  private static let writeLock = NSLock()
  private let directory: URL?
  private let maxRecords: Int
  private let maxBytes: Int

  init(directory: URL?, maxRecords: Int = 96, maxBytes: Int = 64 * 1024) {
    self.directory = directory
    self.maxRecords = max(1, maxRecords)
    self.maxBytes = max(1024, maxBytes)
  }

  @discardableResult
  func append(_ record: RimeInitializationDiagnostics.Record) -> Bool {
    Self.writeLock.lock()
    defer { Self.writeLock.unlock() }
    do {
      guard let directory else { return false }
      let fm = FileManager.default
      let file = directory.appendingPathComponent("initialization.json")
      try FileManager.validateRimeCopyAncestors(file)
      try fm.createDirectory(at: directory, withIntermediateDirectories: true,
        attributes: [.posixPermissions: 0o700])
      try fm.setAttributes([.posixPermissions: 0o700], ofItemAtPath: directory.path)
      var records: [RimeInitializationDiagnostics.Record] = []
      if try RimeDataTransaction.exists(file) {
        let attributes = try fm.attributesOfItem(atPath: file.path)
        guard attributes[.type] as? FileAttributeType == .typeRegular else { return false }
        if let size = attributes[.size] as? NSNumber, size.intValue <= maxBytes {
          // An incomplete diagnostic file is replaceable; no import data is
          // touched. Never read an unbounded file just to rotate a log.
          records = (try? JSONDecoder().decode([RimeInitializationDiagnostics.Record].self,
            from: Data(contentsOf: file))) ?? []
        }
      }
      records.append(record)
      records = Array(records.suffix(maxRecords))
      let encoder = JSONEncoder()
      encoder.outputFormatting = [.sortedKeys]
      var data = try encoder.encode(records)
      while data.count > maxBytes && records.count > 1 {
        records.removeFirst()
        data = try encoder.encode(records)
      }
      guard data.count <= maxBytes else { return false }
      try data.write(to: file, options: .atomic)
      try fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file.path)
      return true
    } catch {
      // Logging failure must never change lease, transaction, or import result.
      return false
    }
  }
}
