import Foundation

/// Filesystem-only helpers. Callers must hold the common exclusive Rime data
/// lease and finalize every writer. Selection is built on a private full-tree
/// stage; the transaction publishes the whole destination, never partial DBs.
public extension FileManager {
  static func validateRimeCopyTree(_ root: URL) throws {
    let fm = FileManager.default
    try validateRimeCopyAncestors(root)
    let attributes = try fm.attributesOfItem(atPath: root.path)
    guard attributes[.type] as? FileAttributeType == .typeDirectory else {
      throw CocoaError(.fileReadUnsupportedScheme)
    }
    var enumerationError: Error?
    guard let items = fm.enumerator(
      at: root,
      includingPropertiesForKeys: [.isDirectoryKey, .isRegularFileKey, .isSymbolicLinkKey],
      errorHandler: { _, error in enumerationError = error; return false }
    ) else { throw CocoaError(.fileReadUnknown) }
    while let item = items.nextObject() as? URL {
      let values = try item.resourceValues(forKeys: [.isDirectoryKey, .isRegularFileKey, .isSymbolicLinkKey])
      guard values.isSymbolicLink != true,
            values.isDirectory == true || values.isRegularFile == true else {
        throw CocoaError(.fileReadUnsupportedScheme)
      }
    }
    if let enumerationError { throw enumerationError }
  }

  /// Check existing destination ancestors before creating or replacing files.
  /// Only the OS aliases /var -> /private/var and /tmp -> /private/tmp are
  /// tolerated. A link inside either application-owned tree is never allowed.
  static func validateRimeCopyAncestors(_ path: URL) throws {
    let fm = FileManager.default
    var current = path.standardizedFileURL
    while current.path != "/" {
      do {
        let attributes = try fm.attributesOfItem(atPath: current.path)
        if attributes[.type] as? FileAttributeType == .typeSymbolicLink {
          // Foundation no longer resolves the root /var alias in newer macOS
          // releases, so read the link target directly. Only the two OS
          // aliases are tolerated; any other link still fails closed.
          let target = (try? fm.destinationOfSymbolicLink(atPath: current.path)) ?? ""
          let relative = URL(fileURLWithPath: target,
                             relativeTo: current.deletingLastPathComponent())
            .standardizedFileURL.path
          let resolved = current.resolvingSymlinksInPath().path
          let destination = target.hasPrefix("/") ? target : relative
          guard (current.path == "/var" && (resolved == "/private/var" ||
                                            destination == "/private/var")) ||
                (current.path == "/tmp" && (resolved == "/private/tmp" ||
                                            destination == "/private/tmp")) else {
            throw CocoaError(.fileReadUnsupportedScheme)
          }
        }
      } catch {
        let failure = error as NSError
        guard failure.domain == NSCocoaErrorDomain,
              failure.code == CocoaError.Code.fileNoSuchFile.rawValue ||
              failure.code == CocoaError.Code.fileReadNoSuchFile.rawValue else { throw error }
      }
      current = current.deletingLastPathComponent()
    }
  }

  private static func validateRimeCopyRoots(_ source: URL, _ destination: URL) throws {
    try validateRimeCopyTree(source)
    try validateRimeCopyAncestors(destination)
    let a = source.resolvingSymlinksInPath().standardizedFileURL.path
    let b = destination.resolvingSymlinksInPath().standardizedFileURL.path
    guard a != b, !a.hasPrefix(b + "/"), !b.hasPrefix(a + "/") else {
      throw CocoaError(.fileWriteInvalidFileName)
    }
    if FileManager.default.fileExists(atPath: destination.path) {
      try validateRimeCopyTree(destination)
    }
  }

  private static func rimeCopyPatterns(_ patterns: [String]?) throws -> [NSRegularExpression] {
    try (patterns ?? []).map { try NSRegularExpression(pattern: $0) }
  }

  private static func rimeCopyMatches(_ path: String, _ patterns: [NSRegularExpression]) -> Bool {
    patterns.isEmpty || patterns.contains {
      $0.firstMatch(in: path, range: NSRange(path.startIndex..., in: path)) != nil
    }
  }

