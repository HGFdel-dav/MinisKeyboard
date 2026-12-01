import Foundation

/// Thread-safe request identity, independent of Rime/UIKit for native host tests.
/// Invalidating a request never releases the data lease: the owning engine must
/// finalize on its serialized worker first. This object only admits input.
final class MinisRimeLifecycle: @unchecked Sendable {
  private let lock = NSLock()
  private var requested: UUID?
  private var ready: UUID?

  func reserve(_ identifier: UUID) {
    lock.lock(); defer { lock.unlock() }
    requested = identifier
    ready = nil
  }

  func isCurrent(_ identifier: UUID) -> Bool {
    lock.lock(); defer { lock.unlock() }
    return requested == identifier
  }

  @discardableResult
  func markReady(_ identifier: UUID) -> Bool {
    lock.lock(); defer { lock.unlock() }
    guard requested == identifier else { return false }
    ready = identifier
    return true
  }

  func acceptsInput(owner: UUID?) -> Bool {
    lock.lock(); defer { lock.unlock() }
    guard let owner else { return false }
    return requested == owner && ready == owner
  }

  /// Return the invalidated identity for generation-specific engine cleanup.
  /// A stale callback cannot invalidate a more recent appearance.
  func invalidate(matching identifier: UUID? = nil) -> UUID? {
    lock.lock(); defer { lock.unlock() }
    if let identifier, requested != identifier { return nil }
    let previous = requested
    requested = nil
    ready = nil
    return previous
  }
}

public enum MinisRimeStartupStatus: Equatable {
  case stopped, starting, ready, requiresFullAccess, busy, notDeployed, failed

  public var userMessage: String? {
    switch self {
    case .stopped, .ready: return nil
    case .starting: return "正在准备中文输入…"
    case .requiresFullAccess: return "请在系统键盘设置中开启“允许完全访问”。当前仍可输入字母。"
    case .busy: return "词库正由另一键盘或主应用使用；稍后点此重试。"
    case .notDeployed: return "中文方案尚未部署成功，请在主应用中完成部署。"
    case .failed: return "中文引擎启动失败，已保护个人词库；点此重试。"
    }
  }
}
