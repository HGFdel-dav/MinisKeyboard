//
//  File.swift
//
//
//  Created by morse on 2023/7/4.
//

import CommonCrypto
import Foundation
import os
import ZIPFoundation

/// FileManager 扩展
public extension FileManager {
  /// 创建文件夹
  /// override: 当目标文件夹存在时，是否覆盖
  /// dst: 目标文件夹URL
  static func createDirectory(override: Bool = false, dst: URL) throws {
    let fm = FileManager.default
    try validateRimeCopyAncestors(dst)
    if override {
      let path = dst.standardizedFileURL.path
      let protected = rimeTransactionRoots.values.contains { root in
        let base = root.standardizedFileURL.path
        return path == base || path.hasPrefix(base + "/") || base.hasPrefix(path + "/")
      }
      guard !protected, !dst.pathComponents.contains(where: { $0.hasSuffix(".userdb") }) else {
        throw RimeDataTransactionError.unsafe("禁止旧入口先删 Rime 树；请使用完整事务或安全重置接口")
      }
    }
    if fm.fileExists(atPath: dst.path) {
      if override {
        try fm.removeItem(atPath: dst.path)
      } else {
        return
      }
    }
    try fm.createDirectory(
      at: dst,
      withIntermediateDirectories: true,
      attributes: nil
    )
  }

  /// Complete-tree replacement with a recoverable role-bound journal. The
  /// caller must own the exclusive lease for production Rime destinations.
  static func copyDirectory(override: Bool = false, src: URL, dst: URL) throws {
    try RimeDataTransaction.recoverBeforeReading(dst)
    try FileManager.validateRimeCopyTree(src)
    try FileManager.validateRimeCopyAncestors(dst)
    if try RimeDataTransaction.exists(dst) {
      try FileManager.validateRimeCopyTree(dst)
      guard override else { return }
    }
    try RimeDataTransaction.replaceTree(from: src, to: dst)
  }

  /// 增量复制
  /// 增量是指文件名相同且内容相同的文件会跳过，如果是目录，则会比较目录下的内容
  /// filterRegex: 正则表达式，用来过滤复制的文件，true: 需要过滤
  /// filterMatchBreak: 匹配后是否跳过 true 表示跳过匹配文件, 只拷贝非匹配的文件 false 表示只拷贝匹配文件
  static func incrementalCopy(
    src: URL,
    dst: URL,
    filterRegex: [String] = [],
    filterMatchBreak: Bool = true,
    override: Bool = true
  ) throws {
    let fm = FileManager.default
    try validateRimeCopyTree(src)
    try validateRimeCopyAncestors(dst)
    if try RimeDataTransaction.exists(dst) { try validateRimeCopyTree(dst) }
    // Legacy incremental APIs are not database transactions. Fail safely if
    // called on any DB unit or a tree containing one; use the staged APIs.
    for root in [src, dst] {
      guard !root.pathComponents.contains(where: { $0.hasSuffix(".userdb") }) else {
        throw RimeDataTransactionError.unsafe("增量入口禁止修改数据库单元")
      }
      if try RimeDataTransaction.exists(root), let entries = fm.enumerator(at: root, includingPropertiesForKeys: nil) {
        while let entry = entries.nextObject() as? URL {
          guard !entry.lastPathComponent.hasSuffix(".userdb") else {
            throw RimeDataTransactionError.unsafe("请通过完整数据库事务复制词库")
          }
        }
      }
    }
    // 递归获取全部文件
    guard let srcFiles = fm.enumerator(at: src, includingPropertiesForKeys: [.isDirectoryKey]) else { return }
    guard let dstFiles = fm.enumerator(at: dst, includingPropertiesForKeys: [.isDirectoryKey]) else { return }

    let dstFilesMapping = dstFiles.allObjects.compactMap { $0 as? URL }.reduce(into: [String: URL]()) { $0[$1.path.replacingOccurrences(of: dst.path, with: "")] = $1 }
    let srcPrefix = src.path

    while let file = srcFiles.nextObject() as? URL {
      // 正则过滤: true 表示正则匹配成功，false 表示没有匹配正则
      let match = !(filterRegex.first(where: { file.path.isMatch(regex: $0) }) ?? "").isEmpty

      // 匹配且需要跳过匹配项, 这是过滤的默认行为
      if match, filterMatchBreak {
        Logger.statistics.debug("filter filterRegex: \(filterRegex), filterMatchBreak: \(filterMatchBreak), file: \(file.path)")
        continue
      }

      // 不匹配且设置了不跳过匹配项，这是反向过滤行为，即只copy匹配过滤项文件
      if !filterRegex.isEmpty, !match, !filterMatchBreak {
        Logger.statistics.debug("filter filterRegex: \(filterRegex), match: \(match), filterMatchBreak: \(filterMatchBreak), file: \(file.path)")
        continue
      }

      let isDirectory = (try? file.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) ?? false
      let relativePath = file.path.hasPrefix(srcPrefix) ? file.path.replacingOccurrences(of: srcPrefix, with: "") : file.path.replacingOccurrences(of: "/private" + srcPrefix, with: "")

      let dstFile = dstFilesMapping[relativePath] ?? dst.appendingPathComponent(relativePath, isDirectory: isDirectory)

      if fm.fileExists(atPath: dstFile.path) {
        // 目录不比较内容
        if isDirectory {
          continue
        }

        if fm.contentsEqual(atPath: file.path, andPath: dstFile.path) {
          continue // 文件已存在, 且内容相同，跳过
        }

        if override {
          try fm.removeItem(at: dstFile)
        }
      }

      if !fm.fileExists(atPath: dstFile.deletingLastPathComponent().path) {
        try FileManager.createDirectory(dst: dstFile.deletingLastPathComponent())
      }

      if isDirectory {
        try FileManager.createDirectory(dst: dstFile)
        continue
      }

      Logger.statistics.debug("incrementalCopy copy file: \(file.path) dst: \(dstFile.path)")
      try fm.copyItem(at: file, to: dstFile)
    }
  }
}