  /// Select a whole database if its name OR any of its descendants matches.
  /// The regex may never turn a LevelDB directory into a partial-file copy.
  private static func rimeDatabaseMatches(_ unit: URL, _ patterns: [NSRegularExpression]) throws -> Bool {
    if rimeCopyMatches(unit.path, patterns) { return true }
    let attributes = try FileManager.default.attributesOfItem(atPath: unit.path)
    guard attributes[.type] as? FileAttributeType == .typeDirectory else { return false }
    var enumerationError: Error?
    guard let items = FileManager.default.enumerator(
      at: unit, includingPropertiesForKeys: nil,
      errorHandler: { _, error in enumerationError = error; return false }
    ) else { throw CocoaError(.fileReadUnknown) }
    var matched = false
    while let item = items.nextObject() as? URL {
      if rimeCopyMatches(item.path, patterns) { matched = true }
    }
    if let enumerationError { throw enumerationError }
    return matched
  }

  @discardableResult
  static func copyRimeUserDatabaseUnits(
    from source: URL, to destination: URL,
    replaceExisting: Bool = false, matching patterns: [String]? = nil
  ) throws -> [String] {
    let stage = try makeRimeUserDataStage(from: source, to: destination,
      mode: .databases(replaceExisting), matching: patterns ?? [])
    defer { try? FileManager.default.removeItem(at: stage.directory) } // scratch only
    try RimeDataTransaction.replaceTree(from: stage.directory, to: destination)
    return stage.units
  }
}

public extension FileManager {
  /// Even ordinary selected files are published as one complete tree. A regex
  /// cannot cause a database descendant to enter the non-database loop.
  static func copyRimeSelectedNonDatabaseFiles(
    from source: URL, to destination: URL, matching patterns: [String] = []
  ) throws {
    let stage = try makeRimeUserDataStage(from: source, to: destination, mode: .nonDatabases, matching: patterns)
    defer { try? FileManager.default.removeItem(at: stage.directory) }
    try RimeDataTransaction.replaceTree(from: stage.directory, to: destination)
  }

  static func copyRimeSelectedUserFiles(
    from source: URL, to destination: URL, matching patterns: [String] = []
  ) throws {
    let stage = try makeRimeUserDataStage(from: source, to: destination, mode: .selected, matching: patterns)
    defer { try? FileManager.default.removeItem(at: stage.directory) }
    try RimeDataTransaction.replaceTree(from: stage.directory, to: destination)
  }

  static func syncRimeUserDataPreservingDictionaries(from source: URL, to destination: URL) throws {
    let stage = try makeRimeUserDataStage(from: source, to: destination, mode: .preserveDatabases)
    defer { try? FileManager.default.removeItem(at: stage.directory) }
    try RimeDataTransaction.replaceTree(from: stage.directory, to: destination)
  }
}

public enum RimeTreeCopyMode {
  case databases(Bool), nonDatabases, selected, preserveDatabases, importReplacingNonDatabases
}

public struct RimeUserDataStage {
  public let directory: URL
  public let units: [String]
}

public extension FileManager {
  /// Builds scratch only. The caller owns its removal and can combine several
  /// results into ONE replaceRimeDataTrees call. Missing source throws; an
  /// existing empty directory is a valid empty snapshot. Never deletes live DBs.
  static func makeRimeUserDataStage(
    from source: URL, to destination: URL, mode: RimeTreeCopyMode, matching patterns: [String] = []
  ) throws -> RimeUserDataStage {
    try RimeDataTransaction.recoverBeforeReading(destination)
    try validateRimeCopyRoots(source, destination)
    let expressions = try rimeCopyPatterns(patterns)
    let fm = FileManager.default
    let stage = fm.temporaryDirectory.appendingPathComponent(".minis-rime-build-\(UUID().uuidString)", isDirectory: true)
    try validateRimeCopyAncestors(stage)
    do {
      if try RimeDataTransaction.exists(destination), case .importReplacingNonDatabases = mode {
        try fm.createDirectory(at: stage, withIntermediateDirectories: false)
        _ = try mergeRimeUnits(from: destination, into: stage, replace: false, patterns: [])
      } else if try RimeDataTransaction.exists(destination) {
        try fm.copyItem(at: destination, to: stage)
      } else {
        try fm.createDirectory(at: stage, withIntermediateDirectories: false)
      }
      var copied: [String] = []
      switch mode {
      case let .databases(replace):
        copied = try mergeRimeUnits(from: source, into: stage, replace: replace, patterns: expressions)
      case .nonDatabases:
        try mergeRimeNonDatabases(from: source, into: stage, patterns: expressions)
      case .selected:
        copied = try mergeRimeUnits(from: source, into: stage, replace: true, patterns: expressions)
        try mergeRimeNonDatabases(from: source, into: stage, patterns: expressions)
      case .preserveDatabases, .importReplacingNonDatabases:
        copied = try mergeRimeUnits(from: source, into: stage, replace: false, patterns: expressions)
        try mergeRimeNonDatabases(from: source, into: stage, patterns: expressions)
      }
      try validateRimeCopyTree(stage)
      return RimeUserDataStage(directory: stage, units: copied)
    } catch {
      let operation = error
      if try RimeDataTransaction.exists(stage) {
        do { try fm.removeItem(at: stage) }
        catch { throw RimeDataTransactionError.rollbackFailed(operation: operation.localizedDescription, rollback: error.localizedDescription) }
      }
      throw operation
    }
  }

