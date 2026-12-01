import Foundation

/// A queued heavy task must atomically claim its start before doing SDK work.
/// Cancellation before claim prevents startup; after claim it only revokes delivery.
public final class MinisInkWorkPermit {
  private let lock = NSLock()
  private var closed = false
  private var claimed = false
  public init() {}
  public func claim() -> Bool {
    lock.lock(); defer { lock.unlock() }
    guard !closed, !claimed else { return false }
    claimed = true
    return true
  }
  public func cancel() {
    lock.lock(); closed = true; lock.unlock()
  }
}
