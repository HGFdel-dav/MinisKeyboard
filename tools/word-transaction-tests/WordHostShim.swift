// Host-only XCTest-compatible surface for the Foundation word gate.
//
// The real test target still uses XCTest. Command-line swiftc cannot load
// XCTest's Swift overlay (only its C headers), so the required host gate
// compiles these minimal definitions instead and still executes the real
// production transaction code and all of its assertions.
#if MINIS_WORD_HOST_FIXTURE
import Foundation
#if canImport(Darwin)
import Darwin
#else
import Glibc
#endif

public enum WordHostAssertions {
  public static var failures = 0
}

open class XCTestCase {
  public required init() {}
  open func setUpWithError() throws {}
  open func tearDownWithError() throws {}
}

private func record(_ message: String, file: StaticString, line: UInt) {
  WordHostAssertions.failures += 1
  FileHandle.standardError.write(Data("FAIL \(file):\(line): \(message)\n".utf8))
}

public func XCTFail(_ message: @autoclosure () -> String = "",
                     file: StaticString = #filePath, line: UInt = #line) {
  record(message(), file: file, line: line)
}

public func XCTAssertTrue(_ expression: @autoclosure () throws -> Bool,
                          _ message: @autoclosure () -> String = "",
                          file: StaticString = #filePath, line: UInt = #line) {
  do {
    if try !expression() { record(message(), file: file, line: line) }
  } catch {
    record("threw \(error). \(message())", file: file, line: line)
  }
}

public func XCTAssertFalse(_ expression: @autoclosure () throws -> Bool,
                           _ message: @autoclosure () -> String = "",
                           file: StaticString = #filePath, line: UInt = #line) {
  do {
    if try expression() { record(message(), file: file, line: line) }
  } catch {
    record("threw \(error). \(message())", file: file, line: line)
  }
}

public func XCTAssertEqual<T: Equatable>(_ expression1: @autoclosure () throws -> T,
                                         _ expression2: @autoclosure () throws -> T,
                                         _ message: @autoclosure () -> String = "",
                                         file: StaticString = #filePath, line: UInt = #line) {
  do {
    let left = try expression1(), right = try expression2()
    if left != right {
      record("\(left) != \(right). \(message())", file: file, line: line)
    }
  } catch {
    record("threw \(error). \(message())", file: file, line: line)
  }
}

public func XCTAssertNotEqual<T: Equatable>(_ expression1: @autoclosure () throws -> T,
                                            _ expression2: @autoclosure () throws -> T,
                                            _ message: @autoclosure () -> String = "",
                                            file: StaticString = #filePath, line: UInt = #line) {
  do {
    let left = try expression1(), right = try expression2()
    if left == right {
      record("values are equal. \(message())", file: file, line: line)
    }
  } catch {
    record("threw \(error). \(message())", file: file, line: line)
  }
}

public func XCTAssertNotNil(_ expression: @autoclosure () throws -> Any?,
                            _ message: @autoclosure () -> String = "",
                            file: StaticString = #filePath, line: UInt = #line) {
  do {
    if try expression() == nil { record("value is nil. \(message())", file: file, line: line) }
  } catch {
    record("threw \(error). \(message())", file: file, line: line)
  }
}

public func XCTAssertThrowsError<T>(_ expression: @autoclosure () throws -> T,
                                    _ message: @autoclosure () -> String = "",
                                    file: StaticString = #filePath, line: UInt = #line,
                                    _ errorHandler: (_ error: Error) -> Void = { _ in }) {
  do {
    _ = try expression()
    record("did not throw. \(message())", file: file, line: line)
  } catch {
    errorHandler(error)
  }
}
#endif
