package org.body.body_mobile

import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.KeyPair
import java.security.Signature

internal object PanelPackage {
    fun nextRelease(plan: Map<*, *>, fresh: Map<String, Any>, share: Boolean): Long {
        // Flutter may narrow a small Long to Int. Reject non-integral channel types.
        check(fresh["board"] == "xiao147" && fresh["slot"] == 7 &&
            (share || fresh["trusted"] == true) && fresh.all { (k, v) ->
                val old = plan[k]
                if (v is Number) (old is Int || old is Long) && (old as Number).toLong() == v.toLong()
                else old == v
            }) { "目标、授权或画稿已变化，请重新核对" }
        val old = fresh.getValue("release") as Long
        check(old in 0L until 0xffffffffL) { "槽位版本已达上限" }
        return old + 1
    }

    // Matches app_library.share_message. All interpolated strings are validated hex.
    fun share(keys: KeyPair, build: String, release: Long, elf: ByteArray,
              encode: (ByteArray) -> String): String {
        require(build.matches(Regex("[a-f0-9]{64}")))
        val manifest = manifest(keys, 7, release, elf)
        val digest = OwnerBundle.hex(OwnerBundle.hash(elf))
        val id = "panel-" + digest.take(16) + "-" + build.take(12) + "-" + release
        val metadata = """{"app":"time_stop","description":"320x172 RGB565","firmware":"$build","kind":"lcd147","name":"LCD147 Panel","release":$release}"""
        val common = """"format":"spinal-app-v1","id":"$id""""
        val hash = OwnerBundle.hex(OwnerBundle.hash(manifest))
        val envelope = """{"elf_sha256":"$digest",$common,"manifest_sha256":"$hash","metadata":$metadata}"""
        val signature = Signature.getInstance("SHA256withECDSA").apply {
            initSign(keys.private)
            update(envelope.toByteArray())
        }.sign()
        return """{$common,"metadata":$metadata,"publisher":"${encode(keys.public.encoded)}","elf":"${encode(elf)}","manifest":"${encode(manifest)}","signature":"${encode(signature)}"}"""
    }

    fun manifest(keys: KeyPair, slot: Int, release: Long, elf: ByteArray): ByteArray {
        require(slot in setOf(7, 34, 37) && release in 1..0xffffffffL && elf.size in 88..4096)
        val header = ByteBuffer.allocate(40).order(ByteOrder.LITTLE_ENDIAN)
            .putInt(elf.size).putInt(release.toInt()).put(OwnerBundle.hash(elf)).array()
        val signature = Signature.getInstance("SHA256withECDSA").apply {
            initSign(keys.private)
            update("BODY-APP-HID-SLOT-V1".toByteArray())
            update(slot.toByte())
            update(header)
        }.sign()
        return header + signature
    }
}
