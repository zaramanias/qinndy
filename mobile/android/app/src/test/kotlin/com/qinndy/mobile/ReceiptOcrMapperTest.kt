package com.qinndy.mobile

import org.junit.Assert.*
import org.junit.Test

class ReceiptOcrMapperTest {
    @Test fun orderingGeometryUnicodeAndRawFidelity() {
        val bottom = OcrLine("TOTAL 21,98", OcrBox(10,80,90,90), .9f, emptyList())
        val top = OcrLine("🍌 PEPINO", OcrBox(10,10,90,20), .8f,
            listOf(OcrElement("🍌",OcrBox(10,10,20,20)),OcrElement("PEPINO",OcrBox(25,10,80,20))))
        val dto = ReceiptOcrMapper.map(listOf(bottom,top),100,100)
        assertEquals("ml-kit",dto["engine"]);assertEquals("android",dto["platform"])
        assertEquals("🍌 PEPINO\nTOTAL 21,98",dto["raw_text"])
        @Suppress("UNCHECKED_CAST") val rows = dto["lines"] as List<Map<String,Any>>
        assertEquals(listOf(0,1),rows.map { it["order"] })
        @Suppress("UNCHECKED_CAST") val bounds = rows[0]["bounding_box"] as Map<String,Double>
        assertEquals(.8,bounds["y"]!!,1e-9);assertEquals(.8,bounds["width"]!!,1e-9)
        @Suppress("UNCHECKED_CAST") val tokens = rows[0]["tokens"] as List<Map<String,Any>>
        assertEquals(listOf(0,1),tokens[0]["span"])
        assertEquals(listOf(2,8),tokens[1]["span"])
    }

    @Test fun missingTokenGeometryIsWarningNotInventedEvidence() {
        val dto=ReceiptOcrMapper.map(listOf(OcrLine("BANANA",OcrBox(0,0,50,10),null,
            listOf(OcrElement("BANANA",null)))),100,100)
        @Suppress("UNCHECKED_CAST") val row=(dto["lines"] as List<Map<String,Any>>)[0]
        assertFalse(row.containsKey("confidence"))
        assertEquals(emptyList<Any>(),row["tokens"])
        assertEquals(listOf(mapOf("order" to 0,"reason" to "native_range_box_unavailable")),dto["warnings"])
    }

    @Test fun invalidOrUnboundedInputRejected() {
        for (lines in listOf(emptyList(),List(1001){OcrLine("x",OcrBox(0,0,1,1),null,emptyList())},
            listOf(OcrLine("x",OcrBox(0,0,0,0),null,emptyList())))) {
            try { ReceiptOcrMapper.map(lines,100,100);fail("must reject") } catch (_:IllegalArgumentException) {}
        }
    }
    @Test fun confidenceIsPreservedOrOmittedNeverDefaulted() {
        fun row(score: Float?): Map<String, Any> {
            val dto = ReceiptOcrMapper.map(listOf(
                OcrLine("TICKET 00123", OcrBox(0,0,50,10), score, emptyList())),100,100)
            @Suppress("UNCHECKED_CAST")
            return (dto["lines"] as List<Map<String, Any>>)[0]
        }
        for (score in listOf(0f, .94f, .975f, 1f)) {
            // Preserve Float->Double exactly, not rounding or boosting to 1.0.
            assertEquals(score.toDouble(), row(score)["confidence"])
        }
        for (score in listOf(null, Float.NaN, Float.POSITIVE_INFINITY,
                Float.NEGATIVE_INFINITY, -.1f, 1.1f)) {
            assertFalse(row(score).containsKey("confidence"))
        }
    }

}
