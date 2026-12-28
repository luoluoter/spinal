package org.body.body_mobile

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.net.wifi.WifiNetworkSpecifier
import android.os.Build
import android.os.ParcelUuid
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.io.Closeable
import java.net.InetSocketAddress
import java.net.Socket
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.SecureRandom
import java.util.UUID
import java.util.concurrent.CompletableFuture
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

@SuppressLint("MissingPermission")
internal class Ee05Setup(private val activity: Activity) {
    private val busy = AtomicBoolean()
    private val discovered = ConcurrentHashMap<String, ScanResult>()

    fun handle(call: MethodCall, result: MethodChannel.Result) {
        if (call.method == "screenTest") {
            screenTest(call, result)
            return
        }
        if (call.method != "provision" && call.method != "scan") {
            result.notImplemented()
            return
        }
        val hotspot = call.argument<Boolean>("hotspot") == true
        val permissions = when {
            hotspot && Build.VERSION.SDK_INT >= 33 -> arrayOf(Manifest.permission.NEARBY_WIFI_DEVICES)
            hotspot || Build.VERSION.SDK_INT < 31 -> arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)
            else -> arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
        }.filter { activity.checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
        if (permissions.isNotEmpty()) {
            activity.requestPermissions(permissions.toTypedArray(), 5405)
            result.error("permission", "请允许附近设备权限，然后点一次开始配网", null)
            return
        }
        if (!busy.compareAndSet(false, true)) {
            result.error("busy", "EE05 正在配网", null)
            return
        }
        Thread {
            val outcome = runCatching<Any> {
                if (call.method == "scan") return@runCatching scanTargets()
                val ssid = call.argument<String>("ssid").orEmpty().toByteArray()
                val password = call.argument<String>("password").orEmpty().toByteArray()
                require(ssid.size in 1..32 && (password.isEmpty() || password.size in 8..63) &&
                    ssid.none { it == 0.toByte() } && password.none { it == 0.toByte() }) {
                    "请检查 Wi-Fi 名称和密码长度"
                }
                val frame = byteArrayOf(0x2D, 1, ssid.size.toByte(), password.size.toByte()) + ssid + password
                val link = if (hotspot) hotspot(call.argument<String>("deviceSsid").orEmpty(),
                    call.argument<String>("deviceKey").orEmpty()) else bluetooth(call.argument<String>("address").orEmpty())
                link.use {
                    var ready = false
                    for (attempt in 1..8) {
                        if (link.exchange(2)[2].toInt() == 4) {
                            ready = true
                            break
                        }
                        Thread.sleep(250)
                    }
                    check(ready) { "EE05 尚未准备好 Wi-Fi 配网" }
                    check(link.exchange(1, frame)[2] == 1.toByte()) { "EE05 尚未进入配网模式，请检查屏幕" }
                    awaitNetwork(link)
                }
            }
            activity.runOnUiThread {
                busy.set(false)
                outcome.fold(result::success) { error ->
                    val message = when (error) {
                        is IllegalArgumentException, is IllegalStateException -> error.message
                        else -> "未收到 EE05 确认。请检查手机连接和设备屏幕后重试。"
                    }
                    result.error("setup_failed", message, null)
                }
            }
        }.start()
    }

