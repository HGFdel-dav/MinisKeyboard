//
//  BackupViewModel.swift
//  Hamster
//
//  Created by morse on 2023/6/14.
//

import Foundation
import HamsterKit
import HamsterKeyboardKit
import OSLog
import ProgressHUD
import ZIPFoundation

public class BackupViewModel {
  // MARK: - properties

  lazy var settingItem = SettingItemModel(
    text: "软件备份",
    buttonAction: { [unowned self] in
      await backup()
    },
    favoriteButton: .appBackup
  )

  /// 备份文件列表
  @Published
  var backupFiles: [FileInfo] = []

  @Published
  var backupSwipeAction: BackupSwipeAction?

  /// 选择文件
  var selectFile: FileInfo?

  private let fileBrowserViewModel: FileBrowserViewModel

  // MARK: methods

  init(fileBrowserViewModel: FileBrowserViewModel) {
    self.fileBrowserViewModel = fileBrowserViewModel
  }

  func loadBackupFiles() {
    backupFiles = fileBrowserViewModel.currentPathFiles().filter { $0.url.pathExtension.lowercased() == "zip" }
  }

  /// 备份应用
  func backup() async {
    await ProgressHUD.animate("软件备份中，请等待……", interaction: false)
    do {
      try Self.withRestoredConfigurationHandoff { publish in
        let dataLease = try RimeDataLease(shared: false, timeout: 0)
        defer { dataLease.release() }
        try FileManager.recoverRimeDataTransactions()
        _ = try publish()
        try makeBackup()
      }
      loadBackupFiles()
      await ProgressHUD.success("备份成功", interaction: false, delay: 1.5)
    } catch {
      Logger.statistics.error("App backup error: \(error.localizedDescription)")
      await ProgressHUD.failed("备份失败")
    }
  }

  /// 应用恢复
  func restore(fileInfo: FileInfo) async {
    await ProgressHUD.animate("恢复中，请等待……", interaction: false)
    let selectRestoreFileURL = fileInfo.url
    var filesCommitted = false
    var latestRestored: HamsterConfiguration?
    do {
      let dataLease = try RimeDataLease(shared: false, timeout: 0)
      defer { dataLease.release() }
      try FileManager.recoverRimeDataTransactions()
      latestRestored = try Self.publishPendingRestoredConfiguration()
      let extracted = try FileManager.default.extractRimeArchive(at: selectRestoreFileURL)
      defer { try? extracted.remove() }
      let fm = FileManager.default
      let backupRoot = extracted.directory.appendingPathComponent("HamsterBackup", isDirectory: true)
      let rimeRoot = backupRoot.appendingPathComponent("RIME", isDirectory: true)
      let support = rimeRoot.appendingPathComponent(HamsterConstants.rimeSharedSupportPathName, isDirectory: true)
      let user = rimeRoot.appendingPathComponent(HamsterConstants.rimeUserPathName, isDirectory: true)
      guard try Set(fm.contentsOfDirectory(atPath: extracted.directory.path)) == ["HamsterBackup"],
            Set(try fm.contentsOfDirectory(atPath: backupRoot.path)).isSubset(of: ["RIME", "hamster.yaml", "swipe.plist"]),
            Set(try fm.contentsOfDirectory(atPath: rimeRoot.path)) ==
              Set([HamsterConstants.rimeSharedSupportPathName, HamsterConstants.rimeUserPathName]) else {
        throw RimeDataTransactionError.unsafe("备份目录结构不完整或含未知根目录")
      }
      try FileManager.validateRimeCopyTree(support)
      try FileManager.validateRimeCopyTree(user)
      let appConfiguration = user.appendingPathComponent("hamster.app.yaml")
      if fm.fileExists(atPath: appConfiguration.path) {
        let config = try HamsterConfigurationRepositories.shared.loadFromYAML(appConfiguration)
        _ = try JSONEncoder().encode(config) // fail BEFORE filesystem commit
        try Data("1".utf8).write(to: user.appendingPathComponent(Self.configurationPendingName), options: .withoutOverwriting)
      }
      // Stage the ENTIRE shared-user tree, replacing restored DB units as whole
      // units while retaining unrelated shared units. No live role changes here.
      let shared = try FileManager.makeRimeUserDataStage(from: user,
        to: FileManager.appGroupUserDataDirectoryURL, mode: .databases(true))
      defer { try? fm.removeItem(at: shared.directory) }
      try Task.checkCancellation()
      let receipt = try FileManager.replaceRimeDataTrees([
        .init(.sandboxSupport, from: support), .init(.sandboxUser, from: user),
        .init(.sharedUser, from: shared.directory)
      ])
      filesCommitted = true
      if let warning = receipt.warning { Logger.statistics.warning("Restore committed, cleanup warning: \(warning)") }
      // A pending marker is part of the committed user tree. A crash here can
      // replay this idempotently in the owning app; rollback never publishes it.
      if let restored = try Self.publishPendingRestoredConfiguration() {
        latestRestored = restored
      }
      dataLease.release()
      if let latestRestored {
        HamsterAppDependencyContainer.shared.configuration = latestRestored
      }
      await ProgressHUD.success("恢复成功, 请重新部署。", delay: 1.5)
    } catch {
      if let latestRestored {
        HamsterAppDependencyContainer.shared.configuration = latestRestored
      }
      Logger.statistics.error("App restore error: \(error.localizedDescription)")
      await ProgressHUD.failed(filesCommitted ? "文件已恢复，配置待重试；请勿重复覆盖" : "恢复失败，未提交的数据已回滚；若提示恢复待完成请打开原应用重试")
    }
  }

