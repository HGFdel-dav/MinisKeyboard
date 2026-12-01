import Foundation

@main
struct FeatureSessionHostTests {
  static func main() {
    let gate = MinisFeatureSession()
    let a = UUID(), b = UUID()
    let first = gate.begin(kind: .voice, documentID: a)
    assert(gate.accepts(first, documentID: a, secure: false))
    assert(!gate.accepts(first, documentID: b, secure: false))
    assert(!gate.accepts(first, documentID: a, secure: true))
    gate.cancel()
    assert(!gate.accepts(first, documentID: a, secure: false))
    let second = gate.begin(kind: .handwriting, documentID: a)
    assert(!gate.consume(first, documentID: a, secure: false))
    assert(gate.accepts(second, documentID: a, secure: false))
    assert(!gate.consume(second, documentID: b, secure: false))
    assert(!gate.consume(second, documentID: a, secure: true))
    assert(gate.consume(second, documentID: a, secure: false))
    assert(!gate.consume(second, documentID: a, secure: false))
    let third = gate.begin(kind: .voice, documentID: b)
    let fourth = gate.begin(kind: .voice, documentID: a)
    assert(third.id != fourth.id)
    assert(!gate.accepts(third, documentID: b, secure: false))
    assert(gate.consume(fourth, documentID: a, secure: false))
    assert(gate.current == nil)
    print("PASS 14 native production feature-session assertions")
  }
}
