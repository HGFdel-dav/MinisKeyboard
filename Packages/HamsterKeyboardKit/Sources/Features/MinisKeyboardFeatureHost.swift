import HamsterKit
import OSLog
import UIKit

/// Lightweight wiring only. No WKWebView, recognizer, model or timer is created
/// when the keyboard opens; those are owned by an explicit feature attempt.
final class MinisKeyboardFeatureHost {
  private weak var controller: KeyboardInputViewController?
  private var observers = [NSObjectProtocol]()
  private let session = MinisFeatureSession()
  private var voice: MinisVoiceCaptureCoordinator?
  private var overlay: UIView?
  private var active = false
  private var committing = false
  private let log = Logger(subsystem: "com.niubiprass.miniskeyboard", category: "features")

  init(controller: KeyboardInputViewController) {
    self.controller = controller
    let center = NotificationCenter.default
    observers.append(center.addObserver(forName: .minisVoiceRequested,
      object: controller.keyboardContext, queue: .main) { [weak self] _ in self?.openVoice() })
    observers.append(center.addObserver(forName: .minisHandwritingRequested,
      object: controller.keyboardContext, queue: .main) { [weak self] _ in self?.openHandwriting() })
  }

  func setActive(_ value: Bool) {
    active = value
    if !value { cancel() }
  }
  func inputContextWillChange() { if !committing { cancel() } }

  private func begin(_ kind: MinisFeatureKind) -> MinisFeatureTicket? {
    guard active, let controller = controller, controller.isViewLoaded,
          controller.view.window != nil,
          controller.textDocumentProxy.isSecureTextEntry != true,
          controller.rimeContext.userInputKey.isEmpty else { return nil }
    cancel()
    let ticket = session.begin(kind: kind, documentID: controller.textDocumentProxy.documentIdentifier)
    log.info("feature=\(kind.rawValue, privacy: .public) stage=open")
    return ticket
  }
  private func accepts(_ ticket: MinisFeatureTicket) -> Bool {
    guard active, let controller = controller, controller.view.window != nil else { return false }
    return session.accepts(ticket, documentID: controller.textDocumentProxy.documentIdentifier,
                           secure: controller.textDocumentProxy.isSecureTextEntry == true)
  }
  private func present(_ view: UIView) {
    guard let controller = controller else { return }
    overlay = view
    view.translatesAutoresizingMaskIntoConstraints = false
    controller.view.addSubview(view)
    NSLayoutConstraint.activate([
      view.topAnchor.constraint(equalTo: controller.view.topAnchor, constant: 4),
      view.bottomAnchor.constraint(equalTo: controller.view.bottomAnchor, constant: -4),
      view.leadingAnchor.constraint(equalTo: controller.view.leadingAnchor, constant: 4),
      view.trailingAnchor.constraint(equalTo: controller.view.trailingAnchor, constant: -4)
    ])
  }
  private func openVoice() {
    guard let ticket = begin(.voice), let controller = controller else { return }
    let view = MinisVoiceOverlayView()
    let voice = MinisVoiceCaptureCoordinator()
    self.voice = voice
    view.onCancel = { [weak self] in self?.cancel() }
    view.onFinish = { [weak self] in self?.voice?.finish() }
    voice.onPartialText = { [weak self, weak view] text in
      guard let self = self, self.accepts(ticket) else { return }
      view?.show(text: text)
    }
    voice.onState = { [weak self, weak view] title in
      guard let self = self, self.accepts(ticket) else { return }
      view?.showState(title)
    }
    voice.onError = { [weak self, weak view] message in
      guard let self = self, self.accepts(ticket) else { return }
      self.log.info("feature=voice stage=failed")
      view?.showError(message)
    }
    voice.onFinalText = { [weak self] text in self?.commit(text, ticket: ticket) }
    present(view)
    voice.start(in: controller.view, fullAccess: controller.hasFullAccess)
  }
  private func openHandwriting() {
    guard let ticket = begin(.handwriting) else { return }
    let view = MinisHandwritingOverlayView()
    view.fullAccessAvailable = { [weak controller] in controller?.hasFullAccess == true }
    view.onCancel = { [weak self] in self?.cancel() }
    view.onCommit = { [weak self] text in self?.commit(text, ticket: ticket) }
    present(view)
  }

  private func commit(_ text: String, ticket: MinisFeatureTicket) {
    guard accepts(ticket), let controller = controller,
          !text.isEmpty, text.utf8.count <= 32768,
          session.consume(ticket, documentID: controller.textDocumentProxy.documentIdentifier,
                          secure: controller.textDocumentProxy.isSecureTextEntry == true) else { return }
    // Invalidate BEFORE insertion: synchronous host callbacks cannot reuse a result.
    cancel()
    committing = true
    controller.textDocumentProxy.insertText(text)
    committing = false
    // Submission is not a host read-back receipt. Never log recognized text/audio.
    log.info("feature=\(ticket.kind.rawValue, privacy: .public) stage=proxy_submit_not_readback")
  }
  func cancel() {
    session.cancel()
    voice?.cancel(); voice = nil
    (overlay as? MinisHandwritingOverlayView)?.cancelRecognition()
    overlay?.removeFromSuperview(); overlay = nil
  }
  func shutdown() {
    active = false
    cancel()
    observers.forEach { NotificationCenter.default.removeObserver($0) }
    observers.removeAll()
  }
  deinit { observers.forEach { NotificationCenter.default.removeObserver($0) } }
}

extension KeyboardInputViewController {
  func setupMinisFeatureNotifications() {
    if minisFeatureHost == nil { minisFeatureHost = MinisKeyboardFeatureHost(controller: self) }
  }
}
