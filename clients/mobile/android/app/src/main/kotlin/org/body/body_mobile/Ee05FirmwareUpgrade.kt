package org.body.body_mobile

import android.content.Context
import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbEndpoint
import android.os.SystemClock
import android.util.AtomicFile
import java.io.File
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Locale

internal class Ee05FirmwareUpgrade(
    private val context: Context,
    private val device: UsbDevice,
    private val connection: UsbDeviceConnection,
    private val input: UsbEndpoint,
    private val output: UsbEndpoint,
    private val attached: () -> Boolean,
) {
    private val control = (0 until device.interfaceCount).map(device::getInterface)
        .single { it.interfaceClass == UsbConstants.USB_CLASS_COMM }
    private val random = SecureRandom()
    private val buffer = ByteArray(1024)

    fun run(image: ByteArray, previous: String, local: Boolean): Map<String, Any> {
        val next = validateImage(image, previous, local)
        val serial = device.serialNumber?.uppercase(Locale.ROOT)
            ?.takeIf { it.matches(Regex("([0-9A-F]{2}:){5}[0-9A-F]{2}")) }
            ?: error("无法核对 EE05 USB 序列号")
        val metadata = ByteArray(8192)
        check(connection.claimInterface(control, true)) { "无法占用 EE05 USB 控制接口" }
        try {
            val target = writeInactive(connection.fileDescriptor, control.id,
                input.address, output.address, serial, previous, next, image, metadata)
            check(target in 0..1) { "没有完成备用槽写入" }

            // The original firmware accepts its slot selector before the first
            // framed command of the new serial session.
            val listening = BodyProbe(ByteArray(17))
            check(waitFor(10_000, listening) { it.board == BOARD }) {
                "备用槽已校验，但原固件没有重新上线，启动项未切换"
            }
            send("\nSLOT:ota_$target\n".toByteArray(Charsets.US_ASCII))
            SystemClock.sleep(2500)

            if (!waitForVersion(next, 8_500)) {
                // Reset an unconfirmed trial so ESP-IDF can select the old slot.
                reset()
                check(waitForVersion(previous, 12_000)) {
                    "新版未通过握手，也未读到旧版，请保持 USB 连接"
                }
                return mapOf("status" to "rolled_back", "firmware" to previous)
            }

            // Keep the same USB handle open through the firmware's 15 s
            // confirmation window and then verify another fresh challenge.
            check(waitForVersion(next, 20_000, stableFor = 17_000)) {
                "新版曾启动，但未能持续应答"
            }
            return mapOf("status" to "applied", "firmware" to next, "slot" to "ota_$target")
        } finally {
            connection.releaseInterface(control)
        }
    }

    @androidx.annotation.Keep
    private fun saveBackup(serial: String, metadata: ByteArray) {
        val file = AtomicFile(File(context.filesDir, "ee05-${serial.replace(":", "")}-otadata.bin"))
        val stream = file.startWrite()
        try {
            stream.write(metadata)
            file.finishWrite(stream)
        } catch (error: Exception) {
            file.failWrite(stream)
            throw error
        }
    }

    private fun send(data: ByteArray) {
        check(attached() && connection.bulkTransfer(output, data, data.size, 650) == data.size) {
            "EE05 USB 写入中断"
        }
    }

    private fun read(probe: BodyProbe) {
        val size = connection.bulkTransfer(input, buffer, buffer.size, 100)
        if (size > 0) probe.receive(buffer.copyOf(size))
    }

    private fun waitFor(timeout: Long, probe: BodyProbe, condition: (BodyProbe) -> Boolean): Boolean {
        val deadline = SystemClock.elapsedRealtime() + timeout
        while (attached() && SystemClock.elapsedRealtime() < deadline) {
            read(probe)
            if (condition(probe)) return true
        }
        return false
    }

    private fun waitForVersion(expected: String, timeout: Long, stableFor: Long = 0): Boolean {
        val start = SystemClock.elapsedRealtime()
        var nextChallenge = start
        val probe = BodyProbe(ByteArray(17))
        return waitFor(timeout, probe) {
            val now = SystemClock.elapsedRealtime()
            if (it.board == BOARD && it.acknowledged && it.report()["firmware"] == expected &&
                now - start >= stableFor && now - it.lastAckMs < 1200) return@waitFor true
            if (now >= nextChallenge) {
                val query = ByteArray(17).also {
                    random.nextBytes(it)
                    it[0] = 0x3e
                }
                probe.nowMs = now
                probe.expectProbe(query)
                send(BodyProbe.command(query))
                nextChallenge = now + 700
            }
            false
        }
    }

    private fun reset() {
        for (mask in listOf(2, 0)) {
            check(connection.controlTransfer(0x21, 0x22, mask, control.id, null, 0, 500) == 0) {
                "EE05 重启命令未送达"
            }
            SystemClock.sleep(200)
        }
    }

    private external fun writeInactive(
        fd: Int, control: Int, input: Int, output: Int,
        serial: String, previous: String, next: String, image: ByteArray, backup: ByteArray,
    ): Int

    companion object {
        private const val BOARD = "xiaoee05"
        private const val MAX_IMAGE_SIZE = 0x320000

        init {
            System.loadLibrary("body_ee05_flasher")
        }

        private fun validateImage(image: ByteArray, previous: String, local: Boolean): String {
            check(image.size in 144..MAX_IMAGE_SIZE && image.size % 4 == 0 &&
                image[0] == 0xe9.toByte() && image[12] == 9.toByte() && image[13] == 0.toByte() &&
                image[23] == 1.toByte() && readText(image, 80) == "body_xiao_s3_ee05") {
                "请选择 EE05 的 ESP32-S3 应用固件 .bin"
            }
            val digest = MessageDigest.getInstance("SHA-256")
            digest.update(image, 0, image.size - 32)
            check(MessageDigest.isEqual(digest.digest(), image.copyOfRange(image.size - 32, image.size))) {
                "固件文件 SHA-256 校验失败"
            }
            val next = readText(image, 48)
            if (local) {
                check(InkVersion.canLink(previous) && InkVersion.local(next) &&
                    next.endsWith(OwnerBundle.hex(image.copyOfRange(176, 182)))) { "本地固件标识无效" }
                return next
            }
            InkVersion.requireUpgrade(previous, next)
            return next
        }

        private fun readText(image: ByteArray, start: Int): String =
            image.copyOfRange(start, start + 32).toString(Charsets.US_ASCII).substringBefore('\u0000')
    }
}
