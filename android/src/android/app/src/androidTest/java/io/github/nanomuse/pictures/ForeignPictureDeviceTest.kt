package io.github.nanomuse.pictures

import android.graphics.Bitmap
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.assert
import androidx.compose.ui.test.assertHasClickAction
import androidx.compose.ui.test.assertHasNoClickAction
import androidx.compose.ui.test.assertHeightIsAtLeast
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.dp
import androidx.room.Room
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.openminis.app.R
import com.openminis.app.ui.chat.StreamingMarkdownText
import com.openminis.app.ui.chat.TextShardId
import com.openminis.app.ui.markdown.MarkdownText
import com.openminis.app.ui.theme.MinisTheme
import io.github.nanomuse.sync.MessagePictures
import io.github.nanomuse.sync.RoomSyncStore
import io.github.nanomuse.sync.SyncDatabase
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.ByteArrayOutputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.util.Collections
import kotlin.concurrent.thread

/** A small server in the test writes down which pictures are really asked for. */
@RunWith(AndroidJUnit4::class)
class ForeignPictureDeviceTest {
    @get:Rule val compose = createComposeRule()

    private val context = InstrumentationRegistry.getInstrumentation().targetContext
    private lateinit var tcp: ServerSocket
    private val asked: MutableList<String> = Collections.synchronizedList(mutableListOf())
    @Volatile private var broken = false
    private val site get() = "127.0.0.1:${tcp.localPort}"

    @Before fun open() {
        KnownPictures.forget()
        val png = ByteArrayOutputStream().also { Bitmap.createBitmap(30, 10, Bitmap.Config.ARGB_8888).compress(Bitmap.CompressFormat.PNG, 100, it) }.toByteArray()
        tcp = ServerSocket(0, 50, InetAddress.getByName("127.0.0.1"))
        thread(isDaemon = true) {
            runCatching {
                while (true) tcp.accept().use { socket ->
                    val line = socket.getInputStream().bufferedReader().readLine() ?: return@use
                    asked += line.split(' ')[1]
                    val out = socket.getOutputStream()
                    if (broken) out.write("HTTP/1.1 404 No\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".toByteArray())
                    else { out.write("HTTP/1.1 200 OK\r\nContent-Type: image/png\r\nContent-Length: ${png.size}\r\nConnection: close\r\n\r\n".toByteArray()); out.write(png) }
                }
            }
        }
    }

    @After fun close() { tcp.close(); KnownPictures.forget() }

    private fun offer(name: String) = context.getString(R.string.nm_picture_load_named, name, site)
    private fun role(role: Role) = SemanticsMatcher.expectValue(SemanticsProperties.Role, role)
    private fun answer(message: String) = TextShardId(message, "0")

    @Test fun inAnAnswerOnlyAKnownPictureLoadsByItself() {
        val known = KnownPictures(mapOf("m1" to setOf("http://$site/known.png?a=1")))
        compose.setContent {
            MinisTheme {
                CompositionLocalProvider(LocalKnownPictures provides known) {
                    StreamingMarkdownText("![Known](HTTP://$site/known.png?a=1#x)\n\n![Roof](http://$site/roof.png?secret=1)", isStreaming = false, shardId = answer("m1"))
                }
            }
        }
        compose.waitUntil(10_000) { asked.isNotEmpty() && compose.onAllNodesWithContentDescription("Known").fetchSemanticsNodes().isNotEmpty() }
        val button = compose.onNodeWithContentDescription(offer("Roof")).assert(role(Role.Button)).assertHasClickAction().assertHeightIsAtLeast(48.dp)
        Thread.sleep(1000)
        assertEquals(listOf("/known.png?a=1"), asked.toList())

        // the picture takes the place of the button: the same element, so TalkBack stays on it
        val before = button.fetchSemanticsNode().id
        button.performClick()
        compose.waitUntil(10_000) { compose.onAllNodesWithContentDescription("Roof").fetchSemanticsNodes().isNotEmpty() }
        val picture = compose.onNodeWithContentDescription("Roof").assert(role(Role.Image))
        assertEquals(before, picture.fetchSemanticsNode().id)
        assertEquals(listOf("/known.png?a=1", "/roof.png?secret=1"), asked.toList())
    }

