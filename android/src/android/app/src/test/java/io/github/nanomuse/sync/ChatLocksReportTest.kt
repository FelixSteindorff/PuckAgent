package io.github.nanomuse.sync

import io.github.nanomuse.cloud.NanoMuseCloud.CloudException
import java.io.IOException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** What the server hears about the chats that are locked on this phone. */
class ChatLocksReportTest {
    private fun chat(session: String, owner: String?) =
        SyncConversation(session, "cid-$session", "side", "", "", pushedTitle = null, pushed = true, owner = owner)

    @Test
    fun `only the ids of this account's locked chats are sent`() {
        val chats = listOf(chat("b", "me"), chat("a", "me"), chat("open", "me"), chat("other", "someone"))
        assertEquals(listOf("cid-a", "cid-b"), ChatLocksReport.cids(setOf("a", "b", "other", "never shared"), chats, "me"))
        val body = ChatLocksReport.body(listOf("cid-a"), "phone-1", "nm_abcdefghijklmnop")
        assertEquals(setOf("op", "phone", "sign_in", "chats"), body.keys().asSequence().toSet())
        assertEquals("nm_abcdefg", body.getString("sign_in"))
        assertEquals("[\"cid-a\"]", body.getJSONArray("chats").toString())
    }

    @Test
    fun `an unlock sends the list without the chat`() {
        assertEquals(emptyList<String>(), ChatLocksReport.cids(emptySet(), listOf(chat("a", "me")), "me"))
    }

    @Test
    fun `a server that is away is asked again and an old one is not`() {
        for (status in listOf(0, 408, 429, 502)) assertTrue(ChatLocksReport.worthAnotherTry(CloudException("x", "", status)))
        for (status in listOf(400, 401, 404)) assertFalse(ChatLocksReport.worthAnotherTry(CloudException("x", "", status)))
        assertTrue(ChatLocksReport.worthAnotherTry(IOException()))
    }
}
