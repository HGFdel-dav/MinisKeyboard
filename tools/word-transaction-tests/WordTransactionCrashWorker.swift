// HOST TEST ONLY. Compile together with the real production transaction/helper.
import Foundation
#if canImport(Darwin)
import Darwin
#else
import Glibc
#endif

@main
struct WordTransactionCrashWorker {
  private enum Injected: Error { case rollback }
  static func main() {
    guard CommandLine.arguments.count == 4 else { exit(2) }
    let command = CommandLine.arguments[1]
    let root = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)
    let point = CommandLine.arguments[3]
    let descriptor = open(root.appendingPathComponent("host-lease").path,
                          O_CREAT | O_RDWR | O_NOFOLLOW, mode_t(0o600))
    guard descriptor >= 0 else { exit(3) }
    // Use nonblocking acquisition: a leaked/incorrect shared lease fails rather
    // than letting a crash test hang. _exit proves OS unlock without Swift defer.
    guard flock(descriptor, LOCK_EX | LOCK_NB) == 0 else { exit(4) }
    defer { _ = flock(descriptor, LOCK_UN); _ = close(descriptor) }
    let roots = Dictionary(uniqueKeysWithValues: RimeDataRole.allCases.map {
      ($0, root.appendingPathComponent("targets/\($0.rawValue)", isDirectory: true))
    })
    let transaction = RimeDataTransaction(roots: roots,
      journalRoot: root.appendingPathComponent("journal", isDirectory: true)) { checkpoint in
      if checkpoint == point {
        FileHandle.standardOutput.write(Data("MINIS_WORD_CRASH_REACHED \(command) \(point)\n".utf8))
        _exit(77)
      }
      if command == "crashRollback", checkpoint == "beforeCommit" { throw Injected.rollback }
    }
    do {
      if command == "recover" {
        let varURL = URL(fileURLWithPath: "/var")
        let varTarget = (try? FileManager.default.destinationOfSymbolicLink(atPath: varURL.path)) ?? "nil"
        let varRelative = URL(fileURLWithPath: varTarget, relativeTo: varURL.deletingLastPathComponent()).standardizedFileURL.path
        FileHandle.standardError.write(Data("worker: varPath=\(varURL.path) target=\(varTarget) relative=\(varRelative) resolved=\(varURL.resolvingSymlinksInPath().path)\n".utf8))
        do {
          try FileManager.validateRimeCopyAncestors(root.appendingPathComponent("journal", isDirectory: true))
          FileHandle.standardError.write(Data("worker: ancestors ok\n".utf8))
        } catch {
          FileHandle.standardError.write(Data("worker: ancestors failed \(error)\n".utf8))
        }
        try transaction.recover()
      } else if command == "crash" || command == "crashRollback" {
        FileHandle.standardError.write(Data("worker: root=\(root.path) journalExists=\(FileManager.default.fileExists(atPath: root.appendingPathComponent("journal/active.json").path))\n".utf8))
        var scan = root.standardizedFileURL
        while scan.path != "/" {
          let attrs = try? FileManager.default.attributesOfItem(atPath: scan.path)
          let kind = (attrs?[.type] as? FileAttributeType).map { String(describing: $0) } ?? "nil"
          FileHandle.standardError.write(Data("anc \(scan.path) type=\(kind) resolved=\(scan.resolvingSymlinksInPath().path)\n".utf8))
          scan = scan.deletingLastPathComponent()
        }
        try transaction.recover()
        FileHandle.standardError.write(Data("worker: recover ok\n".utf8))
        try transaction.replace(RimeDataRole.allCases.map {
          .init($0, from: root.appendingPathComponent("sources/\($0.rawValue)", isDirectory: true))
        })
        // Expected checkpoint was NOT reached: nonzero must fail the test.
        exit(5)
      } else { exit(2) }
    } catch {
      let ns = error as NSError
      var detail = "native crash worker: \(error) [\(ns.domain) \(ns.code)] \(ns.userInfo)\n"
      detail += Thread.callStackSymbols.prefix(8).joined(separator: "\n") + "\n"
      FileHandle.standardError.write(Data(detail.utf8))
      exit(6)
    }
  }
}
