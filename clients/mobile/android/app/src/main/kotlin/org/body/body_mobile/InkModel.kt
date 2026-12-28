package org.body.body_mobile

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.net.URI
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.spec.GCMParameterSpec
import javax.net.ssl.HttpsURLConnection
import org.json.JSONArray
import org.json.JSONObject

/** The endpoint and bearer token form one credential. Neither is sent to JS. */
internal class InkModel(private val context: android.app.Activity) {


    private val store by lazy { KeyStore.getInstance("AndroidKeyStore").apply { load(null) } }

    fun handle(call: MethodCall, result: MethodChannel.Result) {
        val profile = call.argument<String>("profile")
        val coding = PiCli.supports(profile)
        if (profile == "codex" && call.method == "browser") {
            try {
                val uri = android.net.Uri.parse(call.argument<String>("url"))
                require(uri.scheme == "https" && uri.authority == "auth.openai.com" && uri.path == "/oauth/authorize")
                context.startActivity(android.content.Intent(android.content.Intent.ACTION_VIEW, uri))
                result.success(null)
            } catch (_: Exception) { result.error("browser", "无法打开系统浏览器", null) }
            return
        }
        if (!coding && profile !in listOf("codex", "glm", "openai", "custom")) {
            result.error("provider", "请选择模型", null)
            return
        }
        val alias = "body.ink.model.$profile"
        val prefs = context.getSharedPreferences(alias, Context.MODE_PRIVATE)
        Thread {
            try {
                when (call.method) {
                    "status" -> result.success(prefs.getString("label", null))
                    "clear" -> {
                        check(prefs.edit().clear().commit())
                        store.deleteEntry(alias)
                        result.success(null)
                    }
                    "save" -> {
                        val endpoint = URI(when(profile){
                            "codex" -> "https://chatgpt.com"
                            "zai-coding-cn" -> "https://open.bigmodel.cn/api/coding/paas/v4"
                            "zai" -> "https://api.z.ai/api/coding/paas/v4"
                            else -> call.argument<String>("endpoint")!!
                        })
                        val model = call.argument<String>("model")!!
                        val token = call.argument<String>("token")!!
                        require(endpoint.scheme == "https" && !endpoint.host.isNullOrEmpty() &&
                            endpoint.userInfo == null && endpoint.fragment == null && endpoint.query == null &&
                            model.isNotBlank() && token.matches(Regex("[!-~]+")))
                        if (coding) PiCli.run(context, profile!!, model, token, null)
                        val key = store.getKey(alias, null) ?: KeyGenerator.getInstance("AES", "AndroidKeyStore").run {
                            init(KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or
                                KeyProperties.PURPOSE_DECRYPT).setBlockModes("GCM").setEncryptionPaddings("NoPadding").build())
                            generateKey()
                        }
                        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
                        cipher.init(Cipher.ENCRYPT_MODE, key)
                        val config = JSONObject().put("url", endpoint.toString()).put("model", model).put("token", token)
                        val value = cipher.iv + cipher.doFinal(config.toString().toByteArray())
                        val label = "${endpoint.host} · $model"
                        check(prefs.edit().putString("label", label)
                            .putString("config", Base64.encodeToString(value, Base64.NO_WRAP)).commit())
                        result.success(label)
                    }
                    "generate", "readSession", "quota" -> {
                        require(call.method != "quota" || coding)
                        require((profile == "codex") == (call.method == "readSession"))
                        val bytes = Base64.decode(prefs.getString("config", null)!!, Base64.DEFAULT)
                        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
                        cipher.init(Cipher.DECRYPT_MODE, store.getKey(alias, null), GCMParameterSpec(128, bytes, 0, 12))
                        val config = JSONObject(String(cipher.doFinal(bytes, 12, bytes.size - 12), Charsets.UTF_8))
                        if (call.method == "quota") result.success(quota(profile!!, config.getString("token")))
                        else if (profile == "codex") result.success(config.getString("token"))
                        else if (coding) result.success(PiCli.run(context, profile!!, config.getString("model"),
                            config.getString("token"), JSONArray(call.argument<String>("messages")!!)))
                        else generate(config, JSONArray(call.argument<String>("messages")!!), result)
                    }
                    else -> result.notImplemented()
                }
            } catch (e: PiFailure) {
                result.error("pi", e.reason, null)
            } catch (_: Exception) {
                result.error("model", if (coding) "请检查套餐 Key、模型名和内置 Pi 运行环境" else if (call.method == "save") "请检查 HTTPS 地址、模型和密钥" else
                    "模型连接或响应异常，请检查网络和模型设置", null)
            }
        }.start()
    }

    private fun quota(profile: String, token: String): String {
        val host = when (profile) {
            "zai-coding-cn" -> "open.bigmodel.cn"
            "zai" -> "api.z.ai"
            else -> error("Unknown plan")
        }
        val url = URI("https://$host/api/monitor/usage/quota/limit")
        val conn = url.toURL().openConnection() as HttpsURLConnection
        try {
            conn.instanceFollowRedirects = false
            conn.connectTimeout = 6000
            conn.readTimeout = 8000
            conn.setRequestProperty("Authorization", token)
            check(conn.responseCode == 200)
            val response = StringBuilder()
            conn.inputStream.bufferedReader().use { reader ->
                val buffer = CharArray(2048)
                while (true) {
                    val n = reader.read(buffer)
                    if (n < 0) break
                    require(response.length + n <= 65536)
                    response.append(buffer, 0, n)
                }
            }
            return response.toString()
        } finally {
            conn.disconnect()
        }
    }

    private fun generate(config: JSONObject, messages: JSONArray, result: MethodChannel.Result) {
        val conn = URI(config.getString("url")).toURL().openConnection() as HttpsURLConnection
        try {
            conn.instanceFollowRedirects = false
            conn.connectTimeout = 10000
            conn.readTimeout = 40000
            conn.requestMethod = "POST"
            conn.doOutput = true
            conn.setRequestProperty("Content-Type", "application/json")
            conn.setRequestProperty("Authorization", "Bearer " + config.getString("token"))
            val body = JSONObject().put("model", config.getString("model")).put("messages", messages)
                .put("stream", false).put("max_tokens", 3000)
            if (conn.url.host == "open.bigmodel.cn") {
                body.put("thinking", JSONObject().put("type", "disabled"))
            }
            conn.outputStream.use { it.write(body.toString().toByteArray()) }
            val status = conn.responseCode
            if (status != 200) {
                result.error("http", when (status) {
                    401,403 -> "模型授权失败，请重新设置密钥"
                    429 -> "模型额度不足或请求频繁，请稍后重试"
                    else -> "模型请求失败 ($status)，请检查接口和模型名称"
                }, null)
                return
            }
            val response = StringBuilder()
            conn.inputStream.bufferedReader().use { reader ->
                val buffer = CharArray(4096)
                while (true) {
                    val n = reader.read(buffer)
                    if (n < 0) break
                    require(response.length + n <= 262144)
                    response.append(buffer, 0, n)
                }
            }
            val choice = JSONObject(response.toString()).getJSONArray("choices").getJSONObject(0)
            require(choice.optString("finish_reason", "stop") == "stop")
            val content = choice.getJSONObject("message").getString("content")
            require(content.length in 1..16384)
            result.success(content)
        } finally {
            conn.disconnect()
        }
    }
}
