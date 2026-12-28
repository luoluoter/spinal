package org.body.body_mobile

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Path
import android.graphics.Point
import android.graphics.PointF
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import kotlin.math.hypot

internal data class LcdTouchLayout(
    val width: Int, val height: Int, val rotation: Int, val portrait: Boolean, val fill: Boolean,
) {
    fun map(x: Int, y: Int, clamp: Boolean): PointF? {
        if (x !in 0 until CanvasPreviewEncoder.WIDTH || y !in 0 until CanvasPreviewEncoder.HEIGHT) return null
        val lcdWidth = CanvasPreviewEncoder.WIDTH.toFloat()
        val lcdHeight = CanvasPreviewEncoder.HEIGHT.toFloat()
        val dx = x + 0.5f - lcdWidth / 2
        val dy = y + 0.5f - lcdHeight / 2
        val sx = (if (portrait) lcdHeight else lcdWidth) / width
        val sy = (if (portrait) lcdWidth else lcdHeight) / height
        val scale = if (fill) maxOf(sx, sy) else minOf(sx, sy)
        val u = 0.5f + (if (portrait) dy else dx) / scale / width
        val v = 0.5f + (if (portrait) -dx else dy) / scale / height
        if (!clamp && (u !in 0f..1f || v !in 0f..1f)) return null
        return PointF(u.coerceIn(0f, 1f), v.coerceIn(0f, 1f))
    }
}

class LcdTouchService : AccessibilityService() {
    companion object {
        internal var current: LcdTouchService? = null
            private set
    }

    override fun onServiceConnected() { current = this }
    override fun onAccessibilityEvent(event: AccessibilityEvent?) = Unit
    override fun onInterrupt() = Unit
    override fun onDestroy() {
        if (current === this) current = null
        super.onDestroy()
    }

    @Suppress("DEPRECATION")
    internal fun send(layout: LcdTouchLayout, from: PointF, to: PointF, swipe: Boolean, duration: Long) {
        val display = getSystemService(WindowManager::class.java).defaultDisplay
        if (display.rotation != layout.rotation) return
        val size = Point().also(display::getRealSize)
        if (size.x <= 0 || size.y <= 0) return
        val path = Path().apply {
            moveTo(from.x * (size.x - 1), from.y * (size.y - 1))
            if (swipe && hypot(to.x - from.x, to.y - from.y) > 0.005f) {
                lineTo(to.x * (size.x - 1), to.y * (size.y - 1))
            }
        }
        dispatchGesture(
            GestureDescription.Builder()
                .addStroke(GestureDescription.StrokeDescription(path, 0, if (swipe) duration else 60))
                .build(),
            null, null,
        )
    }
}
