import Darwin
import Foundation

public enum RimeDataLeaseError: Error, LocalizedError {
  case appGroupUnavailable
  case openFailed(Int32)
  case busy
  case lockFailed(Int32)
  case cancelled

  public var errorDescription: String? {
    switch self {
    case .appGroupUnavailable:
      return "Rime 共享目录不可用，已停止操作以保护个人词库。"
    case let .openFailed(code):
      return "无法打开 Rime 数据锁（errno \(code)）。"
    case .busy:
      return "键盘仍在使用 Rime 词库；请先收起键盘后重试。"
    case let .lockFailed(code):
      return "无法取得 Rime 数据锁（errno \(code)）。"
    case .cancelled:
      return "本次键盘启动已取消。"
    }
  }
}

/// Cross-process ownership lease for App Group Rime data.
/// Every writing keyboard, maintenance, backup, restore, and dictionary-copy
/// operation requires exclusive ownership. A shared lease is only suitable for
/// genuinely read-only use and is not used by a running Rime engine.
public final class RimeDataLease {
  private let descriptor: Int32
  private let releaseLock = NSLock()
  private var released = false

  public init(shared: Bool, timeout: TimeInterval = 0, cancelled: () -> Bool = { false }) throws {
    guard FileManager.default.containerURL(
      forSecurityApplicationGroupIdentifier: HamsterConstants.appGroupName
    ) != nil else {
      throw RimeDataLeaseError.appGroupUnavailable
    }

    let lockURL = FileManager.rimeDataLeaseURL
    try FileManager.validateRimeCopyAncestors(lockURL)
    let fd = Darwin.open(lockURL.path, O_CREAT | O_RDWR | O_NOFOLLOW | O_CLOEXEC, mode_t(S_IRUSR | S_IWUSR))
    guard fd >= 0 else {
      throw RimeDataLeaseError.openFailed(errno)
    }

    let operation = shared ? LOCK_SH : LOCK_EX
    let deadline = ProcessInfo.processInfo.systemUptime + max(0, timeout)
    while true {
      if cancelled() {
        Darwin.close(fd)
        throw RimeDataLeaseError.cancelled
      }
      if Darwin.flock(fd, operation | LOCK_NB) == 0 {
        self.descriptor = fd
        return
      }
      let code = errno
      if code == EINTR { continue }
      if code != EWOULDBLOCK && code != EAGAIN {
        Darwin.close(fd)
        throw RimeDataLeaseError.lockFailed(code)
      }
      if ProcessInfo.processInfo.systemUptime >= deadline {
        Darwin.close(fd)
        throw RimeDataLeaseError.busy
      }
      _ = usleep(10_000)
    }
  }

  public func release() {
    releaseLock.lock()
    defer { releaseLock.unlock() }
    guard !released else { return }
    released = true
    _ = Darwin.flock(descriptor, LOCK_UN)
    _ = Darwin.close(descriptor)
  }

  deinit {
    release()
  }
}

public extension FileManager {
  /// Stable lock file outside the replaceable InputSchema subtree.
  static var rimeDataLeaseURL: URL {
    shareURL.deletingLastPathComponent().appendingPathComponent(".minis-rime-data.lock")
  }

  /// Update app-group non-database files without replacing any existing
  /// LevelDB user dictionary. Missing database units are copied as complete
  /// directories; existing units remain authoritative until explicit restore.
  static func syncSandboxUserDataPreservingDictionaries() throws {
    try syncRimeUserDataPreservingDictionaries(
      from: sandboxUserDataDirectory,
      to: appGroupUserDataDirectoryURL
    )
  }

}
