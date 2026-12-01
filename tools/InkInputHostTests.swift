import Foundation

var passed = 0
func check(_ condition: @autoclosure () -> Bool, _ name: String) {
  precondition(condition(), name); passed += 1
}
func point(_ x: Float = 10, _ y: Float = 10, _ t: Int = 1000) -> MinisInkPoint {
  MinisInkPoint(x: x, y: y, timeMilliseconds: t)
}
func ink(_ s: [[MinisInkPoint]], _ w: Float = 320, _ h: Float = 120) -> MinisInkInput? {
  MinisInkInput(strokes: s, width: w, height: h)
}
let valid = ink([[point(10, 10, 1000), point(20, 20, 1010)], [point(21, 21, 1020)]])
check(valid != nil, "valid vector ink")
check(valid?.strokes.count == 2, "stroke boundaries")
check(valid?.strokes[1][0].timeMilliseconds == 20, "relative ordered timestamps")
check(valid?.strokes[0][1].x == 20, "coordinates unchanged")
check(ink([]) == nil, "empty ink")
check(ink([[]]) == nil, "empty stroke")
check(ink([[point(.nan)]]) == nil, "NaN x")
check(ink([[point(1, .infinity)]]) == nil, "infinite y")
check(ink([[point(-1)]]) == nil, "negative coordinate")
check(ink([[point(321)]]) == nil, "outside canvas")
check(ink([[point()]], .infinity) == nil, "invalid width")
check(ink([[point()]], 1201) == nil, "oversized canvas")
check(ink([[point()]], 320, 0) == nil, "zero height")
check(ink([[point(1, 1, -1)]]) == nil, "negative timestamp")
check(ink([[point(1, 1, 10), point(1, 1, 9)]]) == nil, "backwards within stroke")
check(ink([[point(1, 1, 10)], [point(1, 1, 9)]]) == nil, "backwards across strokes")
check(ink([[point(1, 1, 0), point(1, 1, 300001)]]) == nil, "duration bound")
check(ink([[point(1, 1, 0), point(1, 1, 300000)]]) != nil, "duration boundary")
check(ink([Array(repeating: point(), count: 1025)]) == nil, "points per stroke bound")
check(ink(Array(repeating: [point()], count: 129)) == nil, "stroke count bound")
check(ink(Array(repeating: Array(repeating: point(), count: 1024), count: 9)) == nil, "total point bound")
check(ink(Array(repeating: Array(repeating: point(), count: 1024), count: 8)) != nil, "total point boundary")
let before = MinisInkWorkPermit(); before.cancel()
check(!before.claim(), "cancel before queued start")
let once = MinisInkWorkPermit()
check(once.claim(), "first claim")
check(!once.claim(), "no duplicate start")
once.cancel(); check(!once.claim(), "cancel after start cannot restart")
var cancellations = 0
let request = MinisInkRequest { cancellations += 1 }
request.cancel(); request.cancel()
check(cancellations == 1, "cancel idempotence")
print("{\"native_ink_core_tests_passed\":\(passed),\"sdk_recognition_tested\":false}")
