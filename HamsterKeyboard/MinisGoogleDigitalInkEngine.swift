import Foundation
import HamsterKeyboardKit
import MLKitCommon
import MLKitDigitalInkRecognition
import OSLog

/// SDK 2.0.0 adapter. No image OCR and no screenshot/text-context upload.
/// One physical operation per extension process; cancellation only revokes
/// delivery until the SDK itself reports a terminal event.
final class MinisGoogleDigitalInkEngine: MinisInkEngine {
  private enum Kind { case preparing, downloading, recognizing }
  private let queue = DispatchQueue(label: "com.niubiprass.miniskeyboard.digital-ink", qos: .userInitiated)
  private let log = Logger(subsystem: "com.niubiprass.miniskeyboard", category: "ink_engine")
  private var model: DigitalInkRecognitionModel?
  private var manager: ModelManager?
  // Recognizer is touched only on `queue`, never on the UI/keyboard startup path.
  private var recognizer: DigitalInkRecognizer?
  private var modelReady = false
  private var activeID: UUID?
  private var kind: Kind?
  private var revoked = false
  private var workPermit: MinisInkWorkPermit?
  private var completion: ((Result<[String], MinisInkFailure>) -> Void)?
  private var progress: Progress?
  private var deadline: Timer?
  private var observers = [NSObjectProtocol]()

  var state: MinisInkState {
    precondition(Thread.isMainThread)
    if activeID != nil { return .busy }
    if modelReady { return .ready }
    return model == nil ? .notPrepared : .modelRequired
  }

  private func begin(_ kind: Kind, seconds: TimeInterval,
    completion: @escaping (Result<[String], MinisInkFailure>) -> Void) -> (UUID, MinisInkRequest)? {
    precondition(Thread.isMainThread)
    guard activeID == nil else {
      DispatchQueue.main.async { completion(.failure(.busy)) }
      return nil
    }
    let id = UUID()
    activeID = id; self.kind = kind; revoked = false; self.completion = completion
    workPermit = MinisInkWorkPermit()
    deadline = Timer.scheduledTimer(withTimeInterval: seconds, repeats: false) { [weak self] _ in
      self?.revoke(id, failure: .timedOut)
    }
    let request = MinisInkRequest { [weak self] in self?.revoke(id, failure: .cancelled) }
    return (id, request)
  }

  func prepare(downloadIfMissing: Bool,
    completion: @escaping (Result<[String], MinisInkFailure>) -> Void) -> MinisInkRequest {
    guard let (id, request) = begin(.preparing, seconds: 120, completion: completion) else {
      return MinisInkRequest(cancel: {})
    }
    // Lookup and on-disk availability checks happen off the UI thread.
    queue.async { [weak self, permit = workPermit] in
      guard let self = self else { return }
      guard permit?.claim() == true else {
        DispatchQueue.main.async { self.finish(id, .failure(.cancelled)) }; return
      }
      guard let identifier = try? DigitalInkRecognitionModelIdentifier.from(languageTag: "zh-Hani-CN"),
            identifier.languageTag == "zh-Hani-CN" else {
        DispatchQueue.main.async { self.finish(id, .failure(.unavailable)) }; return
      }
      let model = DigitalInkRecognitionModel(modelIdentifier: identifier)
      let manager = ModelManager.modelManager()
      let ready = manager.isModelDownloaded(model)
      DispatchQueue.main.async {
        guard self.activeID == id else { return }
        self.model = model; self.manager = manager; self.modelReady = ready
        if self.revoked { self.finish(id, .failure(.cancelled)); return }
        if ready { self.finish(id, .success([])); return }
        guard downloadIfMissing else { self.finish(id, .failure(.modelRequired)); return }
        self.startDownload(id, model: model, manager: manager)
      }
    }
    return request
  }