  /// 修改备份文件名称
  func renameBackupFile(at fileURL: URL, newFileName: String) async throws {
    guard !newFileName.isEmpty else { return }

    let newFileURL = fileURL.deletingLastPathComponent()
      .appendingPathComponent(newFileName.hasSuffix(".zip") ? newFileName : newFileName + ".zip", isDirectory: false)

    try? FileManager.default.moveItem(at: fileURL, to: newFileURL)
  }

  /// Creating a backup never writes a live Rime root. The exclusive lease is
  /// held for the entire snapshot, and a ZIP is published with one final move.
  private func makeBackup() throws {
    let fm = FileManager.default
    try FileManager.validateRimeCopyTree(FileManager.sandboxSharedSupportDirectory)
    try FileManager.validateRimeCopyTree(FileManager.sandboxUserDataDirectory)
    try FileManager.validateRimeCopyTree(FileManager.appGroupUserDataDirectoryURL)
    let workspace = fm.temporaryDirectory.appendingPathComponent(".minis-backup-\(UUID().uuidString)", isDirectory: true)
    try FileManager.validateRimeCopyAncestors(workspace)
    try fm.createDirectory(at: workspace, withIntermediateDirectories: false)
    defer { try? fm.removeItem(at: workspace) }
    let backupRoot = workspace.appendingPathComponent("HamsterBackup", isDirectory: true)
    let rimeRoot = backupRoot.appendingPathComponent("RIME", isDirectory: true)
    try fm.createDirectory(at: rimeRoot, withIntermediateDirectories: true)
    try fm.copyItem(at: FileManager.sandboxSharedSupportDirectory,
      to: rimeRoot.appendingPathComponent(HamsterConstants.rimeSharedSupportPathName, isDirectory: true))
    let user = try FileManager.makeRimeUserDataStage(from: FileManager.appGroupUserDataDirectoryURL,
      to: FileManager.sandboxUserDataDirectory, mode: .databases(true))
    defer { try? fm.removeItem(at: user.directory) }
    let backupUser = rimeRoot.appendingPathComponent(HamsterConstants.rimeUserPathName, isDirectory: true)
    try fm.copyItem(at: user.directory, to: backupUser)
    // Saving config is not optional: an unreadable config must fail the backup,
    // not silently produce a supposedly complete snapshot without UI settings.
    let appConfig = try HamsterConfigurationRepositories.shared.loadAppConfigurationFromUserDefaults()
    try HamsterConfigurationRepositories.shared.saveToYAML(config: appConfig,
      path: backupUser.appendingPathComponent("hamster.app.yaml"))
    let backupURL = FileManager.sandboxBackupDirectory
    try FileManager.validateRimeCopyAncestors(backupURL)
    try fm.createDirectory(at: backupURL, withIntermediateDirectories: true)
    let identity = UUID().uuidString
    let stageZip = backupURL.appendingPathComponent(".minis-backup-\(identity).zip")
    defer { try? fm.removeItem(at: stageZip) }
    let filename = DateFormatter.tempFileNameStyle.string(from: Date()) + "-" + identity + ".zip"
    try fm.zipItem(at: backupRoot, to: stageZip)
    try fm.moveItem(at: stageZip, to: backupURL.appendingPathComponent(filename))
  }