    private fun screenTest(call: MethodCall, result: MethodChannel.Result) {
        val ip = call.argument<String>("ip").orEmpty()
        val deviceId = call.argument<String>("deviceId").orEmpty()
        if (!ip.matches(Regex("([0-9]{1,3}\\.){3}[0-9]{1,3}")) ||
            !deviceId.matches(Regex("[0-9a-f]{12}"))) {
            result.error("setup_required", "请先配网以确认是哪台 EE05", null)
            return
        }
        if (!busy.compareAndSet(false, true)) {
            result.error("busy", "EE05 正在处理上一项操作", null)
            return
        }
        Thread {
            val outcome = runCatching {
                Socket().use { socket ->
                    socket.connect(InetSocketAddress(ip, 7788), 4500)
                    socket.soTimeout = 1300
                    val probe = BodyProbe(ByteArray(0))
                    val input = socket.getInputStream()
                    val buffer = ByteArray(2048)
                    fun send(bytes: ByteArray) = socket.getOutputStream().write(BodyProbe.command(bytes))
                    fun read() {
                        val n = try { input.read(buffer) } catch (_: java.net.SocketTimeoutException) { return }
                        check(n > 0) { "EE05 已断开连接" }
                        probe.receive(buffer.copyOf(n))
                    }

                    val challenge = ByteArray(17).also { SecureRandom().nextBytes(it); it[0] = 0x3e }
                    probe.expectProbe(challenge)
                    send(challenge)
                    send(byteArrayOf(9))
                    val identityDeadline = android.os.SystemClock.elapsedRealtime() + 4200
                    while (android.os.SystemClock.elapsedRealtime() < identityDeadline &&
                        (!probe.acknowledged || probe.ee05Status == null)) read()
                    val status = probe.ee05Status
                    check(probe.acknowledged && probe.board == "xiaoee05" &&
                        status?.slice(15..20)?.joinToString("") { "%02x".format(it) } == deviceId) {
                        "无法确认这是刚配网的 EE05，请检查手机与设备是否在同一个网络"
                    }

                    fun packet(size: Int) = ByteBuffer.allocate(size).order(ByteOrder.LITTLE_ENDIAN)
                    send(packet(5).put(4).putShort(800).putShort(480).array())
                    for (band in 0 until 8) {
                        val width = 800
                        val rows = 60
                        val color: Short = if (band % 2 == 0) -1 else 0
                        send(packet(16).put(1).putShort((band + 1).toShort())
                            .putShort(0).putShort((band * rows).toShort()).putShort(width.toShort())
                            .putShort(rows.toShort()).put(1).putShort((width * rows).toShort())
                            .putShort(color).array())
                        // Drain canvas acknowledgements as each band is queued.
                        while (probe.canvasReply?.let { it[1].toInt() != band + 1 } != false &&
                            android.os.SystemClock.elapsedRealtime() < identityDeadline + 8000) {
                            read()
                        }
                        check(probe.canvasReply?.let { it[1].toInt() == band + 1 && it[3] == 0.toByte() } == true) {
                            "EE05 没有确认测试画面"
                        }
                    }
                    val ticket = SecureRandom().nextInt(Int.MAX_VALUE - 1) + 1
                    send(packet(5).put(5).putInt(ticket).array())
                    val refreshDeadline = android.os.SystemClock.elapsedRealtime() + 18000
                    var complete = false
                    while (android.os.SystemClock.elapsedRealtime() < refreshDeadline && !complete) {
                        send(byteArrayOf(9))
                        read()
                        probe.ee05Status?.let { state ->
                            if (ByteBuffer.wrap(state).order(ByteOrder.LITTLE_ENDIAN).getInt(1) == ticket) {
                                check(state[5].toInt() in 1..3) { "EE05 报告屏幕刷新失败" }
                                complete = state[5] == 3.toByte()
                            }
                        }
                        if (!complete) Thread.sleep(350)
                    }
                    check(complete) { "已提交测试画面，尚未收到刷新完成回执" }
                    mapOf("deviceId" to deviceId, "ticket" to ticket)
                }
            }
            activity.runOnUiThread {
                busy.set(false)
                outcome.fold(result::success) {
                    result.error("screen_test", (it as? IllegalStateException)?.message
                        ?: "无法连接 EE05，请确认双方在同一个 Wi-Fi", null)
                }
            }
        }.start()
    }

    private fun awaitNetwork(link: Link): Map<String, String> {
        repeat(35) {
            Thread.sleep(950)
            when (link.exchange(2)[2].toInt()) {
                2 -> {
                    val reply = link.exchange(3)
                    check(reply.size == 13 && reply[2] == 2.toByte()) { "未收到 EE05 保存确认" }
                    return mapOf(
                        "ip" to reply.slice(3..6).joinToString(".") { (it.toInt() and 255).toString() },
                        "deviceId" to reply.slice(7..12).joinToString("") { "%02x".format(it) },
                    )
                }
                3 -> error("EE05 连不上目标 Wi-Fi，原来的网络仍保留")
            }
        }
        error("EE05 连接 Wi-Fi 超时")
    }

    private class Link(
        private val write: (ByteArray) -> Unit,
        private val closeLink: () -> Unit,
        val replies: LinkedBlockingQueue<ByteArray>,
    ) : Closeable {
        fun exchange(op: Int, payload: ByteArray = byteArrayOf(0x2D, op.toByte())): ByteArray {
            write(BodyProbe.command(payload))
            val reply = replies.poll(6, TimeUnit.SECONDS)
                ?: error("EE05 没有回复，请检查连接")
            check(reply[1].toInt() == op) { "EE05 配网回执顺序异常" }
            return reply
        }
        override fun close() = closeLink()
    }

