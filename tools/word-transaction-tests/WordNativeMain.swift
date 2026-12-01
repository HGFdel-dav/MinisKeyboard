// Explicit Foundation XCTest host entry; 41 tests, never auto-skip.
import XCTest

@main
struct RimeWordFilesystemMain {
  static func main() {
    XCTMain([testCase([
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
    ])])
  }
}
