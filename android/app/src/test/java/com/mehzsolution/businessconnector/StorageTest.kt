package com.mehzsolution.businessconnector

import android.content.Context
import android.content.pm.ApplicationInfo
import android.database.sqlite.SQLiteDatabase
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import androidx.exifinterface.media.ExifInterface
import androidx.test.core.app.ApplicationProvider
import com.mehzsolution.businessconnector.data.AppDatabase
import com.mehzsolution.businessconnector.data.Store
import com.mehzsolution.businessconnector.media.Files
import com.mehzsolution.businessconnector.media.Photos
import com.mehzsolution.businessconnector.media.Recorder
import java.io.File
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.GraphicsMode
import org.xmlpull.v1.XmlPullParser

@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
class StorageTest {
    private val context = ApplicationProvider.getApplicationContext<Context>()

    /** A new version of the tables needs its schema file here and a migration; both are missing until written. */
    @Test
    fun `each version of the tables has its written schema`() {
        val folder = File(System.getProperty("bc.schemas"), AppDatabase::class.java.name)
        val written = folder.list().orEmpty().map { it.removeSuffix(".json").toInt() }.sorted()
        assertEquals((1..AppDatabase.VERSION).toList(), written)
    }

    /** Unsent work is only here, so tables that the app does not know are never emptied. */
    @Test
    fun `tables of an unknown version are refused and kept`() {
        val file = context.getDatabasePath("other.db").apply { parentFile?.mkdirs() }
        SQLiteDatabase.openOrCreateDatabase(file, null).use {
            it.execSQL("CREATE TABLE outbox (seq INTEGER)")
            it.execSQL("INSERT INTO outbox VALUES (7)")
            it.version = AppDatabase.VERSION + 1
        }
        val db = AppDatabase.open(context, "other.db")
        assertThrows(IllegalStateException::class.java) { runBlocking { db.outbox().all() } }
        db.close()
        SQLiteDatabase.openDatabase(file.path, null, SQLiteDatabase.OPEN_READONLY).use { left ->
            left.rawQuery("SELECT seq FROM outbox", null).use {
                assertTrue(it.moveToFirst())
                assertEquals(7, it.getInt(0))
            }
        }
    }

    @Test
    fun `nothing goes into a backup`() {
        val about = context.packageManager.getApplicationInfo(context.packageName, 0)
        assertFalse(about.flags and ApplicationInfo.FLAG_ALLOW_BACKUP != 0)
    }

    /**
     * Seen on an emulator: a file instead of a folder here ended the app when the owner took a photo. FileProvider
     * itself compares with "/", so on Windows only its settings can be checked.
     */
    @Test
    fun `other apps can be given the camera photo and shared papers, and nothing else`() {
        val files = Files(context)
        val open = mutableSetOf<File>()
        context.resources.getXml(R.xml.shared_files).use { xml ->
            while (xml.next() != XmlPullParser.END_DOCUMENT) {
                if (xml.eventType != XmlPullParser.START_TAG || xml.name == "paths") continue
                val root = if (xml.name == "cache-path") context.cacheDir else context.filesDir
                open += File(root, xml.getAttributeValue(null, "path"))
            }
        }
        assertEquals(setOf(files.camera, files.shared), open)
    }

    @Test
    fun `a photo gets smaller, upright and says nothing about its place`() {
        val photo = File.createTempFile("photo", ".jpg")
        val picture = Bitmap.createBitmap(3000, 1000, Bitmap.Config.ARGB_8888)
        photo.outputStream().use { picture.compress(Bitmap.CompressFormat.JPEG, 90, it) }
        ExifInterface(photo.path).apply {
            setAttribute(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_ROTATE_90.toString())
            setAttribute(ExifInterface.TAG_GPS_LATITUDE, "53/1,48/1,0/1")
            setAttribute(ExifInterface.TAG_GPS_LATITUDE_REF, "N")
            saveAttributes()
        }
        val small = checkNotNull(Photos.smaller(photo::inputStream, 4_000_000))
        val seen = BitmapFactory.decodeByteArray(small, 0, small.size)
        assertEquals("the long side is up now", Photos.LONGEST_SIDE, seen.height)
        assertTrue(seen.width in 660..670)
        val left = ExifInterface(small.inputStream())
        assertNull(left.getAttribute(ExifInterface.TAG_GPS_LATITUDE))
        assertFalse("GPS" in small.decodeToString())
        // The server takes plain JPEG only: a frame that starts with FF C0, never the progressive FF C2.
        val frames = small.toList().zipWithNext().filter { (a, _) -> a == 0xFF.toByte() }.map { it.second }
        assertTrue(0xC0.toByte() in frames && 0xC2.toByte() !in frames)
        assertNull(Photos.smaller({ "no picture".byteInputStream() }, 1000))
        photo.delete()
    }

    @Test
    fun `each camera photo has its own file and reaches its note after the app was stopped`() = runBlocking {
        val store = Store(AppDatabase.open(context, "camera.db"), Files(context))
        val photos = Photos(context, store)
        store.startNote("one")
        store.startNote("two")
        val picture = Bitmap.createBitmap(40, 30, Bitmap.Config.ARGB_8888)
        fun take(note: String) = photos.forCamera(note).also { file ->
            file.outputStream().use { picture.compress(Bitmap.CompressFormat.JPEG, 90, it) }
        }
        val first = take("one")
        val files = listOf(first, take("one"), take("two"), take("deleted"), photos.forCamera("two").apply { createNewFile() })
        assertEquals("no photo is written over another one", 5, files.toSet().size)
        assertTrue(photos.taken(first, Photos.USUAL_BYTES))
        Photos(context, store).run { // a new start of the app
            pickUp(this@runBlocking)
            finish()
        }
        assertEquals(2, store.db.notes().find("one")?.photoIds?.size)
        assertEquals(1, store.db.notes().find("two")?.photoIds?.size)
        assertEquals(emptyList<String>(), store.files.camera.list()?.toList())
        assertTrue("it was picked up already", photos.taken(first, Photos.USUAL_BYTES))
        store.wipe()
        store.db.close()
    }

    @Test
    fun `a save is on the disk before the app goes on`() {
        val db = AppDatabase.open(context, "durable.db")
        // Write-ahead mode may lose the last seconds when the battery dies.
        assertFalse(db.openHelper.writableDatabase.isWriteAheadLoggingEnabled)
        db.close()
    }

    @Test
    fun `speech is recorded in the range that the server takes`() {
        assertTrue(Recorder.BITS in 24_000..160_000)
    }

    /** Business text and tokens never reach a log, because nothing here writes one. */
    @Test
    fun `the app writes no log`() {
        val source = File("src/main/java")
        assertTrue(source.isDirectory)
        val words = Regex("""\bLog\.[a-z]+\(|println\(|printStackTrace|HttpLoggingInterceptor|\bTimber\b""")
        val found = source.walk().filter { it.extension == "kt" && words.containsMatchIn(it.readText()) }
        assertEquals(emptyList<File>(), found.toList())
    }
}
