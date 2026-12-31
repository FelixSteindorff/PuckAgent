package io.github.nanomuse.pictures

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PictureAddressTest {
    /** The server's own examples (tests/test_links.py), and more with what its `canonical` answers. */
    @Test fun `an address is spelled the way the server spells it`() {
        for ((written, spelled) in SPELLINGS) assertEquals(written, spelled, PictureAddress.of(written))
        for (none in NO_ADDRESS) assertNull(none, PictureAddress.of(none))
    }

    @Test fun `only the whole address is the same`() {
        for (other in listOf(
            "http://example.com/a?b=1", "https://example.com/a/?b=1", "https://example.com/A?b=1", "https://example.com/a?b=1&c=2",
            "https://x.example.com/a?b=1", "https://example.com:8443/a?b=1", "https://example.com/a?b=1&auto_play=true",
        )) assertNotEquals("https://example.com/a?b=1", PictureAddress.of(other))
    }

    @Test fun `own files and the own relay are not foreign`() {
        val relay = "https://relay.example/base/"
        for (own in listOf("minis://workspace/roof.png", "nanomuse://workspace/roof.png", "roof.png", "/var/a.png", "./pictures/a:b.png", "file:///tmp/a.png", "data:image/png;base64,AA", "content://x/1", "https://RELAY.example:443/media/a.png")) {
            assertFalse(own, PictureAddress.isForeign(own, relay))
        }
        for (foreign in listOf("https://example.org/a.png", "HTTPS://example.org/a.png", " https://example.org/a.png", "ftp://example.org/a.png", "https://relay.example.org/a.png", "http://relay.example/a.png", "https://relay.example:8443/a.png", "https://relay.example@example.org/a.png", "//example.org/a.png", "https://a.com/x y")) {
            assertTrue(foreign, PictureAddress.isForeign(foreign, relay))
            assertTrue(foreign, PictureAddress.isForeign(foreign, null))
        }
    }

    @Test fun `an address is read the way Markdown reads it`() {
        assertEquals("https://example.org/a_b?x=1&y=2", PictureAddress.read("https://example.org/a\\_b?x=1&amp;y=2"))
        assertEquals("https://example.org/a%5Cb", PictureAddress.read("https://example.org/a%5Cb"))
    }

    @Test fun `the site is named with an unusual port`() {
        assertEquals("example.org", PictureAddress.site("https://example.org/a"))
        assertEquals("example.org:8080", PictureAddress.site("http://example.org:8080/?a"))
    }

    companion object {
        val SPELLINGS = listOf(
            "HTTPS://Example.com:443/a?b=1#part" to "https://example.com/a?b=1",
            "HTTPS://Example.ORG:443#top" to "https://example.org/",
            "https://example.com" to "https://example.com/",
            "https://example.com/ü" to "https://example.com/%C3%BC",
            "https://example.com/%c3%bc" to "https://example.com/%C3%BC",
            "https://bücher.example/a" to "https://xn--bcher-kva.example/a",
            "https://bu\u0308cher.example/u\u0308" to "https://xn--bcher-kva.example/u%CC%88",
            "https://BÜCHER.example/ä?q=ö" to "https://xn--bcher-kva.example/%C3%A4?q=%C3%B6",
            "https://xn--bcher-kva.example/a" to "https://xn--bcher-kva.example/a",
            "https://straße.example/a" to "https://strasse.example/a",
            "https://例え.example/図.png" to "https://xn--r8jz45g.example/%E5%9B%B3.png",
            "https://例え。example/a" to "https://xn--r8jz45g.example/a",
            "https://example.com/a?auto_play=true" to "https://example.com/a?auto_play=true",
            "https://example.com/a.png?" to "https://example.com/a.png",
            "https://example.com?q=1" to "https://example.com/?q=1",
            "https://example.com/a|b[1]{2}^3.png" to "https://example.com/a|b[1]{2}^3.png",
            "https://example.com/a%zz%2" to "https://example.com/a%zz%2",
            "https://example.com/a?q=\"x\"" to "https://example.com/a?q=%22x%22",
            "https://example.com/a?u=http://x.org/%2f&b='c'" to "https://example.com/a?u=http://x.org/%2F&b='c'",
            "https://example.com/a//b/../c" to "https://example.com/a//b/../c",
            "https://example.com:80/" to "https://example.com:80/",
            "http://example.com:80/" to "http://example.com/",
            "https://example.com:/a" to "https://example.com/a",
            "https://example.com./a" to "https://example.com./a",
            "https://[2001:DB8::1]:8080/a" to "https://[2001:db8::1]:8080/a",
            "https://a_b.example/x" to "https://a_b.example/x",
            "https://example.com/😀?😀" to "https://example.com/%F0%9F%98%80?%F0%9F%98%80",
        )
        val NO_ADDRESS = listOf(
            "", "roof.png", "ftp://example.com/a", "https://u:p@example.com/a", "https://a.com/x y", "https://a.com/x\u00A0y", "https:///a",
            "https://example.com/a\\b", "https://a..b/", "https://a.com:99999/", "https://a.com:x/", "https://${"a".repeat(64)}.com/",
            "https://a.com/${"a".repeat(4000)}", "https://\u2100.example/",
        )
    }
}