    @Test fun whileItIsWrittenThereIsNoButton() {
        var known by mutableStateOf(KnownPictures(writing = "m1"))
        compose.setContent {
            MinisTheme {
                CompositionLocalProvider(LocalKnownPictures provides known) {
                    StreamingMarkdownText("![Roof](http://$site/roof.png)", isStreaming = false, shardId = answer("m1"))
                }
            }
        }
        compose.waitUntil(10_000) { compose.onAllNodesWithContentDescription("Roof").fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithContentDescription("Roof").assertHasNoClickAction()
        known = KnownPictures()
        compose.waitForIdle()
        compose.onNodeWithContentDescription(offer("Roof")).assertHasClickAction()
        assertEquals(emptyList<String>(), asked.toList())
    }

    @Test fun aPostNamesTheFailureAndTriesAgain() {
        broken = true
        compose.setContent { MinisTheme { MarkdownText("![](http://$site/gone.png)") } }
        val name = context.getString(R.string.nm_picture)
        compose.onNodeWithContentDescription(offer(name)).performClick()
        val failed = context.getString(R.string.nm_picture_failed) + " " + offer(name)
        compose.waitUntil(10_000) { compose.onAllNodesWithContentDescription(failed).fetchSemanticsNodes().isNotEmpty() }
        broken = false
        compose.onNodeWithContentDescription(failed).assert(role(Role.Button)).performClick()
        compose.waitUntil(10_000) { compose.onAllNodesWithContentDescription(name).fetchSemanticsNodes().isNotEmpty() }
        assertEquals(listOf("/gone.png", "/gone.png"), asked.toList())
    }

    /** The table comes to a phone that has chats and mappings already, and takes nothing away. */
    @Test fun theListsArriveWithoutLosingWhatThePhoneKnew() = runBlocking {
        val name = "pictures-migration-test.db"
        fun open() = Room.databaseBuilder(context, SyncDatabase::class.java, name).addMigrations(*SyncDatabase.MIGRATIONS).build()
        context.deleteDatabase(name)
        try {
            open().apply { RoomSyncStore(dao()).putMeta("cursor", "7"); close() }
            context.openOrCreateDatabase(name, 0, null).use { it.execSQL("DROP TABLE message_pictures"); it.version = 4 }
            val db = open()
            val store = RoomSyncStore(db.dao())
            assertEquals("7", store.meta("cursor"))
            store.putPictures("m1", "s1", listOf("HTTPS://Example.org", "no address"))
            store.putPictures("m2", "s2", listOf("https://example.org/b"))
            store.putPictures("m3", "s1", emptyList())
            assertEquals(listOf(MessagePictures("m1", "s1", "https://example.org/")), db.dao().picturesOf("s1").first())
            store.removeMessagesOf("s1")
            assertEquals(emptyList<MessagePictures>(), db.dao().picturesOf("s1").first())
            assertEquals(1, db.dao().picturesOf("s2").first().size)
            db.close()
        } finally {
            context.deleteDatabase(name)
        }
        Unit
    }

    /** The phone's own table for letters in a host is not the desktop's: the server's examples again. */
    @Test fun anAddressIsSpelledTheWayTheServerSpellsIt() {
        for ((written, spelled) in listOf(
            "https://bücher.example/a" to "https://xn--bcher-kva.example/a",
            "https://bu\u0308cher.example/u\u0308" to "https://xn--bcher-kva.example/u%CC%88",
            "https://straße.example/a" to "https://strasse.example/a",
            "https://例え.example/図.png" to "https://xn--r8jz45g.example/%E5%9B%B3.png",
            "https://例え。example/a" to "https://xn--r8jz45g.example/a",
        )) assertEquals(written, spelled, PictureAddress.of(written))
        assertEquals(null, PictureAddress.of("https://\u2100.example/"))
    }
}
