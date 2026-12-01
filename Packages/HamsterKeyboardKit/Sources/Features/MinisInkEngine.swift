import Foundation

/// Vector ink, never a screenshot. Coordinates share the canvas unit; timestamps
/// remain ordered and are rebased per request before entering the model.
public struct MinisInkPoint {
  public let x: Float
  public let y: Float
  public let timeMilliseconds: Int
  public init(x: Float, y: Float, timeMilliseconds: Int) {
    self.x = x; self.y = y; self.timeMilliseconds = timeMilliseconds
  }
}

public struct MinisInkInput {
  public let strokes: [[MinisInkPoint]]
  public let width: Float
  public let height: Float
  public init?(strokes: [[MinisInkPoint]], width: Float, height: Float) {
    guard width.isFinite, height.isFinite, width > 1, height > 1,
          width <= 1200, height <= 600, !strokes.isEmpty, strokes.count <= 128,
          let origin = strokes.first?.first?.timeMilliseconds, origin >= 0 else { return nil }
    var previous = origin
    var count = 0
    var normalized = [[MinisInkPoint]]()
    for stroke in strokes {
      guard !stroke.isEmpty, stroke.count <= 1024 else { return nil }
      count += stroke.count
      guard count <= 8192 else { return nil }
      var points = [MinisInkPoint]()
      for p in stroke {
        guard p.x.isFinite, p.y.isFinite, p.x >= 0, p.x <= width,
              p.y >= 0, p.y <= height, p.timeMilliseconds >= previous,
              p.timeMilliseconds - origin <= 300_000 else { return nil }
        previous = p.timeMilliseconds
        points.append(MinisInkPoint(x: p.x, y: p.y, timeMilliseconds: p.timeMilliseconds - origin))
      }
      normalized.append(points)
    }
    self.strokes = normalized; self.width = width; self.height = height
  }
}

public enum MinisInkState { case notLinked, consentRequired, notPrepared, modelRequired, ready, busy }
public enum MinisInkFailure: Error { case unavailable, modelRequired, busy, failed, cancelled, timedOut }

/// Main-thread cancellation revokes delivery. An SDK may not physically stop an
/// operation; implementations MUST retain their single-flight slot until its end.
public final class MinisInkRequest {
  private var action: (() -> Void)?
  public init(cancel: @escaping () -> Void) { action = cancel }
  public func cancel() {
    precondition(Thread.isMainThread)
    let callback = action; action = nil; callback?()
  }
}

public protocol MinisInkEngine: AnyObject {
  var state: MinisInkState { get }
  func prepare(downloadIfMissing: Bool,
    completion: @escaping (Result<[String], MinisInkFailure>) -> Void) -> MinisInkRequest
  func recognize(_ input: MinisInkInput,
    completion: @escaping (Result<[String], MinisInkFailure>) -> Void) -> MinisInkRequest
  func releaseIdleResources()
}

/// Package code does not import or initialize ML Kit. The extension registers a
/// lazy factory. No SDK access occurs before the in-keyboard disclosure consent.
public final class MinisInkService {
  public static let shared = MinisInkService()
  private static let consentKey = "minis.ink.google-disclosure-consent.v1"
  private var factory: (() -> MinisInkEngine)?
  private var engine: MinisInkEngine?
  private let preferences: UserDefaults
  private init() { preferences = .standard }
  public func registerFactory(_ factory: @escaping () -> MinisInkEngine) {
    precondition(Thread.isMainThread)
    guard self.factory == nil else { return }
    self.factory = factory
  }
  var state: MinisInkState {
    precondition(Thread.isMainThread)
    guard factory != nil else { return .notLinked }
    guard preferences.bool(forKey: Self.consentKey) else { return .consentRequired }
    return engine?.state ?? .notPrepared
  }
  func grantDisclosedConsent() -> Bool {
    precondition(Thread.isMainThread)
    preferences.set(true, forKey: Self.consentKey)
    return preferences.bool(forKey: Self.consentKey)
  }
  private func authorizedEngine() -> MinisInkEngine? {
    guard preferences.bool(forKey: Self.consentKey), let factory = factory else { return nil }
    if engine == nil { engine = factory() }
    return engine
  }
  func prepare(downloadIfMissing: Bool,
    completion: @escaping (Result<[String], MinisInkFailure>) -> Void) -> MinisInkRequest {
    precondition(Thread.isMainThread)
    guard let engine = authorizedEngine() else { return reject(completion) }
    return engine.prepare(downloadIfMissing: downloadIfMissing) { result in
      DispatchQueue.main.async { completion(result) }
    }
  }
  func recognize(_ input: MinisInkInput,
    completion: @escaping (Result<[String], MinisInkFailure>) -> Void) -> MinisInkRequest {
    precondition(Thread.isMainThread)
    guard let engine = authorizedEngine() else { return reject(completion) }
    return engine.recognize(input) { result in
      DispatchQueue.main.async { completion(result) }
    }
  }
  private func reject(_ completion: @escaping (Result<[String], MinisInkFailure>) -> Void) -> MinisInkRequest {
    DispatchQueue.main.async { completion(.failure(.unavailable)) }
    return MinisInkRequest(cancel: {})
  }
  func releaseIdleResources() { engine?.releaseIdleResources() }
}