// MARK: zip/unzip

/// A private extraction workspace. Removing it never removes the original ZIP.
public struct RimeArchiveStage {
  public let directory: URL
  private let workspace: URL
  fileprivate init(directory: URL, workspace: URL) { self.directory = directory; self.workspace = workspace }
  public func remove() throws { try FileManager.default.removeItem(at: workspace) }
}

public extension FileManager {
  func unzip(_ data: Data, dst: URL) async throws {
    let limits = RimeArchiveLimits()
    guard UInt64(data.count) <= limits.archiveBytes else { throw RimeDataTransactionError.unsafe("ZIP 超过大小限制") }
    let zip = temporaryDirectory.appendingPathComponent(".minis-import-\(UUID().uuidString).zip")
    try FileManager.validateRimeCopyAncestors(zip)
    try data.write(to: zip, options: .withoutOverwriting)
    defer { try? removeItem(at: zip) }
    try await unzip(zip, dst: dst)
  }

  /// The former import bypass wrote entry.path directly into live Rime files
  /// and skipped CRC. It now uses the SAME isolated bounded extractor as restore,
  /// then publishes a complete tree while preserving existing personal DBs.
  func unzip(_ zipURL: URL, dst: URL) async throws {
    let extracted = try extractRimeArchive(at: zipURL)
    defer { try? extracted.remove() }
    try Task.checkCancellation()
    let stage = try Self.makeRimeUserDataStage(from: extracted.directory, to: dst, mode: .preserveDatabases)
    defer { try? removeItem(at: stage.directory) }
    try RimeDataTransaction.replaceTree(from: stage.directory, to: dst)
  }

