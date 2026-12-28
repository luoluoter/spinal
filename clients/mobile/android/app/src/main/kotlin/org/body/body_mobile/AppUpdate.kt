package org.body.body_mobile

import android.app.Activity
import android.content.Intent
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.core.content.FileProvider
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.net.URL
import java.security.MessageDigest
import java.util.concurrent.atomic.AtomicBoolean
import javax.net.ssl.HttpsURLConnection

internal class AppUpdate(private val activity: Activity) {
    private val busy = AtomicBoolean()
    @Volatile private var progress: Map<String, Any>? = null
    private val packages = activity.packageManager
    private val manifestUrl by lazy {
        packages.getApplicationInfo(activity.packageName, PackageManager.GET_META_DATA)
            .metaData?.getString("body.appUpdateManifest").orEmpty()
    }

    fun handle(call: MethodCall, result: MethodChannel.Result) {
        if (call.method == "progress") {
            result.success(if (busy.get()) progress else null)
            return
        }
        if (call.method != "check" && call.method != "install") {
            result.notImplemented()
            return
        }
        if (!busy.compareAndSet(false, true)) {
            result.error("busy", "已有应用更新正在处理", null)
            return
        }
        progress = null
        Thread {
            try {
                val current = installed()
                if (manifestUrl.isBlank()) {
                    complete(result, mapOf("status" to "unconfigured", "current" to current.versionName))
                    return@Thread
                }
                val source = httpsUrl(manifestUrl)
                val release = release(source)
                if (release.code <= versionCode(current)) {
                    complete(result, mapOf("status" to "current", "current" to current.versionName))
                } else if (call.method == "check") {
                    complete(result, mapOf("status" to "available", "current" to current.versionName,
                        "version" to release.name, "code" to release.code))
                } else {
                    require(call.argument<Number>("code")?.toLong() == release.code) {
                        "更新版本已变化，请重新检查"
                    }
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !packages.canRequestPackageInstalls()) {
                        activity.runOnUiThread {
                            try {
                                activity.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                                    Uri.parse("package:${activity.packageName}")))
                                result.success(mapOf("status" to "permission"))
                            } catch (_: android.content.ActivityNotFoundException) {
                                result.error("install_permission", "系统未提供安装授权入口", null)
                            } finally {
                                busy.set(false)
                            }
                        }
                    } else {
                        val apk = download(release, current)
                        activity.runOnUiThread {
                            try {
                                val uri = FileProvider.getUriForFile(activity,
                                    "${activity.packageName}.app_updates", apk)
                                val intent = Intent(Intent.ACTION_VIEW).setDataAndType(uri,
                                    "application/vnd.android.package-archive")
                                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                                activity.startActivity(intent)
                                result.success(mapOf("status" to "installer"))
                            } catch (_: android.content.ActivityNotFoundException) {
                                result.error("installer_unavailable", "系统未提供安装界面", null)
                            } finally {
                                busy.set(false)
                            }
                        }
                    }
                }
            } catch (error: Exception) {
                activity.runOnUiThread {
                    busy.set(false)
                    val message = when (error) {
                        is IllegalArgumentException -> error.message
                        is javax.net.ssl.SSLException -> "无法验证更新服务器，请稍后重试"
                        is IOException -> "无法获取应用更新，请检查网络后重试"
                        else -> "无法验证应用更新，请稍后重试"
                    }
                    result.error("update_failed", message, null)
                }
            }
        }.start()
    }

    private data class Transfer(val url: URL, val bytes: Long, val sha: String)
    private data class Delta(val fromCode: Long, val baseSha: String, val transfer: Transfer)
    private data class Release(val name: String, val code: Long, val full: Transfer, val delta: Delta?)
    private val digestPattern = Regex("[0-9a-f]{64}")

    private fun release(source: URL): Release {
        val raw = request(source, manifest = true) { input -> input.readNBytesCompat(4097) }
        require(raw.size <= 4096) { "更新清单过大" }
        val data = JSONObject(raw.toString(Charsets.UTF_8))
        require(data.getString("applicationId") == activity.packageName) { "更新不适用于这个应用" }
        fun transfer(section: JSONObject, urlKey: String): Transfer {
            val url = httpsUrl(section.getString(urlKey))
            require(url.host.equals(source.host, ignoreCase = true) &&
                effectivePort(url) == effectivePort(source)) { "安装包来源与更新渠道不一致" }
            val bytes = section.getLong("size")
            val sha = section.getString("sha256")
            require(bytes in 1..(256L * 1024 * 1024) && digestPattern.matches(sha)) { "更新清单内容无效" }
            return Transfer(url, bytes, sha)
        }
        val full = transfer(data, "apk")
        val code = data.getLong("versionCode")
        val name = data.getString("version")
        require(code > 0 && name.length in 1..48) { "更新清单内容无效" }
        val delta = data.optJSONObject("delta")?.let { section ->
            runCatching {
                val from = section.getLong("fromVersionCode")
                val baseSha = section.getString("baseSha256")
                val patch = transfer(section, "url")
                require(section.getString("format") == "bdp1" && from == code - 1 && from > 0 &&
                    digestPattern.matches(baseSha) && patch.bytes < full.bytes)
                Delta(from, baseSha, patch)
            }.getOrNull()
        }
        return Release(name, code, full, delta)
    }

    @Suppress("DEPRECATION")
    private fun installed(): PackageInfo =
        packages.getPackageInfo(activity.packageName, PackageManager.GET_SIGNATURES)

    @Suppress("DEPRECATION")
    private fun versionCode(info: PackageInfo): Long =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) info.longVersionCode else info.versionCode.toLong()

    @Suppress("DEPRECATION")
    private fun download(release: Release, current: PackageInfo): File {
        val dir = File(activity.cacheDir, "app-updates").apply { mkdirs() }
        val temporary = File.createTempFile("download-", ".apk", dir)
        try {
            val delta = release.delta?.takeIf { it.fromCode == versionCode(current) }
            val merged = delta != null && tryDelta(delta, release, current, temporary)
            if (!merged) downloadFile(release.full, temporary, if (delta == null) "downloading" else "fallback")
            val transferred = if (merged) checkNotNull(delta).transfer.bytes else release.full.bytes
            report("verifying", transferred, transferred)
            val candidate = packages.getPackageArchiveInfo(temporary.path, PackageManager.GET_SIGNATURES)
            require(candidate != null && candidate.packageName == current.packageName &&
                versionCode(candidate) == release.code && candidate.versionName == release.name) {
                "安装包版本或应用身份不符合发布信息"
            }
            val signers = current.signatures.orEmpty().toSet()
            require(signers.isNotEmpty() && candidate.signatures.orEmpty().toSet() == signers) {
                "安装包与当前应用的签名不一致"
            }
            val apk = File(dir, "body-${release.code}.apk")
            if (!temporary.renameTo(apk)) throw IOException("Unable to stage APK")
            dir.listFiles()?.filter { it != apk }?.forEach { it.delete() }
            return apk
        } finally {
            temporary.delete()
        }
    }

    private fun tryDelta(delta: Delta, release: Release, current: PackageInfo, output: File): Boolean {
        val patch = File.createTempFile("delta-", ".bdp", output.parentFile)
        return try {
            val info = current.applicationInfo ?: return false
            if (!info.splitSourceDirs.isNullOrEmpty()) return false
            val base = File(info.sourceDir)
            if (sha256(base) != delta.baseSha) return false
            downloadFile(delta.transfer, patch, "delta")
            report("patching", delta.transfer.bytes, delta.transfer.bytes)
            ApkDelta.apply(base, patch, output, release.full.bytes)
            output.length() == release.full.bytes && sha256(output) == release.full.sha
        } catch (_: IOException) {
            false
        } catch (_: IllegalArgumentException) {
            false
        } finally {
            patch.delete()
        }
    }

    private fun report(stage: String, received: Long, total: Long) {
        progress = mapOf("stage" to stage, "received" to received, "total" to total)
    }

    private fun sha256(file: File): String {
        val hash = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buffer = ByteArray(65536)
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                hash.update(buffer, 0, count)
            }
        }
        return hash.hex()
    }

    private fun MessageDigest.hex() = digest().joinToString("") { "%02x".format(it) }

    private fun downloadFile(transfer: Transfer, file: File, stage: String) {
        val hash = MessageDigest.getInstance("SHA-256")
        var received = 0L
        var reportedPercent = 0L
        report(stage, received, transfer.bytes)
        file.outputStream().use { output ->
            val buffer = ByteArray(65536)
            var interrupted = 0
            while (received < transfer.bytes) {
                try {
                    request(transfer.url, offset = received, size = transfer.bytes) { input ->
                        while (true) {
                            val count = input.read(buffer)
                            if (count < 0) break
                            require(received + count <= transfer.bytes) { "更新文件大小不符合发布信息" }
                            output.write(buffer, 0, count)
                            hash.update(buffer, 0, count)
                            received += count
                            val percent = received * 100 / transfer.bytes
                            if (percent > reportedPercent) {
                                reportedPercent = percent
                                report(stage, received, transfer.bytes)
                            }
                        }
                    }
                    if (received != transfer.bytes) throw IOException("Update download truncated")
                } catch (error: javax.net.ssl.SSLException) {
                    throw error
                } catch (error: IOException) {
                    if (++interrupted > 2 || received == transfer.bytes) throw error
                    Thread.sleep(700L * interrupted)
                }
            }
        }
        require(hash.hex() == transfer.sha) { "更新文件校验失败" }
    }

    private fun httpsUrl(value: String): URL = URL(value).also {
        require(it.protocol == "https" && it.host.isNotBlank() && it.userInfo == null && it.ref == null) {
            "应用更新需要有效的 HTTPS 地址"
        }
    }

    private fun effectivePort(url: URL) = if (url.port == -1) url.defaultPort else url.port

    private fun <T> request(
        url: URL, offset: Long = 0, size: Long = 0, manifest: Boolean = false, read: (java.io.InputStream) -> T,
    ): T {
        val connection = url.openConnection() as HttpsURLConnection
        try {
            WatcherSigner.configureRelayTls(connection)
            connection.instanceFollowRedirects = false
            connection.connectTimeout = 8000
            connection.readTimeout = if (size > 0) 60000 else 20000
            if (manifest) {
                connection.useCaches = false
                connection.setRequestProperty("X-Body-APK-Delta", "1")
            }
            if (offset != 0L) connection.setRequestProperty("Range", "bytes=$offset-")
            val code = connection.responseCode
            if (offset == 0L && code != 200 || offset != 0L &&
                (code != 206 || connection.getHeaderField("Content-Range") != "bytes $offset-${size - 1}/$size")) {
                throw IOException("Unexpected update response")
            }
            return connection.inputStream.use(read)
        } finally {
            connection.disconnect()
        }
    }

    private fun java.io.InputStream.readNBytesCompat(size: Int): ByteArray {
        val bytes = ByteArray(size)
        var offset = 0
        while (offset < size) {
            val count = read(bytes, offset, size - offset)
            if (count < 0) break
            offset += count
        }
        return bytes.copyOf(offset)
    }

    private fun complete(result: MethodChannel.Result, value: Map<String, Any?>) {
        activity.runOnUiThread {
            busy.set(false)
            result.success(value)
        }
    }
}
