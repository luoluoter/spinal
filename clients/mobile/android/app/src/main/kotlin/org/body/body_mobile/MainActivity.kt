package org.body.body_mobile

import android.app.Activity
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.media.projection.MediaProjectionConfig
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.PixelCopy
import java.io.ByteArrayOutputStream
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.android.RenderMode
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    // Include Flutter in the activity window copied by PixelCopy.
    override fun getRenderMode(): RenderMode = RenderMode.texture

    private var usbDiagnostics: UsbDiagnostics? = null
    private var hippocampus: HippocampusBridge? = null
    private var projectionConsent: MethodChannel.Result? = null
    private val projectionRequest = 1471

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        hippocampus = HippocampusBridge(this, flutterEngine.dartExecutor.binaryMessenger)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "body/app_update")
            .setMethodCallHandler(AppUpdate(this)::handle)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "body/ee05_setup")
            .setMethodCallHandler(Ee05Setup(this)::handle)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "body/official_apps")
            .setMethodCallHandler(OfficialApps(this)::handle)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "body/ink_model")
            .setMethodCallHandler(InkModel(this)::handle)
        val diagnostics = UsbDiagnostics(this)
        usbDiagnostics = diagnostics
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "body/usb_diagnostics")
            .setMethodCallHandler(diagnostics::handle)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "body/mobile_media")
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "setTorch" -> {
                        val enabled = call.argument<Boolean>("enabled")
                        if (enabled == null) result.error("invalid_input", "请输入手电筒开关状态", null)
                        else setTorch(enabled, result)
                    }
                    "lcdTouchReady" -> result.success(LcdTouchService.current != null)
                    "openLcdTouchSettings" -> {
                        startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
                        result.success(null)
                    }
                    "requestProjection" -> requestProjection(result)
                    "projectionActive" -> result.success(
                        ScreenProjectionService.starting || ScreenProjectionService.current != null
                    )
                    "stopProjection" -> {
                        stopService(Intent(this, ScreenProjectionService::class.java))
                        result.success(null)
                    }
                    "captureScreen" -> {
                        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) {
                            result.error("unsupported", "截屏需要 Android 8 或更新版本", null)
                        } else captureScreen(
                            result,
                            if (call.argument<Boolean>("preview") == true) 240
                            else if (call.argument<Boolean>("usbPreview") == true) {
                                if (call.argument<Boolean>("speed") == true) 43 else 172
                            } else null,
                            call.argument<Boolean>("portrait") == true,
                            call.argument<Boolean>("fill") == true,
                        )
                    }
                    "captureProjection" -> {
                        val service = ScreenProjectionService.current
                        if (service == null && !ScreenProjectionService.starting) {
                            result.error("projection_stopped", "系统已停止整屏投影", null)
                        } else {
                            try {
                                val bitmap = service?.copyFrame()
                                if (bitmap == null) result.success(null)
                                else try {
                                    encodeScreen(
                                        result, bitmap,
                                        if (call.argument<Boolean>("preview") == true) 240
                                        else if (call.argument<Boolean>("speed") == true) 43 else 172,
                                        call.argument<Boolean>("portrait") == true,
                                        call.argument<Boolean>("fill") == true,
                                        rotation = @Suppress("DEPRECATION") windowManager.defaultDisplay.rotation,
                                    )
                                } finally {
                                    bitmap.recycle()
                                }
                            } catch (error: Exception) {
                                result.error("capture_failed", error.message ?: "无法读取整屏画面", null)
                            }
                        }
                    }
                    else -> result.notImplemented()
                }
            }
    }

    override fun cleanUpFlutterEngine(flutterEngine: FlutterEngine) {
        hippocampus?.close()
        hippocampus = null
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "body/usb_diagnostics")
            .setMethodCallHandler(null)
        torchOff?.let {
            torchHandler.removeCallbacks(it)
            it.run()
        }
        torchOff = null
        projectionConsent?.success(false)
        projectionConsent = null
        stopService(Intent(this, ScreenProjectionService::class.java))
        usbDiagnostics?.close()
        usbDiagnostics = null
        super.cleanUpFlutterEngine(flutterEngine)
    }

    @Suppress("DEPRECATION")
    private fun requestProjection(result: MethodChannel.Result) {
        if (Build.VERSION.SDK_INT < 26) {
            result.error("unsupported", "整屏投影需要 Android 8 或更新版本", null)
            return
        }
        if (projectionConsent != null || ScreenProjectionService.current != null ||
            ScreenProjectionService.starting) {
            result.error("busy", "已有屏幕共享请求", null)
            return
        }
        projectionConsent = result
        val manager = getSystemService(MediaProjectionManager::class.java)
        try {
            val consent = if (Build.VERSION.SDK_INT >= 34) {
                manager.createScreenCaptureIntent(MediaProjectionConfig.createConfigForDefaultDisplay())
            } else {
                manager.createScreenCaptureIntent()
            }
            startActivityForResult(consent, projectionRequest)
        } catch (error: Exception) {
            projectionConsent = null
            result.error("projection_permission", error.message ?: "无法打开系统屏幕共享授权", null)
        }
    }

    @Suppress("DEPRECATION")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode == HippocampusBridge.SCAN_REQUEST) {
            // Keep the one-time pairing code out of unrelated plugins.
            hippocampus?.scanResult(resultCode, data)
            return
        }
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != projectionRequest) return
        val result = projectionConsent ?: return
        projectionConsent = null
        if (resultCode != Activity.RESULT_OK || data == null) {
            result.success(false)
            return
        }
        val service = Intent(this, ScreenProjectionService::class.java)
            .putExtra(ScreenProjectionService.RESULT_CODE, resultCode)
            .putExtra(ScreenProjectionService.RESULT_DATA, data)
        ScreenProjectionService.starting = true
        try {
            startForegroundService(service)
            result.success(true)
        } catch (error: Exception) {
            ScreenProjectionService.starting = false
            result.error("projection_failed", error.message ?: "无法开启整屏投影服务", null)
        }
    }

    private val torchHandler = Handler(Looper.getMainLooper())
    private var torchOff: Runnable? = null

    private fun setTorch(enabled: Boolean, result: MethodChannel.Result) {
        val manager = getSystemService(CameraManager::class.java)
        try {
            val camera = manager.cameraIdList.firstOrNull { id ->
                val info = manager.getCameraCharacteristics(id)
                info.get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true &&
                    info.get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_BACK
            } ?: error("后置摄像头没有可用手电筒")
            manager.setTorchMode(camera, enabled)
            torchOff?.let(torchHandler::removeCallbacks)
            torchOff = if (enabled) Runnable {
                runCatching { manager.setTorchMode(camera, false) }
            }.also { torchHandler.postDelayed(it, 15_000) } else null
            result.success(enabled)
        } catch (error: Exception) {
            result.error("torch_unavailable", error.message ?: "手电筒不可用", null)
        }
    }

    private fun captureScreen(
        result: MethodChannel.Result, previewHeight: Int?, portrait: Boolean, fill: Boolean,
    ) {
        val view = window.decorView
        val bitmap = Bitmap.createBitmap(view.width, view.height, Bitmap.Config.ARGB_8888)
        PixelCopy.request(window, bitmap, { status ->
            if (status == PixelCopy.SUCCESS) {
                encodeScreen(result, bitmap, previewHeight, portrait, fill)
            } else {
                result.error("capture_failed", "无法截取 Body App 画面", status)
            }
            bitmap.recycle()
        }, Handler(Looper.getMainLooper()))
    }

    private fun encodeScreen(
        result: MethodChannel.Result, bitmap: Bitmap, height: Int?, portrait: Boolean, fill: Boolean,
        rotation: Int? = null,
    ) {
        val frame = if (height == null) bitmap else previewFrame(bitmap, height, portrait, fill)
        try {
            val image = ByteArrayOutputStream()
            frame.compress(Bitmap.CompressFormat.JPEG, 80, image)
            result.success(mapOf(
                "bytes" to image.toByteArray(), "width" to frame.width, "height" to frame.height,
                "sourceWidth" to bitmap.width, "sourceHeight" to bitmap.height, "rotation" to rotation,
            ))
        } finally {
            if (frame !== bitmap) frame.recycle()
        }
    }

    private fun previewFrame(source: Bitmap, height: Int, portrait: Boolean, fill: Boolean): Bitmap {
        val width = if (height == 43) 80 else 320
        val visibleHeight = if (height == 43) 43f else 172f
        val frame = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(frame)
        canvas.drawColor(Color.BLACK)
        // Wi-Fi transport has a 240-line JPEG. The ELF displays only the middle 172.
        val top = (height - visibleHeight) / 2f
        canvas.clipRect(0f, top, width.toFloat(), top + visibleHeight)
        val targetWidth = if (portrait) visibleHeight else width.toFloat()
        val targetHeight = if (portrait) width.toFloat() else visibleHeight
        val xScale = targetWidth / source.width
        val yScale = targetHeight / source.height
        val scale = if (fill) maxOf(xScale, yScale) else minOf(xScale, yScale)
        canvas.translate(width / 2f, height / 2f)
        if (portrait) canvas.rotate(90f)
        canvas.scale(scale, scale)
        canvas.drawBitmap(source, -source.width / 2f, -source.height / 2f,
            Paint(Paint.FILTER_BITMAP_FLAG))
        return frame
    }
}
