import Flutter
import UIKit
import Vision
import ImageIO

@main
@objc class AppDelegate: FlutterAppDelegate, FlutterImplicitEngineDelegate {
  override func application(
    _ application: UIApplication,
    didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
  ) -> Bool {
    return super.application(application, didFinishLaunchingWithOptions: launchOptions)
  }

  func didInitializeImplicitFlutterEngine(_ engineBridge: FlutterImplicitEngineBridge) {
    GeneratedPluginRegistrant.register(with: engineBridge.pluginRegistry)
    if let registrar = engineBridge.pluginRegistry.registrar(forPlugin: "QinndyReceiptOCR") {
      let channel = FlutterMethodChannel(name: "qinndy/receipt_ocr", binaryMessenger: registrar.messenger())
      NSLog("receipt_ocr_native registered")
      channel.setMethodCallHandler { call, result in
        guard call.method == "recognize", let bytes = call.arguments as? FlutterStandardTypedData,
              bytes.data.count <= 20 * 1024 * 1024 else {
          result(FlutterError(code: "INVALID_IMAGE", message: "Invalid receipt image", details: nil)); return
        }
        DispatchQueue.global(qos: .userInitiated).async {
          do {
            NSLog("receipt_ocr_native begin")
            let payload = try Self.recognizeReceipt(bytes.data)
            NSLog("receipt_ocr_native complete")
            DispatchQueue.main.async { result(payload) }
          } catch {
            DispatchQueue.main.async { result(FlutterError(code: "OCR_FAILED", message: "Не удалось распознать чек. Выберите другое фото.", details: nil)) }
          }
        }
      }
    }
  }
  // Engine-neutral primitives only. Geometry is normalized bottom-left.
  static func recognizeReceipt(_ data: Data) throws -> [String: Any] {
    guard let source = CGImageSourceCreateWithData(data as CFData, nil),
          let image = CGImageSourceCreateImageAtIndex(source, 0, nil),
          image.width > 0, image.height > 0,
          image.width <= 20000, image.height <= 20000,
          image.width * image.height <= 80000000 else {
      throw NSError(domain: "ReceiptOCR", code: 1)
    }
    let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any]
    let orientation = CGImagePropertyOrientation(rawValue: (properties?[kCGImagePropertyOrientation] as? NSNumber)?.uint32Value ?? 1) ?? .up
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["es-ES", "en-US", "ru-RU"]
    request.usesLanguageCorrection = false
    try VNImageRequestHandler(cgImage: image, orientation: orientation, options: [:]).perform([request])
    func box(_ rect: CGRect) -> [String: Double] {
      return ["x": Double(rect.origin.x), "y": Double(rect.origin.y),
              "width": Double(rect.width), "height": Double(rect.height)]
    }
    var lines = [[String: Any]]()
    var texts = [String]()
    var warnings = [[String: Any]]()
    let expression = try NSRegularExpression(pattern: "\\S+")
    for observation in request.results ?? [] {
      guard let candidate = observation.topCandidates(1).first else { continue }
      let text = candidate.string
      var tokens = [[String: Any]]()
      for match in expression.matches(in: text, range: NSRange(text.startIndex..., in: text)) {
        guard let range = Range(match.range, in: text),
              let tokenBox = try? candidate.boundingBox(for: range) else {
          warnings.append(["order": lines.count, "reason": "native_range_box_unavailable"])
          continue
        }
        let start = text[..<range.lowerBound].unicodeScalars.count
        let end = start + text[range].unicodeScalars.count
        tokens.append(["text": String(text[range]), "span": [start, end], "bounding_box": box(tokenBox.boundingBox)])
      }
      lines.append(["order": lines.count, "text": text, "bounding_box": box(observation.boundingBox),
                    "confidence": Double(candidate.confidence), "tokens": tokens])
      texts.append(text)
    }
    guard !lines.isEmpty, lines.count <= 1000 else { throw NSError(domain: "ReceiptOCR", code: 2) }
    return ["engine": "apple-vision", "platform": "ios", "raw_text": texts.joined(separator: "\n"), "lines": lines, "warnings": warnings]
  }

}
