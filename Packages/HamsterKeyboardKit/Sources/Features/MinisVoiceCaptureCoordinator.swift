import AVFoundation
import Speech
import UIKit

/// One explicit dictation attempt. Partial text is preview-only; final text is
/// committed once by the controller after checking the original input document.
final class MinisVoiceCaptureCoordinator {
  var onPartialText: ((String) -> Void)?
  var onFinalText: ((String) -> Void)?
  var onError: ((String) -> Void)?
  var onState: ((String) -> Void)?
  private enum Phase { case idle, preparing, listening, finalizing, finished }
  private var phase: Phase = .idle
  private var capture: MinisWebMicrophone?
  private var recognizer: SFSpeechRecognizer?
  private var request: SFSpeechAudioBufferRecognitionRequest?
  private var task: SFSpeechRecognitionTask?
  private var deadline: Timer?
  private var samples = 0
  private let attemptID = UUID()

  func start(in container: UIView, fullAccess: Bool) {
    precondition(Thread.isMainThread)
    guard phase == .idle else { return }
    phase = .preparing
    guard fullAccess else { fail("需要已开启完全访问"); return }
    // Initial permission is explicitly requested by the containing app, never
    // by opening it from this button or prompting in the keyboard extension.
    guard AVAudioSession.sharedInstance().recordPermission == .granted,
          SFSpeechRecognizer.authorizationStatus() == .authorized else {
      fail("请先在主应用完成一次麦克风和语音授权"); return
    }
    guard let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "zh-CN")),
          recognizer.isAvailable, recognizer.supportsOnDeviceRecognition else {
      fail("本机中文语音模型暂不可用，未上传录音"); return
    }
    self.recognizer = recognizer
    let request = SFSpeechAudioBufferRecognitionRequest()
    request.shouldReportPartialResults = true
    request.requiresOnDeviceRecognition = true
    request.taskHint = .dictation
    self.request = request
    let id = attemptID
    task = recognizer.recognitionTask(with: request) { [weak self] result, error in
      DispatchQueue.main.async {
        guard let self = self, self.attemptID == id, self.phase != .finished else { return }
        if let result = result {
          let text = result.bestTranscription.formattedString
          guard text.utf8.count <= 32768 else { self.fail("语音结果过长，请分段输入"); return }
          self.onPartialText?(text)
          if result.isFinal {
            self.deliver(text)
            return
          }
        }
        if error != nil { self.fail("语音识别中断，请重试") }
      }
    }
    let capture = MinisWebMicrophone()
    self.capture = capture
    capture.onStarted = { [weak self] in
      guard let self = self, self.phase == .preparing else { return }
      self.phase = .listening
      self.onState?("正在听…")
    }
    capture.onPCM = { [weak self] data in self?.append(data) }
    capture.onFailure = { [weak self] _ in self?.fail("无法在当前键盘采音，请取消后重试") }
    onState?("正在启动麦克风…")
    deadline = Timer.scheduledTimer(withTimeInterval: 55, repeats: false) { [weak self] _ in self?.finish() }
    capture.start(in: container)
  }

  private func append(_ data: Data) {
    guard phase == .preparing || phase == .listening, let request = request,
          data.count > 0, data.count <= 4096, data.count % 2 == 0 else { return }
    let frames = data.count / 2
    guard samples + frames <= 16000 * 60 else { finish(); return }
    guard let format = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000,
                                     channels: 1, interleaved: true),
          let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(frames)),
          let pointer = buffer.int16ChannelData?.pointee else {
      fail("无法准备识别音频"); return
    }
    buffer.frameLength = AVAudioFrameCount(frames)
    data.copyBytes(to: UnsafeMutableRawBufferPointer(start: pointer, count: data.count))
    samples += frames
    request.append(buffer)
  }

  func finish() {
    precondition(Thread.isMainThread)
    guard phase == .listening || phase == .preparing else { return }
    phase = .finalizing
    capture?.stop(); capture = nil
    deadline?.invalidate()
    guard samples > 0 else { fail("没有收到声音"); return }
    onState?("正在确认识别结果…")
    request?.endAudio()
    deadline = Timer.scheduledTimer(withTimeInterval: 6, repeats: false) { [weak self] _ in
      self?.fail("未收到最终识别结果，请重试")
    }
  }

  func cancel() {
    precondition(Thread.isMainThread)
    phase = .finished
    release()
    clearCallbacks()
  }

  private func deliver(_ value: String) {
    let text = value.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !text.isEmpty else { fail("没有识别到内容"); return }
    let callback = onFinalText
    phase = .finished
    release()
    clearCallbacks()
    callback?(text)
  }

  private func fail(_ message: String) {
    guard phase != .finished else { return }
    let callback = onError
    phase = .finished
    release()
    clearCallbacks()
    callback?(message)
  }

  private func release() {
    deadline?.invalidate(); deadline = nil
    capture?.stop(); capture = nil
    task?.cancel(); task = nil
    request = nil; recognizer = nil
  }
  private func clearCallbacks() {
    onPartialText = nil; onFinalText = nil; onError = nil; onState = nil
  }
  deinit {
    deadline?.invalidate()
    task?.cancel()
    // The feature host cancels explicitly before releasing this coordinator.
  }
}
