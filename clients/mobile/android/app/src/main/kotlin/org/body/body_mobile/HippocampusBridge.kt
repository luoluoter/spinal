package org.body.body_mobile

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import android.view.WindowManager
import com.google.zxing.client.android.Intents
import com.journeyapps.barcodescanner.CaptureActivity
import com.journeyapps.barcodescanner.ScanOptions
import io.flutter.plugin.common.BinaryMessenger
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import io.flutter.plugin.common.StandardMethodCodec
import java.io.File
import java.io.FileNotFoundException
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

class HippocampusScanActivity : CaptureActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
    }
}

internal class HippocampusBridge(private val activity: Activity, messenger: BinaryMessenger) {
    companion object {
        const val SCAN_REQUEST = 1472
    }

    private val channel = MethodChannel(
        messenger, "spinal/hippocampus", StandardMethodCodec.INSTANCE, messenger.makeBackgroundTaskQueue(),
    )
    private val store = HippocampusStore(activity.applicationContext)
    // Only the main thread handles the camera and its pending result.
    private var pending: MethodChannel.Result? = null
    private var closed = false

    init {
        channel.setMethodCallHandler(::handle)
    }

    private fun handle(call: MethodCall, result: MethodChannel.Result) {
        when (call.method) {
            "scan" -> activity.runOnUiThread { scan(result) }
            "read", "write" -> {
                val value = try {
                    if (call.method == "read") store.read() else {
                        store.write(call.arguments as String)
                        null
                    }
                } catch (_: Exception) {
                    // Avoid including data from the storage provider or the payload in errors.
                    result.error("memory_storage", "手机海马体读写失败，请检查设备解锁状态和可用空间", null)
                    return
                }
                result.success(value)
            }
            else -> result.notImplemented()
        }
    }

    @Suppress("DEPRECATION")
    private fun scan(result: MethodChannel.Result) {
        if (closed || activity.isFinishing || activity.isDestroyed) return result.success(null)
        if (pending != null) return result.error("scan_busy", "请先结束当前扫码", null)
        pending = result
        try {
            val intent = ScanOptions()
                .setCaptureActivity(HippocampusScanActivity::class.java)
                .setDesiredBarcodeFormats(ScanOptions.QR_CODE)
                .setPrompt("对准电脑神经地图上的海马体配对码")
                .setBeepEnabled(false)
                .setBarcodeImageEnabled(false)
                .addExtra(Intents.Scan.SHOW_MISSING_CAMERA_PERMISSION_DIALOG, false)
                .createScanIntent(activity)
            activity.startActivityForResult(intent, SCAN_REQUEST)
        } catch (_: Exception) {
            pending = null
            result.error("camera_unavailable", "无法打开相机，请关闭其他占用相机的应用后重试", null)
        }
    }

    fun scanResult(resultCode: Int, data: Intent?) {
        val result = pending ?: return
        pending = null
        when {
            data?.getBooleanExtra(Intents.Scan.MISSING_CAMERA_PERMISSION, false) == true ->
                result.error("camera_permission", "请在手机设置里允许此应用使用相机，再重新扫码", null)
            resultCode != Activity.RESULT_OK -> result.success(null)
            else -> result.success(data?.getStringExtra(Intents.Scan.RESULT))
        }
    }

    fun close() {
        closed = true
        channel.setMethodCallHandler(null)
        pending?.success(null)
        pending = null
    }
}

// Serialized by the channel's task queue. Neither the snapshot nor its key is
// part of Android Auto Backup or the USB signing credential store.
private class HippocampusStore(private val context: Context) {
    companion object {
        private const val ALIAS = "spinal.hippocampus.v1"
        private const val MAX_BYTES = 2 * 1024 * 1024
        private const val IV_BYTES = 12
        private const val TAG_BYTES = 16
    }

    private val path by lazy { File(context.noBackupFilesDir, "hippocampus.v1") }
    private val file by lazy { AtomicFile(path) }
    private val exists get() = path.exists() || File(path.path + ".bak").exists()

    private fun key(create: Boolean): SecretKey {
        val keys = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val existing = keys.getKey(ALIAS, null)
        if (existing != null) return existing as SecretKey
        // Never replace a missing key while there is data that needs it.
        check(create && !exists)
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setKeySize(256)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .build(),
        )
        return generator.generateKey()
    }

    fun read(): String? {
        val stream = try {
            file.openRead()
        } catch (error: FileNotFoundException) {
            if (exists) throw error
            return null
        }
        val bytes = stream.use {
            check(it.channel.size() in (IV_BYTES + TAG_BYTES + 1L)..(IV_BYTES + TAG_BYTES + MAX_BYTES.toLong()))
            it.readBytes()
        }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key(false), GCMParameterSpec(TAG_BYTES * 8, bytes, 0, IV_BYTES))
        cipher.updateAAD(ALIAS.toByteArray())
        return cipher.doFinal(bytes, IV_BYTES, bytes.size - IV_BYTES).toString(Charsets.UTF_8)
    }

    fun write(value: String) {
        val body = value.toByteArray()
        require(body.size in 1..MAX_BYTES)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key(true))
        cipher.updateAAD(ALIAS.toByteArray())
        val iv = cipher.iv
        check(iv.size == IV_BYTES)
        val encrypted = cipher.doFinal(body)
        val stream = file.startWrite()
        try {
            stream.write(iv)
            stream.write(encrypted)
            file.finishWrite(stream)
        } catch (error: Exception) {
            file.failWrite(stream)
            throw error
        }
    }
}