  /// Synchronous boundary only: operation must own/release all data leases before
  /// returning or throwing, and must not suspend. Capture ONLY a fully successful
  /// publisher return; partial persistence is not a published configuration.
  /// The outer defer runs after operation's lease/shutdown defers, even on cancel.
  /// No pending value means no write (never reapply a pre-operation snapshot).
  public static func withRestoredConfigurationHandoff<T>(
    _ operation: (_ publish: @escaping () throws -> HamsterConfiguration?) throws -> T
  ) throws -> T {
    var latestPublished: HamsterConfiguration?
    defer {
      if let latestPublished {
        HamsterAppDependencyContainer.shared.configuration = latestPublished
      }
    }
    return try operation {
      let restored = try publishPendingRestoredConfiguration()
      if let restored { latestPublished = restored }
      return restored
    }
  }

  private static let configurationPendingName = ".minis-restored-app-configuration.pending"

  /// Owning APP only; call after recoverRimeDataTransactions, under the same
  /// exclusive lease, before deploy/import takes a configuration snapshot.
  /// On process death after file commit, the durable marker permits replay.
  /// UserDefaults persistence is not a filesystem transaction or a power-loss
  /// guarantee; encode/save/readback occur before removing the replay marker.
  @discardableResult
  public static func publishPendingRestoredConfiguration() throws -> HamsterConfiguration? {
    let fm = FileManager.default
    let user = FileManager.sandboxUserDataDirectory
    let marker = user.appendingPathComponent(configurationPendingName)
    try FileManager.validateRimeCopyAncestors(marker)
    guard fm.fileExists(atPath: marker.path) else { return nil }
    try FileManager.validateRimeCopyTree(user)
    guard try Data(contentsOf: marker) == Data("1".utf8) else {
      throw RimeDataTransactionError.unsafe("待发布配置标记异常")
    }
    let config = try HamsterConfigurationRepositories.shared.loadFromYAML(user.appendingPathComponent("hamster.app.yaml"))
    try HamsterConfigurationRepositories.shared.saveAppConfigurationToUserDefaults(config)
    let savedApp = try HamsterConfigurationRepositories.shared.loadAppConfigurationFromUserDefaults()
    try verifyRestoredConfiguration(config, savedApp)
    // Compute and persist the merged snapshot before consuming the replay marker.
    // If YAML decoding, merge, or UserDefaults persistence fails, the next
    // maintenance operation must retry it.
    let restored = try HamsterConfigurationRepositories.shared.loadConfiguration()
    try HamsterConfigurationRepositories.shared.saveToUserDefaults(restored)
    let savedMerged = try HamsterConfigurationRepositories.shared.loadFromUserDefaults()
    try verifyRestoredConfiguration(restored, savedMerged)
    // A successful decode alone can read an older, valid value. Request the
    // defaults flush before consuming the filesystem replay marker. This is
    // still not a cross-store atomic transaction or a power-loss guarantee.
    guard UserDefaults.hamster.synchronize() else {
      throw RimeDataTransactionError.unsafe("恢复配置保存未完成，请重新打开应用重试")
    }
    try fm.removeItem(at: marker)
    HamsterAppDependencyContainer.shared.applicationConfiguration = config
    return restored
  }

  private static func verifyRestoredConfiguration(_ expected: HamsterConfiguration,
                                                 _ actual: HamsterConfiguration) throws {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys]
    guard try encoder.encode(expected) == encoder.encode(actual) else {
      throw RimeDataTransactionError.unsafe("恢复配置读回不一致，请重新打开应用重试")
    }
  }

  /// 删除备份文件
  func deleteBackupFile(_ backupURL: URL) throws {
    try FileManager.default.removeItem(at: backupURL)
  }
}
