package org.body.body_mobile

import org.json.JSONObject

internal data class OrganSlot(val id: Int, val key: String, val name: String, val installable: Boolean = true)

internal data class OrganDescriptor(
    val board: String, val name: String, val kind: String, val diagnostics: List<String>,
    val maxBytes: Int, val statusFormat: String, val maskBase: Int, val slots: List<OrganSlot>,
    val source: String = "legacy",
) {
    fun installed(version: Int, flags: Int, extension: Int): List<Int> = when {
        statusFormat == "mask-v7" && version == 7 ->
            slots.filter {
                val index = it.id - maskBase
                if (index == 5) extension and 1 != 0 else flags shr 3 and (1 shl index) != 0
            }.map { it.id }
        statusFormat == "lcd147-flags" && version in setOf(3, 4, 5, 6, 8) -> buildList {
            if (version >= 4 && flags and 32 != 0) add(1)
            if (version >= 4 && flags and 64 != 0) add(2)
            if (flags and 8 != 0) add(3)
            if (flags and 16 != 0) add(4)
            if (version >= 6 && flags and 128 != 0) add(5)
            if (version == 8 && extension and 1 != 0) add(7)
        }
        else -> emptyList()
    }

    val buildMatched get() = statusFormat == "lcd147-flags"

    fun report() = mapOf(
        "storage" to "independent",
        "compatibility" to if (buildMatched) "build" else "version",
        "features" to when (board) {
            "xiaoee05" -> listOf("firmware.usb", "ink", "owner.buttons")
            "xiao147" -> listOf("canvas.project", "panel.rgb565")
            else -> emptyList()
        },
        "name" to name, "kind" to kind, "source" to source, "diagnostics" to diagnostics,
        "maxBytes" to maxBytes,
        "slots" to slots.map { mapOf("id" to it.id, "key" to it.key, "name" to it.name, "installable" to it.installable) },
    )

    companion object {
        fun legacy(board: String?, fourthEe05Slot: Boolean = false): OrganDescriptor? = when (board) {
            "xiao147" -> OrganDescriptor(board, "LCD147", "lcd147",
                listOf("imu", "battery", "sound", "touch", "button", "canvas.input-test"),
                8192, "lcd147-flags", 0, listOf(
                    OrganSlot(1, "spectrum", "声谱"), OrganSlot(2, "canvas", "RGB565 画布", false),
                    OrganSlot(3, "pointer", "触摸鼠标"), OrganSlot(4, "touch_trigger", "触摸触发器"),
                    OrganSlot(5, "camera_preview", "图传预览"), OrganSlot(6, "hwcheck", "硬件自检", false),
                    OrganSlot(7, "time_stop", "时停"),
                ))
            "xiaoee05" -> OrganDescriptor(board, "EE05", "ee05", listOf("display.refresh"),
                4096, "mask-v7", 32,
                buildList {
                    add(OrganSlot(34, "calendar", "月历"))
                    add(OrganSlot(35, "wallpaper", "壁纸"))
                    add(OrganSlot(36, "reader", "电子书"))
                    if (fourthEe05Slot) add(OrganSlot(37, "today", "今日大字日历"))
                })
            else -> null
        }

        fun decode(json: String, board: String): OrganDescriptor {
            val doc = JSONObject(json)
            require(doc.getInt("schema") == 1 && doc.getString("board") == board)
            val elf = doc.getJSONObject("elf")
            require(elf.getInt("version") == 1)
            val limit = elf.getInt("max_bytes").also { require(it in 52..131072) }
            val format = elf.getString("status_format").also { require(it in setOf("mask-v7", "lcd147-flags")) }
            val base = elf.getInt("mask_base").also { require(it in 0..255) }
            val rawSlots = elf.getJSONArray("slots").also { require(it.length() <= 32) }
            val slots = (0 until rawSlots.length()).map {
                val slot = rawSlots.getJSONObject(it)
                val id = slot.getInt("id").also { id ->
                    require(id in 1..255 && (format != "mask-v7" || id - base in 0..5))
                }
                OrganSlot(id, slot.getString("key"), slot.getString("name"), slot.getBoolean("installable"))
            }
            require(slots.map { it.id }.distinct().size == slots.size)
            require(slots.map { it.key }.distinct().size == slots.size)
            val diagnostics = doc.getJSONArray("diagnostics")
            // An attached peripheral may narrow, never expand, the trusted USB driver.
            val driver = requireNotNull(legacy(board, true))
            require(driver.kind == doc.getString("package_kind") && driver.statusFormat == format &&
                driver.maskBase == base && limit <= driver.maxBytes)
            val checkedSlots = slots.map { s ->
                val expected = requireNotNull(driver.slots.find { it.id == s.id })
                require(!s.installable || expected.installable)
                // Older LCD147 descriptors named the resident program in this read-only slot.
                // Keep the local ABI key and never authorize USB installs for it.
                if (board == "xiao147" && s.id == 2) {
                    require(driver.slots.none { it.id != s.id && it.key == s.key })
                    expected
                } else {
                    require(s.key == expected.key)
                    s
                }
            }
            return OrganDescriptor(board, doc.getString("name"), doc.getString("package_kind"),
                (0 until diagnostics.length()).map(diagnostics::getString), limit, format, base, checkedSlots, "device")
        }
    }
}
