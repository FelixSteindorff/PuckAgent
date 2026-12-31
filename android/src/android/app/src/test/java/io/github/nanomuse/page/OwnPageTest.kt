package io.github.nanomuse.page

import io.github.nanomuse.page.OwnPage.Step
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.nio.file.Files

/** What a page of the phone's own may reach. The device test asks a real web view (OwnPageDeviceTest). */
class OwnPageTest {
    @get:Rule val temp = TemporaryFolder()

    private fun page(name: String = "page.html"): OwnPage {
        val folder = File(temp.root, "chat").apply { mkdirs() }
        return OwnPage(File(folder, name).apply { writeText("<p>Roof</p>") })
    }

    @Test fun `a page and what lies beside it is found`() {
        val page = page("Dach 100% + Ü#1?.html")
        assertEquals("Dach 100% + Ü#1?.html", page.file(page.address)?.name)
        assertEquals("file://${temp.root}/chat/Dach 100% + Ü#1?.html", page.shown(page.address))
        File(temp.root, "chat/pictures").mkdirs()
        File(temp.root, "chat/pictures/roof 1.png").writeText("x")
        assertNotNull(page.file("${OwnPage.ORIGIN}/pictures/roof%201.png?size=2#top"))
        assertNull(page.file("${OwnPage.ORIGIN}/pictures"))
        assertNull(page.file("${OwnPage.ORIGIN}/missing.png"))
        assertNull(page.file("${OwnPage.ORIGIN}/%zz"))
    }

    @Test fun `nothing outside the folder is handed out`() {
        val page = page()
        File(temp.root, "secret.txt").writeText("x")
        File(temp.root, "chat-2").mkdirs()
        File(temp.root, "chat-2/secret.txt").writeText("x")
        Files.createSymbolicLink(File(temp.root, "chat/link.txt").toPath(), File(temp.root, "secret.txt").toPath())
        for (path in listOf("../secret.txt", "%2e%2e/secret.txt", "..%2fsecret.txt", "/../secret.txt", "../chat-2/secret.txt", "link.txt", "${temp.root}/secret.txt")) {
            assertNull(path, page.file("${OwnPage.ORIGIN}/$path"))
        }
        for (other in listOf("https://example.org/page.html", "http://${OwnPage.HOST}/page.html", "https://${OwnPage.HOST}.example.org/page.html", "https://${OwnPage.HOST}:8443/page.html", "file://${temp.root}/chat/page.html")) {
            assertNull(other, page.file(other))
        }
    }

    @Test fun `only a file of the phone is an own page`() {
        assertNotNull(OwnPage.of("file:///data/a.html"))
        for (url in listOf("https://example.org", "http://example.org/a.html", "about:blank")) assertNull(url, OwnPage.of(url))
    }

    @Test fun `a page goes nowhere by itself and a tapped link asks`() {
        val out = listOf("https://example.org/news?q=1", "http://example.org", "ftp://example.org/a", "mailto:a@example.org?body=x", "tel:123", "intent://x#Intent;scheme=https;end", "https://${OwnPage.HOST}.example.org/", "https://${OwnPage.HOST}@example.org/")
        for (address in out) {
            assertEquals(address, Step.NOTHING, OwnPage.step(address, tapped = false))
            assertEquals(address, Step.ASK, OwnPage.step(address, tapped = true))
        }
        for (address in listOf("file:///data/data/x", "content://x/y", "javascript:alert(1)", "data:text/html,x", "blob:https://x/1", "")) {
            assertEquals(address, Step.NOTHING, OwnPage.step(address, tapped = true))
        }
        assertEquals(Step.NOTHING, OwnPage.step("minis://open_terminal?init_command=ls", tapped = false))
        assertEquals(Step.OPEN_IN_APP, OwnPage.step("minis://workspace/a.png", tapped = true))
        for (tapped in listOf(true, false)) assertEquals(Step.STAY_INSIDE, OwnPage.step("${OwnPage.ORIGIN}/other.html", tapped))
    }

    @Test fun `the policy names no other computer`() {
        val policy = OwnPage.HEADERS.getValue("Content-Security-Policy")
        assertTrue(policy.startsWith("default-src 'none'"))
        for (word in policy.split("; ").flatMap { it.split(" ").drop(1) }) {
            assertTrue(word, word == OwnPage.ORIGIN || word in listOf("data:", "blob:") || word.startsWith("'") || word.startsWith("allow-"))
        }
        assertFalse("downloads" in policy)
        assertEquals("(response-origin)", OwnPage.HEADERS["Connection-Allowlist"])
    }

    @Test fun `an older web view runs no scripts`() {
        for (new in listOf("152.0.7930.12", "161.0.1", "152")) assertTrue(new, OwnPage.sealed(new))
        for (old in listOf("151.0.7922.40", "113.0.5672.136", "", "x", null)) assertFalse("$old", OwnPage.sealed(old))
    }

    @Test fun `there it loses what connects in advance`() {
        val html = "\uFEFF<link rel=preconnect href=//a.example><LINK\nrel=dns-prefetch><iframe srcdoc='&lt;link>'></iframe><p>Ü <linker></p>".toByteArray()
        assertEquals("\uFEFF<x-link rel=preconnect href=//a.example><x-LINK\nrel=dns-prefetch><x-iframe srcdoc='&lt;link>'></iframe><p>Ü <linker></p>", String(OwnPage.tame(html)))
        for (wide in listOf(Charsets.UTF_16LE, Charsets.UTF_16BE)) {
            assertEquals("\uFEFF<x-link rel=preconnect>Ü", String(OwnPage.tame("\uFEFF<link rel=preconnect>Ü".toByteArray(wide))))
        }
    }

    @Test fun `scripts and styles carry their type`() {
        assertEquals("text/javascript", OwnPage.type("a.min.JS"))
        assertEquals("text/css", OwnPage.type("a.css"))
        assertNull(OwnPage.type("a.unknown"))
    }
}
