//
//  IntentProvider.swift
//  Hamster
//
//  Created by morse on 2023/9/25.
//

// AppIntents is introduced in the iPhoneOS 16 SDK, not the fixed 15.5 SDK.
#if canImport(AppIntents)
import AppIntents

@available(iOS 16.0, *)
struct IntentProvider: AppShortcutsProvider {
  static var appShortcuts: [AppShortcut] {
    return [
      AppShortcut(intent: RimeSyncIntent(),
                  phrases: ["Sync ${applicationName} Rime", "同步 ${applicationName} Rime"]),
      AppShortcut(intent: RimeDeployIntent(),
                  phrases: ["Redeploy ${applicationName} Rime", "重新部署 ${applicationName} Rime"]),
    ]
  }
}
#endif
