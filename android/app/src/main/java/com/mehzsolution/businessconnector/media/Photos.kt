package com.mehzsolution.businessconnector.media

import android.content.ContentResolver
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.net.Uri
import androidx.exifinterface.media.ExifInterface
import com.mehzsolution.businessconnector.data.FileRow
import com.mehzsolution.businessconnector.data.Store
import com.mehzsolution.businessconnector.rules.hex
import com.mehzsolution.businessconnector.rules.sha256
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.io.InputStream
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

/**
 * Makes a photo smaller and turns it upright. Only the picture itself is written again, so the place, the time and
 * everything else that a camera adds are gone before the photo is saved here.
 */
class Photos(context: Context, private val store: Store) {
    private val resolver: ContentResolver = context.contentResolver

    private val taking = Mutex()

    /** A new file of its own for the camera app, named after the note. It is found again when this app was stopped. */
    fun forCamera(note: String): File = File(store.files.camera, "$note$BETWEEN${Store.newId()}.jpg")

    /** The camera app is done. A photo that was picked up meanwhile counts as added. */
    suspend fun taken(file: File, largest: Long): Boolean = taking.withLock {
        if (!file.exists()) return@withLock true
        val added = file.length() > 0 && add(file.name.substringBefore(BETWEEN), largest) { file.inputStream() }
        // On a full phone the photo waits here for the next start of the app.
        if (added || !store.files.storageIsLow()) file.delete()
        added
    }

    /** Photos whose note never got them, because this app was stopped while the camera was open. */
    fun pickUp(scope: CoroutineScope, largest: Long = USUAL_BYTES) {
        if (store.files.camera.list().isNullOrEmpty()) return
        begin(scope) { for (file in store.files.camera.listFiles().orEmpty().sorted()) taken(file, largest) }
    }

    private val atWork = MutableStateFlow(0)

    /** How many choices of photos are still being made smaller. */
    val busy: StateFlow<Int> = atWork.asStateFlow()

    /** Counted from the moment of the tap, so that a note never closes before its photos are part of it. */
    fun begin(scope: CoroutineScope, work: suspend () -> Unit) {
        atWork.update { it + 1 }
        scope.launch {
            try {
                work()
            } finally {
                atWork.update { it - 1 }
            }
        }
    }

    suspend fun finish() {
        atWork.first { it == 0 }
    }

    /** False when this picture cannot be read. */
    suspend fun add(note: String, from: Uri, largest: Long): Boolean =
        add(note, largest) { resolver.openInputStream(from) ?: throw IOException("no picture") }

    private suspend fun add(note: String, largest: Long, open: () -> InputStream): Boolean =
        withContext(Dispatchers.IO) {
            val content = try {
                smaller(open, largest)
            } catch (_: IOException) {
                null
            } catch (_: SecurityException) {
                null
            } ?: return@withContext false
            val id = Store.newId()
            val target = store.files.note("$id.jpg")
            try {
                target.writeBytes(content)
                target.settle()
            } catch (_: IOException) {
                target.delete() // the phone is full
                return@withContext false
            }
            val file = FileRow(id, "photo", "$id.jpg", hex(sha256(content)), content.size.toLong())
            store.addFile(file, { it.copy(photoIds = it.photoIds + id) }, note)
        }

    companion object {
        const val LONGEST_SIDE = 2_000

        /** The most for one photo until the server said its own limit once. */
        const val USUAL_BYTES = 4_000_000L
        private const val BETWEEN = "~"
        private const val QUALITY = 85
        private const val LEAST_QUALITY = 40
        private const val QUALITY_STEP = 15

        fun smaller(open: () -> InputStream, largest: Long): ByteArray? {
            val size = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            open().use { BitmapFactory.decodeStream(it, null, size) }
            val longest = maxOf(size.outWidth, size.outHeight)
            if (longest <= 0) return null
            val rough = BitmapFactory.Options().apply {
                inSampleSize = Integer.highestOneBit((longest / LONGEST_SIDE).coerceAtLeast(1))
            }
            val turned = open().use { ExifInterface(it) }
                .getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL)
            val picture = open().use { BitmapFactory.decodeStream(it, null, rough) } ?: return null
            val scale = minOf(1f, LONGEST_SIDE.toFloat() / maxOf(picture.width, picture.height))
            val how = Matrix().apply {
                setScale(scale, scale)
                turn(turned)
            }
            val upright = Bitmap.createBitmap(picture, 0, 0, picture.width, picture.height, how, true)
            var quality = QUALITY
            while (true) {
                val out = ByteArrayOutputStream()
                upright.compress(Bitmap.CompressFormat.JPEG, quality, out)
                if (out.size() <= largest || quality <= LEAST_QUALITY) return out.toByteArray()
                quality -= QUALITY_STEP
            }
        }

        private fun Matrix.turn(orientation: Int) {
            when (orientation) {
                ExifInterface.ORIENTATION_FLIP_HORIZONTAL -> postScale(-1f, 1f)
                ExifInterface.ORIENTATION_ROTATE_180 -> postRotate(180f)
                ExifInterface.ORIENTATION_FLIP_VERTICAL -> postScale(1f, -1f)
                ExifInterface.ORIENTATION_TRANSPOSE -> {
                    postRotate(90f)
                    postScale(-1f, 1f)
                }
                ExifInterface.ORIENTATION_ROTATE_90 -> postRotate(90f)
                ExifInterface.ORIENTATION_TRANSVERSE -> {
                    postRotate(-90f)
                    postScale(-1f, 1f)
                }
                ExifInterface.ORIENTATION_ROTATE_270 -> postRotate(270f)
            }
        }
    }
}
