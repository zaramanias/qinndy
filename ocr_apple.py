import re
from ocr_layout import group_observations

# --- APPLE VISION OCR ---
def ocr_apple_vision_grouped(image_path):
    import Vision
    from Cocoa import NSURL

    input_url = NSURL.fileURLWithPath_(image_path)
    request_handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(input_url, None)
    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    request.setRecognitionLanguages_(["es-ES", "en-US", "ru-RU"])
    request.setUsesLanguageCorrection_(False)

    success, _ = request_handler.performRequests_error_([request], None)
    if not success:
        return []

    boxes = []
    raw_texts = []
    geometry_warnings = []
    for observation in request.results():
        candidates = observation.topCandidates_(1)
        if not candidates:
            continue
        candidate = candidates[0]
        raw_text = candidate.string()
        source_index = len(raw_texts)
        raw_texts.append(raw_text)
        bb = observation.boundingBox()
        tokens = []
        range_box = getattr(candidate, 'boundingBoxForRange_error_', None)
        if range_box is None:
            geometry_warnings.append({'source_index':source_index,'reason':'range_api_unavailable'})
        if range_box is not None:
            for token in re.finditer(r'\S+', raw_text):
                start = len(raw_text[:token.start()].encode('utf-16-le')) // 2
                length = len(token.group().encode('utf-16-le')) // 2
                try:
                    rectangle, error = range_box((start, length), None)
                except Exception as exc:
                    # Optional metadata must never destroy an otherwise successful OCR result.
                    geometry_warnings.append({'source_index':source_index,'span':[token.start(),token.end()],
                                              'reason':type(exc).__name__})
                    continue
                if rectangle is None or error is not None:
                    geometry_warnings.append({'source_index':source_index,'span':[token.start(),token.end()],
                                              'reason':'native_range_box_unavailable'})
                    continue
                tb = rectangle.boundingBox()
                tokens.append({'text': token.group(), 'span': [token.start(), token.end()],
                               'x': tb.origin.x, 'y': tb.origin.y,
                               'width': tb.size.width, 'height': tb.size.height})
        boxes.append({'source_index': source_index, 'raw_text': raw_text, 'tokens': tokens,
                      'text': raw_text.strip(), 'x': bb.origin.x, 'y': bb.origin.y,
                      'width': bb.size.width, 'height': bb.size.height, 'confidence': candidate.confidence()})

    return group_observations(boxes, raw_texts, geometry_warnings)
