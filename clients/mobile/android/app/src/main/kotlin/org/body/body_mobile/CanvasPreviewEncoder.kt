package org.body.body_mobile

import android.graphics.Bitmap
import java.nio.ByteBuffer
import java.nio.ByteOrder

internal object CanvasPreviewEncoder {
    const val WIDTH = 320
    const val HEIGHT = 172
    private const val HEADER_BYTES = 12

    fun bands(image: Bitmap, firstSequence: Int, maxPayload: Int = 4096): Sequence<ByteArray> = sequence {
        require(image.width == WIDTH || image.width == WIDTH / 4)
        require(image.height == HEIGHT || image.height == HEIGHT / 4)
        val pixels = IntArray(image.width * image.height)
        image.getPixels(pixels, 0, image.width, 0, 0, image.width, image.height)
        val rowsPerBand = (maxPayload - HEADER_BYTES) / (WIDTH * 2)
        require(rowsPerBand > 0)
        var sequence = firstSequence
        for (top in 0 until HEIGHT step rowsPerBand) {
            val rows = minOf(rowsPerBand, HEIGHT - top)
            val raw = ByteBuffer.allocate(rows * WIDTH * 2).order(ByteOrder.LITTLE_ENDIAN)
            val rle = ByteBuffer.allocate(raw.capacity()).order(ByteOrder.LITTLE_ENDIAN)
            var current = -1
            var run = 0
            var compressed = true
            fun flushRun() {
                if (run == 0 || !compressed) return
                if (rle.remaining() < 4) {
                    compressed = false
                    return
                }
                rle.putShort(run.toShort()).putShort(current.toShort())
            }

            for (y in top until top + rows) {
                val offset = (y * image.height / HEIGHT) * image.width
                for (x in 0 until WIDTH) {
                    val argb = pixels[offset + x * image.width / WIDTH]
                    val color = ((argb ushr 8) and 0xf800) or
                        ((argb ushr 5) and 0x07e0) or ((argb ushr 3) and 0x001f)
                    raw.putShort(color.toShort())
                    if (color == current) run++ else {
                        flushRun()
                        current = color
                        run = 1
                    }
                }
            }
            flushRun()
            val useRle = compressed && rle.position() < raw.position()
            val data = if (useRle) rle else raw
            yield(ByteBuffer.allocate(HEADER_BYTES + data.position()).order(ByteOrder.LITTLE_ENDIAN)
                .put(1).putShort(sequence++.toShort()).putShort(0).putShort(top.toShort())
                .putShort(WIDTH.toShort()).putShort(rows.toShort()).put(if (useRle) 1 else 0)
                .put(data.array(), 0, data.position()).array())
        }
    }
}
