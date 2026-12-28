package org.body.body_mobile

import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.KeyFactory
import java.security.MessageDigest
import java.security.Signature
import java.security.spec.X509EncodedKeySpec

/** Verify both the published metadata and the slot-specific manifest before requesting consent. */
internal object OwnerBundle {
    fun hash(value: ByteArray) = MessageDigest.getInstance("SHA-256").digest(value)
    fun hex(value: ByteArray) = value.joinToString("") { "%02x".format(it.toInt() and 255) }

    private fun quote(s: String): String {
        require(s.length in 1..180 && s.none { it < ' ' }) { "分享包文字格式错误" }
        return "\"" + s.replace("\\", "\\\\").replace("\"", "\\\"") + "\""
    }

    fun verify(slot: Int, key: ByteArray, elf: ByteArray, manifest: ByteArray,
               id: String, metadata: Map<*, *>, signature: ByteArray) {
        require(key.size == 91 && slot in 34..37 && elf.size in 52..4096 && manifest.size in 41..120)
        require(id.matches(Regex("[a-z0-9][a-z0-9-]{0,63}")))
        require(metadata["kind"] == "ee05" && metadata["app"] ==
            listOf("calendar", "wallpaper", "reader", "today")[slot - 34])
        val fields = listOf("app", "description", "firmware", "kind", "name", "release")
        require(metadata.keys == fields.toSet())
        val bytes = ByteBuffer.wrap(manifest).order(ByteOrder.LITTLE_ENDIAN)
        val release = Integer.toUnsignedLong(bytes.getInt(4))
        require(bytes.getInt(0) == elf.size && release > 0 && metadata["release"].toString() == release.toString())
        val digest = hash(elf)
        require(digest.contentEquals(manifest.copyOfRange(8, 40))) { "应用内容与签名摘要不符" }
        val publicKey = KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(key))
        fun checkSignature(data: ByteArray, sig: ByteArray) {
            val verifier = Signature.getInstance("SHA256withECDSA")
            verifier.initVerify(publicKey)
            verifier.update(data)
            require(verifier.verify(sig)) { "分享包签名无效" }
        }
        checkSignature("BODY-APP-HID-SLOT-V1".toByteArray() + slot.toByte() + manifest.copyOf(40),
            manifest.copyOfRange(40, manifest.size))
        val meta = fields.joinToString(",", "{", "}") {
            quote(it) + ":" + if (it == "release") release.toString() else quote(metadata[it] as String)
        }
        val envelope = """{"elf_sha256":"${hex(digest)}","format":"spinal-app-v1","id":"$id","manifest_sha256":"${hex(hash(manifest))}","metadata":$meta}"""
        checkSignature(envelope.toByteArray(), signature)
    }
}