  /// All paths/types/quotas are preflighted BEFORE extraction; actual bytes and
  /// CRC are checked while streaming. No archive-supplied permissions, links,
  /// file types or target paths are applied. Caller owns the returned workspace.
  /// Unlike the old import bypass, official ZIPFoundation unzipItem already had
  /// a containment check and default CRC; this additionally constrains structure,
  /// special modes, aliases, resource limits and application-owned publication.
  func extractRimeArchive(at zipURL: URL, limits: RimeArchiveLimits = .init()) throws -> RimeArchiveStage {
    let scoped = zipURL.startAccessingSecurityScopedResource()
    defer { if scoped { zipURL.stopAccessingSecurityScopedResource() } }
    try Self.validateRimeCopyAncestors(zipURL)
    let sourceAttributes = try attributesOfItem(atPath: zipURL.path)
    guard sourceAttributes[.type] as? FileAttributeType == .typeRegular else {
      throw RimeDataTransactionError.unsafe("ZIP 必须是普通文件")
    }
    let workspace = temporaryDirectory.appendingPathComponent(".minis-rime-zip-\(UUID().uuidString)", isDirectory: true)
    try Self.validateRimeCopyAncestors(workspace)
    try createDirectory(at: workspace, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
    do {
      let localZip = workspace.appendingPathComponent("archive.zip")
      guard createFile(atPath: localZip.path, contents: nil, attributes: [.posixPermissions: 0o600]) else {
        throw CocoaError(.fileWriteUnknown)
      }
      let reader = try FileHandle(forReadingFrom: zipURL)
      defer { reader.closeFile() }
      let writer = try FileHandle(forWritingTo: localZip)
      defer { writer.closeFile() }
      var archiveBytes: UInt64 = 0
      while true {
        let chunk = try reader.read(upToCount: 64 * 1024) ?? Data()
        if chunk.isEmpty { break }
        guard UInt64(chunk.count) <= limits.archiveBytes,
              archiveBytes <= limits.archiveBytes - UInt64(chunk.count) else {
          throw RimeDataTransactionError.unsafe("ZIP 超过大小限制")
        }
        archiveBytes += UInt64(chunk.count)
        try writer.write(contentsOf: chunk)
      }
      try writer.synchronize()
      let records = try RimeZIPPreflight.records(Data(contentsOf: localZip, options: .mappedIfSafe), limits: limits)
      guard let archive = Archive(url: localZip, accessMode: .read) else { throw CocoaError(.fileReadCorruptFile) }
      var registry = RimeArchivePathRegistry()
      var entries: [(Entry, String, RimeZIPRecord)] = []
      for entry in archive {
        guard entries.count < records.count else { throw CocoaError(.fileReadCorruptFile) }
        let record = records[entries.count]
        guard entry.type != .symlink, (entry.type == .directory) == record.directory,
              entry.uncompressedSize == record.expandedBytes, entry.checksum == record.checksum else {
          throw RimeDataTransactionError.unsafe("ZIP 条目类型、大小或校验元数据不一致")
        }
        if record.utf8 || record.name.allSatisfy({ $0 < 128 }) {
          guard String(data: record.name, encoding: .utf8) == entry.path else { throw CocoaError(.fileReadCorruptFile) }
        }
        let relative = try registry.register(entry.path, directory: record.directory)
        entries.append((entry, relative, record))
      }
      guard entries.count == records.count else { throw CocoaError(.fileReadCorruptFile) }
      let directory = workspace.appendingPathComponent("contents", isDirectory: true)
      try createDirectory(at: directory, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
      var total: UInt64 = 0
      for (entry, relative, record) in entries {
        let output = directory.appendingPathComponent(relative).standardizedFileURL
        guard output.path.hasPrefix(directory.standardizedFileURL.path + "/") else { throw CocoaError(.fileReadInvalidFileName) }
        try Self.validateRimeCopyAncestors(output)
        if record.directory {
          try createDirectory(at: output, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
          continue
        }
        try createDirectory(at: output.deletingLastPathComponent(), withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        guard !(try RimeDataTransaction.exists(output)),
              createFile(atPath: output.path, contents: nil, attributes: [.posixPermissions: 0o600]) else { throw CocoaError(.fileWriteFileExists) }
        let handle = try FileHandle(forWritingTo: output)
        defer { handle.closeFile() }
        var written: UInt64 = 0
        let checksum = try archive.extract(entry, bufferSize: 64 * 1024, skipCRC32: false) { chunk in
          let count = UInt64(chunk.count)
          guard count <= record.expandedBytes, written <= record.expandedBytes - count,
                count <= limits.expandedBytes, total <= limits.expandedBytes - count else {
            throw RimeDataTransactionError.unsafe("ZIP 实际解压字节超限")
          }
          written += count; total += count
          try handle.write(contentsOf: chunk)
        }
        guard written == record.expandedBytes, checksum == record.checksum else { throw CocoaError(.fileReadCorruptFile) }
      }
      try Self.validateRimeCopyTree(directory)
      return RimeArchiveStage(directory: directory, workspace: workspace)
    } catch {
      let operation = error
      do { try removeItem(at: workspace) }
      catch { throw RimeDataTransactionError.rollbackFailed(operation: operation.localizedDescription, rollback: error.localizedDescription) }
      throw operation
    }
  }
}

// MARK: rime tempBackup

public extension FileManager {
  static var tempBackupDirectory: URL {
    FileManager.default.temporaryDirectory
      .appendingPathComponent("HamsterBackup")
  }

  static var tempSharedSupportDirectory: URL {
    tempBackupDirectory.appendingPathComponent("RIME").appendingPathComponent(HamsterConstants.rimeSharedSupportPathName)
  }

  static var tempUserDataDirectory: URL {
    tempBackupDirectory.appendingPathComponent("RIME").appendingPathComponent(HamsterConstants.rimeUserPathName)
  }

  static var tempAppConfigurationYaml: URL {
    tempBackupDirectory.appendingPathComponent("hamster.yaml")
  }

  static var tempSwipePlist: URL {
    tempBackupDirectory.appendingPathComponent("swipe.plist")
  }
}

// MARK: SHA256

public extension FileManager {
  /// 计算文件 SHA256 的值
  func sha256(filePath path: String) -> String {
    guard let fileHandle = FileHandle(forReadingAtPath: path) else { return "" }
    defer { fileHandle.closeFile() }

    var context = CC_SHA256_CTX()
    CC_SHA256_Init(&context)

    let bufferSize = 1024 * 1024
    while autoreleasepool(invoking: {
      let data = fileHandle.readData(ofLength: bufferSize)
      if !data.isEmpty {
        data.withUnsafeBytes { ptr in
          _ = CC_SHA256_Update(&context, ptr.baseAddress, CC_LONG(data.count))
        }
        return true
      } else {
        return false
      }
    }) {}

    var hash = [UInt8](repeating: 0, count: Int(CC_SHA256_DIGEST_LENGTH))
    CC_SHA256_Final(&hash, &context)

    return hash.map { String(format: "%02hhx", $0) }.joined()
  }
}

// MARK: 应用内文件路径及操作

public extension FileManager {
  // AppGroup共享目录
  // 注意：AppGroup已变为Keyboard复制方案使用的中转站
  // App内部使用位置在 Document 和 iCloud 下
  static var shareURL: URL {
    FileManager.default.containerURL(
      forSecurityApplicationGroupIdentifier: HamsterConstants.appGroupName)!
      .appendingPathComponent("InputSchema")
  }

  static var sandboxDirectory: URL {
    try! FileManager.default
      .url(for: .documentDirectory, in: .userDomainMask, appropriateFor: nil, create: true)
  }

  // AppGroup共享下: SharedSupport目录
  static var appGroupSharedSupportDirectoryURL: URL {
    shareURL.appendingPathComponent(
      HamsterConstants.rimeSharedSupportPathName, isDirectory: true
    )
  }

  // AppGroup共享下: userData目录
  static var appGroupUserDataDirectoryURL: URL {
    shareURL.appendingPathComponent(
      HamsterConstants.rimeUserPathName, isDirectory: true
    )
  }

  // 沙盒 Document 目录下备份目录
  static var appGroupBackupDirectory: URL {
    shareURL.appendingPathComponent("backups", isDirectory: true)
  }

  // AppGroup共享下：userData目录下: default.custom.yaml文件路径
  static var appGroupUserDataDefaultCustomYaml: URL {
    appGroupUserDataDirectoryURL.appendingPathComponent("default.custom.yaml")
  }

  // Sandbox下：userData目录下: default.custom.yaml文件路径
  static var sandboxUserDataDefaultCustomYaml: URL {
    sandboxUserDataDirectory.appendingPathComponent("default.custom.yaml")
  }

  // AppGroup共享下：userData目录下: installation.yaml文件路径
  static var appGroupInstallationYaml: URL {
    appGroupUserDataDirectoryURL.appendingPathComponent("installation.yaml")
  }

  // Sandbox下：userData目录下: installation.yaml文件路径
  static var sandboxInstallationYaml: URL {
    sandboxUserDataDirectory.appendingPathComponent("installation.yaml")
  }

  /// Sandbox/SharedSupport/hamster.yaml 文件
  static var hamsterConfigFileOnSandboxSharedSupport: URL {
    sandboxSharedSupportDirectory.appendingPathComponent("hamster.yaml")
  }

  /// Sandbox/Rime/hamster.yaml 文件
  static var hamsterConfigFileOnUserData: URL {
    sandboxUserDataDirectory.appendingPathComponent("hamster.yaml")
  }

  /// Sandbox/Rime/hamster.custom.yaml 文件
  static var hamsterPatchConfigFileOnUserData: URL {
    sandboxUserDataDirectory.appendingPathComponent("hamster.custom.yaml")
  }

  /// Sandbox/Rime/hamster.app.yaml 文件
  /// 用于存储应用配置
  /// 注意：此文件已废弃，应用操作产生的配置存储在 UserDefaults 中
  static var hamsterAppConfigFileOnUserData: URL {
    sandboxUserDataDirectory.appendingPathComponent("hamster.app.yaml")
  }

  /// Sandbox/Rime/hamster.all.yaml 文件
  static var hamsterAllConfigFileOnUserData: URL {
    sandboxUserDataDirectory.appendingPathComponent("hamster.all.yaml")
  }

  /// Sandbox/Rime/build/hamster.yaml 文件
  static var hamsterConfigFileOnBuild: URL {
    sandboxUserDataDirectory.appendingPathComponent("/build/hamster.yaml")
  }

  /// AppGroup/Rime/build/hamster.yaml 文件
  static var hamsterConfigFileOnAppGroupBuild: URL {
    appGroupUserDataDirectoryURL.appendingPathComponent("/build/hamster.yaml")
  }

  // 沙盒 Document 目录下 ShareSupport 目录
  static var sandboxSharedSupportDirectory: URL {
    sandboxDirectory
      .appendingPathComponent(HamsterConstants.rimeSharedSupportPathName, isDirectory: true)
  }

  // 沙盒 Document 目录下 userData 目录
  static var sandboxUserDataDirectory: URL {
    sandboxDirectory
      .appendingPathComponent(HamsterConstants.rimeUserPathName, isDirectory: true)
  }

  // 沙盒 Document 目录下备份目录
  static var sandboxBackupDirectory: URL {
    sandboxDirectory.appendingPathComponent("backups", isDirectory: true)
  }

  // 沙盒 Document 目录下日志目录
  static var sandboxRimeLogDirectory: URL {
    sandboxDirectory.appendingPathComponent("RIMELogger", isDirectory: true)
  }

  // 安装包ShareSupport资源目录
  static var appSharedSupportDirectory: URL {
    Bundle.main.bundleURL
      .appendingPathComponent(
        HamsterConstants.rimeSharedSupportPathName, isDirectory: true
      )
  }

  /// 初始 AppGroup 共享目录下SharedSupport目录资源
  static func initAppGroupSharedSupportDirectory(override: Bool = false) throws {
    try initSharedSupportDirectory(override: override, dst: appGroupSharedSupportDirectoryURL)
  }

  /// 初始沙盒目录下 SharedSupport 目录资源
  static func initSandboxSharedSupportDirectory(override: Bool = false) throws {
    guard !override else {
      throw RimeDataTransactionError.unsafe("旧分步重置已阻止；请使用 resetSandboxRimeDataPreservingDictionaries")
    }
    try initSharedSupportDirectory(override: false, dst: sandboxSharedSupportDirectory)
  }

  // 初始化 SharedSupport 目录资源
  private static func initSharedSupportDirectory(override: Bool = false, dst: URL) throws {
    try recoverRimeDataTransactions()
    try validateRimeCopyAncestors(dst)
    if try RimeDataTransaction.exists(dst), !override {
      try validateRimeCopyTree(dst)
      return
    }
    let zip = appSharedSupportDirectory.appendingPathComponent(HamsterConstants.inputSchemaZipFile)
    let extracted = try FileManager.default.extractRimeArchive(at: zip)
    defer { try? extracted.remove() }
    try RimeDataTransaction.replaceTree(from: extracted.directory, to: dst)
  }

  // 初始化 AppGroup 共享目录下 UserData 目录资源
  static func initAppGroupUserDataDirectory(override: Bool = false) throws {
    try FileManager.createDirectory(
      override: override, dst: appGroupUserDataDirectoryURL
    )
  }

  // 初始化沙盒目录下 UserData 目录资源
  static func initSandboxUserDataDirectory(override: Bool = false, unzip: Bool = false) throws {
    guard !override else {
      throw RimeDataTransactionError.unsafe("旧分步重置已阻止；请使用 resetSandboxRimeDataPreservingDictionaries")
    }
    try recoverRimeDataTransactions()
    if unzip {
      let zip = appSharedSupportDirectory.appendingPathComponent(HamsterConstants.userDataZipFile)
      let extracted = try FileManager.default.extractRimeArchive(at: zip)
      defer { try? extracted.remove() }
      let stage = try makeRimeUserDataStage(from: extracted.directory, to: sandboxUserDataDirectory, mode: .preserveDatabases)
      defer { try? FileManager.default.removeItem(at: stage.directory) }
      try replaceRimeDataTrees([.init(.sandboxUser, from: stage.directory)])
    } else {
      try FileManager.createDirectory(dst: sandboxUserDataDirectory)
    }
  }

  /// Safe reset replacement for the old pair of destructive init calls.
  /// Requires the existing exclusive lease and finalized Rime; preserves both
  /// existing sandbox and shared dictionaries, resetting only non-DB resources.
  static func resetSandboxRimeDataPreservingDictionaries() throws {
    try recoverRimeDataTransactions()
    let fm = FileManager.default
    let supportZip = appSharedSupportDirectory.appendingPathComponent(HamsterConstants.inputSchemaZipFile)
    let userZip = appSharedSupportDirectory.appendingPathComponent(HamsterConstants.userDataZipFile)
    let support = try fm.extractRimeArchive(at: supportZip)
    defer { try? support.remove() }
    let user = try fm.extractRimeArchive(at: userZip)
    defer { try? user.remove() }
    let supportStage = try makeRimeUserDataStage(from: support.directory,
      to: sandboxSharedSupportDirectory, mode: .importReplacingNonDatabases)
    defer { try? fm.removeItem(at: supportStage.directory) }
    let userStage = try makeRimeUserDataStage(from: user.directory,
      to: sandboxUserDataDirectory, mode: .importReplacingNonDatabases)
    defer { try? fm.removeItem(at: userStage.directory) }
    try replaceRimeDataTrees([.init(.sandboxSupport, from: supportStage.directory),
                              .init(.sandboxUser, from: userStage.directory)])
  }

  /// 初始化沙盒目录下 Backup 目录
  static func initSandboxBackupDirectory(override: Bool = false) throws {
    try FileManager.createDirectory(
      override: override, dst: sandboxBackupDirectory
    )
  }

  // 同步 AppGroup 共享目录下SharedSupport目录至沙盒目录
  static func syncAppGroupSharedSupportDirectoryToSandbox(override: Bool = false) throws {
    Logger.statistics.info("rime syncAppGroupSharedSupportDirectory: override \(override)")
    try FileManager.copyDirectory(override: override, src: appGroupSharedSupportDirectoryURL, dst: sandboxSharedSupportDirectory)
  }

  // 同步 AppGroup 共享目录下 UserData 目录至沙盒目录
  static func syncAppGroupUserDataDirectoryToSandbox(override: Bool = false) throws {
    Logger.statistics.info("rime syncAppGroupUserDataDirectory: override \(override)")
    try FileManager.copyDirectory(override: override, src: appGroupUserDataDirectoryURL, dst: sandboxUserDataDirectory)
  }

  // 同步 Sandbox 目录下 SharedSupport 目录至 AppGroup 目录
  static func syncSandboxSharedSupportDirectoryToAppGroup(override: Bool = false) throws {
    Logger.statistics.info("rime syncSandboxSharedSupportDirectoryToApGroup: override \(override)")
    try FileManager.copyDirectory(override: override, src: sandboxSharedSupportDirectory, dst: appGroupSharedSupportDirectoryURL)
  }

  // Sync application-owned files while preserving any existing Rime user DB.
  // Existing App Group .userdb units are authoritative; only absent units are seeded.
  static func syncSandboxUserDataDirectoryToAppGroup(override: Bool = false) throws {
    Logger.statistics.info("rime syncSandboxUserDataDirectoryToApGroup preserving userdb: override \(override)")
    if !override, FileManager.default.fileExists(atPath: appGroupUserDataDirectoryURL.path) {
      try FileManager.copyDirectory(override: false, src: sandboxUserDataDirectory, dst: appGroupUserDataDirectoryURL)
      return
    }
    try FileManager.syncSandboxUserDataPreservingDictionaries()
  }

  /// 拷贝 Sandbox 下 SharedSupport 目录至 AppGroup 下 SharedSupport 目录
  static func copySandboxSharedSupportDirectoryToAppGroup(_ filterRegex: [String] = [], filterMatchBreak: Bool = true) throws {
    Logger.statistics.info("rime copySandboxSharedSupportDirectoryToAppGroupSharedSupportDirectory: fileRegex \(filterRegex)")
    try FileManager.incrementalCopy(src: sandboxSharedSupportDirectory, dst: appGroupSharedSupportDirectoryURL, filterRegex: filterRegex, filterMatchBreak: filterMatchBreak)
  }

  /// 拷贝 Sandbox 下 UserData 目录至 AppGroup 下 UserData 目录
  static func copySandboxUserDataDirectoryToAppGroup(_ filterRegex: [String] = [], filterMatchBreak: Bool = true) throws {
    Logger.statistics.info("rime copySandboxUserDataDirectoryToAppGroupUserDirectory: filterRegex \(filterRegex)")
    try FileManager.incrementalCopy(src: sandboxUserDataDirectory, dst: appGroupUserDataDirectoryURL, filterRegex: filterRegex, filterMatchBreak: filterMatchBreak)
  }

  /// 拷贝 Sandbox 下 SharedSupport 目录至 AppGroup 下 SharedSupport 目录
  static func copySandboxSharedSupportDirectoryToAppleCloud(_ filterRegex: [String] = [], filterMatchBreak: Bool = true) throws {
    Logger.statistics.info("rime copySandboxSharedSupportDirectoryToAppleCloud: fileRegex \(filterRegex)")
    try FileManager.incrementalCopy(src: sandboxSharedSupportDirectory, dst: URL.iCloudSharedSupportURL, filterRegex: filterRegex, filterMatchBreak: filterMatchBreak)
  }

  /// 拷贝 Sandbox 下 UserData 目录至 AppGroup 下 UserData 目录
  static func copySandboxUserDataDirectoryToAppleCloud(_ filterRegex: [String] = [], filterMatchBreak: Bool = true) throws {
    Logger.statistics.info("rime copySandboxUserDataDirectoryToAppleCloud: filterRegex \(filterRegex)")
    try FileManager.incrementalCopy(src: sandboxUserDataDirectory, dst: URL.iCloudUserDataURL, filterRegex: filterRegex, filterMatchBreak: filterMatchBreak)
  }

  /// 拷贝 iCloud 下 SharedSupport 目录至 Sandbox 下 SharedSupport 目录
  static func copyAppleCloudSharedSupportDirectoryToSandbox(_ filterRegex: [String] = []) throws {
    Logger.statistics.info("rime copyAppleCloudSharedSupportDirectoryToSandboxSharedSupportDirectory")
    try FileManager.incrementalCopy(src: URL.iCloudSharedSupportURL, dst: sandboxSharedSupportDirectory, filterRegex: filterRegex)
  }

  /// 拷贝 iCloud 下 UserData 目录至 Sandbox 下 UserData 目录
  static func copyAppleCloudUserDataDirectoryToSandbox(_ filterRegex: [String] = []) throws {
    Logger.statistics.info("rime copyAppleCloudUserDataDirectoryToSandboxUserDirectory:")
    try FileManager.incrementalCopy(src: URL.iCloudUserDataURL, dst: sandboxUserDataDirectory, filterRegex: filterRegex)
  }

  /// 拷贝 iCloud 下 SharedSupport 目录至 AppGroup 下 SharedSupport 目录
  static func copyAppleCloudSharedSupportDirectoryToAppGroup(_ filterRegex: [String] = []) throws {
    Logger.statistics.info("rime copyAppleCloudSharedSupportDirectoryToAppGroupSharedSupportDirectory")
    try FileManager.incrementalCopy(src: URL.iCloudSharedSupportURL, dst: appGroupSharedSupportDirectoryURL, filterRegex: filterRegex)
  }

  /// 拷贝 iCloud 下 UserData 目录至 AppGroup 下 UserData 目录
  static func copyAppleCloudUserDataDirectoryToAppGroup(_ filterRegex: [String] = []) throws {
    Logger.statistics.info("rime copyAppleCloudUserDataDirectoryToAppGroupUserDirectory:")
    try FileManager.incrementalCopy(src: URL.iCloudUserDataURL, dst: appGroupUserDataDirectoryURL, filterRegex: filterRegex)
  }

  /// 拷贝 AppGroup 下 SharedSupport 目录至 iCloud 下 SharedSupport 目录
  static func copyAppGroupSharedSupportDirectoryToAppleCloud(_ filterRegex: [String] = [], filterMatchBreak: Bool = true) throws {
    Logger.statistics.info("rime copyAppGroupSharedSupportDirectoryToAppleCloudSharedSupportDirectory")
    try FileManager.incrementalCopy(src: appGroupSharedSupportDirectoryURL, dst: URL.iCloudSharedSupportURL, filterRegex: filterRegex, filterMatchBreak: filterMatchBreak)
  }

  /// 拷贝 AppGroup 下 UserData 目录至 iCloud 下 UserData 目录
  static func copyAppGroupUserDirectoryToAppleCloud(_ filterRegex: [String] = [], filterMatchBreak: Bool = true) throws {
    Logger.statistics.info("rime copyAppGroupUserDirectoryToAppleCloudUserDataDirectory:")
    try FileManager.incrementalCopy(src: appGroupUserDataDirectoryURL, dst: URL.iCloudUserDataURL, filterRegex: filterRegex, filterMatchBreak: filterMatchBreak)
  }

  /// 拷贝 AppGroup 下 SharedSupport 目录至 sandbox 下 SharedSupport 目录
  static func copyAppGroupSharedSupportDirectoryToSandbox(_ filterRegex: [String] = [], filterMatchBreak: Bool = true, override: Bool = true) throws {
    Logger.statistics.info("rime copyAppGroupSharedSupportDirectoryToAppleCloudSharedSupportDirectory")
    try FileManager.incrementalCopy(src: appGroupSharedSupportDirectoryURL, dst: sandboxSharedSupportDirectory, filterRegex: filterRegex, filterMatchBreak: filterMatchBreak, override: override)
  }

  /// 拷贝 AppGroup 下 UserData 目录至 sandbox 下 UserData 目录
  static func copyAppGroupUserDirectoryToSandbox(_ filterRegex: [String] = [], filterMatchBreak: Bool = true, override: Bool = true) throws {
    Logger.statistics.info("rime copyAppGroupUserDirectoryToAppleCloudUserDataDirectory:")
    try FileManager.incrementalCopy(src: appGroupUserDataDirectoryURL, dst: sandboxUserDataDirectory, filterRegex: filterRegex, filterMatchBreak: filterMatchBreak, override: override)
  }

  /// 拷贝 AppGroup 下词库文件；数据库始终作为完整单元处理。
  /// 过滤项若命中数据库内部文件，则选择整个数据库，而非混拷片段。
  static func copyAppGroupUserDict(_ regex: [String] = []) throws {
    try recoverRimeDataTransactions()
    let supportSource = appGroupSharedSupportDirectoryURL
    let userSource = appGroupUserDataDirectoryURL
    // Before the first successful deployment either shared tree may not exist.
    // Skip only genuinely absent roots; malformed or unreadable roots still fail.
    var stagedDirectories: [URL] = []
    defer { for directory in stagedDirectories { try? FileManager.default.removeItem(at: directory) } }
    var replacements: [RimeDataReplacement] = []
    if try RimeDataTransaction.exists(supportSource) {
      let support = try makeRimeUserDataStage(from: supportSource,
        to: sandboxSharedSupportDirectory, mode: .selected, matching: regex)
      stagedDirectories.append(support.directory)
      replacements.append(.init(.sandboxSupport, from: support.directory))
    }
    if try RimeDataTransaction.exists(userSource) {
      let user = try makeRimeUserDataStage(from: userSource,
        to: sandboxUserDataDirectory, mode: .selected, matching: regex)
      stagedDirectories.append(user.directory)
      replacements.append(.init(.sandboxUser, from: user.directory))
    }
    if !replacements.isEmpty { try replaceRimeDataTrees(replacements) }
  }
}
