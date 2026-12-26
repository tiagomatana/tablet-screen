package dev.tabletscreen

import android.app.Activity
import android.graphics.Color
import android.media.MediaCodec
import android.media.MediaFormat
import android.os.Build
import android.os.Bundle
import android.util.DisplayMetrics
import android.util.Log
import android.view.MotionEvent
import android.view.Surface
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.View
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.TextView
import java.io.DataInputStream
import java.io.DataOutputStream
import java.net.Socket
import java.nio.ByteBuffer
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread

private const val PORT = 27183 // forwarded to the PC by `adb reverse`
private const val MAX_FRAME = 8 * 1024 * 1024
private const val TAG = "TabletScreen"

class MainActivity : Activity(), SurfaceHolder.Callback {
    private lateinit var status: TextView
    private lateinit var surfaceView: SurfaceView
    private val touchSender = Executors.newSingleThreadExecutor()

    @Volatile private var session: Session? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        surfaceView = SurfaceView(this)
        surfaceView.holder.addCallback(this)
        surfaceView.setOnTouchListener { view, event -> sendTouch(view, event); true }
        status = TextView(this).apply {
            setText(R.string.waiting)
            setTextColor(Color.WHITE)
            textSize = 20f
            gravity = android.view.Gravity.CENTER
        }
        setContentView(FrameLayout(this).apply {
            setBackgroundColor(Color.BLACK)
            addView(surfaceView)
            addView(status)
        })
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        @Suppress("DEPRECATION") // still the one call that works from API 26 up
        window.decorView.systemUiVisibility = View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY or
            View.SYSTEM_UI_FLAG_FULLSCREEN or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION or
            View.SYSTEM_UI_FLAG_LAYOUT_STABLE or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN or
            View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
    }

    override fun surfaceCreated(holder: SurfaceHolder) {
        val metrics = DisplayMetrics()
        @Suppress("DEPRECATION")
        windowManager.defaultDisplay.getRealMetrics(metrics)
        val s = Session(holder.surface, metrics.widthPixels, metrics.heightPixels)
        session = s
        s.start()
    }

    override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {}

    override fun surfaceDestroyed(holder: SurfaceHolder) {
        session?.stop()
        session = null
    }

    override fun onDestroy() {
        touchSender.shutdown()
        super.onDestroy()
    }

    private fun sendTouch(view: View, event: MotionEvent) {
        val s = session ?: return
        fun send(action: Int, index: Int) {
            val slot = event.getPointerId(index)
            if (slot > 9) return
            val x = event.getX(index) / view.width
            val y = event.getY(index) / view.height
            touchSender.execute { s.touch(action, slot, x, y) }
        }
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN, MotionEvent.ACTION_POINTER_DOWN -> send(0, event.actionIndex)
            MotionEvent.ACTION_MOVE -> repeat(event.pointerCount) { send(1, it) }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_POINTER_UP -> send(2, event.actionIndex)
            MotionEvent.ACTION_CANCEL -> repeat(event.pointerCount) { send(2, it) }
        }
    }

    private fun showStatus(visible: Boolean) = runOnUiThread {
        status.visibility = if (visible) View.VISIBLE else View.GONE
    }

    /** Connects, plays the video and reconnects until stopped. */
    private inner class Session(val surface: Surface, val width: Int, val height: Int) {
        @Volatile private var running = true
        private val stopped = CountDownLatch(1) // no interrupt(): it would skip codec.release()
        @Volatile private var socket: Socket? = null
        @Volatile private var out: DataOutputStream? = null
        private val worker = thread(start = false, name = "video") { loop() }

        fun start() = worker.start()

        fun stop() {
            running = false
            socket?.close() // unblocks the read
            stopped.countDown()
            worker.join(1000) // the surface must not be used after surfaceDestroyed returns
        }

        fun touch(action: Int, slot: Int, x: Float, y: Float) {
            val stream = out ?: return
            try {
                synchronized(stream) {
                    stream.writeByte(action)
                    stream.writeByte(slot)
                    stream.writeFloat(x)
                    stream.writeFloat(y)
                    stream.flush()
                }
            } catch (e: java.io.IOException) {
                socket?.close()
            }
        }

        private fun loop() {
            while (running) {
                try {
                    Socket("127.0.0.1", PORT).use { play(it) }
                } catch (e: Exception) {
                    Log.i(TAG, "not connected: $e")
                }
                out = null
                showStatus(true)
                stopped.await(1, TimeUnit.SECONDS)
            }
        }

        private fun play(s: Socket) {
            socket = s
            if (!running) return
            s.tcpNoDelay = true
            val input = DataInputStream(s.getInputStream().buffered())
            val output = DataOutputStream(s.getOutputStream().buffered())
            output.writeInt(width)
            output.writeInt(height)
            output.flush()

            // The PC rounds odd sizes down and repeats SPS/PPS on each keyframe.
            val format = MediaFormat.createVideoFormat(
                MediaFormat.MIMETYPE_VIDEO_AVC, width and 1.inv(), height and 1.inv())
            format.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, MAX_FRAME)
            format.setInteger(MediaFormat.KEY_PRIORITY, 0)
            if (Build.VERSION.SDK_INT >= 30) format.setInteger(MediaFormat.KEY_LOW_LATENCY, 1)

            val codec = MediaCodec.createDecoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
            var renderer: Thread? = null
            val decoding = AtomicBoolean(true)
            try {
                codec.configure(format, surface, null, 0)
                codec.start()
                renderer = thread(name = "render") {
                    val info = MediaCodec.BufferInfo()
                    var shown = false
                    try {
                        while (decoding.get()) {
                            val index = codec.dequeueOutputBuffer(info, 10_000)
                            if (index < 0) continue
                            codec.releaseOutputBuffer(index, true)
                            if (!shown) showStatus(false)
                            shown = true
                        }
                    } catch (e: IllegalStateException) {
                        Log.w(TAG, "decoder failed", e)
                        s.close()
                    }
                }
                out = output
                var frame = ByteArray(256 * 1024)
                var count = 0L
                while (running) {
                    val size = input.readInt()
                    require(size in 1..MAX_FRAME) { "bad frame size $size" }
                    if (size > frame.size) frame = ByteArray(size)
                    input.readFully(frame, 0, size)
                    var index = -1
                    while (running && index < 0) index = codec.dequeueInputBuffer(10_000)
                    if (index < 0) break
                    val buffer: ByteBuffer = codec.getInputBuffer(index)!!
                    buffer.put(frame, 0, size)
                    codec.queueInputBuffer(index, 0, size, count++ * 16_666, 0)
                }
            } finally {
                decoding.set(false)
                renderer?.join()
                codec.release()
            }
        }
    }
}
