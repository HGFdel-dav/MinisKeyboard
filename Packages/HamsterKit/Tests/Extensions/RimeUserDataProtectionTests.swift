import Foundation
#if !MINIS_WORD_HOST_FIXTURE
import XCTest
#endif
#if MINIS_WORD_HOST_FIXTURE
#if canImport(Darwin)
import Darwin
#else
import Glibc
#endif
#endif
#if !MINIS_WORD_HOST_FIXTURE
@testable import HamsterKit
#endif

/// Tests actual production filesystem/transaction/preflight code, not a Python
/// model. Fixtures are retained. A real Rime engine and device power-loss are
/// deliberately outside the claims made by this Foundation host suite.
final class RimeUserDataProtectionTests: XCTestCase {
  private var root: URL!
  private let fm = FileManager.default

  override func setUpWithError() throws {
    root = fm.temporaryDirectory.resolvingSymlinksInPath()
      .appendingPathComponent("MinisWordTest-\(UUID().uuidString)")
    try fm.createDirectory(at: root, withIntermediateDirectories: true)
    // Keep fixtures after execution for inspection; never touch real user data.
    print("MINIS_WORD_FIXTURE \(root.path)")
  }
  private func write(_ relative: String, _ text: String) throws {
    let url = root.appendingPathComponent(relative)
    try fm.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
    try Data(text.utf8).write(to: url)
  }
  private func text(_ relative: String) throws -> String {
    try String(contentsOf: root.appendingPathComponent(relative), encoding: .utf8)
  }
  private func exists(_ relative: String) -> Bool {
    fm.fileExists(atPath: root.appendingPathComponent(relative).path)
  }
  private func url(_ relative: String) -> URL { root.appendingPathComponent(relative) }
  private func seed() throws {
    try write("source/rime_ice.userdb/CURRENT", "new-current")
    try write("source/rime_ice.userdb/000007.ldb", "new-table")
    try write("source/installation.yaml", "new-config")
    try write("target/rime_ice.userdb/CURRENT", "old-current")
    try write("target/rime_ice.userdb/000001.ldb", "old-table")
    try write("target/installation.yaml", "old-config")
  }

  func testNormalDeploymentPreservesDatabaseAndUpdatesOtherFiles() throws {
    try seed()
    try FileManager.syncRimeUserDataPreservingDictionaries(from: url("source"), to: url("target"))
    XCTAssertEqual(try text("target/rime_ice.userdb/CURRENT"), "old-current")
    XCTAssertTrue(exists("target/rime_ice.userdb/000001.ldb"))
    XCTAssertFalse(exists("target/rime_ice.userdb/000007.ldb"))
    XCTAssertEqual(try text("target/installation.yaml"), "new-config")
  }

  func testMissingDatabaseIsSeededAsACompleteUnit() throws {
    try write("source/rime_ice.userdb/CURRENT", "current")
    try write("source/rime_ice.userdb/000007.ldb", "table")
    let copied = try FileManager.copyRimeUserDatabaseUnits(from: url("source"), to: url("target"))
    XCTAssertEqual(copied, ["rime_ice.userdb"])
    XCTAssertEqual(try text("target/rime_ice.userdb/CURRENT"), "current")
    XCTAssertEqual(try text("target/rime_ice.userdb/000007.ldb"), "table")
  }

  func testExplicitReplacementDoesNotLeaveOldDatabaseMembers() throws {
    try seed()
    let copied = try FileManager.copyRimeUserDatabaseUnits(from: url("source"), to: url("target"), replaceExisting: true)
    XCTAssertEqual(copied, ["rime_ice.userdb"])
    XCTAssertEqual(try text("target/rime_ice.userdb/CURRENT"), "new-current")
    XCTAssertFalse(exists("target/rime_ice.userdb/000001.ldb"))
    XCTAssertTrue(exists("target/rime_ice.userdb/000007.ldb"))
  }

