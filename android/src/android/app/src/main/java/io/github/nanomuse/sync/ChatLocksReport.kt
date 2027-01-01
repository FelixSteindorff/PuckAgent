package io.github.nanomuse.sync

import android.content.Context
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.ProcessLifecycleOwner
import com.openminis.app.logging.AppLogger
import io.github.nanomuse.cloud.NanoMuseCloud
import io.github.nanomuse.guard.SessionAccess
import io.github.nanomuse.hub.Hub
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

/**
 * Tells the server which chats are locked on this phone, by their ids alone, so that a search
 * there leaves them out. The whole list goes each time: when it changes, and when the app comes
 * to the front, because the server may be a new one that has heard nothing yet.
 */
object ChatLocksReport {
    private const val TAG = "ChatLocksReport"
    private const val KEY_CHARS = 10
    private val PAUSES_S = listOf(5L, 30L, 120L, 600L)

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val looks = MutableSharedFlow<Unit>(extraBufferCapacity = 1, onBufferOverflow = BufferOverflow.DROP_OLDEST)

    /** What was told last, and to whom; null when it has to go again whatever it is. */
    @Volatile private var told: Pair<String, List<String>>? = null

    fun init(context: Context) {
        val ctx = context.applicationContext
        // the newest look takes the place of one that is still trying
        scope.launch { looks.collectLatest { tell(ctx) } }
        scope.launch { SessionAccess.protected.collect { look() } }
        ProcessLifecycleOwner.get().lifecycle.addObserver(
            LifecycleEventObserver { _, event ->
                if (event == Lifecycle.Event.ON_START) {
                    told = null
                    look()
                }
            },
        )
    }

    /** The locks or the chats the account shares may have changed. */
    fun look() {
        looks.tryEmit(Unit)
    }

    private suspend fun tell(ctx: Context) {
        delay(1_000)
        if (!NanoMuseCloud.awaitSignedIn()) return
        val key = NanoMuseCloud.apiKey(ctx) ?: return
        val store = RoomSyncStore(ctx)
        val chats = cids(SessionAccess.protected.value, store.conversations(), store.meta(SyncStore.ACCOUNT))
        if (told == key to chats) return
        val body = body(chats, Hub.deviceId(ctx), key)
        for (pause in PAUSES_S + null) {
            try {
                NanoMuseCloud.changePlan(ctx, body)
                told = key to chats
                return
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                AppLogger.info(TAG, "not told: ${e.message}")
                if (pause == null || !worthAnotherTry(e)) return
                delay(pause * 1_000)
            }
        }
    }

    internal fun cids(locked: Set<String>, chats: List<SyncConversation>, account: String?): List<String> =
        chats.filter { it.sessionId in locked && (it.owner == null || it.owner == account) }.map { it.cid }.sorted()

    internal fun body(chats: List<String>, phone: String, key: String): JSONObject = JSONObject()
        .put("op", "locks").put("phone", phone).put("sign_in", key.take(KEY_CHARS)).put("chats", JSONArray(chats))

    /** A server that does not know this, or a relay with none behind it, is asked again at the next start. */
    internal fun worthAnotherTry(e: Exception): Boolean {
        val status = (e as? NanoMuseCloud.CloudException)?.status ?: return true
        return status !in 400..499 || status == 408 || status == 429
    }
}