  private static func mergeRimeUnits(
    from source: URL, into stage: URL, replace: Bool, patterns: [NSRegularExpression]
  ) throws -> [String] {
    let fm = FileManager.default
    let sourceRoot = source.resolvingSymlinksInPath().standardizedFileURL
    let prefix = sourceRoot.path + "/"
    var failure: Error?
    guard let items = fm.enumerator(at: sourceRoot, includingPropertiesForKeys: [.isDirectoryKey],
      errorHandler: { _, error in failure = error; return false }) else { throw CocoaError(.fileReadUnknown) }
    var units: [(URL, String)] = []
    while let item = items.nextObject() as? URL {
      guard item.lastPathComponent.hasSuffix(".userdb") else { continue }
      guard item.standardizedFileURL.path.hasPrefix(prefix) else { throw CocoaError(.fileReadUnknown) }
      if try rimeDatabaseMatches(item, patterns) {
        units.append((item, String(item.standardizedFileURL.path.dropFirst(prefix.count))))
      }
      if try item.resourceValues(forKeys: [.isDirectoryKey]).isDirectory == true { items.skipDescendants() }
    }
    if let failure { throw failure }
    var copied: [String] = []
    for (source, relative) in units.sorted(by: { $0.1 < $1.1 }) {
      let target = stage.appendingPathComponent(relative)
      if try RimeDataTransaction.exists(target) {
        if !replace { continue }
        try fm.removeItem(at: target) // PRIVATE stage, never a live unit
      }
      try fm.createDirectory(at: target.deletingLastPathComponent(), withIntermediateDirectories: true)
      try fm.copyItem(at: source, to: target)
      copied.append(relative)
    }
    return copied
  }

  private static func mergeRimeNonDatabases(from source: URL, into stage: URL, patterns: [NSRegularExpression]) throws {
    let fm = FileManager.default
    let sourceRoot = source.resolvingSymlinksInPath().standardizedFileURL
    let prefix = sourceRoot.path + "/"
    var failure: Error?
    guard let items = fm.enumerator(at: sourceRoot, includingPropertiesForKeys: [.isDirectoryKey, .isRegularFileKey],
      errorHandler: { _, error in failure = error; return false }) else { throw CocoaError(.fileReadUnknown) }
    while let item = items.nextObject() as? URL {
      let values = try item.resourceValues(forKeys: [.isDirectoryKey, .isRegularFileKey])
      if item.lastPathComponent.hasSuffix(".userdb") {
        if values.isDirectory == true { items.skipDescendants() }
        continue
      }
      guard item.standardizedFileURL.path.hasPrefix(prefix) else { throw CocoaError(.fileReadUnknown) }
      guard values.isRegularFile == true, rimeCopyMatches(item.path, patterns) else { continue }
      let target = stage.appendingPathComponent(String(item.standardizedFileURL.path.dropFirst(prefix.count)))
      try fm.createDirectory(at: target.deletingLastPathComponent(), withIntermediateDirectories: true)
      if try RimeDataTransaction.exists(target) {
        let attributes = try fm.attributesOfItem(atPath: target.path)
        guard attributes[.type] as? FileAttributeType == .typeRegular else {
          // Never remove a parent directory (possibly holding authoritative
          // .userdb units) because an imported ordinary file has the same name.
          throw RimeDataTransactionError.unsafe("普通文件与现有目录冲突")
        }
        try fm.removeItem(at: target)
      }
      try fm.copyItem(at: item, to: target)
    }
    if let failure { throw failure }
  }
}