  private func startDownload(_ id: UUID, model: DigitalInkRecognitionModel, manager: ModelManager) {
    guard activeID == id, !revoked else { finish(id, .failure(.cancelled)); return }
    kind = .downloading
    let center = NotificationCenter.default
    for name in [Notification.Name.mlkitModelDownloadDidSucceed, .mlkitModelDownloadDidFail] {
      observers.append(center.addObserver(forName: name, object: nil, queue: .main) { [weak self] note in
        guard let self = self, self.activeID == id,
              let remote = note.userInfo?[ModelDownloadUserInfoKey.remoteModel.rawValue] as? DigitalInkRecognitionModel,
              remote.modelIdentifier.languageTag == model.modelIdentifier.languageTag else { return }
        self.queue.async {
          let ready = manager.isModelDownloaded(model)
          DispatchQueue.main.async {
            guard self.activeID == id else { return }
            self.modelReady = ready
            self.finish(id, ready ? .success([]) : .failure(.failed))
          }
        }
      })
    }
    log.info("stage=model_download_requested wifi_only=true")
    // Explicit user action only. No cellular access or background download.
    progress = manager.download(model, conditions: ModelDownloadConditions(
      allowsCellularAccess: false, allowsBackgroundDownloading: false))
  }

  func recognize(_ input: MinisInkInput,
    completion: @escaping (Result<[String], MinisInkFailure>) -> Void) -> MinisInkRequest {
    precondition(Thread.isMainThread)
    guard modelReady, let model = model else {
      DispatchQueue.main.async { completion(.failure(.modelRequired)) }
      return MinisInkRequest(cancel: {})
    }
    guard let (id, request) = begin(.recognizing, seconds: 15, completion: completion) else {
      return MinisInkRequest(cancel: {})
    }
    log.info("stage=recognition_started")
    queue.async { [weak self, permit = workPermit] in
      guard let self = self else { return }
      guard permit?.claim() == true else {
        DispatchQueue.main.async { self.finish(id, .failure(.cancelled)) }; return
      }
      autoreleasepool {
        let strokes = input.strokes.map { points in
          Stroke(points: points.map { StrokePoint(x: $0.x, y: $0.y, t: $0.timeMilliseconds) })
        }
        let ink = Ink(strokes: strokes)
        let context = DigitalInkRecognitionContext(preContext: nil,
          writingArea: WritingArea(width: input.width, height: input.height))
        if self.recognizer == nil {
          let options = DigitalInkRecognizerOptions(model: model)
          options.maxResultCount = 5
          self.recognizer = DigitalInkRecognizer.digitalInkRecognizer(options: options)
        }
        self.recognizer?.recognize(ink: ink, context: context) { [weak self] result, error in
          DispatchQueue.main.async {
            guard let self = self, self.activeID == id else { return }
            guard !self.revoked else { self.finish(id, .failure(.cancelled)); return }
            guard error == nil, let result = result else { self.finish(id, .failure(.failed)); return }
            var texts = [String]()
            for candidate in result.candidates.prefix(5) {
              let text = candidate.text
              if !text.isEmpty, text.utf8.count <= 1024, !texts.contains(text) { texts.append(text) }
            }
            self.finish(id, .success(texts))
          }
        }
      }
    }
    return request
  }

  private func revoke(_ id: UUID, failure: MinisInkFailure) {
    precondition(Thread.isMainThread)
    guard activeID == id, !revoked else { return }
    revoked = true
    workPermit?.cancel()
    deadline?.invalidate(); deadline = nil
    progress?.cancel() // Advisory; NOT proof that a transfer has physically stopped.
    let callback = completion; completion = nil
    log.info("stage=delivery_revoked physical_slot_retained=true")
    callback?(.failure(failure))
    // Never clear activeID here. There is no supported inference-cancel API.
  }

  private func finish(_ id: UUID, _ result: Result<[String], MinisInkFailure>) {
    precondition(Thread.isMainThread)
    guard activeID == id else { return }
    deadline?.invalidate(); deadline = nil
    observers.forEach { NotificationCenter.default.removeObserver($0) }; observers.removeAll()
    progress = nil
    let callback = completion; completion = nil
    activeID = nil; kind = nil; revoked = false; workPermit = nil
    log.info("stage=physical_operation_finished")
    // Release native model resources when a task ends, not at keyboard startup.
    queue.async { [weak self] in self?.recognizer = nil }
    callback?(result)
  }

  func releaseIdleResources() {
    precondition(Thread.isMainThread)
    guard activeID == nil else { return }
    queue.async { [weak self] in self?.recognizer = nil }
  }
}