  func testDatabaseDescendantRegexCopiesWholeDatabase() throws {
    try seed()
    try FileManager.copyRimeSelectedUserFiles(from: url("source"), to: url("target"), matching: [#"000007\.ldb$"#])
    XCTAssertEqual(try text("target/rime_ice.userdb/CURRENT"), "new-current")
    XCTAssertFalse(exists("target/rime_ice.userdb/000001.ldb"))
    XCTAssertEqual(try text("target/installation.yaml"), "old-config")
  }

  func testNonDatabaseLoopNeverCopiesDatabaseDescendants() throws {
    try seed()
    try FileManager.copyRimeSelectedNonDatabaseFiles(from: url("source"), to: url("target"))
    XCTAssertEqual(try text("target/rime_ice.userdb/CURRENT"), "old-current")
    XCTAssertFalse(exists("target/rime_ice.userdb/000007.ldb"))
    XCTAssertEqual(try text("target/installation.yaml"), "new-config")
  }

  func testTextSelectionKeepsDatabaseAndUnmatchedConfiguration() throws {
    try seed()
    try write("source/custom_phrase.txt", "new-phrase")
    try write("target/custom_phrase.txt", "old-phrase")
    try FileManager.copyRimeSelectedUserFiles(from: url("source"), to: url("target"), matching: [#"\.txt$"#])
    XCTAssertEqual(try text("target/custom_phrase.txt"), "new-phrase")
    XCTAssertEqual(try text("target/installation.yaml"), "old-config")
    XCTAssertEqual(try text("target/rime_ice.userdb/CURRENT"), "old-current")
  }

  func testSymbolicLinkInsideDatabaseIsRejectedBeforeWrites() throws {
    try seed()
    try write("outside/private.txt", "outside")
    try fm.createSymbolicLink(at: url("source/rime_ice.userdb/linked.txt"), withDestinationURL: url("outside/private.txt"))
    XCTAssertThrowsError(try FileManager.copyRimeUserDatabaseUnits(from: url("source"), to: url("target"), replaceExisting: true))
    XCTAssertEqual(try text("target/rime_ice.userdb/CURRENT"), "old-current")
    XCTAssertFalse(exists("target/rime_ice.userdb/linked.txt"))
  }

  func testSymbolicSourceRootIsRejected() throws {
    try seed()
    try fm.createSymbolicLink(at: url("source-alias"), withDestinationURL: url("source"))
    XCTAssertThrowsError(try FileManager.copyRimeUserDatabaseUnits(from: url("source-alias"), to: url("new-target")))
    XCTAssertFalse(exists("new-target"))
  }

  func testSymbolicDestinationAncestorIsRejected() throws {
    try seed()
    try fm.createDirectory(at: url("outside"), withIntermediateDirectories: true)
    try fm.createSymbolicLink(at: url("destination-alias"), withDestinationURL: url("outside"))
    XCTAssertThrowsError(try FileManager.copyRimeUserDatabaseUnits(from: url("source"), to: url("destination-alias/child")))
    XCTAssertFalse(exists("outside/child"))
  }

  func testMissingSourceIsNotReportedAsAnEmptySnapshot() throws {
    XCTAssertThrowsError(try FileManager.copyRimeUserDatabaseUnits(from: url("missing"), to: url("new-target")))
    XCTAssertFalse(exists("new-target"))
  }

  func testOverlappingCopyRootsAreRejected() throws {
    try seed()
    XCTAssertThrowsError(try FileManager.copyRimeUserDatabaseUnits(from: url("source"), to: url("source/child")))
    XCTAssertThrowsError(try FileManager.copyRimeUserDatabaseUnits(from: url("source"), to: url("source")))
    XCTAssertFalse(exists("source/child"))
  }

  func testMalformedRegexFailsBeforeAnyDestinationMutation() throws {
    try seed()
    XCTAssertThrowsError(try FileManager.copyRimeSelectedUserFiles(from: url("source"), to: url("target"), matching: ["["]))
    XCTAssertEqual(try text("target/rime_ice.userdb/CURRENT"), "old-current")
    XCTAssertEqual(try text("target/installation.yaml"), "old-config")
  }
  private enum Injected: Error { case copy, rename, rollback }
  private var transactionRoots: [RimeDataRole: URL] {
    Dictionary(uniqueKeysWithValues: RimeDataRole.allCases.map { ($0, url("targets/\($0.rawValue)")) })
  }
  private var replacements: [RimeDataReplacement] {
    RimeDataRole.allCases.map { .init($0, from: url("sources/\($0.rawValue)")) }
  }
  private func transaction(_ checkpoint: ((String) throws -> Void)? = nil) -> RimeDataTransaction {
    RimeDataTransaction(roots: transactionRoots, journalRoot: url("journal"), checkpoint: checkpoint)
  }
  private func seedTransaction(missing: RimeDataRole? = nil) throws {
    for role in RimeDataRole.allCases {
      try write("sources/\(role.rawValue)/generation", "new-\(role.rawValue)")
      try write("sources/\(role.rawValue)/a.userdb/CURRENT", "new-\(role.rawValue)")
      if role != missing {
        try write("targets/\(role.rawValue)/generation", "old-\(role.rawValue)")
        try write("targets/\(role.rawValue)/a.userdb/CURRENT", "old-\(role.rawValue)")
      }
    }
  }
  private func assertGeneration(_ generation: String, missing: RimeDataRole? = nil,
                                file: StaticString = #filePath, line: UInt = #line) throws {
    for role in RimeDataRole.allCases {
      if role == missing {
        XCTAssertFalse(exists("targets/\(role.rawValue)"), file: file, line: line)
      } else {
        XCTAssertEqual(try text("targets/\(role.rawValue)/generation"), "\(generation)-\(role.rawValue)", file: file, line: line)
        XCTAssertEqual(try text("targets/\(role.rawValue)/a.userdb/CURRENT"), "\(generation)-\(role.rawValue)", file: file, line: line)
      }
    }
  }

  func testAllRolesCommitAsOneGeneration() throws {
    try seedTransaction()
    let receipt = try transaction().replace(replacements)
    XCTAssertFalse(receipt.cleanupPending)
    try assertGeneration("new")
    XCTAssertFalse(exists("journal/active.json"))
    XCTAssertEqual(try transaction().recover().rawValue, "none")
  }

  func testSecondCopyFailureLeavesAllOriginals() throws {
    try seedTransaction()
    let failing = transaction { point in
      // Actual FileManager.copyItem must fail, AFTER first stage succeeds.
      if point == "beforeStage:sandboxUser" { try self.fm.removeItem(at: self.url("sources/sandboxUser")) }
    }
    XCTAssertThrowsError(try failing.replace(replacements))
    try assertGeneration("old")
    XCTAssertFalse(exists("journal/active.json"))
  }

  func testSecondRoleFailureRollsBackEveryRole() throws {
    try seedTransaction()
    XCTAssertThrowsError(try transaction { point in
      if point == "oldMoved:sandboxUser" { throw Injected.rename }
    }.replace(replacements))
    try assertGeneration("old")
    XCTAssertEqual(try transaction().recover().rawValue, "none")
  }

  func testEveryOldTreeIsRetainedUntilExplicitCommit() throws {
    try seedTransaction()
    var inspected = false
    let receipt = try transaction { point in
      if point == "beforeCommit" {
        inspected = true
        let entries = try self.fm.contentsOfDirectory(atPath: self.url("targets").path)
        XCTAssertEqual(entries.filter { $0.hasSuffix("-previous") }.count, 4)
        try self.assertGeneration("new")
      }
    }.replace(replacements)
    XCTAssertTrue(inspected)
    XCTAssertFalse(receipt.cleanupPending)
  }

  func testRollbackFailureIsExplicitAndRecoveryCompletes() throws {
    try seedTransaction()
    XCTAssertThrowsError(try transaction { point in
      if point == "newMoved:sandboxUser" { throw Injected.rename }
      if point == "rollbackNewMoved:sandboxUser" { throw Injected.rollback }
    }.replace(replacements)) { error in
      guard case RimeDataTransactionError.rollbackFailed = error else { return XCTFail("rollback error must be explicit: \(error)") }
    }
    XCTAssertTrue(exists("journal/active.json"))
    XCTAssertEqual(try transaction().recover().rawValue, "rolledBack")
    try assertGeneration("old")
    XCTAssertEqual(try transaction().recover().rawValue, "none")
  }

  func testMissingDestinationReturnsToMissingOnRollback() throws {
    try seedTransaction(missing: .sharedUser)
    XCTAssertThrowsError(try transaction { point in
      if point == "beforeCommit" { throw Injected.rename }
    }.replace(replacements))
    try assertGeneration("old", missing: .sharedUser)
  }

  func testExistingEmptySourceIsAValidSnapshot() throws {
    try fm.createDirectory(at: url("empty"), withIntermediateDirectories: true)
    try write("targets/sandboxUser/old", "old")
    _ = try transaction().replace([.init(.sandboxUser, from: url("empty"))])
    XCTAssertEqual(try fm.contentsOfDirectory(atPath: url("targets/sandboxUser").path), [])
  }

  func testMissingSecondSourceFailsBeforeStaging() throws {
    try seedTransaction()
    try fm.removeItem(at: url("sources/sandboxUser"))
    XCTAssertThrowsError(try transaction().replace(replacements))
    try assertGeneration("old")
    XCTAssertFalse(exists("journal"))
  }

  func testDuplicateRoleFailsBeforeStaging() throws {
    try seedTransaction()
    XCTAssertThrowsError(try transaction().replace([replacements[0], replacements[0]]))
    try assertGeneration("old")
  }

  func testCommittedCleanupFailureIsNotReportedAsRollback() throws {
    try seedTransaction()
    let receipt = try transaction { point in
      if point == "committed" { throw Injected.rename }
    }.replace(replacements)
    XCTAssertTrue(receipt.cleanupPending)
    XCTAssertNotNil(receipt.warning)
    try assertGeneration("new")
    XCTAssertEqual(try transaction().recover().rawValue, "committed")
    try assertGeneration("new")
    XCTAssertFalse(exists("journal/active.json"))
  }

  private func writeJournal(id: String = UUID().uuidString, expected: String? = nil,
                            phase: RimeDataTransaction.Phase = .installing) throws {
    try fm.createDirectory(at: url("journal"), withIntermediateDirectories: true)
    let journal = RimeDataTransaction.Journal(version: 1, id: id, phase: phase, entries: [
      .init(role: .sandboxUser, hadOriginal: true, expectedRoot: expected ?? url("targets/sandboxUser").path)
    ])
    try JSONEncoder().encode(journal).write(to: url("journal/active.json"))
  }

  func testJournalCannotRedirectToAnArbitraryTarget() throws {
    try seedTransaction()
    try write("outside/never-delete", "sentinel")
    try writeJournal(expected: url("outside").path)
    XCTAssertThrowsError(try transaction().recover())
    XCTAssertEqual(try text("outside/never-delete"), "sentinel")
    try assertGeneration("old")
  }

  func testJournalUUIDCannotInjectArtifactPaths() throws {
    try seedTransaction()
    try writeJournal(id: "../../outside")
    XCTAssertThrowsError(try transaction().recover())
    try assertGeneration("old")
  }

  func testCorruptJournalFailsClosedAndIsRetained() throws {
    try seedTransaction()
    try write("journal/active.json", "{incomplete")
    XCTAssertThrowsError(try transaction().recover())
    XCTAssertEqual(try text("journal/active.json"), "{incomplete")
    try assertGeneration("old")
  }

  func testForeignSandboxJournalFailsBeforeChangingAnyRole() throws {
    try seedTransaction()
    try writeJournal(expected: url("other-process/Documents/Rime").path)
    XCTAssertThrowsError(try transaction().recover())
    try assertGeneration("old")
    XCTAssertTrue(exists("journal/active.json"))
  }

  func testOrdinaryFileCannotRemoveParentOfExistingDatabase() throws {
    try write("source/nested", "ordinary-file")
    try write("target/nested/protected.userdb/CURRENT", "protected")
    XCTAssertThrowsError(try FileManager.syncRimeUserDataPreservingDictionaries(from: url("source"), to: url("target")))
    XCTAssertEqual(try text("target/nested/protected.userdb/CURRENT"), "protected")
  }

  func testReplaceImportKeepsExistingPersonalDatabases() throws {
    try seed()
    try write("target/obsolete.yaml", "obsolete")
    let stage = try FileManager.makeRimeUserDataStage(from: url("source"), to: url("target"), mode: .importReplacingNonDatabases)
    XCTAssertEqual(try String(contentsOf: stage.directory.appendingPathComponent("rime_ice.userdb/CURRENT"), encoding: .utf8), "old-current")
    XCTAssertFalse(fm.fileExists(atPath: stage.directory.appendingPathComponent("obsolete.yaml").path))
    XCTAssertTrue(exists("target/obsolete.yaml")) // building stage never changes live files
  }

  func testDirectorySnapshotIncludesEmptyDatabaseUnit() throws {
    try fm.createDirectory(at: url("source/empty.userdb"), withIntermediateDirectories: true)
    let copied = try FileManager.copyRimeUserDatabaseUnits(from: url("source"), to: url("target"))
    XCTAssertEqual(copied, ["empty.userdb"])
    XCTAssertEqual(try fm.contentsOfDirectory(atPath: url("target/empty.userdb").path), [])
  }
  private func zipFixture(path: String = "schema.yaml", mode: UInt32 = 0x8000,
                          payload: Data = Data("ok".utf8), advertisedSize: UInt32? = nil,
                          checksum: UInt32? = nil) -> Data {
    func little(_ value: UInt32, _ size: Int) -> Data {
      Data((0..<size).map { UInt8(truncatingIfNeeded: value >> ($0 * 8)) })
    }
    var crc: UInt32 = 0xffffffff
    for byte in payload {
      crc ^= UInt32(byte)
      for _ in 0..<8 { crc = crc & 1 != 0 ? (crc >> 1) ^ 0xedb88320 : crc >> 1 }
    }
    crc = checksum ?? (crc ^ 0xffffffff)
    let name = Data(path.utf8), size = advertisedSize ?? UInt32(payload.count)
    var local = Data()
    let localFields: [(UInt32, Int)] = [(0x04034b50, 4), (20, 2), (0x800, 2), (0, 2), (0, 2), (0, 2),
                                     (crc, 4), (UInt32(payload.count), 4), (size, 4), (UInt32(name.count), 2), (0, 2)]
    for (n, width) in localFields { local.append(little(n, width)) }
    local.append(name); local.append(payload)
    var central = Data()
    let centralFields: [(UInt32, Int)] = [(0x02014b50, 4), (0x314, 2), (20, 2), (0x800, 2), (0, 2), (0, 2), (0, 2),
                                     (crc, 4), (UInt32(payload.count), 4), (size, 4), (UInt32(name.count), 2), (0, 2),
                                     (0, 2), (0, 2), (0, 2), (mode << 16, 4), (0, 4)]
    for (n, width) in centralFields { central.append(little(n, width)) }
    central.append(name)
    var archive = local
    archive.append(central)
    let endFields: [(UInt32, Int)] = [(0x06054b50, 4), (0, 2), (0, 2), (1, 2), (1, 2),
                                     (UInt32(central.count), 4), (UInt32(local.count), 4), (0, 2)]
    for (n, width) in endFields { archive.append(little(n, width)) }
    return archive
  }

  func testZIPPreflightAcceptsARegularFile() throws {
    let entries = try RimeZIPPreflight.records(zipFixture(), limits: .init())
    XCTAssertEqual(entries.count, 1)
    XCTAssertEqual(entries[0].expandedBytes, 2)
    XCTAssertFalse(entries[0].directory)
  }

  func testZIPPreflightRejectsSymlinkAndSpecialUnixModes() throws {
    for mode in [UInt32(0xa000), 0x1000, 0x2000, 0x6000, 0xc000] {
      XCTAssertThrowsError(try RimeZIPPreflight.records(zipFixture(mode: mode), limits: .init()))
    }
  }

  func testZIPPreflightRejectsDeclaredByteAndEntryExcess() throws {
    XCTAssertThrowsError(try RimeZIPPreflight.records(zipFixture(advertisedSize: 100),
      limits: .init(entries: 1, archiveBytes: 4096, expandedBytes: 10, fileBytes: 10)))
    XCTAssertThrowsError(try RimeZIPPreflight.records(zipFixture(), limits: .init(entries: 0)))
    XCTAssertThrowsError(try RimeZIPPreflight.records(zipFixture(), limits: .init(archiveBytes: 10)))
  }

  func testZIPPreflightRejectsTruncatedArchive() throws {
    var bytes = zipFixture()
    bytes.removeLast()
    XCTAssertThrowsError(try RimeZIPPreflight.records(bytes, limits: .init()))
  }

  func testZIPPathsRejectTraversalAbsoluteAndControlCharacters() throws {
    for path in ["../escape", "a/../../escape", "/absolute", "C:/drive", "a\\b", "a//b", "./schema", "bad\u{0}name", "bad\nname"] {
      var registry = RimeArchivePathRegistry()
      XCTAssertThrowsError(try registry.register(path, directory: false), path)
    }
  }

  func testZIPPathsRejectDuplicatesAliasesAndParentFileConflicts() throws {
    var duplicate = RimeArchivePathRegistry()
    _ = try duplicate.register("A/file", directory: false)
    XCTAssertThrowsError(try duplicate.register("A/file", directory: false))
    XCTAssertThrowsError(try duplicate.register("a/other", directory: false))
    var conflict = RimeArchivePathRegistry()
    _ = try conflict.register("parent", directory: false)
    XCTAssertThrowsError(try conflict.register("parent/child", directory: false))
  }

  func testZIPPathsAcceptExplicitDirectoryAfterItsImplicitParent() throws {
    var registry = RimeArchivePathRegistry()
    XCTAssertEqual(try registry.register("RIME/schema.yaml", directory: false), "RIME/schema.yaml")
    XCTAssertEqual(try registry.register("RIME/", directory: true), "RIME")
  }

  func testZIPCannotSupplyTransactionOrConfigurationMarkers() throws {
    var registry = RimeArchivePathRegistry()
    XCTAssertThrowsError(try registry.register("Rime/.minis-restored-app-configuration.pending", directory: false))
    XCTAssertThrowsError(try registry.register(".minis-rime-transactions/active.json", directory: false))
  }

  #if MINIS_WORD_HOST_FIXTURE
  private func worker(_ command: String, checkpoint: String = "") throws -> Int32 {
    guard let executable = ProcessInfo.processInfo.environment["MINIS_WORD_CRASH_WORKER"],
          fm.isExecutableFile(atPath: executable) else {
      XCTFail("Required native crash worker is missing; this is not a skipped test")
      throw Injected.copy
    }
    let process = Process()
    process.executableURL = URL(fileURLWithPath: executable)
    process.arguments = [command, root.path, checkpoint]
    try process.run()
    process.waitUntilExit()
    return process.terminationStatus
  }

  func testRealProcessExitBetweenEveryForwardRenameRecoversOldGeneration() throws {
    let parent = root!
    defer { root = parent }
    let points = ["journalPrepared", "beforeCommit"] + RimeDataRole.allCases.flatMap {
      ["oldMoved:\($0.rawValue)", "newMoved:\($0.rawValue)"]
    }
    for (index, point) in points.enumerated() {
      root = parent.appendingPathComponent("crash-forward-\(index)")
      try seedTransaction()
      XCTAssertEqual(try worker("crash", checkpoint: point), 77, point)
      XCTAssertEqual(try worker("recover"), 0, point) // re-acquires SAME flock
      try assertGeneration("old")
      XCTAssertFalse(exists("journal/active.json"))
    }
  }

  func testRealProcessExitAfterCommitOnlyFinishesNewGeneration() throws {
    let parent = root!
    defer { root = parent }
    for (index, point) in ["committed", "beforeJournalRemoval"].enumerated() {
      root = parent.appendingPathComponent("crash-commit-\(index)")
      try seedTransaction()
      XCTAssertEqual(try worker("crash", checkpoint: point), 77)
      XCTAssertEqual(try worker("recover"), 0)
      try assertGeneration("new")
    }
  }

  func testRealProcessExitDuringEveryRollbackRenameIsRecoverable() throws {
    let parent = root!
    defer { root = parent }
    let points = ["rolledBack", "beforeJournalRemoval"] + RimeDataRole.allCases.flatMap {
      ["rollbackNewMoved:\($0.rawValue)", "rollbackOldRestored:\($0.rawValue)"]
    }
    for (index, point) in points.enumerated() {
      root = parent.appendingPathComponent("crash-rollback-\(index)")
      try seedTransaction()
      XCTAssertEqual(try worker("crashRollback", checkpoint: point), 77, point)
      XCTAssertEqual(try worker("recover"), 0, point)
      try assertGeneration("old")
    }
  }

  func testRealProcessExitRestoresAbsentDestinationAndReleasesLock() throws {
    try seedTransaction(missing: .sharedUser)
    XCTAssertEqual(try worker("crash", checkpoint: "newMoved:sharedUser"), 77)
    XCTAssertEqual(try worker("recover"), 0)
    try assertGeneration("old", missing: .sharedUser)
  }
  #endif

  #if !MINIS_WORD_HOST_FIXTURE
  func testActualExtractorRejectsBadCRCWithoutPublishingFiles() throws {
    try zipFixture(checksum: 0).write(to: url("bad-crc.zip"))
    XCTAssertThrowsError(try fm.extractRimeArchive(at: url("bad-crc.zip")))
    XCTAssertFalse(exists("schema.yaml"))
    XCTAssertTrue(exists("bad-crc.zip"))
  }

  func testActualExtractorRejectsTraversalAndLinks() throws {
    try zipFixture(path: "../../escape").write(to: url("traversal.zip"))
    XCTAssertThrowsError(try fm.extractRimeArchive(at: url("traversal.zip")))
    try zipFixture(mode: 0xa000).write(to: url("link.zip"))
    XCTAssertThrowsError(try fm.extractRimeArchive(at: url("link.zip")))
  }

  func testActualExtractorReturnsOnlyIsolatedCRCVerifiedStage() throws {
    try zipFixture().write(to: url("good.zip"))
    let stage = try fm.extractRimeArchive(at: url("good.zip"))
    XCTAssertNotEqual(stage.directory.deletingLastPathComponent().path, root.path)
    XCTAssertEqual(try String(contentsOf: stage.directory.appendingPathComponent("schema.yaml"), encoding: .utf8), "ok")
    try stage.remove()
    XCTAssertTrue(exists("good.zip"))
  }
  #endif
}
