package io.github.nanomuse.pictures

import java.net.IDN

/**
 * The address of a picture in a text the agent wrote. A picture is requested as soon as it is drawn,
 * and its address goes out with the request, so a page the agent read could have it write one that
 * carries private things. The server names the addresses that did not come from the model; what is
 * compared, and then asked for, is the one spelling below.
 */
object PictureAddress {
    private const val MAX_BYTES = 4000
    private val OWN = setOf("minis", "nanomuse", "file", "content", "data", "android.resource")
    private const val PLAIN = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789/%:@!$&'()*+,;=?~-._[]|{}^"
    private val ESCAPE = Regex("%[0-9A-Fa-f]{2}")
    private val NOT_IN_A_HOST = "/?#@:%[]\\".toSet()

    /**
     * One spelling per request, as `canonical` in nanomuse/links.py: scheme and host in lower case,
     * other letters in the host as Punycode, no default port, no fragment, `/` for an empty path,
     * escapes in capitals. Nothing is dropped that a server would see. Null for what is no plain
     * address on the web.
     */
    fun of(source: String): String? {
        val text = source.trim()
        val mark = text.indexOf("://")
        if (mark < 0 || text.toByteArray().size > MAX_BYTES) return null
        if (text.any { it.isWhitespace() || Character.isSpaceChar(it) || it.isISOControl() || it == '\\' }) return null
        val scheme = text.substring(0, mark).lowercase()
        val usual = when (scheme) { "http" -> 80; "https" -> 443; else -> return null }
        val whole = text.substring(mark + 3).substringBefore('#')
        val place = whole.takeWhile { it != '/' && it != '?' }
        val rest = whole.substring(place.length)
        val path = rest.substringBefore('?')
        val query = rest.substringAfter('?', "")
        val (name, port) = split(place) ?: return null
        val host = host(name) ?: return null
        return buildString {
            append(scheme).append("://").append(host)
            if (port != null && port != usual) append(':').append(port)
            append(if (path.isEmpty()) "/" else escaped(path))
            if (query.isNotEmpty()) append('?').append(escaped(query))
        }
    }

    private fun split(place: String): Pair<String, Int?>? {
        if ('@' in place) return null
        val colon = if (place.startsWith("[")) place.indexOf("]:").let { if (it < 0) -1 else it + 1 } else place.indexOf(':')
        if (colon < 0) return place to null
        val number = place.substring(colon + 1)
        if (number.isEmpty()) return place.substring(0, colon) to null
        if (!number.all { it in '0'..'9' }) return null
        val port = number.toIntOrNull()?.takeIf { it <= 65535 } ?: return null
        return place.substring(0, colon) to port
    }

    private fun host(name: String): String? {
        if (name.startsWith("[")) return if (name.endsWith("]") && name.length > 2) name.lowercase() else null
        // The same table as the server's: an "ß" becomes "ss". What is asked for is this spelling.
        val plain = if (name.all { it.code < 0x80 }) name else runCatching { IDN.toASCII(name, IDN.ALLOW_UNASSIGNED) }.getOrNull() ?: return null
        val labels = plain.lowercase().removeSuffix(".").split('.')
        if (labels.any { it.length !in 1..63 } || plain.any { it in NOT_IN_A_HOST || it.code !in 0x21..0x7E }) return null
        return plain.lowercase()
    }

    private fun escaped(text: String): String {
        val out = StringBuilder()
        for (byte in text.toByteArray()) {
            val value = byte.toInt() and 0xFF
            if (value < 0x80 && value.toChar() in PLAIN) out.append(value.toChar())
            else out.append('%').append("0123456789ABCDEF"[value shr 4]).append("0123456789ABCDEF"[value and 15])
        }
        return ESCAPE.replace(out) { it.value.uppercase() }
    }

    private val ESCAPED_SIGN = Regex("""\\([!-/:-@\[-`{-~])""")

    /** The address as Markdown reads it, which is the one that would be asked for. */
    fun read(source: String): String = ESCAPED_SIGN.replace(source.replace("&amp;", "&"), "$1")

    /** The site as it is named on the button: the host, and the port where it is not the usual one. */
    fun site(address: String): String = address.substringAfter("://").takeWhile { it != '/' && it != '?' }

    private fun origin(address: String): String = address.substringBefore("://") + "://" + site(address)

    /**
     * Whether loading it asks a computer that is neither this phone nor the person's own relay.
     * A bare path is a file in the chat's folder.
     */
    fun isForeign(source: String, relay: String?): Boolean {
        val text = source.trim()
        val scheme = text.substringBefore(':', "").trim().lowercase()
        // the phone's image loader takes neither, but a "//host/a.png" is an address of a site
        if (text.startsWith("//") || text.startsWith("\\\\")) return true
        if (scheme.isEmpty() || '/' in scheme || scheme in OWN) return false
        val address = of(text) ?: return true
        return relay?.let(::of)?.let(::origin) != origin(address)
    }

    fun set(addresses: Collection<String>?): Set<String> = addresses.orEmpty().mapNotNullTo(LinkedHashSet(), ::of)
}