    private fun parser(queue: LinkedBlockingQueue<ByteArray>) =
        BodyProbe(ByteArray(0)).apply { onSetupReply = { queue.offer(it) } }

    private fun hotspot(ssid: String, key: String): Link {
        check(Build.VERSION.SDK_INT >= 29) { "App 内连接设备热点需要 Android 10 或更新版本" }
        require(ssid.matches(Regex("EE05-[0-9A-Fa-f]{4}")) && key.matches(Regex("[0-9]{10}"))) {
            "请输入 EE05 屏幕上的热点名称和密码"
        }
        val connectivity = activity.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val requested = CompletableFuture<Network>()
        val callback = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) { requested.complete(network) }
            override fun onUnavailable() { requested.completeExceptionally(IllegalStateException("未连接 EE05 热点")) }
        }
        val specifier = WifiNetworkSpecifier.Builder().setSsid(ssid.uppercase())
            .setWpa2Passphrase(key).build()
        val request = NetworkRequest.Builder().addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
            .removeCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET).setNetworkSpecifier(specifier).build()
        connectivity.requestNetwork(request, callback, 30000)
        var socket: Socket? = null
        val close: () -> Unit = {
            try {
                socket?.close()
            } finally {
                connectivity.unregisterNetworkCallback(callback)
            }
        }
        try {
            val connected = requested.get(34, TimeUnit.SECONDS).socketFactory.createSocket()
            socket = connected
            connected.connect(InetSocketAddress("192.168.4.1", 7788), 4500)
            val queue = LinkedBlockingQueue<ByteArray>(8)
            val probe = parser(queue)
            Thread {
                runCatching {
                    val input = connected.getInputStream()
                    val buffer = ByteArray(1024)
                    while (true) {
                        val size = input.read(buffer)
                        if (size < 0) break
                        probe.receive(buffer.copyOf(size))
                    }
                }
            }.start()
            return Link({ connected.getOutputStream().write(it) }, close, queue)
        } catch (error: Exception) {
            close()
            throw error
        }
    }

    private fun scanTargets(): List<Map<String, String>> {
        val manager = activity.getSystemService(Context.BLUETOOTH_SERVICE) as BluetoothManager
        val scanner = manager.adapter?.bluetoothLeScanner ?: error("请开启手机蓝牙")
        discovered.clear()
        val failure = CompletableFuture<Int>()
        val scan = object : ScanCallback() {
            override fun onScanResult(type: Int, result: ScanResult) {
                // Scan responses may arrive after the first advertisement.
                discovered.compute(result.device.address) { _, previous ->
                    if (result.scanRecord?.deviceName != null || previous == null) result else previous
                }
            }
            override fun onScanFailed(code: Int) { failure.complete(code) }
        }
        scanner.startScan(listOf(ScanFilter.Builder().setServiceUuid(ParcelUuid(SERVICE)).build()),
            ScanSettings.Builder().setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY).build(), scan)
        try {
            try {
                failure.get(4200, TimeUnit.MILLISECONDS)
                error("蓝牙扫描失败，请重试")
            } catch (_: java.util.concurrent.TimeoutException) {
                // Android scanning delivers results until we stop it.
            }
        } finally {
            scanner.stopScan(scan)
        }
        return discovered.values.sortedByDescending { it.rssi }.map {
            mapOf("address" to it.device.address, "name" to
                (it.scanRecord?.deviceName ?: "EE05 · " + it.device.address.takeLast(5)))
        }
    }

    private fun bluetooth(address: String): Link {
        val device = discovered[address]?.device ?: error("请先扫描，再点选屏幕上显示的 EE05")
        val services = CompletableFuture<Unit>()
        val results = LinkedBlockingQueue<Int>(8)
        val queue = LinkedBlockingQueue<ByteArray>(8)
        val probe = parser(queue)
        val callbacks = object : BluetoothGattCallback() {
            override fun onConnectionStateChange(gatt: BluetoothGatt, status: Int, state: Int) {
                if (status == BluetoothGatt.GATT_SUCCESS && state == BluetoothProfile.STATE_CONNECTED) {
                    if (!gatt.discoverServices()) services.completeExceptionally(IllegalStateException("无法读取 EE05 蓝牙服务"))
                } else if (state == BluetoothProfile.STATE_DISCONNECTED) {
                    services.completeExceptionally(IllegalStateException("EE05 蓝牙连接已断开"))
                    results.offer(-1)
                }
            }

            override fun onServicesDiscovered(gatt: BluetoothGatt, status: Int) {
                if (status == BluetoothGatt.GATT_SUCCESS) services.complete(Unit)
                else services.completeExceptionally(IllegalStateException("无法读取 EE05 蓝牙服务"))
            }

            @Suppress("OVERRIDE_DEPRECATION", "DEPRECATION")
            override fun onCharacteristicRead(gatt: BluetoothGatt, characteristic: BluetoothGattCharacteristic, status: Int) {
                if (Build.VERSION.SDK_INT < 33) results.offer(status)
            }
            override fun onCharacteristicRead(gatt: BluetoothGatt, characteristic: BluetoothGattCharacteristic, value: ByteArray, status: Int) {
                results.offer(status)
            }
            override fun onCharacteristicWrite(gatt: BluetoothGatt, characteristic: BluetoothGattCharacteristic, status: Int) {
                results.offer(status)
            }
            override fun onDescriptorWrite(gatt: BluetoothGatt, descriptor: BluetoothGattDescriptor, status: Int) {
                results.offer(status)
            }
            @Suppress("OVERRIDE_DEPRECATION", "DEPRECATION")
            override fun onCharacteristicChanged(gatt: BluetoothGatt, characteristic: BluetoothGattCharacteristic) {
                if (Build.VERSION.SDK_INT < 33) probe.receive(characteristic.value)
            }
            override fun onCharacteristicChanged(gatt: BluetoothGatt, characteristic: BluetoothGattCharacteristic, value: ByteArray) {
                probe.receive(value)
            }
        }
        val gatt = device.connectGatt(activity, false, callbacks, BluetoothDevice.TRANSPORT_LE)
            ?: error("无法连接 EE05 蓝牙")
        try {
            services.get(18, TimeUnit.SECONDS)
            val service = gatt.getService(SERVICE) ?: error("未找到 EE05 配网服务")
            val rx = service.getCharacteristic(RX) ?: error("未找到 EE05 蓝牙写入通道")
            val tx = service.getCharacteristic(TX) ?: error("未找到 EE05 蓝牙回执通道")
            val cccd = tx.getDescriptor(CCCD) ?: error("未找到 EE05 蓝牙通知配置")
            check(gatt.readCharacteristic(rx)) { "无法启动 EE05 蓝牙配对" }
            check(results.poll(55, TimeUnit.SECONDS) == BluetoothGatt.GATT_SUCCESS) {
                "蓝牙配对失败，请核对 EE05 屏幕上的配对码"
            }
            check(gatt.setCharacteristicNotification(tx, true) && writeDescriptor(gatt, cccd) &&
                results.poll(8, TimeUnit.SECONDS) == BluetoothGatt.GATT_SUCCESS) { "无法订阅 EE05 蓝牙回执" }
            fun send(value: ByteArray) {
                check(writeCharacteristic(gatt, rx, value) &&
                    results.poll(8, TimeUnit.SECONDS) == BluetoothGatt.GATT_SUCCESS) { "发送到 EE05 失败" }
            }
            send(byteArrayOf(0))
            return Link({ frame ->
                frame.asList().chunked(20).forEach { send(it.toByteArray()) }
            }, { gatt.close() }, queue)
        } catch (error: Exception) {
            gatt.close()
            throw error
        }
    }

    @Suppress("DEPRECATION")
    private fun writeCharacteristic(gatt: BluetoothGatt, rx: BluetoothGattCharacteristic, bytes: ByteArray): Boolean {
        if (Build.VERSION.SDK_INT >= 33)
            return gatt.writeCharacteristic(rx, bytes, BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT) == 0
        rx.writeType = BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT
        rx.value = bytes
        return gatt.writeCharacteristic(rx)
    }

    @Suppress("DEPRECATION")
    private fun writeDescriptor(gatt: BluetoothGatt, descriptor: BluetoothGattDescriptor): Boolean {
        val value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
        if (Build.VERSION.SDK_INT >= 33) return gatt.writeDescriptor(descriptor, value) == 0
        descriptor.value = value
        return gatt.writeDescriptor(descriptor)
    }

    private companion object {
        val SERVICE = UUID.fromString("467a40a0-bda9-4dda-95b2-f4a1bbcd1020")
        val RX = UUID.fromString("467a40a0-bda9-4dda-95b2-f4a1bbcd1011")
        val TX = UUID.fromString("467a40a0-bda9-4dda-95b2-f4a1bbcd1012")
        val CCCD = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb")
    }
}
