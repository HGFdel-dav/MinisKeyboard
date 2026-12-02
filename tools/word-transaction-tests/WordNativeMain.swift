// Host-only Foundation entry: 41 tests, never auto-skip.
// Uses WordHostShim.swift because command-line swiftc cannot load XCTest's
// Swift overlay; the real XCTest target is unaffected.
#if MINIS_WORD_HOST_FIXTURE
import Foundation
#if canImport(Darwin)
import Darwin
#else
import Glibc
#endif

@main
struct RimeWordFilesystemMain {
  static func main() {
    let cases: [(String, (RimeUserDataProtectionTests) -> () throws -> Void)] = [
      ("testNormalDeploymentPreservesDatabaseAndUpdatesOtherFiles", RimeUserDataProtectionTests.testNormalDeploymentPreservesDatabaseAndUpdatesOtherFiles),
      ("testMissingDatabaseIsSeededAsACompleteUnit", RimeUserDataProtectionTests.testMissingDatabaseIsSeededAsACompleteUnit),
      ("testExplicitReplacementDoesNotLeaveOldDatabaseMembers", RimeUserDataProtectionTests.testExplicitReplacementDoesNotLeaveOldDatabaseMembers),
      ("testDatabaseDescendantRegexCopiesWholeDatabase", RimeUserDataProtectionTests.testDatabaseDescendantRegexCopiesWholeDatabase),
      ("testNonDatabaseLoopNeverCopiesDatabaseDescendants", RimeUserDataProtectionTests.testNonDatabaseLoopNeverCopiesDatabaseDescendants),
      ("testTextSelectionKeepsDatabaseAndUnmatchedConfiguration", RimeUserDataProtectionTests.testTextSelectionKeepsDatabaseAndUnmatchedConfiguration),
      ("testSymbolicLinkInsideDatabaseIsRejectedBeforeWrites", RimeUserDataProtectionTests.testSymbolicLinkInsideDatabaseIsRejectedBeforeWrites),
      ("testSymbolicSourceRootIsRejected", RimeUserDataProtectionTests.testSymbolicSourceRootIsRejected),
      ("testSymbolicDestinationAncestorIsRejected", RimeUserDataProtectionTests.testSymbolicDestinationAncestorIsRejected),
      ("testMissingSourceIsNotReportedAsAnEmptySnapshot", RimeUserDataProtectionTests.testMissingSourceIsNotReportedAsAnEmptySnapshot),
      ("testOverlappingCopyRootsAreRejected", RimeUserDataProtectionTests.testOverlappingCopyRootsAreRejected),
      ("testMalformedRegexFailsBeforeAnyDestinationMutation", RimeUserDataProtectionTests.testMalformedRegexFailsBeforeAnyDestinationMutation),
      ("testAllRolesCommitAsOneGeneration", RimeUserDataProtectionTests.testAllRolesCommitAsOneGeneration),
      ("testSecondCopyFailureLeavesAllOriginals", RimeUserDataProtectionTests.testSecondCopyFailureLeavesAllOriginals),
      ("testSecondRoleFailureRollsBackEveryRole", RimeUserDataProtectionTests.testSecondRoleFailureRollsBackEveryRole),
      ("testEveryOldTreeIsRetainedUntilExplicitCommit", RimeUserDataProtectionTests.testEveryOldTreeIsRetainedUntilExplicitCommit),
      ("testRollbackFailureIsExplicitAndRecoveryCompletes", RimeUserDataProtectionTests.testRollbackFailureIsExplicitAndRecoveryCompletes),
      ("testMissingDestinationReturnsToMissingOnRollback", RimeUserDataProtectionTests.testMissingDestinationReturnsToMissingOnRollback),
      ("testExistingEmptySourceIsAValidSnapshot", RimeUserDataProtectionTests.testExistingEmptySourceIsAValidSnapshot),
      ("testMissingSecondSourceFailsBeforeStaging", RimeUserDataProtectionTests.testMissingSecondSourceFailsBeforeStaging),
      ("testDuplicateRoleFailsBeforeStaging", RimeUserDataProtectionTests.testDuplicateRoleFailsBeforeStaging),
      ("testCommittedCleanupFailureIsNotReportedAsRollback", RimeUserDataProtectionTests.testCommittedCleanupFailureIsNotReportedAsRollback),
      ("testJournalCannotRedirectToAnArbitraryTarget", RimeUserDataProtectionTests.testJournalCannotRedirectToAnArbitraryTarget),
      ("testJournalUUIDCannotInjectArtifactPaths", RimeUserDataProtectionTests.testJournalUUIDCannotInjectArtifactPaths),
      ("testCorruptJournalFailsClosedAndIsRetained", RimeUserDataProtectionTests.testCorruptJournalFailsClosedAndIsRetained),
      ("testForeignSandboxJournalFailsBeforeChangingAnyRole", RimeUserDataProtectionTests.testForeignSandboxJournalFailsBeforeChangingAnyRole),
      ("testOrdinaryFileCannotRemoveParentOfExistingDatabase", RimeUserDataProtectionTests.testOrdinaryFileCannotRemoveParentOfExistingDatabase),
      ("testReplaceImportKeepsExistingPersonalDatabases", RimeUserDataProtectionTests.testReplaceImportKeepsExistingPersonalDatabases),
      ("testDirectorySnapshotIncludesEmptyDatabaseUnit", RimeUserDataProtectionTests.testDirectorySnapshotIncludesEmptyDatabaseUnit),
      ("testZIPPreflightAcceptsARegularFile", RimeUserDataProtectionTests.testZIPPreflightAcceptsARegularFile),
      ("testZIPPreflightRejectsSymlinkAndSpecialUnixModes", RimeUserDataProtectionTests.testZIPPreflightRejectsSymlinkAndSpecialUnixModes),
      ("testZIPPreflightRejectsDeclaredByteAndEntryExcess", RimeUserDataProtectionTests.testZIPPreflightRejectsDeclaredByteAndEntryExcess),
      ("testZIPPreflightRejectsTruncatedArchive", RimeUserDataProtectionTests.testZIPPreflightRejectsTruncatedArchive),
      ("testZIPPathsRejectTraversalAbsoluteAndControlCharacters", RimeUserDataProtectionTests.testZIPPathsRejectTraversalAbsoluteAndControlCharacters),
      ("testZIPPathsRejectDuplicatesAliasesAndParentFileConflicts", RimeUserDataProtectionTests.testZIPPathsRejectDuplicatesAliasesAndParentFileConflicts),
      ("testZIPPathsAcceptExplicitDirectoryAfterItsImplicitParent", RimeUserDataProtectionTests.testZIPPathsAcceptExplicitDirectoryAfterItsImplicitParent),
      ("testZIPCannotSupplyTransactionOrConfigurationMarkers", RimeUserDataProtectionTests.testZIPCannotSupplyTransactionOrConfigurationMarkers),
      ("testRealProcessExitBetweenEveryForwardRenameRecoversOldGeneration", RimeUserDataProtectionTests.testRealProcessExitBetweenEveryForwardRenameRecoversOldGeneration),
      ("testRealProcessExitAfterCommitOnlyFinishesNewGeneration", RimeUserDataProtectionTests.testRealProcessExitAfterCommitOnlyFinishesNewGeneration),
      ("testRealProcessExitDuringEveryRollbackRenameIsRecoverable", RimeUserDataProtectionTests.testRealProcessExitDuringEveryRollbackRenameIsRecoverable),
      ("testRealProcessExitRestoresAbsentDestinationAndReleasesLock", RimeUserDataProtectionTests.testRealProcessExitRestoresAbsentDestinationAndReleasesLock),
    ]
    var executed = 0
    for (name, body) in cases {
      let test = RimeUserDataProtectionTests()
      do {
        try test.setUpWithError()
        try body(test)()
        try test.tearDownWithError()
      } catch {
        WordHostAssertions.failures += 1
        FileHandle.standardError.write(Data("FAIL \(name): \(error)\n".utf8))
      }
      executed += 1
    }
    print("Executed \(executed) tests, with \(WordHostAssertions.failures) failures")
    exit(WordHostAssertions.failures == 0 ? 0 : 1)
  }
}
#endif
