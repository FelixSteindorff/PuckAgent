package io.github.nanomuse.pictures

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.role
import androidx.compose.ui.unit.dp
import coil.compose.AsyncImagePainter
import coil.compose.SubcomposeAsyncImage
import coil.compose.SubcomposeAsyncImageContent
import coil.request.ImageRequest
import com.openminis.app.R
import com.openminis.app.ui.DisplayBitmapLimits.limitDisplaySize
import com.openminis.app.ui.chat.LocalMarkdownImageTapHandler
import com.openminis.app.ui.chat.LocalShardId

private enum class Shows { WORDS, OFFER, LOADING, PICTURE, FAILED }

/**
 * A picture of another site in a text. It loads by itself when the server named its address, and
 * otherwise once the person says so: until then its description and the site stand there, and the
 * whole card is the button.
 *
 * For TalkBack the card, the wait and the picture are one element that changes what it is. So the
 * focus stays where it was when the button turns into the picture.
 */
@Composable
fun ForeignPicture(source: String, alt: String, modifier: Modifier = Modifier) {
    val context = LocalContext.current
    val view = LocalView.current
    val known = LocalKnownPictures.current
    val message = LocalShardId.current?.messageId
    val open = LocalMarkdownImageTapHandler.current

    val whole = remember(source) { PictureAddress.of(PictureAddress.read(source)) }
    val address = known.allowed(source, message)
    val tries = whole?.let(KnownPictures::tries) ?: 0
    val site = whole?.let(PictureAddress::site).orEmpty()
    val name = alt.trim().ifEmpty { stringResource(R.string.nm_picture) }

    var result by remember(address, tries) { mutableStateOf<Boolean?>(null) }
    val shows = when {
        address == null -> if (whole == null || known.isWriting(message)) Shows.WORDS else Shows.OFFER
        result == null -> Shows.LOADING
        result == true -> Shows.PICTURE
        else -> Shows.FAILED
    }

    val offer = stringResource(R.string.nm_picture_load, site)
    val failure = stringResource(R.string.nm_picture_failed)
    val spoken = when (shows) {
        Shows.WORDS, Shows.PICTURE -> name
        Shows.OFFER -> stringResource(R.string.nm_picture_load_named, name, site)
        Shows.LOADING -> stringResource(R.string.nm_picture_loading, name)
        Shows.FAILED -> failure + " " + stringResource(R.string.nm_picture_load_named, name, site)
    }

    // Told only to a person who asked for it, and once for each thing that happens.
    val told = when (shows) {
        Shows.LOADING -> spoken
        Shows.PICTURE -> stringResource(R.string.nm_picture_loaded, name)
        Shows.FAILED -> "$name: $failure"
        else -> null
    }
    var before by remember(source) { mutableStateOf(shows) }
    LaunchedEffect(shows, tries) {
        if (tries > 0 && before != shows && told != null) {
            @Suppress("DEPRECATION") // a live region would speak at every picture that loads by itself
            view.announceForAccessibility(told)
        }
        before = shows
    }

    val press: (() -> Unit)? = when (shows) {
        Shows.OFFER, Shows.FAILED -> { { whole?.let(KnownPictures::ask) } }
        Shows.PICTURE -> if (open != null && message != null) { { open(message, source) } } else null
        else -> null
    }
    val shape = RoundedCornerShape(8.dp)
    Box(
        modifier
            .fillMaxWidth()
            .padding(bottom = 8.dp)
            .clip(shape)
            .then(if (press != null) Modifier.clickable(onClick = press) else Modifier)
            .clearAndSetSemantics {
                contentDescription = spoken
                if (shows == Shows.PICTURE) role = Role.Image
                if (shows == Shows.OFFER || shows == Shows.FAILED) role = Role.Button
                if (press != null) onClick { press(); true }
            },
    ) {
        if (address != null && shows != Shows.FAILED) {
            val request = remember(address, tries) { ImageRequest.Builder(context).data(address).limitDisplaySize().build() }
            SubcomposeAsyncImage(model = request, contentDescription = null, modifier = Modifier.fillMaxWidth(), contentScale = ContentScale.FillWidth) {
                val state = painter.state
                LaunchedEffect(state) {
                    if (state is AsyncImagePainter.State.Success) result = true
                    if (state is AsyncImagePainter.State.Error) result = false
                }
                if (state is AsyncImagePainter.State.Success) SubcomposeAsyncImageContent() else Card(shape, name, stringResource(R.string.nm_picture_loading, site), pressable = false)
            }
        } else {
            Card(shape, if (shows == Shows.FAILED) "$name: $failure" else name, offer.takeIf { shows != Shows.WORDS }, pressable = true)
        }
    }
}

@Composable
private fun Card(shape: RoundedCornerShape, words: String, action: String?, pressable: Boolean) {
    Surface(
        shape = shape,
        color = MaterialTheme.colorScheme.surfaceVariant,
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outline.copy(alpha = 0.5f)),
        modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp),
    ) {
        Column(Modifier.padding(horizontal = 14.dp, vertical = 10.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(words, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            if (action != null) {
                Text(
                    action,
                    style = MaterialTheme.typography.labelLarge,
                    color = if (pressable) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}
