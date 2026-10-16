package com.qinndy.mobile

import android.graphics.BitmapFactory
import android.graphics.Rect
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.latin.TextRecognizerOptions
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import org.json.JSONObject
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

class MainActivity : FlutterActivity() {
    private val worker = Executors.newSingleThreadExecutor()
    private val busy = AtomicBoolean(false)

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "qinndy/receipt_ocr").setMethodCallHandler { call, result ->
            if (call.method != "recognize") { result.notImplemented(); return@setMethodCallHandler }
            val bytes = call.arguments as? ByteArray
            if (bytes == null || bytes.isEmpty() || bytes.size > 20*1024*1024) {
                result.error("OCR_INPUT", "Invalid receipt image", null); return@setMethodCallHandler
            }
            if (!busy.compareAndSet(false, true)) {
                result.error("OCR_BUSY", "Recognition already running", null); return@setMethodCallHandler
            }
            worker.execute {
                try {
                    val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
                    BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
                    require(bounds.outWidth in 1..20000 && bounds.outHeight in 1..20000 && bounds.outWidth.toLong()*bounds.outHeight <= 80000000)
                    val options = BitmapFactory.Options()
                    // Keep low-memory Android devices below ~48MiB decoded raster.
                    options.inSampleSize = 1
                    while (bounds.outWidth.toLong()*bounds.outHeight/(options.inSampleSize.toLong()*options.inSampleSize) > 12000000) options.inSampleSize *= 2
                    val bitmap = BitmapFactory.decodeByteArray(bytes, 0, bytes.size, options) ?: error("Invalid image")
                    val recognizer = TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS)
                    // Dart sends upright, EXIF-free normalized JPEG (camera and gallery).
                    recognizer.process(InputImage.fromBitmap(bitmap, 0))
                        .addOnSuccessListener { text ->
                            try {
                                fun Rect.dto() = OcrBox(left, top, right, bottom)
                                val lines = text.textBlocks.flatMap { block -> block.lines }.map { line ->
                                    OcrLine(line.text, line.boundingBox?.dto() ?: error("Missing line geometry"), line.confidence,
                                        line.elements.map { OcrElement(it.text, it.boundingBox?.dto()) })
                                }
                                val dto = ReceiptOcrMapper.map(lines, bitmap.width, bitmap.height)
                                require(JSONObject(dto).toString().toByteArray(Charsets.UTF_8).size <= 512*1024)
                                if (!isDestroyed) result.success(dto)
                            } catch (_: Exception) {
                                if (!isDestroyed) result.error("OCR_RESULT", "No usable receipt text", null)
                            }
                        }
                        .addOnFailureListener {
                            if (!isDestroyed) result.error("OCR_FAILED", "Receipt recognition failed", null)
                        }
                        .addOnCompleteListener { recognizer.close(); bitmap.recycle(); busy.set(false) }
                } catch (_: Exception) {
                    busy.set(false)
                    runOnUiThread { if (!isDestroyed) result.error("OCR_INPUT", "Unable to read receipt image", null) }
                } catch (_: OutOfMemoryError) {
                    busy.set(false)
                    runOnUiThread { if (!isDestroyed) result.error("OCR_MEMORY", "Image too large; choose a smaller image", null) }
                }
            }
        }
    }

    override fun onDestroy() {
        worker.shutdown() // Do not interrupt an image used by an in-flight ML Kit task.
        super.onDestroy()
    }
}
