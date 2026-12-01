import XCTest
@testable import RimeKit

/// Native Swift -> real ObjC bridge checks. No mock Swift wrapper is compiled.
final class RimeInputBoundaryTests: XCTestCase {
  func testSwiftRejectsInvalidSignedAndOverflowRanges() {
    let rime = Rime.shared
    let originalSession = rime.getSession()
    XCTAssertFalse(rime.replaceInputKeys("x", startPos: -1, count: 0))
    XCTAssertFalse(rime.replaceInputKeys("x", startPos: 0, count: -1))
    XCTAssertFalse(rime.replaceInputKeys("x", startPos: Int.max, count: 0))
    XCTAssertFalse(rime.replaceInputKeys("x", startPos: 0, count: Int.max))
    XCTAssertEqual(rime.getSession(), originalSession)
  }

  func testSwiftRejectsEmbeddedNUL() {
    XCTAssertFalse(Rime.shared.replaceInputKeys("a\0b", startPos: 0, count: 0))
  }

  func testObjCBridgeRejectsInvalidSignedAndInactiveSession() {
    let api = IRimeAPI()
    XCTAssertFalse(api.replaceInputKeys("x", withStartPos: -1, andCount: 0, andSession: 0))
    XCTAssertFalse(api.replaceInputKeys("x", withStartPos: 0, andCount: -1, andSession: 0))
    XCTAssertFalse(api.replaceInputKeys("x", withStartPos: 0, andCount: 0, andSession: 0))
  }

  func testInactiveSwiftReplacementDoesNotCreateSession() {
    // Run without parallel testing. The real-engine suite always shuts down.
    XCTAssertEqual(Rime.shared.getSession(), 0)
    XCTAssertFalse(Rime.shared.replaceInputKeys("abc", startPos: 0, count: 0))
    XCTAssertEqual(Rime.shared.getSession(), 0)
  }
}
