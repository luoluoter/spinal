package org.body.body_mobile

import android.app.Activity
import android.util.Base64
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import org.json.JSONObject
import java.net.URL
import java.security.KeyFactory
import java.security.MessageDigest
import java.security.Signature
import java.security.spec.X509EncodedKeySpec
import javax.net.ssl.HttpsURLConnection

internal class OfficialApps(private val activity: Activity) {
    fun handle(call: MethodCall, result: MethodChannel.Result) {
        if (call.method == "targets") {
            result.success(sources.keys.toList())
            return
        }
        if (call.method !in setOf("list", "download")) {
            result.notImplemented()
            return
        }
        Thread {
            val response = runCatching<Any> {
                val kind = call.argument<String>("kind") ?: error("缺少器官类型")
                val source = sources[kind] ?: error("当前器官暂无官方应用")
                val entries = list(kind, source)
                if (call.method == "list") entries.map { entry ->
                    entry.keys().asSequence().associateWith { entry.get(it) }
                } else {
                    val entry = entries.singleOrNull {
                        it.getString("id") == call.argument<String>("id") &&
                            it.getLong("release") == call.argument<Number>("release")?.toLong() &&
                            it.getString("package_sha256") == call.argument<String>("sha256")
                    } ?: error("应用发布已改变，请重新打开目录")
                    val bytes = read(source.directory + entry.getString("id") + ".spinalapp")
                    check(sha256(bytes) == entry.getString("package_sha256")) { "应用包校验失败" }
                    bytes
                }
            }
            activity.runOnUiThread {
                response.fold(result::success) {
                    result.error("official_apps", it.message ?: "无法读取官方应用", null)
                }
            }
        }.start()
    }

    private fun list(kind: String, source: Source): List<JSONObject> {
        val index = JSONObject(read(source.directory + "index.json").toString(Charsets.UTF_8))
        val publisher = index.getString("publisher")
        val key = Base64.decode(publisher, Base64.DEFAULT)
        check(sha256(key) == source.publisherHash) { "官方应用发布者不匹配" }
        val format = index.getString("format")
        val items = index.getJSONArray("items")
        check(format == "spinal-app-index-v1" && items.length() <= 64) { "官方应用目录格式错误" }
        val entries = (0 until items.length()).map { items.getJSONObject(it) }
        val encoded = entries.joinToString(",", "[", "]") { item ->
            check(item.keys().asSequence().toSet() == fields.toSet()) { "官方应用目录项目格式错误" }
            fields.joinToString(",", "{", "}") { field ->
                val value = if (field == "release") {
                    val release = item.get(field)
                    check((release is Int || release is Long) && (release as Number).toLong() in 1..0xffffffffL)
                    release.toString()
                } else {
                    val value = item.get(field)
                    check(value is String && value.length in 1..360)
                    quote(value)
                }
                "\"$field\":$value"
            }
        }
        val message = "{\"format\":${quote(format)},\"items\":$encoded,\"publisher\":${quote(publisher)}}"
        val verifier = Signature.getInstance("SHA256withECDSA")
        verifier.initVerify(KeyFactory.getInstance("EC").generatePublic(X509EncodedKeySpec(key)))
        verifier.update(message.toByteArray(Charsets.UTF_8))
        check(verifier.verify(Base64.decode(index.getString("signature"), Base64.DEFAULT))) { "官方应用目录验签失败" }
        check(entries.map { it.getString("id") }.toSet().size == entries.size) { "官方应用目录有重复项目" }
        return entries.filter {
            it.getString("kind") == kind &&
                identifier.matches(it.getString("id")) && digest.matches(it.getString("package_sha256"))
        }
    }

    // The publisher uses compact UTF-8 JSON with sorted fields and unescaped Unicode.
    private fun quote(value: String): String {
        check(value.none { it < ' ' }) { "应用目录文字格式错误" }
        return "\"" + value.replace("\\", "\\\\").replace("\"", "\\\"") + "\""
    }

    private fun read(path: String): ByteArray {
        check(WatcherSigner.RELAY_HOST.isNotEmpty()) { "此构建未配置应用目录中继" }
        val url = URL("https", WatcherSigner.RELAY_HOST, WatcherSigner.RELAY_PORT, "/v1/board-apps/$path")
        val connection = url.openConnection() as HttpsURLConnection
        try {
            WatcherSigner.configureRelayTls(connection)
            connection.instanceFollowRedirects = false
            connection.connectTimeout = 8000
            connection.readTimeout = 12000
            check(connection.responseCode == 200) { "暂时无法获取官方应用，请稍后重试" }
            val size = connection.contentLength
            check(size in 1..128 * 1024) { "官方应用响应大小无效" }
            val bytes = ByteArray(size)
            java.io.DataInputStream(connection.inputStream).use { it.readFully(bytes) }
            return bytes
        } finally {
            connection.disconnect()
        }
    }

    private fun sha256(value: ByteArray) = MessageDigest.getInstance("SHA-256").digest(value)
        .joinToString("") { "%02x".format(it.toInt() and 255) }

    private data class Source(val directory: String, val publisherHash: String)

    companion object {
        private val fields = listOf("app", "description", "firmware", "id", "kind", "name", "package_sha256", "release")
        private val identifier = Regex("[a-z0-9][a-z0-9-]{0,63}")
        private val digest = Regex("[a-f0-9]{64}")
        private val sources = mapOf(
            "ee05" to Source("ee05/", BuildConfig.EE05_PUBLISHER),
            "lcd147" to Source("", BuildConfig.LCD147_PUBLISHER),
        ).filterValues { it.publisherHash.isNotEmpty() && BuildConfig.RELAY_HOST.isNotEmpty() }
    }
}
