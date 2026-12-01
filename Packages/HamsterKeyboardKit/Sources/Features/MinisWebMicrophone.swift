import UIKit
import WebKit

// WebKit capture adapted from ios-keyboard-dictation c86b6cf (MIT).
// iOS 15.5 compatibility is a candidate, not a proven microphone exemption.
final class MinisWebMicrophone: NSObject, WKUIDelegate, WKNavigationDelegate {
  var onStarted: (() -> Void)?
  var onPCM: ((Data) -> Void)?
  var onFailure: ((String) -> Void)?
  private let token = UUID().uuidString
  private var webView: WKWebView?
  private var heartbeat: Timer?
  private var deadline: Timer?
  private var active = false
  private var expectedSequence = 0
  private var receivedPCM = false
  private static let origin = "minis-keyboard.invalid"

  func start(in container: UIView) {
    precondition(Thread.isMainThread)
    guard webView == nil, !active else { return }
    guard let url = Bundle.module.url(forResource: "minis-capture", withExtension: "js"),
          let script = try? String(contentsOf: url, encoding: .utf8) else {
      onFailure?("capture_resource"); return
    }
    active = true
    let config = WKWebViewConfiguration()
    config.websiteDataStore = .nonPersistent()
    config.allowsInlineMediaPlayback = true
    config.mediaTypesRequiringUserActionForPlayback = []
    config.userContentController.add(MinisWeakCaptureHandler(self), name: "minisCapture")
    let view = WKWebView(frame: CGRect(x: 0, y: 0, width: 1, height: 1), configuration: config)
    webView = view
    view.uiDelegate = self
    view.navigationDelegate = self
    view.alpha = 0.01
    view.isUserInteractionEnabled = false
    view.accessibilityElementsHidden = true
    container.addSubview(view)
    container.sendSubviewToBack(view)
    let page = """
    <!doctype html><html><head><meta name="viewport" content="width=device-width">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; connect-src 'none'; media-src blob:; frame-src 'none'">
    </head><body><script>window.minisCaptureSessionID='\(token)';\(script)</script></body></html>
    """
    armDeadline(seconds: 8, code: "capture_loading_timeout")
    view.loadHTMLString(page, baseURL: URL(string: "https://\(Self.origin)/"))
  }

  private func armDeadline(seconds: TimeInterval, code: String) {
    deadline?.invalidate()
    deadline = Timer.scheduledTimer(withTimeInterval: seconds, repeats: false) { [weak self] _ in
      self?.fail(code)
    }
  }

  fileprivate func receive(_ message: WKScriptMessage) {
    precondition(Thread.isMainThread)
    guard active, message.webView === webView, message.frameInfo.isMainFrame,
          let value = message.body as? [String: Any],
          value["token"] as? String == token, let type = value["type"] as? String else { return }
    switch type {
    case "ready":
      // The page is isolated and loaded only for this explicit recording attempt.
      armDeadline(seconds: 12, code: "capture_no_audio")
      heartbeat = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
        self?.webView?.evaluateJavaScript("minisCaptureHeartbeat(); 0", completionHandler: nil)
      }
      webView?.evaluateJavaScript("minisStartCapture(); 0") { [weak self] _, error in
        if error != nil { self?.fail("capture_start") }
      }
    case "started": onStarted?()
    case "pcm":
      guard let sequence = value["seq"] as? Int, sequence == expectedSequence,
            expectedSequence < 5000, let base64 = value["data"] as? String,
            base64.utf8.count <= 5500, let data = Data(base64Encoded: base64),
            !data.isEmpty, data.count <= 4096, data.count % 2 == 0 else {
        fail("capture_format"); return
      }
      expectedSequence += 1
      if !receivedPCM {
        receivedPCM = true
        armDeadline(seconds: 60, code: "capture_duration")
      }
      onPCM?(data)
    case "ended": fail("capture_ended")
    default: break
    }
  }

  func stop() {
    precondition(Thread.isMainThread)
    active = false
    heartbeat?.invalidate(); heartbeat = nil
    deadline?.invalidate(); deadline = nil
    onStarted = nil; onPCM = nil; onFailure = nil
    guard let view = webView else { return }
    webView = nil
    view.evaluateJavaScript("minisStopCapture(); 0", completionHandler: nil)
    // This stops WebKit capture even if page JS is no longer running.
    view.setMicrophoneCaptureState(.none, completionHandler: nil)
    view.stopLoading()
    view.configuration.userContentController.removeScriptMessageHandler(forName: "minisCapture")
    view.uiDelegate = nil; view.navigationDelegate = nil
    view.removeFromSuperview()
  }

  private func fail(_ code: String) {
    guard active else { return }
    let callback = onFailure
    stop()
    callback?(code)
  }

  func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
               initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
               decisionHandler: @escaping (WKPermissionDecision) -> Void) {
    let allowed = active && webView === self.webView && frame.isMainFrame
      && origin.protocol == "https" && origin.host == Self.origin && type == .microphone
    decisionHandler(allowed ? .grant : .deny)
  }

  func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
               decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
    let url = navigationAction.request.url
    let local = url?.absoluteString == "about:blank"
      || (url?.scheme == "https" && url?.host == Self.origin && url?.path == "/")
    decisionHandler(active && local ? .allow : .cancel)
  }

  func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { fail("capture_webcontent") }
  func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
    fail("capture_navigation")
  }
  func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
    fail("capture_navigation")
  }

  deinit {
    heartbeat?.invalidate()
    deadline?.invalidate()
  }
}

private final class MinisWeakCaptureHandler: NSObject, WKScriptMessageHandler {
  weak var target: MinisWebMicrophone?
  init(_ target: MinisWebMicrophone) { self.target = target }
  func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
    target?.receive(message)
  }
}
