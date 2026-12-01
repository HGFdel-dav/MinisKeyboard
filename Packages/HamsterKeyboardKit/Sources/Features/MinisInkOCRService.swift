import Foundation
import Vision

/// Temporary image-recognition experiment, NOT the dedicated Chinese digital-ink
/// engine. Stroke/time data is kept separately for the real model adapter.
/// One global physical OCR request at a time: cancelling never queues more images.
final class MinisInkOCRService {
  static let shared = MinisInkOCRService()
  private let queue = DispatchQueue(label: "com.niubiprass.miniskeyboard.ink-ocr", qos: .userInitiated)
  private var busy = false
  enum Failure: Error { case busy, unavailable, failed }

  func recognize(image: CGImage, completion: @escaping (Result<[String], Failure>) -> Void) -> VNRecognizeTextRequest? {
    precondition(Thread.isMainThread)
    guard !busy else { completion(.failure(.busy)); return nil }
    busy = true
    let request = VNRecognizeTextRequest()
    request.revision = VNRecognizeTextRequestRevision2
    // On SDK/iOS 15 the fast path is Latin only. Chinese must use accurate.
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = true
    request.recognitionLanguages = ["zh-Hans", "en-US"]
    queue.async {
      let result: Result<[String], Failure> = autoreleasepool {
        do {
          let languages = try request.supportedRecognitionLanguages()
          guard languages.contains("zh-Hans") else { return .failure(.unavailable) }
          try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
          let observations = (request.results ?? []).sorted {
            if abs($0.boundingBox.midY - $1.boundingBox.midY) < 0.03 {
              return $0.boundingBox.minX < $1.boundingBox.minX
            }
            return $0.boundingBox.midY > $1.boundingBox.midY
          }
          guard observations.count <= 32 else { return .failure(.failed) }
          let lines = observations.map { $0.topCandidates(5).map(\.string) }.filter { !$0.isEmpty }
          var candidates = [String]()
          for rank in 0..<5 {
            let text = lines.map { $0[min(rank, $0.count - 1)] }.joined()
            if !text.isEmpty, text.utf8.count <= 1024, !candidates.contains(text) { candidates.append(text) }
          }
          return .success(candidates)
        } catch { return .failure(.failed) }
      }
      DispatchQueue.main.async {
        self.busy = false
        completion(result)
      }
    }
    return request
  }
}
