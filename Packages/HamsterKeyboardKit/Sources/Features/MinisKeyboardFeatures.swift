import AVFoundation
import Speech
import UIKit
import Vision

public extension Notification.Name {
  static let minisVoiceRequested = Notification.Name("com.niubiprass.miniskeyboard.voiceRequested")
  static let minisHandwritingRequested = Notification.Name("com.niubiprass.miniskeyboard.handwritingRequested")
}

// Voice capture and recognition live in MinisVoiceCaptureCoordinator.swift.
// The standard AVAudioEngine microphone path is not used in this extension.

final class MinisVoiceOverlayView: UIView {
  var onCancel: (() -> Void)?
  var onFinish: (() -> Void)?

  private let titleLabel = UILabel()
  private let resultLabel = UILabel()
  private let cancelButton = UIButton(type: .system)
  private let finishButton = UIButton(type: .system)

  override init(frame: CGRect) {
    super.init(frame: frame)
    translatesAutoresizingMaskIntoConstraints = false
    backgroundColor = .secondarySystemBackground
    layer.cornerRadius = 14
    layer.masksToBounds = true

    titleLabel.text = "正在听…"
    titleLabel.font = .preferredFont(forTextStyle: .headline)
    titleLabel.textAlignment = .center
    titleLabel.translatesAutoresizingMaskIntoConstraints = false

    resultLabel.text = "请说话"
    resultLabel.textColor = .secondaryLabel
    resultLabel.numberOfLines = 3
    resultLabel.textAlignment = .center
    resultLabel.translatesAutoresizingMaskIntoConstraints = false

    cancelButton.setTitle("取消", for: .normal)
    cancelButton.addTarget(self, action: #selector(cancelPressed), for: .touchUpInside)
    cancelButton.translatesAutoresizingMaskIntoConstraints = false

    finishButton.setTitle("完成", for: .normal)
    finishButton.addTarget(self, action: #selector(finishPressed), for: .touchUpInside)
    finishButton.translatesAutoresizingMaskIntoConstraints = false

    addSubview(titleLabel)
    addSubview(resultLabel)
    addSubview(cancelButton)
    addSubview(finishButton)
    NSLayoutConstraint.activate([
      titleLabel.topAnchor.constraint(equalTo: topAnchor, constant: 14),
      titleLabel.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 16),
      titleLabel.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -16),
      resultLabel.topAnchor.constraint(equalTo: titleLabel.bottomAnchor, constant: 10),
      resultLabel.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 16),
      resultLabel.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -16),
      resultLabel.bottomAnchor.constraint(lessThanOrEqualTo: cancelButton.topAnchor, constant: -8),
      cancelButton.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 24),
      cancelButton.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -12),
      finishButton.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -24),
      finishButton.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -12),
      cancelButton.widthAnchor.constraint(equalToConstant: 72),
      finishButton.widthAnchor.constraint(equalToConstant: 72)
    ])
  }

  required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

  func show(text: String) {
    resultLabel.text = text.isEmpty ? "请说话" : text
  }

  func showState(_ title: String) {
    titleLabel.text = title
    finishButton.isEnabled = title == "正在听…"
  }

  func showError(_ text: String) {
    titleLabel.text = "语音不可用"
    resultLabel.text = text
    resultLabel.textColor = .systemRed
    finishButton.isEnabled = false
  }

  @objc private func cancelPressed() { onCancel?() }
  @objc private func finishPressed() { onFinish?() }
}

final class MinisHandwritingCanvasView: UIView {
  private(set) var paths: [UIBezierPath] = []
  private(set) var strokes: [[MinisInkPoint]] = []
  private(set) var isDrawing = false
  var onChange: (() -> Void)?
  private var currentPath: UIBezierPath?
  private var currentPoints = [MinisInkPoint]()
  private var pointCount = 0

  override init(frame: CGRect) {
    super.init(frame: frame)
    translatesAutoresizingMaskIntoConstraints = false
    backgroundColor = .systemBackground
    isMultipleTouchEnabled = false
  }

  required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

