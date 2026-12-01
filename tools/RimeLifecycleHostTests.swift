import Foundation

@main
struct RimeLifecycleHostTests {
  static func main() {
    var tests = 0
    func test(_ name: String, _ body: () -> Void) {
      body(); tests += 1
      print("PASS \(name)")
    }
    let gate = MinisRimeLifecycle()
    let a = UUID(), b = UUID(), c = UUID()
    test("empty gate rejects input") {
      assert(!gate.acceptsInput(owner: nil)); assert(!gate.acceptsInput(owner: a))
    }
    test("reserve is not ready") {
      gate.reserve(a); assert(gate.isCurrent(a)); assert(!gate.acceptsInput(owner: a))
    }
    test("ready owner alone accepts input") {
      assert(gate.markReady(a)); assert(gate.acceptsInput(owner: a)); assert(!gate.acceptsInput(owner: b))
    }
    test("new appearance invalidates previous readiness") {
      gate.reserve(b); assert(!gate.isCurrent(a)); assert(!gate.acceptsInput(owner: a)); assert(!gate.acceptsInput(owner: b))
    }
    test("old initializer cannot publish ready") {
      assert(!gate.markReady(a)); assert(gate.isCurrent(b)); assert(!gate.acceptsInput(owner: b))
    }
    test("old cancellation cannot stop a replacement") {
      assert(gate.invalidate(matching: a) == nil); assert(gate.markReady(b)); assert(gate.acceptsInput(owner: b))
    }
    test("hide invalidates before finalization") {
      assert(gate.invalidate() == b); assert(!gate.acceptsInput(owner: b)); assert(!gate.markReady(b))
    }
    test("repeated stop has no phantom owner") {
      assert(gate.invalidate() == nil); assert(!gate.isCurrent(b))
    }
    test("failed start cannot accidentally become ready") {
      gate.reserve(c); assert(!gate.acceptsInput(owner: c)); assert(gate.invalidate(matching: c) == c)
      assert(!gate.markReady(c))
    }
    test("reuse of the same request still clears readiness") {
      gate.reserve(a); assert(gate.markReady(a)); gate.reserve(a); assert(!gate.acceptsInput(owner: a))
    }
    test("busy and permission messages disclose no filesystem data") {
      assert(MinisRimeStartupStatus.busy.userMessage?.contains("重试") == true)
      assert(MinisRimeStartupStatus.requiresFullAccess.userMessage?.contains("完全访问") == true)
      assert(MinisRimeStartupStatus.ready.userMessage == nil)
    }
    test("concurrent reserve cancel cannot corrupt a final owner") {
      DispatchQueue.concurrentPerform(iterations: 1000) { _ in
        let id = UUID(); gate.reserve(id); _ = gate.markReady(id); _ = gate.invalidate(matching: id)
      }
      let final = UUID(); gate.reserve(final); assert(gate.markReady(final)); assert(gate.acceptsInput(owner: final))
      _ = gate.invalidate()
    }
    precondition(tests == 12)
    print("MINIS_RIME_LIFECYCLE_TESTS=\(tests)")
  }
}
