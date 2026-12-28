package org.body.body_mobile

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Bitmap
import android.graphics.PixelFormat
import android.graphics.Point
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.Image
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.view.Display
import java.nio.ByteBuffer

class ScreenProjectionService : Service() {
    companion object {
        const val RESULT_CODE = "projection_result_code"
        const val RESULT_DATA = "projection_result_data"
        private const val STOP = "org.body.body_mobile.STOP_SCREEN_PROJECTION"
        private const val CHANNEL = "body_screen_projection"
        @Volatile var current: ScreenProjectionService? = null
            private set
        var starting = false
    }

    private val handler = Handler(Looper.getMainLooper())
    private var projection: MediaProjection? = null
    private var display: VirtualDisplay? = null
    private var reader: ImageReader? = null
    private var latest: Image? = null

    private val projectionCallback = object : MediaProjection.Callback() {
        override fun onStop() {
            stopSelf()
        }

        override fun onCapturedContentResize(width: Int, height: Int) {
            if (width > 0 && height > 0) resize(width, height)
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent == null || intent.action == STOP) {
            stopSelf()
            return START_NOT_STICKY
        }
        if (projection != null) return START_NOT_STICKY
        try {
            val notification = notification()
            if (Build.VERSION.SDK_INT >= 29) {
                startForeground(147, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)
            } else {
                startForeground(147, notification)
            }

            @Suppress("DEPRECATION")
            val data = intent.getParcelableExtra<Intent>(RESULT_DATA)
                ?: error("Missing screen sharing authorization")
            val manager = getSystemService(MediaProjectionManager::class.java)
            val session = manager.getMediaProjection(intent.getIntExtra(RESULT_CODE, 0), data)
                ?: error("Screen sharing authorization is no longer valid")
            projection = session
            session.registerCallback(projectionCallback, handler)

            val size = Point()
            @Suppress("DEPRECATION")
            getSystemService(DisplayManager::class.java).getDisplay(Display.DEFAULT_DISPLAY).getRealSize(size)
            resize(size.x, size.y)
            current = this
        } catch (error: Exception) {
            android.util.Log.e("BodyScreenProjection", "Unable to start screen projection", error)
            stopSelf()
        } finally {
            starting = false
        }
        return START_NOT_STICKY
    }

    private fun notification(): Notification {
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL, "Body 整屏投影", NotificationManager.IMPORTANCE_LOW)
        )
        val stop = PendingIntent.getService(
            this, 0, Intent(this, ScreenProjectionService::class.java).setAction(STOP),
            PendingIntent.FLAG_IMMUTABLE
        )
        return Notification.Builder(this, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_menu_camera)
            .setContentTitle("Body 正在共享手机屏幕")
            .setContentText("屏幕画面正在发往 LCD147")
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .addAction(Notification.Action.Builder(null, "停止投屏", stop).build())
            .build()
    }

    private fun resize(width: Int, height: Int) {
        val session = projection ?: return
        val scale = minOf(1f, 1280f / maxOf(width, height))
        val w = (width * scale).toInt().coerceAtLeast(1)
        val h = (height * scale).toInt().coerceAtLeast(1)
        if (reader?.width == w && reader?.height == h) return
        val next = ImageReader.newInstance(w, h, PixelFormat.RGBA_8888, 3)
        next.setOnImageAvailableListener({ source ->
            if (source == reader) {
                val image = source.acquireLatestImage()
                if (image != null) {
                    latest?.close()
                    latest = image
                }
            }
        }, handler)
        val density = resources.displayMetrics.densityDpi
        try {
            val existing = display
            if (existing == null) {
                display = session.createVirtualDisplay(
                    "Body LCD147", w, h, density, DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
                    next.surface, null, handler
                )
            } else {
                existing.resize(w, h, density)
                existing.surface = next.surface
            }
        } catch (error: Exception) {
            next.close()
            throw error
        }
        latest?.close()
        latest = null
        reader?.close()
        reader = next
    }

    fun copyFrame(): Bitmap? {
        val image = latest ?: return null
        val plane = image.planes.first()
        val paddedWidth = plane.rowStride / plane.pixelStride
        val bitmap = Bitmap.createBitmap(paddedWidth, image.height, Bitmap.Config.ARGB_8888)
        try {
            plane.buffer.rewind()
            val input = if (plane.buffer.remaining() >= bitmap.byteCount) plane.buffer else
                ByteBuffer.allocate(bitmap.byteCount).apply { put(plane.buffer); rewind() }
            bitmap.copyPixelsFromBuffer(input)
            if (paddedWidth == image.width) return bitmap
            return Bitmap.createBitmap(bitmap, 0, 0, image.width, image.height).also { bitmap.recycle() }
        } catch (error: Exception) {
            bitmap.recycle()
            throw error
        }
    }

    override fun onDestroy() {
        if (current === this) current = null
        starting = false
        display?.release()
        latest?.close()
        reader?.close()
        projection?.unregisterCallback(projectionCallback)
        projection?.stop()
        projection = null
        stopForeground(STOP_FOREGROUND_REMOVE)
        super.onDestroy()
    }
}
