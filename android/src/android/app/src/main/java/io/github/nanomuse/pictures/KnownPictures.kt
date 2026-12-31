package io.github.nanomuse.pictures

import android.content.Context
import androidx.compose.runtime.Composable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.collectAsState
import androidx.compose.ui.platform.LocalContext
import io.github.nanomuse.cloud.NanoMuseCloud
import io.github.nanomuse.sync.MessagePictures
import io.github.nanomuse.sync.RoomSyncStore
import io.github.nanomuse.sync.SyncDatabase
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.map

/**
 * Which pictures from another site may load. The server names the addresses that did not come from
 * the model; what the phone itself answered or posted has no such list. [writing] is the answer
 * being written just now: its end, and with it the list, is still to come.
 */
class KnownPictures(private val lists: Map<String, Set<String>> = emptyMap(), private val writing: String? = null) {

    /** The address to ask for, or null while the picture waits. */
    fun allowed(source: String, message: String?): String? =
        PictureAddress.of(PictureAddress.read(source))?.takeIf { it in asked || it in lists[id(message)].orEmpty() }

    fun isWriting(message: String?): Boolean = message != null && id(message) == writing?.let(::id)

    companion object {
        /** What the person had loaded since the app started; the address went out already. The number counts the tries. */
        private val asked = mutableStateMapOf<String, Int>()

        /** A long answer stands in several pieces, `id#2`. */
        private fun id(message: String?): String = message.orEmpty().substringBefore('#')

        fun ask(address: String) { asked[address] = (asked[address] ?: 0) + 1 }

        fun tries(address: String): Int = asked[address] ?: 0

        internal fun forget() = asked.clear()

        fun lists(rows: List<MessagePictures>): Map<String, Set<String>> =
            rows.associate { it.messageId to it.addresses.split('\n').filterTo(HashSet()) { line -> line.isNotEmpty() } }

        /** The list that came with an answer another device gave in this chat. */
        suspend fun remember(context: Context, sessionId: String, messageId: String, addresses: Collection<String>) {
            if (addresses.isNotEmpty()) runCatching { RoomSyncStore(context).putPictures(messageId, sessionId, addresses.toList()) }
        }

        fun isForeign(context: Context, source: String): Boolean =
            PictureAddress.isForeign(PictureAddress.read(source), NanoMuseCloud.baseUrl(context))
    }
}

/** Without a chat around it (a post of the phone's own, a skill's page) no picture is known. */
val LocalKnownPictures = compositionLocalOf { KnownPictures() }

@Composable
fun rememberKnownPictures(sessionId: String, writing: String?): KnownPictures {
    val context = LocalContext.current
    val lists by remember(sessionId) {
        SyncDatabase.get(context).dao().picturesOf(sessionId).map(KnownPictures::lists).catch { emit(emptyMap()) }
    }.collectAsState(emptyMap())
    return remember(lists, writing) { KnownPictures(lists, writing) }
}
