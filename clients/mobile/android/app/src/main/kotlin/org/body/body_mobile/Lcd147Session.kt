package org.body.body_mobile

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.Handler
import android.os.Looper
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbEndpoint
import android.os.SystemClock
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.SecureRandom
import kotlin.math.hypot

/** One USB reader handles Body events and the existing board-app request/reply protocol. */
internal class Lcd147Session(
    private val connection: UsbDeviceConnection,
    private val input: UsbEndpoint,
    private val output: UsbEndpoint,
    private val attached: () -> Boolean = { true },
    private val running: () -> Boolean,
) {
    private companion object {
        const val APP_REMOVE = 19
    }

    private val buffer = ByteArray(1024)
    private val random = SecureRandom()
    private val decoder = BodyProbe(ByteArray(17)).apply { onTouch = ::receiveTouch }
    private val ui = Handler(Looper.getMainLooper())
    private var touchLayout: LcdTouchLayout? = null
    private data class TouchDown(val x: Int, val y: Int, val time: Long, val layout: LcdTouchLayout)
    private var touchDown: TouchDown? = null

    private fun receiveTouch(x: Int, y: Int, phase: Int) {
        val layout = touchLayout ?: return
        val now = SystemClock.elapsedRealtime()
        if (phase == 0) {
            touchDown = layout.map(x, y, clamp = false)?.let { TouchDown(x, y, now, layout) }
        }
        if (phase != 2) return
        val down = touchDown ?: return
        touchDown = null
        if (down.layout != layout || now - down.time > 1800) return
        val from = layout.map(down.x, down.y, clamp = false) ?: return
        val to = layout.map(x, y, clamp = true) ?: return
        val swipe = hypot((x - down.x).toFloat(), (y - down.y).toFloat()) >= 7f
        val projection = ScreenProjectionService.current ?: return
        val duration = (now - down.time).coerceIn(120, 400)
        ui.post {
            if (running() && attached() && ScreenProjectionService.current === projection) {
                LcdTouchService.current?.send(layout, from, to, swipe, duration)
            }
        }
    }
    private val start = SystemClock.elapsedRealtime()
    private var nextProbe = 0L
    private var requestId = random.nextInt()
    private var previousTouchApp: Int? = null
    private var restoringTouch = false
    var status: Map<String, Any>? = null
        private set

    private var deviceDescriptor: OrganDescriptor? = null
    private var resolved = false
    val descriptor get() = deviceDescriptor ?: OrganDescriptor.legacy(decoder.board, status?.get("slotCount") == 4)

    private fun readDescriptor(board: String) {
        val query = ByteBuffer.allocate(5).order(ByteOrder.LITTLE_ENDIAN).put(0x3f).putInt(++requestId).array()
        decoder.descriptorReply = null
        send(query)
        val deadline = SystemClock.elapsedRealtime() + 650
        while (running() && attached() && SystemClock.elapsedRealtime() < deadline) {
            val size = connection.bulkTransfer(input, buffer, buffer.size, 90)
            if (size > 0) decoder.receive(buffer.copyOf(size))
            val reply = decoder.descriptorReply ?: continue
            if (!reply.copyOf(5).contentEquals(query)) continue
            deviceDescriptor = OrganDescriptor.decode(reply.copyOfRange(5, reply.size).toString(Charsets.UTF_8), board)
            break
        }
        resolved = true
    }

    fun tick(idle: Boolean = false) {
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
        val timeout = if (idle && previousTouchApp != null) 5 else 100
        val size = connection.bulkTransfer(input, buffer, buffer.size, timeout)
        if (size > 0) decoder.receive(buffer.copyOf(size))
        if (idle && !resolved && decoder.lastAckMs > 0) decoder.board?.let {
            if (OrganDescriptor.legacy(it) != null) readDescriptor(it)
        }
        check(now - decoder.lastAckMs < 3800) { "未收到 Body 心跳，USB 会话已结束" }
    }

    val isEe05: Boolean get() = decoder.board == "xiaoee05"

    fun ready() = decoder.lastAckMs > 0 && descriptor != null

    fun snapshot(): Map<String, Any> = decoder.report() + mapOf(
        "connected" to true,
        "verified" to ready(),
        "touchTest" to (previousTouchApp != null),
        "elf" to (status ?: emptyMap<String, Any>())
    ) + (descriptor?.let { mapOf("descriptor" to it.report()) } ?: emptyMap())

    fun refresh(): Map<String, Any> = exchange(0, if (isEe05) 0 else 7)

    fun uninstall(app: Int): Map<String, Any> {
        val current = refresh()
        check(current["canRemove"] == true) { "当前器官或固件不支持 USB 卸载" }
        check(app in (current["installed"] as List<*>)) { "目标 App 已不在安装清单中" }
        check(current["active"] != app) { "请先停止这个 App" }
        val removed = exchange(APP_REMOVE, app, current)
        check(removed["result"] == "applied") { "板端拒绝卸载：${removed["result"]}" }
        val verified = refresh()
        check(verified["boot"] == current["boot"] &&
            verified["generation"] == removed["generation"] &&
            app !in (verified["installed"] as List<*>)) { "设备状态已改变，请重读清单" }
        return verified
    }

    fun pointerStartup(): Map<String, Any> {
        val id = ++requestId
        val payload = ByteBuffer.allocate(15).order(ByteOrder.LITTLE_ENDIAN)
            .put(0x31).put(18).putInt(id).array()
        decoder.pointerStartup = null
        send(payload)
        val deadline = SystemClock.elapsedRealtime() + 450
        while (SystemClock.elapsedRealtime() < deadline) {
            tick()
            val reply = decoder.pointerStartup ?: continue
            val fields = ByteBuffer.wrap(reply).order(ByteOrder.LITTLE_ENDIAN)
            if (fields.getInt(2) != id) continue
            val stage = listOf("idle", "slot_read", "elf_init", "elf_relocate", "elf_reset", "ble", "ready")
                .getOrNull(reply[6].toInt()) ?: "unknown"
            val bleStage = listOf("ok", "disabled", "init", "name", "gatt_count", "gatt_add")
                .getOrNull(reply[11].toInt()) ?: "unknown"
            return mapOf("stage" to stage, "elfCode" to fields.getInt(7),
                "bleAllowed" to (reply[16] == 1.toByte())) +
                if (stage == "ble") mapOf("bleStage" to bleStage, "bleCode" to fields.getInt(12)) else emptyMap()
        }
        return mapOf("stage" to "unavailable")
    }

    fun control(op: Int, app: Int): Map<String, Any> {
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

    fun projectImage(jpeg: ByteArray, layout: LcdTouchLayout? = null): Map<String, Any> {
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
                    touchLayout = layout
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
        touchLayout = null
        touchDown = null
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

    fun applicationVersions(): Map<String, Any> {
        val list = refresh()
        val identified = readDetails(list, if (descriptor?.buildMatched == true) 9 else 20)
        return if (descriptor?.buildMatched == true && descriptor?.diagnostics?.contains("elf.releases") == true)
            readDetails(identified, 20) else identified
    }

    private fun readDetails(list: Map<String, Any>, op: Int): Map<String, Any> {
        val id = ++requestId
        val request = ByteBuffer.allocate(15).order(ByteOrder.LITTLE_ENDIAN)
            .put(0x31).put(op.toByte()).putInt(id)
        decoder.appDetails = null
        send(request.array())
        val deadline = SystemClock.elapsedRealtime() + 900
        while (running() && attached() && SystemClock.elapsedRealtime() < deadline) {
            tick()
            val reply = decoder.appDetails ?: continue
            val bytes = ByteBuffer.wrap(reply).order(ByteOrder.LITTLE_ENDIAN)
            if (reply[1].toInt() != op || bytes.getInt(2) != id ||
                bytes.getInt(6) != list["boot"]) continue
            if (op == 9) {
                val build = reply.copyOfRange(10, 42).joinToString("") { "%02x".format(it.toInt() and 255) }
                return (list + ("firmwareBuild" to build)).also { status = it }
            }
            check(bytes.getInt(10) == list["generation"]) { "应用列表正在变化，请刷新" }
            val releases = (14 until reply.size step 5).associate {
                (reply[it].toInt() and 255).toString() to Integer.toUnsignedLong(bytes.getInt(it + 1))
            }.filterValues { it != 0L }
            return (list + ("releases" to releases)).also { status = it }
        }
        return list
    }

    // A local drawing may replace only TIME_STOP_APP on an already trusted board.
    fun panelPlan(key: ByteArray, elf: ByteArray): Map<String, Any> {
        val profile = descriptor
        check(decoder.board == "xiao147" && profile?.board == "xiao147" &&
            profile.slots.any { it.id == 7 && it.installable && it.key == "time_stop" }) {
            "请连接支持时停槽的 LCD147"
        }
        require(elf.size in 88..4096)
        val state = applicationVersions()
        check(state["version"] == 8 && state["firmwareBuild"] is String && state["releases"] is Map<*, *>) {
            "需要支持槽位版本读取的 LCD147 固件"
        }
        check(state["active"] == 0) { "请先停止当前应用" }
        val release = (state["releases"] as Map<*, *>)["7"] as? Long ?: 0L
        check((7 in (state["installed"] as List<*>)) == (release > 0L)) { "槽位信息不一致，请刷新" }
        val id = ++requestId
        decoder.appDetails = null
        val request = ByteBuffer.allocate(15).order(ByteOrder.LITTLE_ENDIAN)
            .put(0x31).put(11).putInt(id).put(14, 0xfe.toByte())
        send(request.array())
        val deadline = SystemClock.elapsedRealtime() + 1800
        while (running() && attached() && SystemClock.elapsedRealtime() < deadline) {
            tick()
            val reply = decoder.appDetails ?: continue
            val b = ByteBuffer.wrap(reply).order(ByteOrder.LITTLE_ENDIAN)
            if (reply.size != 47 || reply[1].toInt() != 11 || b.getInt(2) != id) continue
            return mapOf("board" to "xiao147", "slot" to 7, "release" to release,
                "device" to OwnerBundle.hex(reply.copyOfRange(6, 12)),
                "boot" to state.getValue("boot"), "generation" to state.getValue("generation"),
                "build" to state.getValue("firmwareBuild"), "epoch" to b.getShort(12).toInt(),
                "trusted" to reply.copyOfRange(14, 46).contentEquals(OwnerBundle.hash(key)),
                "publisher" to OwnerBundle.hex(key), "digest" to OwnerBundle.hex(OwnerBundle.hash(elf)))
        }
        error("无法确认 LCD147 授权，未写入")
    }

    fun commitPanel(plan: Map<*, *>, keys: java.security.KeyPair, elf: ByteArray, share: Boolean): Map<String, Any> {
        val fresh = panelPlan(keys.public.encoded, elf)
        val release = PanelPackage.nextRelease(plan, fresh, share)
        if (share) return mapOf("package" to PanelPackage.share(keys, fresh["build"] as String, release, elf) {
            android.util.Base64.encodeToString(it, android.util.Base64.NO_WRAP)
        })
        val manifest = PanelPackage.manifest(keys, 7, release, elf)
        install(7, elf, manifest, fresh["boot"] as Int, fresh["generation"] as Int)
        val result = applicationVersions()
        check(result["boot"] == fresh["boot"] && (result["releases"] as? Map<*, *>)?.get("7") == release) {
            "未确认安装，请重新读取槽位"
        }
        return result
    }

    fun inkPlan(slot: Int, fingerprint: String): Map<String, Any> {
        check(isEe05) { "需要 EE05 USB 连接" }
        if (slot == 0) {
            val state = refresh()
            decoder.ee05Status = null
            send(byteArrayOf(9))
            val deadline = SystemClock.elapsedRealtime() + 2000
            while (decoder.ee05Status == null && SystemClock.elapsedRealtime() < deadline && attached() && running()) tick()
            val info = decoder.ee05Status ?: error("无法确认 EE05 连接模式")
            check(info[6].toInt() == 0) { "请在 EE05 设置中切到 USB 模式再写本地固件" }
            val version = decoder.report()["firmware"] as? String ?: error("固件版本未知")
            check(InkVersion.canLink(version)) { "当前基座 $version 不支持本地实验。请先返回 0.5.30–0.5.36 正式版或 ${InkVersion.SOURCE_BASE}" }
            return mapOf("boot" to state.getValue("boot"), "generation" to state.getValue("generation"),
                "slot" to slot, "version" to version, "device" to OwnerBundle.hex(info.copyOfRange(15, 21)))
        }
        require(slot == 34 || slot == 37)
        val state = ownerStatus()
        check(state["active"] == 0) { "请先在 EE05 停止运行中的应用" }
        val versions = applicationVersions()
        check(state["boot"] == versions["boot"] && state["generation"] == versions["generation"]) {
            "应用状态已变化，请重试"
        }
        val releases = versions["releases"] as? Map<*, *> ?: error("无法读取槽位版本")
        val release = releases[slot.toString()] as? Long ?: 0L
        val policy = when {
            state["owned"] != true -> {
                check(state["fingerprint"] == "0".repeat(64)) { "存在旧发布者授权，不能自动改为手机认主" }
                "bind"
            }
            state["fingerprint"] == fingerprint -> "owner"
            else -> "guest"
        }
        return mapOf("boot" to state.getValue("boot"), "generation" to state.getValue("generation"),
            "epoch" to state.getValue("epoch"), "device" to state.getValue("device"), "slot" to slot,
            "release" to release, "policy" to policy, "signer" to fingerprint)
    }

    fun installInk(plan: Map<*, *>, keys: java.security.KeyPair, elf: ByteArray): Map<String, Any> {
        val slot = plan["slot"] as Int
        val key = keys.public.encoded
        val fresh = inkPlan(slot, OwnerBundle.hex(OwnerBundle.hash(key)))
        // Flutter's StandardMessageCodec may narrow a small Long to Int.
        check(fresh.all { (k, v) -> if (v is Number) (plan[k] as? Number)?.toLong() == v.toLong()
                                    else plan[k] == v }) { "设备、归属或槽位已变化，请重新核对" }
        val old = fresh["release"] as Long
        val release = if (old == 0L) java.text.SimpleDateFormat("yyyyMMdd00", java.util.Locale.US)
            .format(java.util.Date()).toLong() else old + 1
        val manifest = PanelPackage.manifest(keys, slot, release, elf)
        val boot = fresh["boot"] as Int
        val device = fresh["device"] as String
        var epoch = fresh["epoch"] as Int
        if (fresh["policy"] == "bind") {
            val bound = ownerAction(1, boot, epoch, device, slot, key, elf, manifest)
            epoch = bound["epoch"] as Int
        }
        ownerAction(4, boot, epoch, device, slot, key, elf, manifest)
        val result = applicationVersions()
        check(result["boot"] == boot && (result["releases"] as? Map<*, *>)?.get(slot.toString()) == release) {
            "已提交，未能核实槽位版本，请重新读取"
        }
        return result
    }

    fun ownerStatus(): Map<String, Any> {
        check(isEe05)
        val state = refresh()
        val id = ++requestId
        decoder.appDetails = null
        send(ByteBuffer.allocate(15).order(ByteOrder.LITTLE_ENDIAN)
            .put(0x31).put(21).putInt(id).array())
        val deadline = SystemClock.elapsedRealtime() + 1800
        while (running() && attached() && SystemClock.elapsedRealtime() < deadline) {
            tick()
            val reply = decoder.appDetails ?: continue
            val b = ByteBuffer.wrap(reply).order(ByteOrder.LITTLE_ENDIAN)
            if (reply.size != 55 || b.getInt(2) != id || reply[1].toInt() != 21) continue
            check(b.getInt(6) == state["boot"] && b.getInt(10) == state["generation"]) { "设备已变化，请重试" }
            return state + mapOf("owned" to (reply[54].toInt() == 1),
                "device" to OwnerBundle.hex(reply.copyOfRange(14, 20)),
                "epoch" to (b.getShort(20).toInt() and 65535),
                "fingerprint" to OwnerBundle.hex(reply.copyOfRange(22, 54)))
        }
        error("未收到认主状态，请检查连接和 EE05 固件版本")
    }

    fun ownerAction(action: Int, expectedBoot: Int, epoch: Int, device: String,
                    slot: Int, key: ByteArray, elf: ByteArray, manifest: ByteArray): Map<String, Any> {
        val state = ownerStatus()
        check(state["boot"] == expectedBoot && state["epoch"] == epoch && state["device"] == device) {
            "设备或归属已变化，请重新选择"
        }
        check(state["active"] == 0) { "请先停止运行中的应用" }
        val data = when (action) {
            1 -> byteArrayOf(slot.toByte()) + key + manifest
            2, 3 -> byteArrayOf()
            4 -> {
                check(state["owned"] == true) { "请先认主" }
                if (state["fingerprint"] == OwnerBundle.hex(OwnerBundle.hash(key)))
                    return install(slot, elf, manifest, expectedBoot)
                key + manifest
            }
            else -> error("未知操作")
        }
        val code = if (action == 4) slot else action
        check(exchange(22, code, state, data)["result"] == "applied") { "设备未接受请求，请检查归属或稍后再试" }
        val deadline = SystemClock.elapsedRealtime() + 62000
        while (running() && attached() && SystemClock.elapsedRealtime() < deadline) {
            repeat(3) { tick() }
            val response = exchange(23, code, state, data)
            when (response["result"]) {
                "locked" -> continue
                "applied" -> {
                    if (action == 3) return mapOf("resetPending" to true)
                    if (action == 4) return writeStarted(slot, elf, state)
                    val updated = ownerStatus()
                    check(updated["boot"] == expectedBoot && updated["device"] == device &&
                        updated["epoch"] == epoch + 1 && updated["owned"] == (action == 1) &&
                        (action != 1 || updated["fingerprint"] == OwnerBundle.hex(OwnerBundle.hash(key)))) {
                        "未能核实设备归属，请重新读取"
                    }
                    return updated
                }
                "older_release" -> error("已有同版或更新版本")
                "stale" -> error("已取消或超时，请重新发起")
                else -> error("操作未完成，请重新读取设备状态")
            }
        }
        error("等待设备确认超时，请重新连接")
    }

    fun officialFirmware(operation: Int, version: String? = null): Map<String, Any> {
        check(isEe05) { "只支持 EE05" }
        val id = ++requestId
        val request = ByteBuffer.allocate(if (operation == 2) 38 else 6)
            .order(ByteOrder.LITTLE_ENDIAN).put(0x3c).put(operation.toByte()).putInt(id)
        if (operation == 2) {
            val target = requireNotNull(version)
            require(target.length in 1..32 && target.all { it.code in 32..126 })
            request.put(target.toByteArray(Charsets.US_ASCII))
        }
        decoder.ee05UsbUpdate = null
        send(request.array())
        val deadline = SystemClock.elapsedRealtime() + 2200
        while (running() && attached() && SystemClock.elapsedRealtime() < deadline) {
            tick()
            val reply = decoder.ee05UsbUpdate ?: continue
            if (reply[1].toInt() != operation ||
                ByteBuffer.wrap(reply).order(ByteOrder.LITTLE_ENDIAN).getInt(5) != id) continue
            fun text(start: Int) = reply.copyOfRange(start, start + 32)
                .takeWhile { it != 0.toByte() }.toByteArray().toString(Charsets.US_ASCII)
            return mapOf(
                "accepted" to (reply[2].toInt() == 1),
                "stage" to (listOf("ready", "checking", "current", "available", "downloading",
                    "verifying", "restarting", "offline", "failed", "busy", "confirmed", "trial",
                    "rolled_back").getOrNull(reply[3].toInt()) ?: "failed"),
                "percent" to (reply[4].toInt() and 255),
                "transfer" to (reply.getOrNull(79)?.toInt() ?: 0),
                "received" to (if (reply.size == 88) ByteBuffer.wrap(reply).order(ByteOrder.LITTLE_ENDIAN).getInt(80) else 0),
                "total" to (if (reply.size == 88) ByteBuffer.wrap(reply).order(ByteOrder.LITTLE_ENDIAN).getInt(84) else 0),
                "hardware" to reply.copyOfRange(9, 15).joinToString("") { "%02x".format(it.toInt() and 255) },
                "version" to text(15), "running" to text(47),
            )
        }
        error("当前固件或连接模式未响应官方更新")
    }

    fun install(app: Int, elf: ByteArray, manifest: ByteArray, expectedBoot: Int? = null, expectedGeneration: Int? = null): Map<String, Any> {
        val current = refresh()
        check(expectedGeneration == null || current["generation"] == expectedGeneration) { "槽位已变化，请重新确认" }
        check(expectedBoot == null || current["boot"] == expectedBoot) { "器官会话已改变，请重新选择应用" }
        check(isEe05 || current["active"] != app) { "请先停止正在运行的应用" }
        check((current["version"] as Int) >= 3) { "当前固件不支持签名 ELF" }
        val begin = exchange(4, app, current, manifest, 20_000)["result"]
        if (begin == "already_installed") return refresh() + ("alreadyInstalled" to true)
        check(begin == "applied") {
            when (begin) {
                "older_release" -> "设备已有同版或更新的应用，请刷新目录"
                "bad_signature" -> "应用签名不受器官信任"
                "busy" -> if (current["active"] == app) "请先停止正在运行的应用" else "器官正忙，请稍后重试"
                "stale" -> "器官状态已改变，请重新选择应用"
                else -> "板端未能开始安装"
            }
        }
        return writeStarted(app, elf, current)
    }

    private fun writeStarted(app: Int, elf: ByteArray, current: Map<String, Any>): Map<String, Any> {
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
            val verified = refresh()
            check(verified["boot"] == current["boot"] && verified["generation"] == reply["generation"] &&
                app in (verified["installed"] as List<*>)) { "请重新读取器官上的应用清单" }
            return verified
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
            val model = deviceDescriptor ?: requireNotNull(OrganDescriptor.legacy(decoder.board, reply.size == 20))
            val installed = model.installed(version, flags, reply.getOrNull(19)?.toInt() ?: 0)
            val state = mapOf(
                "result" to (listOf("applied", "busy", "stale", "unsupported", "denied", "failed", "locked",
                    "already_installed", "older_release", "bad_signature")
                    .getOrNull(reply[6].toInt()) ?: "failed"),
                "boot" to bytes.getInt(7),
                "generation" to bytes.getInt(11),
                "active" to (reply[15].toInt() and 255),
                "count" to (reply[17].toInt() and 255),
                "version" to version,
                "installed" to installed,
                "slotCount" to if (isEe05) (if (version == 7 && reply.size == 20) 4 else 3) else 0,
                "canRemove" to (isEe05 && version == 7 && flags and 4 != 0),
                "locked" to (flags and 2 != 0)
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
