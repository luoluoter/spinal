package org.body.body_mobile

import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.os.SystemClock
import android.util.Base64
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.MessageDigest

internal class WatcherUsbUpgrade(
    private val device: UsbDevice,
    private val connection: UsbDeviceConnection,
    private val attached: () -> Boolean,
    private val image: ByteArray,
) : AutoCloseable {
    private val interfaces = (0 until device.interfaceCount).map(device::getInterface)
    // The CH342 bridge exposes two CDC functions. Interface 2/3 is ESP32, 0/1 is Himax.
    private val control = interfaces.single { it.id == 2 && it.interfaceClass == UsbConstants.USB_CLASS_COMM }
    private val data = interfaces.single { it.id == 3 && it.interfaceClass == UsbConstants.USB_CLASS_CDC_DATA }
    private val endpoints = (0 until data.endpointCount).map(data::getEndpoint)
        .filter { it.type == UsbConstants.USB_ENDPOINT_XFER_BULK }
    private val input = endpoints.single { it.direction == UsbConstants.USB_DIR_IN }
    private val output = endpoints.single { it.direction == UsbConstants.USB_DIR_OUT }
    private val receive = ByteArray(1024)
    private val probe = BodyProbe(ByteArray(17))
    private lateinit var initial: Info
    private var stage = 0

    private data class Info(val raw: ByteArray) {
        val pending get() = raw[3].toInt() != 0
        val slot get() = raw[4].toInt()
        val healthy get() = raw[5].toInt() != 0
        val challenge get() = raw.copyOfRange(6, 38)
        val fingerprint get() = raw.copyOfRange(38, 70)
        val layout get() = raw.copyOfRange(70, 86)
        val mac get() = raw.copyOfRange(86, 92)
    }

    private val fingerprint: ByteArray
    private val descriptor: ByteArray

    init {
        check(image.size in 256..0xc00000 && image[0] == 0xe9.toByte() &&
            image[12] == 9.toByte() && image[13] == 0.toByte() && image[23] == 1.toByte() &&
            image.copyOfRange(32, 36).contentEquals(byteArrayOf(0x32, 0x54, 0xcd.toByte(), 0xab.toByte())) &&
            image.copyOfRange(80, 112).toString(Charsets.US_ASCII).substringBefore('\u0000') == "body_sensecap_watcher") {
            "请选择 SenseCAP Watcher 的 ESP32-S3 应用固件"
        }
        val hash = MessageDigest.getInstance("SHA-256")
        hash.update(image, 0, image.size - 32)
        check(hash.digest().contentEquals(image.copyOfRange(image.size - 32, image.size))) { "固件校验失败" }
        fingerprint = image.copyOfRange(176, 208)
        descriptor = le32(image.size) + hash.digest(image)
        check(connection.claimInterface(control, true) && connection.claimInterface(data, true)) {
            "无法占用 Watcher 的 USB 串口"
        }
        val coding = le32(2_000_000) + byteArrayOf(0, 0, 8)
        check(connection.controlTransfer(0x21, 0x20, 0, control.id, coding, coding.size, 1000) == coding.size) {
            "无法设置 Watcher 串口速率"
        }
    }

    fun prepare(): Map<String, Any> {
        initial = info()
        val expected = le32(0x110000) + le32(0xc00000) + le32(0xd10000) + le32(0xc00000)
        check(initial.layout.contentEquals(expected) && initial.slot in 0x10..0x11 &&
            !initial.pending && initial.mac.any { it.toInt() != 0 }) {
            "当前仅支持原厂双 12 MiB 分区布局，且设备不能处于待确认状态"
        }
        check(!initial.fingerprint.contentEquals(fingerprint)) { "目标固件已在运行" }
        return authorization(initial, 2, descriptor)
    }

    fun advance(signature: ByteArray): Map<String, Any> {
        check(signature.size in 8..80 && signature[0] == 0x30.toByte()) { "签名格式错误" }
        return when (stage) {
            2 -> {
                command(2, descriptor + signature, 3)
                var offset = 0
                while (offset < image.size) {
                    val end = minOf(offset + 898, image.size)
                    val response = command(3, le32(offset) + image.copyOfRange(offset, end), 7)
                    check(response.copyOfRange(3, 7).contentEquals(le32(end))) { "板端写入进度不匹配" }
                    offset = end
                }
                command(4, size = 3)
                val current = info()
                check(current.mac.contentEquals(initial.mac) && current.slot == initial.slot) { "签名会话中的设备已变更" }
                authorization(current, 5)
            }
            5 -> {
                command(5, signature, 3)
                stage = 0
                SystemClock.sleep(1800)
                val next = awaitNew()
                check(displayTest()) { "候选固件未确认显示健康状态" }
                val checked = info()
                checkCandidate(checked)
                check(checked.healthy) { "候选固件未报告就绪" }
                if (next.pending && checked.pending) authorization(checked, 6)
                else if (!checked.pending) success(checked)
                else error("候选固件状态变化")
            }
            6 -> {
                command(6, signature, 3)
                val checked = info()
                checkCandidate(checked)
                check(!checked.pending && checked.healthy) { "未读到确认后的新版固件" }
                success(checked)
            }
            else -> error("没有待签名的操作")
        }
    }

    private fun authorization(info: Info, operation: Int, payload: ByteArray = byteArrayOf()): Map<String, Any> {
        stage = operation
        val request = (info.mac + info.challenge + byteArrayOf(operation.toByte()) + payload)
        return mapOf("stage" to operation, "request" to Base64.encodeToString(request, Base64.NO_WRAP))
    }

    private fun success(info: Info): Map<String, Any> {
        stage = 0
        return mapOf("stage" to 0, "slot" to info.slot - 0x10,
            "fingerprint" to fingerprint.joinToString("") { "%02x".format(it) })
    }

    private fun checkCandidate(info: Info) {
        check(info.mac.contentEquals(initial.mac) && info.layout.contentEquals(initial.layout) &&
            info.slot == (initial.slot xor 1) && info.fingerprint.contentEquals(fingerprint)) {
            "未读到目标固件，或设备已更换"
        }
    }

    private fun awaitNew(): Info {
        val deadline = SystemClock.elapsedRealtime() + 20_000
        while (attached() && SystemClock.elapsedRealtime() < deadline) {
            val candidate = runCatching { info(1800) }.getOrNull()
            if (candidate != null && candidate.fingerprint.contentEquals(fingerprint)) {
                checkCandidate(candidate)
                return candidate
            }
        }
        error("未读到重启后的目标固件")
    }

    private fun displayTest(): Boolean {
        probe.canvasReply = null
        val canvas = ByteBuffer.allocate(12 + 128).order(ByteOrder.LITTLE_ENDIAN)
        canvas.put(1).putShort(1).putShort(0).putShort(0).putShort(8).putShort(8).put(0)
        canvas.put(ByteArray(128) { 0xff.toByte() })
        send(canvas.array())
        return waitFor(4000) { probe.canvasReply?.takeIf { it.contentEquals(byteArrayOf(1, 1, 0, 0)) } } != null
    }

    private fun info(timeout: Long = 6500) = Info(command(1, size = 92, timeout = timeout))

    private fun command(op: Int, args: ByteArray = byteArrayOf(), size: Int, timeout: Long = 9000): ByteArray {
        probe.otaReply = null
        send(byteArrayOf(0x30, op.toByte()) + args)
        val reply = waitFor(timeout) {
            probe.otaReply?.takeIf { it.size == size && it[1] == op.toByte() }
        } ?: error("Watcher 未响应升级命令 $op")
        check(reply[2].toInt() == 0) { "Watcher 拒绝升级命令 $op，代码 ${reply[2].toInt() and 255}" }
        return reply
    }

    private fun send(message: ByteArray) {
        val frame = BodyProbe.command(message)
        check(attached() && connection.bulkTransfer(output, frame, frame.size, 1000) == frame.size) {
            "Watcher USB 写入中断"
        }
    }

    private fun <T> waitFor(timeout: Long, result: () -> T?): T? {
        val deadline = SystemClock.elapsedRealtime() + timeout
        while (attached() && SystemClock.elapsedRealtime() < deadline) {
            val n = connection.bulkTransfer(input, receive, receive.size, 100)
            if (n > 0) probe.receive(receive.copyOf(n))
            result()?.let { return it }
        }
        return null
    }

    override fun close() {
        connection.releaseInterface(data)
        connection.releaseInterface(control)
        connection.close()
    }

    companion object {
        fun supports(device: UsbDevice): Boolean {
            if (device.vendorId != 0x1a86) return false
            val all = (0 until device.interfaceCount).map(device::getInterface)
            return all.any { it.id == 2 && it.interfaceClass == UsbConstants.USB_CLASS_COMM } &&
                all.any { it.id == 3 && it.interfaceClass == UsbConstants.USB_CLASS_CDC_DATA }
        }

        private fun le32(value: Int) =
            ByteBuffer.allocate(4).order(ByteOrder.LITTLE_ENDIAN).putInt(value).array()
    }
}
