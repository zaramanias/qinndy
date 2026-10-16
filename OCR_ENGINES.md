# OCR engines

`receipt_service.analyze_receipt` uses `ocr.recognize_receipt(path) -> ReceiptLines`.
Only the selected adapter imports its native dependency. macOS defaults to Apple;
other platforms require explicit `QINNDY_OCR_ENGINE=paddle`. Invalid selection
or inference failure never falls back to another engine.

Apple's recognition languages, correction setting, grouping, confidence and logo
heuristics are unchanged. Install its optional dependencies with
`python -m pip install -r requirements-ocr-apple.txt` on macOS.

## Linux CPU prototype (separate environment)

```sh
python3.11 -m venv .venv-paddle
. .venv-paddle/bin/activate
python -m pip install -r requirements-ocr-paddle.txt
QINNDY_OCR_ENGINE=paddle python ocr_diagnose.py /path/receipt.jpg --engine paddle
```

Pins: PaddleOCR 3.3.2, PaddlePaddle CPU 3.2.0, PaddleX OCR-core 3.3.0.
Spanish `lang=es`, PP-OCRv5, CPU, no automatic preprocessing. These pins satisfy
published package requirements; native installation/inference still needs Linux
validation. No Paddle packages were installed in the development environment.
Some Linux images require OpenCV runtime libraries (e.g. libGL/libgomp).
Initial model download requires network access and writable model cache.

These requirements contain OCR dependencies only. For API operation retain the
existing backend dependencies and requirements-api.txt in that environment, then:

```sh
QINNDY_OCR_ENGINE=paddle QINNDY_PADDLE_MODE=plain uvicorn api_app:app
```

## Compare A/B on the same receipt

```sh
python ocr_diagnose.py /path/receipt.jpg --engine paddle --mode plain
python ocr_diagnose.py /path/receipt.jpg --engine paddle --mode unwarp
# On macOS with PyObjC:
python ocr_diagnose.py /path/receipt.jpg --engine apple
```

`unwarp` explicitly enables document orientation, document unwarping and textline
orientation. It is experimental, not the default. Duration includes cold model
initialization/download. Compare merchant, category, total, date, lines and raw OCR.
The diagnostic calls the existing parser without service/DB/online merchant
lookup or memory enrichment. It does not create expenses or pending receipts.
Parser results can therefore differ from service enrichment.

Paddle polygons/confidence are converted into normalized bottom-origin boxes.
Dimensions come from the actual pipeline `doc_preprocessor_res.output_img`.
With preprocessing they are marked `coordinate_space=processed`; no inverse warp
is fabricated and these boxes must NOT be overlaid on the original photo.
`image_size` records the coordinate image dimensions. Missing geometry fails
explicitly. Plain mode uses original decoded image coordinates. Row grouping
preserves split totals and uses relative height tolerance; raw OCR remains in
engine result order. Logo candidates use the existing shared heuristic.

References: https://www.paddleocr.ai/v3.3.2/version3.x/installation.html
and https://github.com/PaddlePaddle/PaddleX/blob/v3.3.0/paddlex/inference/pipelines/ocr/pipeline.py

No Linux CPU smoke-test or real Paddle accuracy benchmark has been performed.
Before enabling in deployment, compare plain/unwarp on the existing Spanish
receipt corpus without changing parser fixtures or expected results.
