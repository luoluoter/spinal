package org.body.body_mobile

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbEndpoint
import android.os.SystemClock
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.SecureRandom

/** One USB reader handles Body events and the existing board-app request/reply protocol. */
internal class BodyOrganSession(
    private val connection: UsbDeviceConnection,
    private val input: UsbEndpoint,
    private val output: UsbEndpoint,
    private val running: () -> Boolean,
) {
    private val buffer = ByteArray(1024)
    private val random = SecureRandom()
    private val decoder = BodyProbe(ByteArray(17))
    private val start = SystemClock.elapsedRealtime()
    private var nextProbe = 0L
    private var requestId = random.nextInt()
    private var previousTouchApp: Int? = null
    private var restoringTouch = false
    private var descriptorQuery: ByteArray? = null
    private var descriptorDeadline = 0L
    private var descriptor: OrganDescriptor? = null
    var status: Map<String, Any>? = null
        private set

    fun tick() {
        check(running()) { "USB 会话已结束" }
        val now = SystemClock.elapsedRealtime() - start
        decoder.nowMs = now
        if (now >= nextProbe) {
            val challenge = ByteArray(17).also {
                random.nextBytes(it)
                it[0] = 0x3e
            }
            decoder.expectProbe(challenge)
            send(challenge)
            nextProbe = now + 900
        }
        val size = connection.bulkTransfer(input, buffer, buffer.size, 100)
        if (size > 0) decoder.receive(buffer.copyOf(size))
        val board = decoder.board
        if (board != null && decoder.lastAckMs > 0 && descriptor == null) {
            val query = descriptorQuery
            if (query == null) {
                val packet = ByteBuffer.allocate(5).order(ByteOrder.LITTLE_ENDIAN)
                    .put(0x3f).putInt(++requestId).array()
                descriptorQuery = packet
                descriptorDeadline = now + 600
                send(packet)
            } else {
                val reply = decoder.descriptorReply
                if (reply != null && reply.copyOfRange(0, 5).contentEquals(query)) {
                    descriptor = OrganDescriptor.decode(reply.copyOfRange(5, reply.size).toString(Charsets.UTF_8), board)
                } else if (now >= descriptorDeadline) {
                    descriptor = OrganDescriptor.legacy(board) ?: error("器官未提供兼容说明书：$board")
                }
            }
        }
        check(now - decoder.lastAckMs < 3800) { "未收到 Body 心跳，USB 会话已结束" }
    }

    fun ready() = decoder.lastAckMs > 0 && descriptor != null

    fun snapshot(): Map<String, Any> = decoder.report() + mapOf(
        "connected" to true,
        "verified" to ready(),
        "descriptor" to (descriptor?.report() ?: emptyMap<String, Any>()),
        "touchTest" to (previousTouchApp != null),
        "elf" to (status ?: emptyMap<String, Any>())
    )

    fun refresh(): Map<String, Any> = exchange(0, if (descriptor?.statusFormat == "lcd147-flags") 7 else 0)

    fun control(op: Int, app: Int): Map<String, Any> {
        check(op == 3 || descriptor?.slots?.any { it.id == app } == true) { "无效 ELF 槽位" }
        val current = refresh()
        val active = current["active"] as Int
        if (op == 3 && active == 0) return current
        val changed = exchange(op, if (op == 3) active else app, current)
        check(changed["result"] == "applied") { "板端拒绝操作：${changed["result"]}" }
        val verified = refresh()
        check(verified["active"] == if (op == 2) app else 0) { "板端运行项未达到目标状态" }
        return verified
    }

    fun startTouchTest(): Map<String, Any> {
        check(descriptor?.diagnostics?.contains("canvas.input-test") == true) { "器官不支持画布输入测试" }
        check(previousTouchApp == null) { "触摸测试已开启" }
        val before = refresh()
        val active = before["active"] as Int
        if (active != 0) control(3, active)
        previousTouchApp = active
        try {
            val sequence = (++requestId).toShort()
            val frame = ByteBuffer.allocate(16).order(ByteOrder.LITTLE_ENDIAN)
                .put(1).putShort(sequence).putShort(0).putShort(0)
                .putShort(320).putShort(172).put(1)
                .putShort((320 * 172).toShort()).putShort(0x2530).array()
            decoder.canvasReply = null
            send(frame)
            val until = SystemClock.elapsedRealtime() + 1800
            while (SystemClock.elapsedRealtime() < until) {
                tick()
                val reply = decoder.canvasReply ?: continue
                if (ByteBuffer.wrap(reply).order(ByteOrder.LITTLE_ENDIAN).getShort(1) != sequence) continue
                check(reply[3] == 0.toByte()) { "板端拒绝触摸测试画布" }
                return snapshot()
            }
            error("板端未确认触摸测试画布")
        } catch (error: Exception) {
            runCatching { endTouchTest() }
            throw error
        }
    }

    fun projectImage(jpeg: ByteArray): Map<String, Any> {
        check(previousTouchApp != null) { "请先接管 LCD147 画布" }
        check(jpeg.size in 4..1_900_000) { "截屏图像大小无效" }
        val source = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.size) ?: error("无法解码手机画面")
        try {
            val image = if ((source.width == 320 && source.height == 172) ||
                (source.width == 80 && source.height == 43)) source
            else Bitmap.createScaledBitmap(source, 320, 172, true)
            try {
                val begin = ByteBuffer.allocate(5).order(ByteOrder.LITTLE_ENDIAN)
                    .put(4).putShort(320).putShort(172).array()
                decoder.canvasReply = null
                send(begin)
                var sequence = 0.toShort()
                var bytes = 0
                for (band in CanvasPreviewEncoder.bands(image, requestId + 1)) {
                    check(running()) { "投屏已结束" }
                    requestId++
                    sequence = requestId.toShort()
                    send(band)
                    bytes += band.size + 8
                }
                send(byteArrayOf(5))
                val deadline = SystemClock.elapsedRealtime() + 1800
                while (SystemClock.elapsedRealtime() < deadline) {
                    tick()
                    val reply = decoder.canvasReply ?: continue
                    if (ByteBuffer.wrap(reply).order(ByteOrder.LITTLE_ENDIAN).getShort(1) != sequence) continue
                    check(reply[3] == 0.toByte()) { "板端拒绝显示此帧" }
                    return mapOf("width" to image.width, "height" to image.height, "bytes" to bytes)
                }
                error("未收到 LCD147 显示回执")
            } finally {
                if (image !== source) image.recycle()
            }
        } finally {
            source.recycle()
        }
    }

    fun endTouchTest(): Map<String, Any> {
        val previous = previousTouchApp ?: return snapshot()
        if (previous != 0) {
            restoringTouch = true
            try {
                if (refresh()["active"] == 0) control(2, previous)
            } finally {
                restoringTouch = false
            }
        }
        previousTouchApp = null
        return snapshot()
    }

    fun install(app: Int, elf: ByteArray, manifest: ByteArray): Map<String, Any> {
        val profile = checkNotNull(descriptor)
        check(profile.slots.any { it.id == app && it.installable } &&
            elf.size in 52..profile.maxBytes && manifest.size in 41..120) { "ELF 超出器官说明书规定" }
        val current = refresh()
        check((current["version"] as Int) >= 3) { "当前固件不支持签名 ELF" }
        check(exchange(4, app, current, manifest, 20_000)["result"] == "applied") { "板端拒绝签名清单" }
        var committed = false
        try {
            for (offset in elf.indices step 889) {
                val chunk = elf.copyOfRange(offset, minOf(offset + 889, elf.size))
                val reply = exchange(5, app, current, chunk, 3_000)
                check(reply["result"] == "applied") { "板端拒绝数据块：${reply["result"]}" }
            }
            val reply = exchange(6, app, current, timeout = 10_000)
            check(reply["result"] == "applied") { "板端未提交 ELF：${reply["result"]}" }
            committed = true
            return refresh()
        } finally {
            if (!committed && running()) runCatching { exchange(7, app, current) }
        }
    }

    private fun exchange(op: Int, app: Int, expected: Map<String, Any>? = null,
                         data: ByteArray = ByteArray(0), timeout: Long = 2_500): Map<String, Any> {
        val id = ++requestId
        val payload = ByteBuffer.allocate(15 + data.size).order(ByteOrder.LITTLE_ENDIAN)
            .put(0x31).put(op.toByte()).putInt(id)
            .putInt(expected?.get("boot") as? Int ?: 0)
            .putInt(expected?.get("generation") as? Int ?: 0)
            .put(app.toByte()).put(data).array()
        decoder.appStatus = null
        send(payload)
        val deadline = SystemClock.elapsedRealtime() + timeout
        // The board may spend time writing/verifying a slot before resuming its session pump.
        while (SystemClock.elapsedRealtime() < deadline && (running() || restoringTouch)) {
            val size = connection.bulkTransfer(input, buffer, buffer.size, 100)
            if (size > 0) {
                decoder.nowMs = SystemClock.elapsedRealtime() - start
                decoder.receive(buffer.copyOf(size))
            }
            val reply = decoder.appStatus ?: continue
            val bytes = ByteBuffer.wrap(reply).order(ByteOrder.LITTLE_ENDIAN)
            if (reply[1].toInt() != op || bytes.getInt(2) != id) continue
            val flags = reply[16].toInt() and 255
            val version = reply[18].toInt() and 255
            val profile = checkNotNull(descriptor)
            val installed = profile.installed(version, flags, reply.getOrNull(19)?.toInt() ?: 0)
            val state = mapOf(
                "result" to (listOf("applied", "busy", "stale", "unsupported", "denied", "failed", "locked")
                    .getOrNull(reply[6].toInt()) ?: "failed"),
                "boot" to bytes.getInt(7),
                "generation" to bytes.getInt(11),
                "active" to (reply[15].toInt() and 255),
                "count" to (reply[17].toInt() and 255),
                "version" to version,
                "installed" to installed,
                "locked" to (profile.statusFormat == "lcd147-flags" && flags and 2 != 0)
            )
            status = state
            return state
        }
        error("未收到板端 ELF 回执")
    }

    private fun send(payload: ByteArray) {
        val frame = BodyProbe.command(payload)
        check(connection.bulkTransfer(output, frame, frame.size, 650) == frame.size) { "USB 写入失败" }
    }
}
