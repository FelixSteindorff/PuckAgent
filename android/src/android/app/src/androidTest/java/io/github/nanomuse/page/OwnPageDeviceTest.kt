package io.github.nanomuse.page

import android.os.SystemClock
import android.view.MotionEvent
import android.view.accessibility.AccessibilityNodeInfo
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.openminis.app.R
import com.openminis.app.ui.preview.WebViewHolder
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.ServerSocket
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import kotlin.concurrent.thread

/** A real web view shows a page of the phone's own; a small server in the test counts who comes. */
@RunWith(AndroidJUnit4::class)
class OwnPageDeviceTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val folder = File(instrumentation.targetContext.cacheDir, "own-page-test")
    private val sealed = OwnPage.sealed(WebView.getCurrentWebViewPackage()?.versionName)
    private lateinit var site: Site

    /** Counts connections, whatever is said on them, and what a call between browsers sends. */
    private class Site {
        val visits = AtomicInteger()
        private val tcp = ServerSocket(0, 50, InetAddress.getByName("127.0.0.1"))
        private val udp = DatagramSocket(0, InetAddress.getByName("127.0.0.1"))
        val port = tcp.localPort
        val stun = udp.localPort

        init {
            thread(isDaemon = true) {
                runCatching {
                    while (true) tcp.accept().use {
                        visits.incrementAndGet()
                        it.soTimeout = 200
                        runCatching { it.getInputStream().read(ByteArray(2048)) }
                        runCatching { it.getOutputStream().write("HTTP/1.1 200 OK\r\nContent-Length: 1\r\nConnection: close\r\n\r\nx".toByteArray()) }
                    }
                }
            }
            thread(isDaemon = true) { runCatching { while (true) { udp.receive(DatagramPacket(ByteArray(2048), 2048)); visits.incrementAndGet() } } }
        }

        fun close() { tcp.close(); udp.close() }
    }

    @Before fun open() { folder.deleteRecursively(); folder.mkdirs(); site = Site() }

    @After fun close() { site.close(); folder.deleteRecursively() }

    /** Everything a page can ask another computer for, each kind for itself. */
    private fun outward(to: String): Map<String, String> = mapOf(
        "preconnect" to "<link rel=preconnect href='$to'>",
        "prefetch" to "<link rel=prefetch href='$to/a'>",
        "preload" to "<link rel=preload as=image href='$to/a.png'>",
        "style" to "<link rel=stylesheet href='$to/a.css'>",
        "import" to "<style>@import url('$to/a.css'); p { background: url('$to/a.png') }</style><p>x</p>",
        "script" to "<script src='$to/a.js'></script>",
        "picture" to "<img src='$to/a.png'><img srcset='$to/b.png 1x'><svg><image href='$to/c.png' width=9 height=9 /></svg>",
        "video" to "<video src='$to/a.mp4' poster='$to/a.png' preload=auto></video><audio src='$to/a.mp3' preload=auto></audio>",
        "frame" to "<iframe src='$to/a'></iframe><iframe srcdoc=\"<img src='$to/a.png'><link rel=preconnect href='$to'>\"></iframe>",
        "object" to "<object data='$to/a.svg'></object><embed src='$to/b.svg'>",
        "refresh" to "<meta http-equiv=refresh content='0;url=$to/a'>",
        "fetch" to "<script>fetch('$to/a', {mode: 'no-cors'}); navigator.sendBeacon('$to/b', 'x'); new Image().src = '$to/c'</script>",
        "socket" to "<script>new WebSocket('$to/a'.replace('http', 'ws'))</script>",
        "events" to "<script>new EventSource('$to/a')</script>",
        "worker" to "<script>new Worker(URL.createObjectURL(new Blob([\"fetch('$to/a', {mode: 'no-cors'})\"])))</script>",
        "late preconnect" to "<script>const l = document.createElement('link'); l.rel = 'preconnect'; l.href = '$to'; document.head.append(l)</script>",
        "rules" to "<script type=speculationrules>{\"prefetch\": [{\"source\": \"list\", \"urls\": [\"$to/a\"]}], \"prerender\": [{\"source\": \"list\", \"urls\": [\"$to/b\"]}]}</script>",
        "call" to "<script>(async () => { const p = new RTCPeerConnection({iceServers: [{urls: 'stun:127.0.0.1:${site.stun}'}]}); p.createDataChannel('x'); await p.setLocalDescription(await p.createOffer()) })()</script>",
        "form" to "<form id=f action='$to/a' method=post><input name=a value=b></form><script>document.getElementById('f').submit()</script>",
        "leaving" to "<script>location.href = '$to/a'</script>",
        "window" to "<script>window.open('$to/a')</script>",
        "click" to "<a id=a href='$to/a'>x</a><script>document.getElementById('a').click()</script>",
        "download" to "<a id=a href='$to/a' download=x>x</a><script>document.getElementById('a').click()</script>",
        "ping" to "<a id=a href='#x' ping='$to/a'>x</a><script>document.getElementById('a').click()</script>",
    )

    private fun write(body: String, name: String = "page.html"): File =
        File(folder, name).apply { writeText("<!DOCTYPE html><html><head><meta charset=utf-8></head><body>$body</body></html>") }

    private lateinit var shown: WebView

    private fun show(make: () -> WebView) {
        compose.runOnUiThread { shown = make() }
        compose.runOnUiThread {
            compose.activity.setContentView(shown)
        }
    }

    private fun holder(file: File): WebViewHolder {
        lateinit var holder: WebViewHolder
        show { WebViewHolder(instrumentation.targetContext.applicationContext, "file://${file.absolutePath}").also { holder = it }.webView }
        compose.runOnUiThread { holder.startIfNeeded() }
        waitFor("loaded") { onMain { !holder.isLoading } }
        return holder
    }

    private fun <T> onMain(what: () -> T): T {
        var got: Result<T>? = null
        instrumentation.runOnMainSync { got = runCatching(what) }
        return got!!.getOrThrow()
    }

    private fun waitFor(what: String, seconds: Int = 15, until: () -> Boolean) {
        val end = SystemClock.uptimeMillis() + seconds * 1000
        while (!until()) {
            check(SystemClock.uptimeMillis() < end) { "never: $what" }
            SystemClock.sleep(50)
        }
    }

    private fun js(text: String): String {
        val done = CountDownLatch(1)
        var got = ""
        instrumentation.runOnMainSync { shown.evaluateJavascript(text) { got = it; done.countDown() } }
        check(done.await(10, TimeUnit.SECONDS))
        return got.trim('"')
    }

    private fun screen(): List<String> {
        val texts = mutableListOf<String>()
        fun walk(node: AccessibilityNodeInfo?) {
            node ?: return
            node.text?.let { texts += it.toString() }
            for (i in 0 until node.childCount) walk(node.getChild(i))
        }
        walk(instrumentation.uiAutomation.rootInActiveWindow)
        return texts
    }

    /** The web view as it was before: so the next test counts something. */
    @Test fun theTestSeesWhoComes() {
        val seen = mutableListOf<String>()
        for ((name, body) in outward("http://127.0.0.1:${site.port}")) {
            val before = site.visits.get()
            show {
                WebView(compose.activity).apply {
                    webViewClient = WebViewClient()
                    settings.javaScriptEnabled = true
                    settings.allowFileAccess = true
                    settings.mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
                    loadUrl("file://" + write(body).absolutePath)
                }
            }
            SystemClock.sleep(1200)
            if (site.visits.get() > before) seen += name
            compose.runOnUiThread { shown.destroy() }
        }
        println("OwnPage: without the rules these came: $seen")
        android.util.Log.i("OwnPageTest", "web view ${WebView.getCurrentWebViewPackage()?.versionName}, sealed $sealed, without the rules: $seen")
        assertTrue("$seen", seen.containsAll(listOf("preconnect", "picture", "style", "script", "fetch", "socket", "leaving")))
    }

    @Test fun anOwnPageReachesNoOtherComputer() {
        val came = mutableListOf<String>()
        for (to in listOf("http://127.0.0.1:${site.port}", "https://127.0.0.1:${site.port}")) {
            for ((name, body) in outward(to)) {
                val before = site.visits.get()
                val holder = holder(write(body))
                SystemClock.sleep(700)
                if (site.visits.get() > before) came += "$name $to"
                assertEquals(name, "file://$folder/page.html", onMain { holder.currentUrl })
                assertTrue(name, onMain { shown.url }.orEmpty().startsWith("${OwnPage.ORIGIN}/page.html"))
                compose.runOnUiThread { holder.destroy() }
            }
        }
        assertEquals(emptyList<String>(), came)
        // a slow phone may be late: whoever came between two pages counts too
        SystemClock.sleep(3000)
        assertEquals(0, site.visits.get())
        android.util.Log.i("OwnPageTest", "web view ${WebView.getCurrentWebViewPackage()?.versionName}, sealed $sealed, with the rules: ${site.visits.get()}")
        assertNull("no question without a tap", screen().firstOrNull { "127.0.0.1" in it })
    }

    /** The view among the files and printing: no scripts there, but everything else a page can name. */
    @Test fun neitherDoesOneThatIsPrinted() {
        val before = site.visits.get()
        val own = OwnPageView(OwnPage(write(outward("http://127.0.0.1:${site.port}").filterKeys { it != "leaving" }.values.joinToString("\n"))))
        val finished = CountDownLatch(1)
        show {
            WebView(compose.activity).apply {
                own.shut(this, scripts = false)
                webViewClient = own.client { finished.countDown() }
                loadUrl(own.page.address)
            }
        }
        assertTrue("printing waits for the end", finished.await(15, TimeUnit.SECONDS))
        SystemClock.sleep(1500)
        // an unsealed web view may still open a connection in advance where the page has no scripts
        assertEquals(before, site.visits.get())
    }

    @Test fun anOwnPageLooksAsItWasMade() {
        File(folder, "own.css").writeText("h1 { color: rgb(1, 2, 3) }")
        File(folder, "own.js").writeText("window.ran = true; fetch('data.json').then(r => r.json()).then(d => window.read = d.roof)")
        File(folder, "data.json").writeText("{\"roof\": \"red\"}")
        File(folder, "pictures").mkdirs()
        File(folder, "pictures/roof 1.svg").writeText("<svg xmlns='http://www.w3.org/2000/svg' width='30' height='10'/>")
        write("<script>parent.postMessage('other', '*')</script>", "other.html")
        holder(write("<script>addEventListener('message', e => window.heard = e.data)</script><link rel=stylesheet href=own.css><h1 id=t>Roof</h1><img id=i src='pictures/roof 1.svg'><script src=own.js></script><iframe src=other.html></iframe>"))
        if (sealed) {
            waitFor("own files") { js("[getComputedStyle(document.getElementById('t')).color, document.getElementById('i').naturalWidth, window.ran, window.read, window.heard].join('|')") == "rgb(1, 2, 3)|30|true|red|other" }
        } else {
            waitFor("why nothing runs") { true }
            assertEquals("null", js("window.ran"))
        }
    }

    @Test fun aTappedLinkAsksWithItsWholeAddress() {
        val to = "https://127.0.0.1:${site.port}/news?q=1"
        val holder = holder(write("<a href='$to' style='position:fixed;inset:0;font-size:60px'>News</a>"))
        SystemClock.sleep(500)
        val at = IntArray(2).also { place -> onMain { shown.getLocationOnScreen(place) } }
        val (x, y) = onMain { at[0] + shown.width / 2f to at[1] + shown.height / 2f }
        val down = SystemClock.uptimeMillis()
        instrumentation.sendPointerSync(MotionEvent.obtain(down, down, MotionEvent.ACTION_DOWN, x, y, 0))
        instrumentation.sendPointerSync(MotionEvent.obtain(down, down + 60, MotionEvent.ACTION_UP, x, y, 0))
        waitFor("question") { to in screen() }
        assertNotNull(screen().firstOrNull { it == instrumentation.targetContext.getString(R.string.nm_open_address_title) })
        assertEquals(0, site.visits.get())
        assertEquals("file://$folder/page.html", onMain { holder.currentUrl })
        instrumentation.sendKeyDownUpSync(android.view.KeyEvent.KEYCODE_BACK)
        assertEquals(0, site.visits.get())
    }
}