  override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent?) {
    guard let touch = touches.first, paths.count < 128, pointCount < 8192 else { return }
    let path = UIBezierPath()
    path.lineWidth = 5
    path.lineCapStyle = .round
    path.lineJoinStyle = .round
    path.move(to: touch.location(in: self))
    currentPath = path
    paths.append(path)
    currentPoints.removeAll(keepingCapacity: true)
    isDrawing = true
    appendPoint(touch)
  }

  private func appendPoint(_ touch: UITouch) {
    guard currentPath != nil, pointCount < 8192, currentPoints.count < 1024 else { return }
    let point = touch.location(in: self)
    guard point.x.isFinite, point.y.isFinite else { return }
    let x = min(bounds.width, max(0, point.x))
    let y = min(bounds.height, max(0, point.y))
    currentPoints.append(MinisInkPoint(x: Float(x), y: Float(y),
      timeMilliseconds: Int(touch.timestamp * 1000)))
    pointCount += 1
    currentPath?.addLine(to: CGPoint(x: x, y: y))
    onChange?()
    setNeedsDisplay()
  }

  override func touchesMoved(_ touches: Set<UITouch>, with event: UIEvent?) {
    guard let touch = touches.first else { return }
    for item in event?.coalescedTouches(for: touch) ?? [touch] { appendPoint(item) }
  }

  override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent?) {
    guard isDrawing else { return }
    if let touch = touches.first { appendPoint(touch) }
    strokes.append(currentPoints)
    currentPoints.removeAll(keepingCapacity: true)
    currentPath = nil
    isDrawing = false
  }

  override func touchesCancelled(_ touches: Set<UITouch>, with event: UIEvent?) {
    if isDrawing {
      _ = paths.popLast()
      pointCount -= currentPoints.count
    }
    currentPoints.removeAll(keepingCapacity: true)
    currentPath = nil
    isDrawing = false
    onChange?()
    setNeedsDisplay()
  }

  override func draw(_ rect: CGRect) {
    UIColor.label.setStroke()
    for path in paths { path.stroke() }
  }

  func clear() {
    paths.removeAll(keepingCapacity: true)
    strokes.removeAll(keepingCapacity: true)
    currentPoints.removeAll(keepingCapacity: true)
    pointCount = 0
    currentPath = nil
    isDrawing = false
    onChange?()
    setNeedsDisplay()
  }

  func renderImage() -> UIImage? {
    guard bounds.width > 1, bounds.height > 1, bounds.width <= 1200,
          bounds.height <= 600, !paths.isEmpty, !isDrawing else { return nil }
    let format = UIGraphicsImageRendererFormat()
    format.scale = 1
    format.opaque = true
    let renderer = UIGraphicsImageRenderer(bounds: bounds, format: format)
    return renderer.image { context in
      UIColor.white.setFill()
      context.fill(bounds)
      UIColor.black.setStroke()
      for path in paths { path.stroke() }
    }
  }
}

final class MinisHandwritingOverlayView: UIView {
  var onCommit: ((String) -> Void)?
  var onCancel: (() -> Void)?

  private let canvas = MinisHandwritingCanvasView()
  private let statusLabel = UILabel()
  private let candidateStack = UIStackView()
  private let clearButton = UIButton(type: .system)
  private let recognizeButton = UIButton(type: .system)
  private let cancelButton = UIButton(type: .system)
  var fullAccessAvailable: (() -> Bool)?
  private var activeRequest: MinisInkRequest?
  private var requestID: UUID?
  private var operationIsRecognition = false
  private let inkService = MinisInkService.shared
  private var generation = UUID()
  private var invalidated = false

