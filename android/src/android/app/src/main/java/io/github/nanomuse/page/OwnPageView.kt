package io.github.nanomuse.page

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.ContextWrapper
import android.content.Intent
import android.net.Uri
import android.view.View
import android.webkit.CookieManager
import android.webkit.MimeTypeMap
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import com.openminis.app.R
import com.openminis.app.ui.browser.BrowserExternalSchemeHandler
import kotlinx.coroutines.MainScope
import kotlinx.coroutines.launch
import java.io.ByteArrayInputStream
import java.io.File

/** Keeps one web view to its [OwnPage]: the preview in the chat, the one among the files, and printing. */
class OwnPageView(val page: OwnPage) {

    /** Asked from the web view's own threads as well; no until [load] knows better. */
    @Volatile private var sealed = false
    private var wantsScripts = false
    private var told = false

    /** Before anything loads. [scripts] is what the place wants, given only when nothing can get out. */
    fun shut(view: WebView, scripts: Boolean) {
        wantsScripts = scripts
        view.settings.apply {
            javaScriptEnabled = false
            blockNetworkLoads = true
            allowFileAccess = false
            allowContentAccess = false
            setGeolocationEnabled(false)
        }
        CookieManager.getInstance().setAcceptThirdPartyCookies(view, false)
    }

    /** Opens the page, the first time after a look at whether this web view keeps it in. */
    fun load(view: WebView) {
        MainScope().launch {
            sealed = OwnPageProbe.sealed(view.context)
            view.settings.javaScriptEnabled = wantsScripts && sealed
            view.loadUrl(page.address)
        }
    }

    /** Every request the web view tells about is answered here, and only from the page's folder. */
    fun answer(view: WebView, request: WebResourceRequest): WebResourceResponse? {
        val address = request.url.toString()
        if (request.url.scheme in listOf("data", "blob", "about")) return null
        val file = if (OwnPage.isOwn(address)) page.file(address) else null
        if (file == null) return nothing(if (OwnPage.isOwn(address)) 404 else 403)
        val type = OwnPage.type(file.name)
            ?: MimeTypeMap.getSingleton().getMimeTypeFromExtension(file.extension.lowercase())
            ?: "application/octet-stream"
        return runCatching { answer(view, file, type) }.getOrElse { nothing(404) }
    }

    private fun answer(view: WebView, file: File, type: String): WebResourceResponse {
        val body = if (sealed || "html" !in type) {
            file.inputStream()
        } else {
            val html = file.readBytes()
            if (OwnPage.hasScript(html)) tellOnce(view)
            ByteArrayInputStream(OwnPage.tame(html))
        }
        // No charset: the page says it itself, as it does when it is opened from a disk.
        return WebResourceResponse(type, null, 200, "OK", OwnPage.HEADERS, body)
    }

    private fun nothing(status: Int) =
        WebResourceResponse("text/plain", null, status, "Nothing here", OwnPage.HEADERS, ByteArrayInputStream(ByteArray(0)))

    /** Why a page does nothing: TalkBack reads a toast out. */
    private fun tellOnce(view: WebView) {
        view.post {
            if (told || !wantsScripts) return@post
            told = true
            Toast.makeText(view.context, R.string.nm_own_page_old_webview, Toast.LENGTH_LONG).show()
        }
    }

    /** Where the page may go; true when the web view is not to go there itself. */
    fun go(view: WebView, request: WebResourceRequest): Boolean {
        val step = OwnPage.step(request.url.toString(), tapped = request.hasGesture() && !request.isRedirect)
        when (step) {
            OwnPage.Step.STAY_INSIDE -> return false
            OwnPage.Step.NOTHING -> Unit
            OwnPage.Step.OPEN_IN_APP -> BrowserExternalSchemeHandler.handle(view.context, request.url)
            OwnPage.Step.ASK -> ask(view, request.url)
        }
        return true
    }

    private var question: AlertDialog? = null

    private fun ask(view: WebView, url: Uri) {
        val activity = activity(view) ?: return
        if (question?.isShowing == true) return
        question = AlertDialog.Builder(activity)
            .setTitle(R.string.nm_open_address_title)
            .setMessage(url.toString())
            .setNegativeButton(android.R.string.cancel, null)
            .setPositiveButton(R.string.nm_open_address_open) { _, _ ->
                val open = Intent(Intent.ACTION_VIEW, url).addCategory(Intent.CATEGORY_BROWSABLE)
                runCatching { activity.startActivity(open) }.onFailure {
                    Toast.makeText(activity, R.string.nm_open_address_no_app, Toast.LENGTH_LONG).show()
                }
            }
            .show()
    }

    /** The client for a web view that has no other. */
    fun client(finished: (WebView) -> Unit = {}): WebViewClient = object : WebViewClient() {
        override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest) = answer(view, request)
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = go(view, request)
        override fun onPageFinished(view: WebView, url: String) = finished(view)
    }

    companion object {
        /** The web view itself may be made with the application's context; what it hangs in is not. */
        private fun activity(view: View): Activity? =
            generateSequence(view) { it.parent as? View }.firstNotNullOfOrNull { activity(it.context) }

        private tailrec fun activity(context: Context?): Activity? = when (context) {
            is Activity -> context
            is ContextWrapper -> activity(context.baseContext)
            else -> null
        }
    }
}
