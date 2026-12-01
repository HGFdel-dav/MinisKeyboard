import Foundation
import XCTest
@testable import RimeKit

/// REQUIRED real-library acceptance test of application contract v1.
/// No hard-coded user directory, print-only test, XCTSkip or fake engine.
/// Tests the same default-enabled C implementation as production; passing
/// establishes this explicit application contract, not historical equivalence.
final class RimeKitTests: XCTestCase {
  func testRequiredRealEngineInputReplacement() throws {
    let rime = Rime.shared
    let api = rime.API()
    guard api.inputReplacementContractEnabled() else {
      XCTFail("Application contract v1 was explicitly disabled; it is required in production.")
      return
    }
    guard api.inputReplacementAvailable() else {
      XCTFail("Requires pinned official librime 1.18.0 API")
      return
    }
    let fm = FileManager.default
    let root = fm.temporaryDirectory.appendingPathComponent("MinisInput-\(UUID().uuidString)")
    let shared = root.appendingPathComponent("shared", isDirectory: true)
    let user = root.appendingPathComponent("user", isDirectory: true)
    try fm.createDirectory(at: shared, withIntermediateDirectories: true)
    try fm.createDirectory(at: user, withIntermediateDirectories: true)
    defer { try? fm.removeItem(at: root) }
    // Minimal schema follows upstream data/minimal/luna_pinyin.schema.yaml's
    // script translator pipeline, with an isolated tiny test dictionary.
    try """
    config_version: '1.0'
    schema_list:
      - schema: minis_replace_probe
    """.write(to: shared.appendingPathComponent("default.yaml"), atomically: true, encoding: .utf8)
    try """
    schema:
      schema_id: minis_replace_probe
      name: Minis Input Probe
      version: '1.0'
    engine:
      processors: [speller, selector, express_editor]
      segmentors: [abc_segmentor, fallback_segmentor]
      translators: [script_translator, echo_translator]
    speller:
      alphabet: abcdefghijklmnopqrstuvwxyz23456789
      delimiter: " '"
    translator:
      dictionary: minis_replace_probe
      enable_user_dict: false
      enable_sentence: true
      enable_completion: false
    """.write(to: shared.appendingPathComponent("minis_replace_probe.schema.yaml"), atomically: true, encoding: .utf8)
    try """
    ---
    name: minis_replace_probe
    version: '1.0'
    sort: by_weight
    ...
    甲\tabc\t100
    乙\tdef\t100
    改\tghi\t100
    唐\ttang\t100
    来\tlai\t100
    开\tkai\t100
    唐\t8264\t100
    来\t524\t100
    """.write(to: shared.appendingPathComponent("minis_replace_probe.dict.yaml"), atomically: true, encoding: .utf8)
    let traits = Rime.createTraits(sharedSupportDir: shared.path, userDataDir: user.path)
    traits.appName = "rime.minis-input-contract-tests"
    rime.start(traits, maintenance: true, fullCheck: true)
    defer { rime.shutdown() }
    rime.createSession() // start() alone does not create a session.
    guard rime.getSession() != 0, api.findSession(rime.getSession()) else {
      XCTFail("Real Rime session was not created")
      return
    }
    guard rime.setSchema("minis_replace_probe") else {
      XCTFail("Isolated test schema did not deploy/load")
      return
    }

    func seed(_ text: String, file: StaticString = #filePath, line: UInt = #line) {
      rime.cleanComposition()
      XCTAssertTrue(rime.replaceInputKeys(text, startPos: 0, count: 0), file: file, line: line)
      XCTAssertEqual(rime.getInputKeys(), text, file: file, line: line)
    }
    func replace(_ text: String, _ pos: Int, _ count: Int, _ expected: String,
                 file: StaticString = #filePath, line: UInt = #line) {
      XCTAssertTrue(rime.replaceInputKeys(text, startPos: pos, count: count), file: file, line: line)
      XCTAssertEqual(rime.getInputKeys(), expected, file: file, line: line)
      XCTAssertEqual(api.getCaretPosition(rime.getSession()), Int32(expected.utf8.count), file: file, line: line)
    }
    seed("")
    XCTAssertTrue(rime.inputKey("a")) // Ordinary key path must remain usable.
    XCTAssertEqual(rime.getInputKeys(), "a")
    replace("bc", 1, 0, "abc")
    replace("XY", 1, 1, "aXYc")
    replace("中", 1, 2, "a中c")
    replace("文", 4, 0, "a中文c")
    replace("", 1, 6, "ac")
    replace("", 0, 2, "")
    replace("", 0, 0, "")

    seed("abcdef")
    for oldCaret in [1, 3, 5] { // before/inside/after [2,4)
      seed("abcdef")
      rime.setCaretPosition(oldCaret)
      replace("X", 2, 2, "abXef") // proposed v1: entire-input end
    }
    seed("a中c")
    let unchanged = rime.getInputKeys()
    let oldCaret = api.getCaretPosition(rime.getSession())
    for (pos, count) in [(-1, 0), (0, -1), (Int.max, 0), (0, Int.max), (2, 1), (1, 2), (99, 0)] {
      XCTAssertFalse(rime.replaceInputKeys("x", startPos: pos, count: count))
      XCTAssertEqual(rime.getInputKeys(), unchanged)
      XCTAssertEqual(api.getCaretPosition(rime.getSession()), oldCaret)
    }
    XCTAssertFalse(api.replaceInputKeys("a\0b", withStartPos: 0, andCount: 1, andSession: rime.getSession()))
    XCTAssertFalse(api.replaceInputKeys("x", withStartPos: -1, andCount: 0, andSession: rime.getSession()))
    XCTAssertFalse(api.replaceInputKeys("x", withStartPos: 0, andCount: -1, andSession: rime.getSession()))
    XCTAssertFalse(api.replaceInputKeys("x", withStartPos: 0, andCount: 0, andSession: 0))
    XCTAssertEqual(rime.getInputKeys(), unchanged)
    seed("8264524")
    replace("tang", 0, 4, "tang524")
    XCTAssertTrue(rime.inputKey("2"))
    XCTAssertEqual(rime.getInputKeys(), "tang5242")
    replace("8264", 0, 4, "82645242") // T9 cancellation/reverse
    XCTAssertTrue(rime.inputKey("3"))
    XCTAssertEqual(rime.getInputKeys(), "826452423")
    XCTAssertEqual(api.getCaretPosition(rime.getSession()), 9)

    // A real selected prefix must survive a disjoint raw-input suffix edit.
    // Never derive raw offsets from displayed preedit.selStart/selEnd.
    seed("abc'def")
    let prefix = try XCTUnwrap(rime.candidateList().firstIndex { $0.text == "甲" })
    XCTAssertTrue(rime.selectCandidate(index: prefix))
    XCTAssertTrue((rime.context().composition.preedit ?? "").contains("甲"))
    XCTAssertEqual(rime.getInputKeys(), "abc'def")
    XCTAssertEqual(rime.getCommitText(), "")
    replace("ghi", 4, 3, "abc'ghi")
    XCTAssertTrue((rime.context().composition.preedit ?? "").contains("甲"))
    XCTAssertTrue((rime.context().commitTextPreview ?? "").contains("甲"))
    XCTAssertEqual(rime.getCommitText(), "")
    // Editing an already-selected prefix must invalidate, not restore it.
    replace("ghi", 0, 3, "ghi'ghi")
    XCTAssertFalse((rime.context().composition.preedit ?? "").hasPrefix("甲"))

    rime.cleanComposition()
    XCTAssertTrue(api.destroySession(rime.getSession()))
    XCTAssertFalse(rime.replaceInputKeys("x", startPos: 0, count: 0))
    // A stale nonzero session must not be recreated by replacement.
    XCTAssertFalse(api.findSession(rime.getSession()))
  }
}
