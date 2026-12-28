package org.body.body_mobile

/** Read-only PROBE / PROBE_ACK framing from core/PROTOCOL.md. */
internal class BodyProbe(private var challenge: ByteArray) {
    private var pending = ByteArray(0)
    private var firmware: String? = null
    private var protocol: String? = null
    private var imu: List<Int>? = null
    private var battery: List<Int>? = null
    private var touch: List<Int>? = null
    private var sound: Int? = null
    private val buttons = ArrayDeque<List<Int>>()
    private val buttonStates = mutableMapOf<Int, Int>()
    private val samples = mutableMapOf<String, Long>()
    var pointerStartup: ByteArray? = null
    var appStatus: ByteArray? = null
    var ee05UsbUpdate: ByteArray? = null
    var appDetails: ByteArray? = null
    var descriptorReply: ByteArray? = null
    var onTouch: ((Int, Int, Int) -> Unit)? = null
    var canvasReply: ByteArray? = null
    var otaReply: ByteArray? = null
    var onSetupReply: ((ByteArray) -> Unit)? = null
    var ee05Status: ByteArray? = null
    var nowMs: Long = 0
    var lastAckMs: Long = 0
        private set
    var imuHistory = ArrayDeque<List<Int>>()
        private set

    fun expectProbe(value: ByteArray) {
        challenge = value
        acknowledged = false
    }
    var acknowledged = false
        private set
    var board: String? = null
        private set

    fun receive(bytes: ByteArray) {
        pending += bytes
        var offset = 0
        while (offset + 6 <= pending.size) {
            if (pending[offset] != 0x62.toByte() || pending[offset + 1] != 0x6f.toByte() ||
                pending[offset + 2] != 1.toByte()) {
                offset++
                continue
            }
            val size = little16(pending, offset + 4)
            if (size > 4096) {
                offset++
                continue
            }
            val end = offset + 6 + size
            if (end + 2 > pending.size) break
            if (crc(pending, offset, end) == little16(pending, end)) {
                val payload = pending.copyOfRange(offset + 6, end)
                val kind = pending[offset + 3].toInt()
                if (kind == 0x41 && payload.size == 18 && payload[0] == 1.toByte()) {
                    board = printable(payload.copyOfRange(1, 9))
                }
                if (kind == 0x41 && payload.size == 13 && payload[0] == 3.toByte()) {
                    imu = (0 until 6).map { little16(payload, 1 + it * 2).toShort().toInt() }
                    imuHistory.addLast(imu!!.take(3))
                    if (imuHistory.size > 48) imuHistory.removeFirst()
                    samples["imu"] = nowMs
                }
                if (kind == 0x41) {
                    when (payload.firstOrNull()?.toInt()) {
                        2 -> if (size == 6) {
                            touch = listOf(little16(payload, 1), little16(payload, 3), payload[5].toInt())
                            samples["touch"] = nowMs
                            touch?.let { onTouch?.invoke(it[0], it[1], it[2]) }
                        }
                        4 -> if ((size == 3 || size == 7) && payload[2].toInt() in 0..1) {
                            val key = payload[1].toInt() and 255
                            val state = payload[2].toInt()
                            buttonStates[key] = state
                            samples["button"] = nowMs
                            buttons.addLast(listOf(key, state, nowMs.toInt()))
                            if (buttons.size > 16) buttons.removeFirst()
                        }
                        5 -> if (size == 4) {
                            battery = listOf(little16(payload, 1), payload[3].toInt() and 255)
                            samples["battery"] = nowMs
                        }
                        6 -> if (size == 3) {
                            sound = little16(payload, 1)
                            samples["sound"] = nowMs
                        }
                        0x08 -> if (size == 21) ee05Status = payload
                        0x2D -> if (size == 3 || size == 13) onSetupReply?.invoke(payload)
                        0x3c -> if (size in setOf(79, 80, 88)) ee05UsbUpdate = payload
                        0x30 -> if (size in setOf(3, 7, 92)) otaReply = payload
                        0x31 -> when {
                            size == 17 && payload[1] == 18.toByte() -> pointerStartup = payload
                            size == 19 || size == 20 -> appStatus = payload
                            size == 47 && payload[1] == 11.toByte() -> appDetails = payload
                            size == 42 && payload[1] == 9.toByte() -> appDetails = payload
                            (size == 34 || size == 44) && payload[1] == 20.toByte() -> appDetails = payload
                            size == 55 && payload[1] == 21.toByte() -> appDetails = payload
                        }
                    }
                }
                if (kind == 0x43 && size in 6..1029 && payload[0] == 0x3f.toByte()) descriptorReply = payload
                if (kind == 0x43 && size == 4 && payload[0] == 1.toByte()) canvasReply = payload
                if (kind == 0x43 && (size == 17 || size == 49 || size == 52) &&
                    payload.copyOfRange(0, 17).contentEquals(challenge)) {
                    acknowledged = true
                    lastAckMs = nowMs
                    if (size >= 49) firmware = printable(payload.copyOfRange(17, 49))
                    if (size == 52) protocol = payload.drop(49).joinToString(".") { (it.toInt() and 255).toString() }
                }
                offset = end + 2
            } else {
                offset++
            }
        }
        pending = pending.copyOfRange(offset, pending.size)
    }

    fun report(): Map<String, Any> = buildMap {
        put("acknowledged", acknowledged)
        board?.let { put("board", it) }
        firmware?.let { put("firmware", it) }
        protocol?.let { put("protocol", it) }
        imu?.let { put("imu", it) }
        put("imuHistory", imuHistory.toList())
        battery?.let { put("battery", it) }
        touch?.let { put("touch", it) }
        sound?.let { put("sound", it) }
        put("buttons", buttons.toList())
        put("pressedKeys", buttonStates.filterValues { it == 1 }.keys.toList())
        put("sampleAgeMs", samples.mapValues { nowMs - it.value })
    }

    private fun printable(bytes: ByteArray): String? {
        val value = bytes.takeWhile { it != 0.toByte() }
        if (value.isEmpty() || value.any { it.toInt() !in 32..126 }) return null
        return value.toByteArray().toString(Charsets.US_ASCII)
    }

    companion object {
        fun command(payload: ByteArray): ByteArray {
            val frame = byteArrayOf(0x62, 0x6f, 1, 0x42, payload.size.toByte(), (payload.size shr 8).toByte()) + payload
            val crc = crc(frame, 0, frame.size)
            return frame + byteArrayOf(crc.toByte(), (crc shr 8).toByte())
        }

        private fun little16(bytes: ByteArray, at: Int): Int =
            (bytes[at].toInt() and 255) or ((bytes[at + 1].toInt() and 255) shl 8)

        private fun crc(bytes: ByteArray, start: Int, end: Int): Int {
            var value = 0xffff
            for (index in start until end) {
                value = value xor ((bytes[index].toInt() and 255) shl 8)
                repeat(8) {
                    value = ((value shl 1) xor if (value and 0x8000 != 0) 0x1021 else 0) and 0xffff
                }
            }
            return value
        }
    }
}
