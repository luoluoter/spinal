package org.body.body_mobile

import android.util.Base64
import org.json.JSONObject
import java.net.URL
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.SSLContext
import javax.net.ssl.X509TrustManager
import javax.net.ssl.HttpsURLConnection

internal class WatcherSigner(endpoint: String, private val token: String) {
    private val url = URL(endpoint)
    private var ticket: String? = null

    init {
        require(url.protocol == "https" && url.host.isNotBlank() && url.userInfo == null &&
            url.path == "/v1/watcher/sign" && url.query == null && url.ref == null) {
            "请输入 HTTPS 签名服务完整地址，路径为 /v1/watcher/sign"
        }
        require(token.length >= 32 && token.none(Char::isWhitespace)) { "签名访问令牌格式错误" }
    }

    private fun connect(address: URL): HttpsURLConnection {
        val client = address.openConnection() as HttpsURLConnection
        configureRelayTls(client)
        client.instanceFollowRedirects = false
        client.connectTimeout = 8000
        client.readTimeout = 15000
        client.setRequestProperty("Authorization", "Bearer $token")
        return client
    }

    fun firmware(): ByteArray {
        val client = connect(URL(url, "/v1/watcher/firmware"))
        try {
            val status = client.responseCode
            check(status == 200) { "无法取得 Watcher 固件（HTTP $status）" }
            val length = client.contentLength
            check(length in 256..0xc00000) { "服务器固件大小无效" }
            val image = ByteArray(length)
            client.inputStream.use { stream ->
                var received = 0
                while (received < image.size) {
                    val n = stream.read(image, received, image.size - received)
                    check(n > 0) { "固件下载未完成" }
                    received += n
                }
            }
            val hash = MessageDigest.getInstance("SHA-256").digest(image)
                .joinToString("") { "%02x".format(it.toInt() and 0xff) }
            check(hash == client.getHeaderField("X-Firmware-SHA256")) { "下载的固件 SHA-256 不匹配" }
            return image
        } finally {
            client.disconnect()
        }
    }

    fun sign(request: String): ByteArray {
        val client = connect(url)
        try {
            client.requestMethod = "POST"
            client.doOutput = true
            client.setRequestProperty("Content-Type", "application/json")
            val body = JSONObject().put("request", request)
            ticket?.let { body.put("ticket", it) }
            client.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            val status = client.responseCode
            check(status == 200) { "签名服务拒绝请求（HTTP $status）" }
            val response = client.inputStream.use { stream ->
                val buffer = ByteArray(1025)
                var size = 0
                while (size < buffer.size) {
                    val n = stream.read(buffer, size, buffer.size - size)
                    if (n <= 0) break
                    size += n
                }
                check(size <= 1024) { "签名服务响应过大" }
                JSONObject(String(buffer, 0, size, Charsets.UTF_8))
            }
            ticket = response.getString("ticket")
            return Base64.decode(response.getString("signature"), Base64.DEFAULT)
        } finally {
            client.disconnect()
        }
    }

    companion object {
        internal fun configureRelayTls(connection: HttpsURLConnection) {
            val url = connection.url
            val port = if (url.port == -1) url.defaultPort else url.port
            if (BuildConfig.RELAY_PIN.isNotEmpty() && url.host == RELAY_HOST && port == RELAY_PORT) {
                connection.sslSocketFactory = relayTls.socketFactory
            }
        }

        val RELAY_HOST = BuildConfig.RELAY_HOST
        val RELAY_PORT = BuildConfig.RELAY_PORT
        private val relayCertificateSha256 =
            BuildConfig.RELAY_PIN
                .chunked(2).map { it.toInt(16).toByte() }.toByteArray()
        private val relayTls: SSLContext by lazy {
            val trust = object : X509TrustManager {
                override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()

                override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) {
                    throw CertificateException("Client certificates are not accepted")
                }

                override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
                    val leaf = chain.firstOrNull() ?: throw CertificateException("Missing relay certificate")
                    leaf.checkValidity()
                    val actual = MessageDigest.getInstance("SHA-256").digest(leaf.encoded)
                    if (!MessageDigest.isEqual(actual, relayCertificateSha256))
                        throw CertificateException("Watcher relay certificate does not match the app")
                }
            }
            SSLContext.getInstance("TLS").apply { init(null, arrayOf(trust), null) }
        }
    }
}

internal class WatcherSignerSettings(context: android.content.Context) {
    private val prefs = context.getSharedPreferences("watcher_signer", android.content.Context.MODE_PRIVATE)
    private val keys = java.security.KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
    private val alias = "body.watcher.signer"

    fun configured() = prefs.contains("credentials")

    fun save(endpoint: String, token: String) {
        WatcherSigner(endpoint, token)
        val key = keys.getKey(alias, null) ?: javax.crypto.KeyGenerator.getInstance("AES", "AndroidKeyStore").run {
            init(android.security.keystore.KeyGenParameterSpec.Builder(
                alias, android.security.keystore.KeyProperties.PURPOSE_ENCRYPT or
                    android.security.keystore.KeyProperties.PURPOSE_DECRYPT
            ).setBlockModes("GCM").setEncryptionPaddings("NoPadding").build())
            generateKey()
        }
        val cipher = javax.crypto.Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(javax.crypto.Cipher.ENCRYPT_MODE, key)
        val body = JSONObject().put("endpoint", endpoint).put("token", token).toString()
        val encrypted = cipher.iv + cipher.doFinal(body.toByteArray(Charsets.UTF_8))
        check(prefs.edit().putString("credentials", Base64.encodeToString(encrypted, Base64.NO_WRAP)).commit()) {
            "无法保存签名服务设置"
        }
    }

    fun open(): WatcherSigner {
        val saved = prefs.getString("credentials", null) ?: error("请先设置签名服务")
        val encrypted = Base64.decode(saved, Base64.DEFAULT)
        val key = keys.getKey(alias, null) ?: error("签名服务设置无法解密，请重新设置")
        val cipher = javax.crypto.Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(javax.crypto.Cipher.DECRYPT_MODE, key,
            javax.crypto.spec.GCMParameterSpec(128, encrypted.copyOfRange(0, 12)))
        val body = JSONObject(cipher.doFinal(encrypted, 12, encrypted.size - 12).toString(Charsets.UTF_8))
        return WatcherSigner(body.getString("endpoint"), body.getString("token"))
    }

    fun clear() {
        check(prefs.edit().remove("credentials").commit()) { "无法清除签名服务设置" }
        keys.deleteEntry(alias)
    }
}
