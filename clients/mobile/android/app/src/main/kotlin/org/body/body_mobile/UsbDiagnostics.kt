package org.body.body_mobile

import android.app.Activity
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import android.os.Build
import android.util.Base64
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicReference

class UsbDiagnostics(private val activity: Activity) {
    private val usb = activity.getSystemService(Context.USB_SERVICE) as UsbManager
    private val executor = Executors.newSingleThreadExecutor()
    private val action = "${activity.packageName}.USB_DIAGNOSTIC_PERMISSION"
    private var pending: Pair<UsbDevice, MethodChannel.Result>? = null
    private var busy = false
    private var watcherImage: ByteArray? = null
    private var watcherAutomatic = false
    private var watcherUpgrade: WatcherUsbUpgrade? = null
    @Volatile private var running = false
    @Volatile private var snapshot: Map<String, Any> = mapOf("connected" to false)
    private val queued = AtomicReference<BoardOperation?>(null)

    private data class BoardOperation(
        val call: MethodCall,
        val result: MethodChannel.Result,
    )

    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            if (intent.action != action) return
            val (device, result) = pending ?: return
            pending = null
            if (usb.hasPermission(device)) {
                val image = watcherImage.also { watcherImage = null }
                if (image == null && !watcherAutomatic) runProbe(device, result)
                else prepareWatcher(device, image, watcherAutomatic, result)
                watcherAutomatic = false
            } else {
                busy = false
                watcherImage = null
                watcherAutomatic = false
                result.error("permission", "USB 授权被拒绝或设备已断开", null)
            }
        }
    }

    init {
        val filter = IntentFilter(action)
        if (Build.VERSION.SDK_INT >= 33) {
            activity.registerReceiver(receiver, filter, Context.RECEIVER_NOT_EXPORTED)
        } else {
            @Suppress("DEPRECATION")
            activity.registerReceiver(receiver, filter)
        }
    }

    fun close() {
        activity.unregisterReceiver(receiver)
        pending?.second?.error("closed", "诊断页面已关闭", null)
        pending = null
        running = false
        watcherImage = null
        executor.execute { releaseWatcher() }
        executor.shutdown()
    }

    fun handle(call: MethodCall, result: MethodChannel.Result) {
        when (call.method) {
            "list" -> result.success(mapOf(
                "hostSupported" to activity.packageManager.hasSystemFeature(PackageManager.FEATURE_USB_HOST),
                "devices" to usb.deviceList.values.sortedBy { it.deviceName }.map { device ->
                    mapOf(
                        "id" to device.deviceName,
                        "name" to (device.productName ?: "USB 设备"),
                        "vid" to "%04X".format(device.vendorId),
                        "pid" to "%04X".format(device.productId),
                        "probeSupported" to supportsProbe(device),
                        "watcherUpgradeSupported" to WatcherUsbUpgrade.supports(device)
                    )
                }
            ))
            "snapshot" -> result.success(snapshot)
            "stop" -> {
                running = false
                pending?.second?.error("closed", "USB 会话已取消", null)
                if (pending != null) busy = false
                pending = null
                watcherImage = null
                watcherAutomatic = false
                executor.execute { releaseWatcher() }
                result.success(null)
            }
            "panelPlan", "panelShare", "panelInstall", "inkPlan", "inkInstall", "ownerStatus", "ownerAction", "checkPublisher", "elfList", "elfVersions", "elfStart", "elfStop", "elfRemove", "elfInstall", "ee05OfficialFirmware", "ee05FirmwareUpgrade", "pointerStartup", "touchTestStart", "touchTestEnd", "projectImage" -> {
                if (!running || snapshot["verified"] != true) {
                    result.error("offline", "器官尚未建立 Body 会话", null)
                } else if (!queued.compareAndSet(null, BoardOperation(call, result))) {
                    result.error("busy", "正在等待上一项 ELF 命令", null)
                }
            }
            "watcherSignerDefault" -> result.success(
                if (WatcherSigner.RELAY_HOST.isEmpty()) ""
                else "https://${WatcherSigner.RELAY_HOST}:${WatcherSigner.RELAY_PORT}/v1/watcher/sign"
            )
            "watcherSignerConfigured", "watcherSignerSave", "watcherSignerClear" -> {
                executor.execute {
                    val response = runCatching {
                        val settings = WatcherSignerSettings(activity)
                        when (call.method) {
                            "watcherSignerSave" -> settings.save(
                                call.argument<String>("endpoint") ?: error("缺少服务地址"),
                                call.argument<String>("token") ?: error("缺少访问令牌")
                            )
                            "watcherSignerClear" -> settings.clear()
                        }
                        settings.configured()
                    }
                    activity.runOnUiThread {
                        response.fold(result::success) { result.error("signer", it.message ?: "签名设置失败", null) }
                    }
                }
            }
            "watcherUpgradePrepare" -> {
                val device = usb.deviceList[call.argument<String>("id")]
                val image = call.argument<ByteArray>("image")
                val automatic = call.argument<Boolean>("automatic") == true
                if (busy || device == null || !WatcherUsbUpgrade.supports(device) || (!automatic && image == null)) {
                    result.error("watcher", "请断开其他会话，再连接 Watcher USB 数据口并选择固件", null)
                } else {
                    busy = true
                    if (usb.hasPermission(device)) {
                        prepareWatcher(device, image, automatic, result)
                    } else {
                        watcherImage = image
                        watcherAutomatic = automatic
                        pending = device to result
                        val callback = PendingIntent.getBroadcast(
                            activity, 0, Intent(action).setPackage(activity.packageName),
                            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
                        )
                        try {
                            usb.requestPermission(device, callback)
                        } catch (error: RuntimeException) {
                            pending = null
                            watcherImage = null
                            watcherAutomatic = false
                            busy = false
                            result.error("permission", "无法请求 USB 权限", null)
                        }
                    }
                }
            }
            "watcherUpgradeAdvance" -> {
                val text = call.argument<String>("signature")
                executor.execute {
                    completeWatcher(result) {
                        val signature = Base64.decode(text ?: error("请粘贴授权签名"), Base64.DEFAULT)
                        (watcherUpgrade ?: error("Watcher USB 会话已结束")).advance(signature)
                    }
                }
            }
            "probe" -> {
                val device = usb.deviceList[call.argument<String>("id")]
                if (busy) {
                    result.error("busy", "已有诊断正在进行", null)
                } else if (device == null || !supportsProbe(device)) {
                    result.error("unsupported", "当前仅探测已连接的 ESP USB Serial/JTAG", null)
                } else {
                    busy = true
                    if (usb.hasPermission(device)) {
                        runProbe(device, result)
                    } else {
                        pending = device to result
                        val callback = PendingIntent.getBroadcast(
                            activity, 0, Intent(action).setPackage(activity.packageName),
                            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
                        )
                        try {
                            usb.requestPermission(device, callback)
                        } catch (error: RuntimeException) {
                            pending = null
                            busy = false
                            result.error("permission", "无法请求 USB 权限", null)
                        }
                    }
                }
            }
            else -> result.notImplemented()
        }
    }

    private fun prepareWatcher(device: UsbDevice, image: ByteArray?, automatic: Boolean, result: MethodChannel.Result) {
        executor.execute {
            completeWatcher(result) {
                val signer = if (automatic) WatcherSignerSettings(activity).open() else null
                val candidate = if (signer != null) signer.firmware() else image ?: error("请选择固件")
                val connection = usb.openDevice(device) ?: error("无法打开 Watcher USB")
                val upgrade = try {
                    WatcherUsbUpgrade(device, connection,
                        { usb.deviceList[device.deviceName]?.deviceId == device.deviceId }, candidate)
                } catch (error: Exception) {
                    connection.close()
                    throw error
                }
                watcherUpgrade = upgrade
                var step = upgrade.prepare()
                if (signer != null) {
                    for (expected in listOf(2, 5, 6)) {
                        if (step["stage"] == 0) break
                        check(step["stage"] == expected) { "Watcher 授权阶段不匹配" }
                        val request = step["request"] as? String ?: error("缺少设备授权请求")
                        step = upgrade.advance(signer.sign(request))
                    }
                    check(step["stage"] == 0) { "Watcher 自动授权未完成" }
                }
                step
            }
        }
    }

    private fun completeWatcher(result: MethodChannel.Result, step: () -> Map<String, Any>) {
        val response = runCatching(step)
        val done = response.getOrNull()?.get("stage") == 0 || response.isFailure
        if (done) releaseWatcher()
        activity.runOnUiThread {
            if (done) busy = false
            response.fold(result::success) { result.error("watcher", it.message ?: "Watcher 升级失败", null) }
        }
    }

    private fun releaseWatcher() {
        val upgrade = watcherUpgrade ?: return
        watcherUpgrade = null
        upgrade.close()
        activity.runOnUiThread { busy = false }
    }

    private fun supportsProbe(device: UsbDevice): Boolean =
        device.vendorId == 0x303a && device.productId == 0x1001 &&
            (0 until device.interfaceCount).any {
                device.getInterface(it).interfaceClass == UsbConstants.USB_CLASS_CDC_DATA
            }

    private fun runProbe(device: UsbDevice, result: MethodChannel.Result) {
        running = true
        snapshot = mapOf("connected" to false)
        executor.execute {
            var replied = false
            try {
                withSession(device) { newSession, upgrade ->
                    var session = newSession()
                    try {
                    while (running && usb.deviceList[device.deviceName]?.deviceId == device.deviceId) {
                        session.tick(idle = true)
                        snapshot = session.snapshot()
                        if (!replied && session.ready()) {
                            replied = true
                            val verified = snapshot
                            activity.runOnUiThread { result.success(verified) }
                        }
                        queued.getAndSet(null)?.let { operation ->
                            val flashing = operation.call.method == "ee05FirmwareUpgrade"
                            val response = runCatching {
                                if (!flashing) return@runCatching perform(session, operation.call)
                                check(session.isEe05) { "只支持直连 EE05" }
                                val previous = session.snapshot()["firmware"] as? String
                                    ?: error("需要先核对当前固件")
                                val image = operation.call.argument<ByteArray>("image")
                                    ?: error("请选择固件")
                                val plan = operation.call.argument<Map<*, *>>("plan")
                                if (plan != null) {
                                    check(session.inkPlan(0, "") == plan) { "设备或固件已变化，请重新核对" }
                                }
                                upgrade(image, previous, plan != null)
                            }
                            if (flashing && session.isEe05 && running) {
                                session = newSession()
                                runCatching {
                                    while (running && !session.ready()) session.tick()
                                    if (session.ready()) session.refresh()
                                }
                            }
                            snapshot = session.snapshot()
                            activity.runOnUiThread {
                                response.fold(operation.result::success) {
                                    operation.result.error("elf", it.message ?: "ELF 操作失败", null)
                                }
                            }
                        }
                    }
                    } finally {
                        if (usb.deviceList[device.deviceName]?.deviceId == device.deviceId) {
                            runCatching { session.endTouchTest() }
                        }
                    }
                }
            } catch (error: Exception) {
                val message = error.message ?: "USB 诊断失败"
                snapshot = snapshot + mapOf("connected" to false, "error" to message)
                if (!replied) {
                    replied = true
                    activity.runOnUiThread { result.error("usb", message, null) }
                }
            } finally {
                running = false
                snapshot = snapshot + mapOf("connected" to false)
                val pendingOperation = queued.getAndSet(null)
                activity.runOnUiThread {
                    busy = false
                    if (!replied) result.error("closed", "USB 会话已结束", null)
                    pendingOperation?.result?.error("offline", "USB 会话已结束", null)
                }
            }
        }
    }

    private fun perform(session: Lcd147Session, call: MethodCall): Map<String, Any> {
        check(!session.isEe05 || call.method in setOf("inkPlan", "inkInstall", "ownerStatus", "ownerAction", "checkPublisher", "elfList", "elfVersions", "elfStart", "elfStop", "elfRemove", "elfInstall", "ee05OfficialFirmware")) {
            "当前操作仅支持 LCD147"
        }
        return when (call.method) {
            "ee05OfficialFirmware" -> {
                val op = call.argument<Int>("op") ?: error("缺少固件更新操作")
                require(op in 0..2)
                session.officialFirmware(op, call.argument<String>("version"))
            }
            "panelPlan" -> session.panelPlan(InkSigner.identity().public.encoded,
                requireNotNull(call.argument<ByteArray>("elf")))
            "panelShare", "panelInstall" -> session.commitPanel(requireNotNull(call.argument<Map<*, *>>("plan")),
                InkSigner.identity(), requireNotNull(call.argument<ByteArray>("elf")), call.method == "panelShare")
            "inkPlan" -> {
                val slot = requireNotNull(call.argument<Int>("slot"))
                val signer = if (slot == 0) "" else OwnerBundle.hex(OwnerBundle.hash(InkSigner.identity().public.encoded))
                session.inkPlan(slot, signer)
            }
            "inkInstall" -> session.installInk(requireNotNull(call.argument<Map<*, *>>("plan")),
                InkSigner.identity(), requireNotNull(call.argument<ByteArray>("elf")))
            "ownerStatus" -> session.ownerStatus()
            "ownerAction", "checkPublisher" -> {
                val action = requireNotNull(call.argument<Int>("action"))
                val slot = call.argument<Int>("app") ?: 0
                val key = call.argument<ByteArray>("key") ?: byteArrayOf()
                val elf = call.argument<ByteArray>("elf") ?: byteArrayOf()
                val manifest = call.argument<ByteArray>("manifest") ?: byteArrayOf()
                if (action == 1 || action == 4) {
                    OwnerBundle.verify(slot, key, elf, manifest, requireNotNull(call.argument<String>("id")),
                        requireNotNull(call.argument<Map<*, *>>("metadata")), requireNotNull(call.argument<ByteArray>("signature")))
                    if (call.method == "checkPublisher") return mapOf("fingerprint" to OwnerBundle.hex(OwnerBundle.hash(key)))
                }
                check(call.method == "ownerAction")
                session.ownerAction(action, requireNotNull(call.argument<Int>("boot")),
                    requireNotNull(call.argument<Int>("epoch")), requireNotNull(call.argument<String>("device")),
                    slot, key, elf, manifest)
            }
            "elfList" -> session.refresh()
            "elfVersions" -> session.applicationVersions()
            "pointerStartup" -> session.pointerStartup()
            "touchTestStart" -> session.startTouchTest()
            "projectImage" -> {
                val width = call.argument<Int>("sourceWidth")
                val height = call.argument<Int>("sourceHeight")
                val rotation = call.argument<Int>("rotation")
                val layout = if (call.argument<Boolean>("touchControl") == true &&
                    width != null && width > 0 && height != null && height > 0 && rotation != null
                ) {
                    LcdTouchLayout(width, height, rotation,
                        call.argument<Boolean>("portrait") == true, call.argument<Boolean>("fill") == true)
                } else null
                session.projectImage(call.argument<ByteArray>("jpeg") ?: error("缺少手机画面"), layout)
            }
            "touchTestEnd" -> {
                val state = session.endTouchTest()
                // Release host canvas ownership by ending the existing Body session.
                running = false
                state
            }
            "elfStart" -> {
                val app = call.argument<Int>("app") ?: error("请选择 ELF")
                check(session.descriptor?.slots?.any { it.id == app } == true) { "无效 ELF 槽位" }
                session.control(2, app)
            }
            "elfStop" -> session.control(3, 7)
            "elfRemove" -> {
                check(session.isEe05) { "当前仅 EE05 支持 USB 卸载" }
                val app = call.argument<Int>("app") ?: error("请选择要卸载的 App")
                session.uninstall(app)
            }
            "elfInstall" -> {
                val app = call.argument<Int>("app") ?: error("缺少 ELF 槽位")
                val elf = call.argument<ByteArray>("elf") ?: error("缺少 ELF")
                val manifest = call.argument<ByteArray>("manifest") ?: error("缺少签名清单")
                val model = requireNotNull(session.descriptor)
                check(call.argument<String>("kind") == model.kind &&
                    model.slots.any { it.id == app && it.installable } && elf.size in 52..model.maxBytes && manifest.size in 41..120) {
                    "ELF 或签名清单不符合当前器官的安装格式"
                }
                session.install(app, elf, manifest, requireNotNull(call.argument<Int>("boot")), requireNotNull(call.argument<Int>("generation")))
            }
            else -> error("未知 ELF 操作")
        }
    }

    private fun withSession(
        device: UsbDevice,
        run: (() -> Lcd147Session, (ByteArray, String, Boolean) -> Map<String, Any>) -> Unit,
    ) {
        val data = (0 until device.interfaceCount).map(device::getInterface)
            .first { it.interfaceClass == UsbConstants.USB_CLASS_CDC_DATA }
        val endpoints = (0 until data.endpointCount).map(data::getEndpoint)
            .filter { it.type == UsbConstants.USB_ENDPOINT_XFER_BULK }
        val input = endpoints.firstOrNull { it.direction == UsbConstants.USB_DIR_IN }
            ?: error("缺少 USB Bulk IN 端点")
        val output = endpoints.firstOrNull { it.direction == UsbConstants.USB_DIR_OUT }
            ?: error("缺少 USB Bulk OUT 端点")
        val connection = usb.openDevice(device) ?: error("无法打开 USB 设备")
        try {
            // Android may bind its CDC driver before the app obtains USB access.
            check(connection.claimInterface(data, true)) { "无法占用 ESP USB 串口接口" }
            try {
                val attached = { usb.deviceList[device.deviceName]?.deviceId == device.deviceId }
                run(
                    { Lcd147Session(connection, input, output, attached) { running } },
                    { image, previous, local ->
                        Ee05FirmwareUpgrade(activity, device, connection, input, output, attached)
                            .run(image, previous, local)
                    },
                )
            } finally {
                connection.releaseInterface(data)
            }
        } finally {
            connection.close()
        }
    }
}
