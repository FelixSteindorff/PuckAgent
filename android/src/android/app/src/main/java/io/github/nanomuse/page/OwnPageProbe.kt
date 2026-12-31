package io.github.nanomuse.page

import android.annotation.SuppressLint
import android.content.Context
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import com.openminis.app.logging.AppLogger
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import java.io.ByteArrayInputStream
import java.io.Closeable
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.ServerSocket
import java.util.concurrent.atomic.AtomicInteger
import kotlin.concurrent.thread

/**
 * Whether this phone's web view keeps a page with scripts in. A version number is a promise, so it
 * is tried out: a page opens a connection in advance and a call between browsers, both to a port of
 * this app, once without the rule and once with it. Only when both arrive without it and neither
 * with it may an own page run its scripts. Anything unclear counts as no.
 *
 * Nothing of this leaves the phone. A yes is kept until the web view is updated; a no is tried again.
 */
object OwnPageProbe {
    private const val TAG = "OwnPageProbe"
    private const val PREFS = "nm_own_page"
    private const val KEY = "sealed_web_view"
    private const val WAIT_MS = 5_000L
    private const val QUIET_MS = 1_500L

    private val lock = Mutex()

    suspend fun sealed(context: Context): Boolean = lock.withLock {
        val view = WebView.getCurrentWebViewPackage() ?: return@withLock false
        if (!OwnPage.sealed(view.versionName)) return@withLock false
        val which = "${view.packageName} ${view.versionName} ${view.lastUpdateTime}"
        val kept = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        if (withContext(Dispatchers.IO) { kept.getString(KEY, null) } == which) return@withLock true
        val holds = runCatching { tried(context) }.getOrElse { AppLogger.warning(TAG, "not tried: ${it.message}"); false }
        AppLogger.info(TAG, "web view ${view.versionName} keeps an own page in: $holds")
        if (holds) kept.edit().putString(KEY, which).apply()
        holds
    }

    private suspend fun tried(context: Context): Boolean = withContext(Dispatchers.Main) {
        // two pairs of ports: a connection of the first page must not be taken for one of the second
        Counter().use { open -> Counter().use { shut ->
            if (!visit(context, open, rule = false)) return@withContext false
            if (!visit(context, shut, rule = true)) return@withContext false
            shut.connections.get() == 0 && shut.packets.get() == 0
        } }
    }

    /** True when the page ran, and, without the rule, when both ways out were seen to work. */
    @SuppressLint("SetJavaScriptEnabled")
    private suspend fun visit(context: Context, counter: Counter, rule: Boolean): Boolean {
        val page = """<!DOCTYPE html><link rel="preconnect" href="https://127.0.0.1:${counter.port}"><script>
            const call = new RTCPeerConnection({ iceServers: [{ urls: "stun:127.0.0.1:${counter.stun}" }] });
            call.createDataChannel("x"); call.createOffer().then(offer => call.setLocalDescription(offer));
            </script><script>document.title = "ran"</script>""".toByteArray()
        val headers = if (rule) mapOf(OwnPage.ALLOWLIST) else emptyMap()
        val view = WebView(context.applicationContext)
        return try {
            view.settings.javaScriptEnabled = true
            view.settings.allowFileAccess = false
            view.webViewClient = object : WebViewClient() {
                override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest) =
                    WebResourceResponse("text/html", "utf-8", 200, "OK", headers, ByteArrayInputStream(page))
                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = true
            }
            view.loadUrl("${OwnPage.ORIGIN}/probe.html")
            val ran = withTimeoutOrNull(WAIT_MS) {
                while (view.title != "ran") delay(50)
                if (!rule) while (counter.connections.get() == 0 || counter.packets.get() == 0) delay(50)
            } != null
            if (ran && rule) delay(QUIET_MS)
            ran
        } finally {
            view.destroy()
        }
    }

    private class Counter : Closeable {
        private val tcp = ServerSocket(0, 20, InetAddress.getByName("127.0.0.1"))
        private val udp = DatagramSocket(0, InetAddress.getByName("127.0.0.1"))
        val port: Int = tcp.localPort
        val stun: Int = udp.localPort
        val connections = AtomicInteger()
        val packets = AtomicInteger()

        init {
            thread(isDaemon = true, name = TAG) { runCatching { while (true) { tcp.accept().close(); connections.incrementAndGet() } } }
            thread(isDaemon = true, name = TAG) { runCatching { while (true) { udp.receive(DatagramPacket(ByteArray(2048), 2048)); packets.incrementAndGet() } } }
        }

        override fun close() { runCatching { tcp.close() }; runCatching { udp.close() } }
    }
}
