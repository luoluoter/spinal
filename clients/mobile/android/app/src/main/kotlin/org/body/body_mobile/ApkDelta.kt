package org.body.body_mobile

import java.io.DataInputStream
import java.io.File
import java.io.RandomAccessFile
import java.util.zip.GZIPInputStream

/** Applies the publisher's gzip stream of BSDIFF control records. */
internal object ApkDelta {
    fun apply(base: File, patch: File, output: File, targetSize: Long) {
        DataInputStream(GZIPInputStream(patch.inputStream().buffered())).use { input ->
            require(input.readInt() == 0x42445031 && input.readLong() == targetSize) { "差分包格式不符" }
            RandomAccessFile(base, "r").use { old ->
                output.outputStream().buffered().use { result ->
                    val delta = ByteArray(65536)
                    val original = ByteArray(delta.size)
                    var written = 0L
                    var position = 0L
                    var emptyRecords = 0
                    while (written < targetSize) {
                        val diff = input.readInt()
                        val extra = input.readInt()
                        val seek = input.readInt()
                        require(diff >= 0 && extra >= 0 && diff.toLong() + extra <= targetSize - written) {
                            "差分记录超出安装包大小"
                        }
                        emptyRecords = if (diff == 0 && extra == 0) emptyRecords + 1 else 0
                        require(emptyRecords <= 1024) { "差分记录没有产生数据" }

                        var remaining = diff
                        while (remaining > 0) {
                            val count = minOf(remaining, delta.size)
                            input.readFully(delta, 0, count)
                            val start = maxOf(0L, position)
                            val end = minOf(old.length(), position + count)
                            if (start < end) {
                                val offset = (start - position).toInt()
                                val available = (end - start).toInt()
                                old.seek(start)
                                old.readFully(original, 0, available)
                                for (i in 0 until available) {
                                    delta[offset + i] = (delta[offset + i] + original[i]).toByte()
                                }
                            }
                            result.write(delta, 0, count)
                            position += count
                            remaining -= count
                        }

                        remaining = extra
                        while (remaining > 0) {
                            val count = minOf(remaining, delta.size)
                            input.readFully(delta, 0, count)
                            result.write(delta, 0, count)
                            remaining -= count
                        }
                        written += diff.toLong() + extra
                        position += seek
                    }
                    require(input.read() == -1) { "差分包含多余数据" }
                }
            }
        }
    }
}
