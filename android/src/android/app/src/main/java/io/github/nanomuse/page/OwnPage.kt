package io.github.nanomuse.page

import java.io.File
import java.net.URI
import java.net.URLDecoder

/**
 * A web page among the phone's own files, mostly one the agent wrote. A picture in it is requested
 * as soon as the page opens, and its address goes out with the request, so a page the agent read
 * could have it write one that carries private things. While such a page is shown or printed,
 * nothing in it reaches another computer. What lies beside it loads as ever.
 *
 * The page is not opened as a `file:` address, where it could read whatever the app can. It gets a
 * host of its own that does not exist, and the app answers for it out of the page's folder
 * ([OwnPageView]). This file holds what needs no Android: the addresses, the files and the rules.
 */
class OwnPage(file: File) {

    private val page: File = file.absoluteFile
    private val folder: File = page.parentFile ?: page

    /** Where the web view finds the page. */
    val address: String = URI("https", HOST, "/" + page.name, null).toASCIIString()

    /** The file behind an address of this page's host; null for one that is not there or lies outside. */
    fun file(address: String): File? {
        val path = path(address) ?: return null
        return runCatching {
            // a link inside the folder may point out of it
            val root = folder.canonicalFile
            File(root, path).canonicalFile.takeIf { it.isFile && it.toPath().startsWith(root.toPath()) }
        }.getOrNull()
    }

    /** The `file://` spelling the rest of the app knows the page by; other addresses stay. */
    fun shown(address: String): String = path(address)?.let { "file://" + File(folder, it).path } ?: address

    private fun path(address: String): String? {
        if (!isOwn(address)) return null
        val raw = address.substring(ORIGIN.length).substringBefore('#').substringBefore('?')
        // URLDecoder reads a plus as a space, a path does not
        return runCatching { URLDecoder.decode(raw.replace("+", "%2B"), "UTF-8") }.getOrNull()?.trimStart('/')
    }

    /** What happens when the page, or somebody in it, wants to go somewhere. */
    enum class Step { STAY_INSIDE, NOTHING, OPEN_IN_APP, ASK }

    companion object {
        /** `.invalid` never leads anywhere (RFC 2606). */
        const val HOST = "puck-page.invalid"
        const val ORIGIN = "https://$HOST"

        /** The first WebView that keeps to [HEADERS]' Connection-Allowlist. */
        const val SEALED_SINCE = 152

        fun of(url: String): OwnPage? =
            if (url.startsWith("file://")) OwnPage(File(url.removePrefix("file://"))) else null

        fun isOwn(address: String): Boolean =
            address == ORIGIN || address.startsWith("$ORIGIN/")

        /** Whether this WebView (its version name, "152.0.7930.12") should know the rule; [OwnPageProbe] tries it. */
        fun sealed(version: String?): Boolean =
            (version?.substringBefore('.')?.trim()?.toIntOrNull() ?: 0) >= SEALED_SINCE

        /** No connection to anywhere but the page's own host, however it is opened. */
        val ALLOWLIST: Pair<String, String> = "Connection-Allowlist" to "(response-origin)"

        /**
         * The policy keeps every load inside. What it does not reach is a connection opened in
         * advance, a page fetched in advance and a call between browsers: those stop at the
         * allowlist, which a WebView before [SEALED_SINCE] does not know. Where [OwnPageProbe] does not
         * see it work, a page gets no scripts, and [tame] takes the rest.
         */
        val HEADERS: Map<String, String> = mapOf(
            "Content-Security-Policy" to listOf(
                "default-src 'none'",
                "script-src $ORIGIN 'unsafe-inline' 'unsafe-eval' data: blob:",
                "style-src $ORIGIN 'unsafe-inline' data: blob:",
                "img-src $ORIGIN data: blob:",
                "media-src $ORIGIN data: blob:",
                "font-src $ORIGIN data: blob:",
                "connect-src $ORIGIN data: blob:",
                "frame-src $ORIGIN data: blob:",
                "worker-src $ORIGIN blob:",
                "object-src 'none'",
                "base-uri $ORIGIN",
                "form-action $ORIGIN",
                "sandbox allow-scripts allow-same-origin allow-forms allow-modals allow-popups allow-pointer-lock",
            ).joinToString("; "),
            ALLOWLIST,
            "X-DNS-Prefetch-Control" to "off",
            "Referrer-Policy" to "no-referrer",
            "Cache-Control" to "no-store",
        )

        /** For a WebView that cannot be sealed: without links in the head and without frames. */
        fun tame(html: ByteArray): ByteArray {
            val wide = when {
                html.size < 2 -> null
                html[0] == 0xFE.toByte() && html[1] == 0xFF.toByte() -> Charsets.UTF_16
                html[0] == 0xFF.toByte() && html[1] == 0xFE.toByte() -> Charsets.UTF_16
                else -> null
            }
            // one letter per byte, so that every other byte stays what it was
            val text = String(html, wide ?: Charsets.ISO_8859_1)
            val tamed = OPENS_A_WAY.replace(text) { "<x-" + it.groupValues[1] }
            return if (wide == null) tamed.toByteArray(Charsets.ISO_8859_1) else ("\uFEFF" + tamed).toByteArray(Charsets.UTF_8)
        }

        private val OPENS_A_WAY = Regex("<(link|iframe|frame)(?![a-z0-9-])", RegexOption.IGNORE_CASE)

        fun hasScript(html: ByteArray): Boolean =
            String(html, Charsets.ISO_8859_1).contains("<script", ignoreCase = true)

        /**
         * [tapped] is whether a person touched the page just now. A page that sends itself, a form or
         * a click somewhere stays where it is; a tapped link asks first and shows its whole address.
         */
        fun step(address: String, tapped: Boolean): Step {
            val scheme = address.substringBefore(':', "").lowercase()
            return when {
                isOwn(address) || scheme == "about" -> Step.STAY_INSIDE
                !tapped || scheme in listOf("", "file", "content", "data", "blob", "javascript") -> Step.NOTHING
                scheme == "minis" || scheme == "nanomuse" -> Step.OPEN_IN_APP
                else -> Step.ASK
            }
        }

        private val TYPES = mapOf(
            "html" to "text/html", "htm" to "text/html", "xhtml" to "application/xhtml+xml",
            "css" to "text/css", "js" to "text/javascript", "mjs" to "text/javascript",
            "json" to "application/json", "map" to "application/json", "wasm" to "application/wasm",
            "txt" to "text/plain", "md" to "text/plain", "csv" to "text/csv", "xml" to "text/xml",
            "svg" to "image/svg+xml", "png" to "image/png", "jpg" to "image/jpeg", "jpeg" to "image/jpeg",
            "gif" to "image/gif", "webp" to "image/webp", "avif" to "image/avif", "ico" to "image/x-icon",
            "woff" to "font/woff", "woff2" to "font/woff2", "ttf" to "font/ttf", "otf" to "font/otf",
            "mp3" to "audio/mpeg", "m4a" to "audio/mp4", "wav" to "audio/wav", "ogg" to "audio/ogg",
            "mp4" to "video/mp4", "webm" to "video/webm",
        )

        /** A script or a style of the wrong type is not run, so these do not hang on the phone's own table. */
        fun type(name: String): String? = TYPES[name.substringAfterLast('.', "").lowercase()]
    }
}
