package com.qinndy.mobile

// No Android/ML Kit types: independently testable conversion to the existing DTO.
data class OcrBox(val left: Int, val top: Int, val right: Int, val bottom: Int)
data class OcrElement(val text: String, val box: OcrBox?)
data class OcrLine(val text: String, val box: OcrBox, val confidence: Float?, val elements: List<OcrElement>)

object ReceiptOcrMapper {
    private fun box(rect: OcrBox, width: Int, height: Int): Map<String, Double> {
        val l = rect.left.coerceIn(0, width); val r = rect.right.coerceIn(0, width)
        val t = rect.top.coerceIn(0, height); val b = rect.bottom.coerceIn(0, height)
        require(r > l && b > t) { "Invalid OCR geometry" }
        return mapOf("x" to l.toDouble()/width, "y" to 1.0-b.toDouble()/height,
            "width" to (r-l).toDouble()/width, "height" to (b-t).toDouble()/height)
    }

    fun map(lines: List<OcrLine>, width: Int, height: Int): Map<String, Any> {
        require(width > 0 && height > 0 && lines.isNotEmpty() && lines.size <= 1000)
        val ordered = lines.sortedWith(compareBy<OcrLine> { it.box.top }.thenBy { it.box.left })
        val warnings = mutableListOf<Map<String, Any>>()
        val rows = ordered.mapIndexed { order, line ->
            require(line.text.isNotEmpty() && line.text.length <= 2048 && line.elements.size <= 128)
            var cursor = 0
            val tokens = mutableListOf<Map<String, Any>>()
            for (element in line.elements) {
                val start = line.text.indexOf(element.text, cursor)
                if (element.box == null || element.text.isEmpty() || element.text.length > 512 || start < 0) {
                    warnings.add(mapOf("order" to order, "reason" to "native_range_box_unavailable")); continue
                }
                val end = start + element.text.length
                val bounds = try { box(element.box, width, height) } catch (_: IllegalArgumentException) {
                    warnings.add(mapOf("order" to order, "reason" to "native_range_box_unavailable")); continue
                }
                tokens.add(mapOf("text" to element.text, "span" to listOf(
                    line.text.codePointCount(0, start), line.text.codePointCount(0, end)), "bounding_box" to bounds))
                cursor = end
            }
            val row = mutableMapOf<String, Any>("order" to order, "text" to line.text,
                "bounding_box" to box(line.box, width, height), "tokens" to tokens)
            line.confidence?.takeIf { it.isFinite() && it in 0f..1f }?.let { row["confidence"] = it.toDouble() }
            row
        }
        val raw = ordered.joinToString("\n") { it.text }
        require(raw.codePointCount(0, raw.length) <= 131072)
        return mapOf("engine" to "ml-kit", "platform" to "android", "raw_text" to raw,
            "lines" to rows, "warnings" to warnings.distinct().take(1000))
    }
}
