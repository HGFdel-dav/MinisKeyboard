//
//  SettingsViewController.swift
//
//  Created by morse on 2023/6/12.
//

import HamsterKit
import HamsterUIKit
import OSLog
import ProgressHUD
import UIKit

protocol SettingsViewModelFactory {
  func makeSettingsViewModel() -> SettingsViewModel
}

public class SettingsViewController: NibLessViewController {
  // MARK: - properties

  private var initializationTask: Task<Void, Never>?
  private var settingsViewModel: SettingsViewModel
  private var rimeViewModel: RimeViewModel
  private var backupViewModel: BackupViewModel

  init(settingsViewModel: SettingsViewModel, rimeViewModel: RimeViewModel, backupViewModel: BackupViewModel) {
    self.settingsViewModel = settingsViewModel
    self.rimeViewModel = rimeViewModel
    self.backupViewModel = backupViewModel
    super.init()
  }
}

// MARK: override UIViewController

public extension SettingsViewController {
  override func loadView() {
    title = "输入法设置"
    navigationItem.rightBarButtonItem = UIBarButtonItem(title: "语音与手写", style: .plain,
      target: self, action: #selector(openMinisInputSetup))
    view = SettingsRootView(settingsViewModel: settingsViewModel, rimeViewModel: rimeViewModel, backupViewModel: backupViewModel)
  }

  @objc func openMinisInputSetup() {
    navigationController?.pushViewController(MinisInputSetupViewController(), animated: true)
  }

  override func viewDidAppear(_ animated: Bool) {
    super.viewDidAppear(animated)
    guard initializationTask == nil else { return }
    initializationTask = Task { [weak self] in
      guard let self else { return }
      defer { self.initializationTask = nil }
      let diagnostics = RimeInitializationDiagnostics()
      do {
        try await self.settingsViewModel.loadAppData(diagnostics: diagnostics)
      } catch is CancellationError {
        ProgressHUD.dismiss()
      } catch {
        let message = diagnostics.failureMessage(for: error)
        ProgressHUD.failed(message, interaction: false, delay: 4)
        Logger.statistics.error("load app data failed: \(message, privacy: .public)")
      }
    }
  }
}
