import Foundation
import RimeKit

/// librime invokes its delegate on the calling/maintenance thread. Marshal only
/// the message (never a borrowed C pointer) and bind it to this engine request.
final class MinisRimeNotificationBridge: NSObject, IRimeNotificationDelegate {
  weak var context: RimeContext?
  let identifier: UUID

  init(context: RimeContext, identifier: UUID) {
    self.context = context
    self.identifier = identifier
  }

  private func deliver(_ kind: String, _ value: String = "") {
    let identifier = identifier
    let context = context
    Task { @MainActor [weak context] in
      context?.receiveRimeNotification(kind, value: value, identifier: identifier)
    }
  }

  func onDeployStart() { deliver("deploy-start") }
  func onDeploySuccess() { deliver("deploy-success") }
  func onDeployFailure() { deliver("deploy-failure") }
  func onChangeMode(_ mode: String) { deliver("option", mode) }
  func onLoadingSchema(_ schema: String) { deliver("schema", schema) }
}
