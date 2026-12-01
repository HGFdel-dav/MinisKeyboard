import Foundation

// Pure policy separated from UIKit for native host tests. All callers are on main.
enum MinisFeatureKind: String { case voice, handwriting }
struct MinisFeatureTicket: Equatable {
  let id: UUID
  let documentID: UUID
  let kind: MinisFeatureKind
}
final class MinisFeatureSession {
  private(set) var current: MinisFeatureTicket?
  func begin(kind: MinisFeatureKind, documentID: UUID) -> MinisFeatureTicket {
    let ticket = MinisFeatureTicket(id: UUID(), documentID: documentID, kind: kind)
    current = ticket
    return ticket
  }
  func accepts(_ ticket: MinisFeatureTicket, documentID: UUID, secure: Bool) -> Bool {
    current == ticket && ticket.documentID == documentID && !secure
  }
  func consume(_ ticket: MinisFeatureTicket, documentID: UUID, secure: Bool) -> Bool {
    guard accepts(ticket, documentID: documentID, secure: secure) else { return false }
    current = nil
    return true
  }
  func cancel() { current = nil }
}