  override init(frame: CGRect) {
    super.init(frame: frame)
    translatesAutoresizingMaskIntoConstraints = false
    backgroundColor = .secondarySystemBackground
    layer.cornerRadius = 14
    layer.masksToBounds = true

    canvas.onChange = { [weak self] in self?.inkDidChange() }
    statusLabel.font = .preferredFont(forTextStyle: .footnote)
    statusLabel.numberOfLines = 0
    statusLabel.textAlignment = .center
    statusLabel.translatesAutoresizingMaskIntoConstraints = false

    candidateStack.axis = .horizontal
    candidateStack.alignment = .fill
    candidateStack.distribution = .fillEqually
    candidateStack.spacing = 6
    candidateStack.translatesAutoresizingMaskIntoConstraints = false

    clearButton.setTitle("清空", for: .normal)
    clearButton.addTarget(self, action: #selector(clearPressed), for: .touchUpInside)
    clearButton.translatesAutoresizingMaskIntoConstraints = false

    recognizeButton.setTitle("识别", for: .normal)
    recognizeButton.addTarget(self, action: #selector(recognizePressed), for: .touchUpInside)
    recognizeButton.translatesAutoresizingMaskIntoConstraints = false

    cancelButton.setTitle("取消", for: .normal)
    cancelButton.addTarget(self, action: #selector(cancelPressed), for: .touchUpInside)
    cancelButton.translatesAutoresizingMaskIntoConstraints = false

    addSubview(statusLabel)
    addSubview(canvas)
    addSubview(candidateStack)
    addSubview(clearButton)
    addSubview(recognizeButton)
    addSubview(cancelButton)
    NSLayoutConstraint.activate([
      statusLabel.topAnchor.constraint(equalTo: topAnchor, constant: 10),
      statusLabel.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 12),
      statusLabel.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -12),
      canvas.topAnchor.constraint(equalTo: statusLabel.bottomAnchor, constant: 6),
      canvas.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 10),
      canvas.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -10),
      canvas.heightAnchor.constraint(greaterThanOrEqualToConstant: 64),
      candidateStack.bottomAnchor.constraint(equalTo: recognizeButton.topAnchor, constant: -4),
      recognizeButton.heightAnchor.constraint(greaterThanOrEqualToConstant: 32),
      candidateStack.topAnchor.constraint(equalTo: canvas.bottomAnchor, constant: 5),
      candidateStack.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 10),
      candidateStack.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -10),
      candidateStack.heightAnchor.constraint(equalToConstant: 32),
      clearButton.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 18),
      clearButton.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -8),
      recognizeButton.centerXAnchor.constraint(equalTo: centerXAnchor),
      recognizeButton.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -8),
      cancelButton.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -18),
      cancelButton.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -8)
    ])
    refreshInkState()
  }

  required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

  @objc private func clearPressed() {
    canvas.clear()
    if activeRequest == nil { refreshInkState() }
  }

  private func inkDidChange() {
    generation = UUID()
    if operationIsRecognition {
      requestID = nil
      activeRequest?.cancel(); activeRequest = nil
      operationIsRecognition = false
      recognizeButton.isEnabled = true
    }
    candidateStack.arrangedSubviews.forEach { $0.removeFromSuperview() }
  }

  private func refreshInkState() {
    guard !invalidated else { return }
    recognizeButton.isEnabled = true
    switch inkService.state {
    case .notLinked:
      statusLabel.text = "专用手写组件尚未编入；不会用图片OCR冒充手写"
      recognizeButton.setTitle("组件未就绪", for: .normal)
      recognizeButton.isEnabled = false
    case .consentRequired:
      statusLabel.text = "使用Google本机笔迹识别，不发送笔迹或输入框文字。SDK会联网发送性能和使用诊断数据；中文模型需另点下载，仅Wi-Fi。iOS 15.5扩展尚待验证。"
      recognizeButton.setTitle("同意并检查", for: .normal)
    case .notPrepared:
      statusLabel.text = "中文手写 · 检查本机模型（不会自动下载）"
      recognizeButton.setTitle("检查模型", for: .normal)
    case .modelRequired:
      statusLabel.text = "首次需下载中文模型；仅Wi-Fi且需完全访问。模型保存在本键盘容器，不与主应用假定共享。"
      recognizeButton.setTitle("下载中文模型", for: .normal)
    case .ready:
      statusLabel.text = "中文笔迹识别 · 本机运行 · 准确度尚待验收"
      recognizeButton.setTitle("识别", for: .normal)
    case .busy:
      statusLabel.text = "上一轮尚未结束，请稍后再试；不会叠加识别任务"
      recognizeButton.setTitle("检查状态", for: .normal)
    }
  }

  func cancelRecognition() {
    invalidated = true
    generation = UUID(); requestID = nil
    activeRequest?.cancel(); activeRequest = nil
    inkService.releaseIdleResources()
    onCommit = nil; onCancel = nil; fullAccessAvailable = nil
  }

  @objc private func cancelPressed() { onCancel?() }

  @objc private func recognizePressed() {
    guard !invalidated, activeRequest == nil else { return }
    switch inkService.state {
    case .notLinked, .busy: refreshInkState(); return
    case .consentRequired:
      guard inkService.grantDisclosedConsent() else { statusLabel.text = "授权偏好未保存"; return }
      prepareInk(download: false); return
    case .notPrepared: prepareInk(download: false); return
    case .modelRequired:
      guard fullAccessAvailable?() == true else {
        statusLabel.text = "下载需要完全访问和Wi-Fi；当前未发起下载"; return
      }
      prepareInk(download: true); return
    case .ready: break
    }
    guard !canvas.isDrawing,
          let input = MinisInkInput(strokes: canvas.strokes,
            width: Float(canvas.bounds.width), height: Float(canvas.bounds.height)) else {
      statusLabel.text = "请先写完一笔；笔迹需在画布内且不超过5分钟"
      return
    }
    let id = UUID()
    generation = id; requestID = id; operationIsRecognition = true
    candidateStack.arrangedSubviews.forEach { $0.removeFromSuperview() }
    statusLabel.text = "本机中文笔迹识别中…"
    recognizeButton.isEnabled = false
    activeRequest = inkService.recognize(input) { [weak self] result in
      guard let self = self, self.requestID == id, !self.invalidated else { return }
      self.activeRequest = nil; self.requestID = nil; self.operationIsRecognition = false
      self.refreshInkState()
      guard self.generation == id else { return }
      switch result {
      case .success(let candidates): self.finishRecognition(candidates, id: id)
      case .failure(let error): self.showInkFailure(error)
      }
    }
  }

  private func prepareInk(download: Bool) {
    let id = UUID()
    requestID = id; operationIsRecognition = false
    statusLabel.text = download ? "正在准备中文模型；取消会撤销结果，网络停止需等待SDK回执" : "检查本机中文模型…"
    recognizeButton.isEnabled = false
    activeRequest = inkService.prepare(downloadIfMissing: download) { [weak self] result in
      guard let self = self, self.requestID == id, !self.invalidated else { return }
      self.activeRequest = nil; self.requestID = nil
      self.refreshInkState()
      if case .failure(let error) = result { self.showInkFailure(error) }
    }
  }

  private func showInkFailure(_ error: MinisInkFailure) {
    switch error {
    case .busy: statusLabel.text = "上一轮仍在结束，请稍后重试"
    case .modelRequired: break // Keep the explicit download button and disclosure.
    case .unavailable: statusLabel.text = "中文专用模型接口不可用；未切换图片OCR"
    case .failed: statusLabel.text = "本次未完成，请检查网络或重写；未自动重试"
    case .cancelled: statusLabel.text = "本次结果已取消"
    case .timedOut: statusLabel.text = "等待超时，已撤销结果；旧任务结束前不再启动新任务"
    }
  }

  private func finishRecognition(_ candidates: [String], id: UUID) {
    guard generation == id, !invalidated else { return }
    candidateStack.arrangedSubviews.forEach { $0.removeFromSuperview() }
    guard !candidates.isEmpty else {
      statusLabel.text = "未识别到；中文手写精度尚未验收"
      return
    }
    statusLabel.text = "选择中文手写结果 · 本机识别"
    for text in candidates.prefix(5) {
      let button = UIButton(type: .system)
      button.setTitle(text, for: .normal)
      button.titleLabel?.adjustsFontSizeToFitWidth = true
      button.addAction(UIAction { [weak self] _ in
        guard let self = self, self.generation == id, !self.invalidated else { return }
        let callback = self.onCommit
        self.cancelRecognition()
        callback?(text)
      }, for: .touchUpInside)
      candidateStack.addArrangedSubview(button)
    }
  }
}
