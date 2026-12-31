package io.github.nanomuse.pictures

import io.github.nanomuse.sync.MessagePictures
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class KnownPicturesTest {
    private val known = KnownPictures(
        KnownPictures.lists(listOf(MessagePictures("m1", "s", "https://example.org/a.png?size=1\nhttps://example.org/b.png"), MessagePictures("m2", "s", ""))),
        writing = "m3",
    )

    @After fun forget() = KnownPictures.forget()

    @Test fun `only what came with this answer loads by itself`() {
        assertEquals("https://example.org/a.png?size=1", known.allowed("https://EXAMPLE.org/a.png?size=1#x", "m1"))
        assertEquals("a piece of the same answer", "https://example.org/b.png", known.allowed("https://example.org/b.png", "m1#2"))
        for (other in listOf("https://example.org/a.png", "https://example.org/a.png?size=12", "http://example.org/b.png", "")) assertNull(other, known.allowed(other, "m1"))
        for (message in listOf("m2", "m3", "", null)) assertNull("$message", known.allowed("https://example.org/b.png", message))
        assertNull(KnownPictures().allowed("https://example.org/b.png", "m1"))
    }

    @Test fun `what a person asked for loads everywhere, and only that`() {
        KnownPictures.ask("https://example.org/c.png")
        assertEquals("https://example.org/c.png", known.allowed("https://example.org/c.png", null))
        assertNull(known.allowed("https://example.org/c.png?q=1", null))
        KnownPictures.ask("https://example.org/c.png")
        assertEquals(2, KnownPictures.tries("https://example.org/c.png"))
    }

    @Test fun `an answer being written is told apart`() {
        assertTrue(known.isWriting("m3#1"))
        for (message in listOf("m1", "", null)) assertFalse("$message", known.isWriting(message))
        assertFalse(KnownPictures().isWriting(""))
    }
}
