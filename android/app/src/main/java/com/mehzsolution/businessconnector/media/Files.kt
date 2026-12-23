package com.mehzsolution.businessconnector.media

import android.annotation.SuppressLint
import android.content.Context
import android.net.Uri
import androidx.core.content.FileProvider
import com.mehzsolution.businessconnector.BuildConfig
import java.io.File
import java.io.RandomAccessFile

/** Where files live: private folders of the app, which no backup takes. */
class Files(private val context: Context) {
    private val root = context.filesDir

    /** Voice and photos until the server has them. */
    val notes = File(root, "notes").apply { mkdirs() }

    /** Where a camera app puts its photo. Other apps may only write here, so it has a folder of its own. */
    val camera = File(root, "camera").apply { mkdirs() }

    /** PDFs that were loaded once, so that they open without a signal. */
    val papers = File(root, "papers").apply { mkdirs() }

    /** Copies for other apps, with a readable name. Android may empty this. */
    val shared = File(context.cacheDir, "shared")

    /** Photos of old notes, loaded again to look at them. */
    val seen = File(context.cacheDir, "seen")

    fun note(name: String) = File(notes, name)

    fun paper(id: String) = File(papers, "$id.pdf")

    /** The address under which one other app may use this file. Only the folders in shared_files.xml have one. */
    fun address(file: File): Uri = FileProvider.getUriForFile(context, "${BuildConfig.APPLICATION_ID}.files", file)

    /** Only what is really free counts: a recording cannot wait until the system has cleared the caches of others. */
    @SuppressLint("UsableSpace")
    fun storageIsLow(): Boolean = root.usableSpace < LOW_BYTES

    fun clear() {
        for (folder in listOf(notes, camera, papers, shared, seen)) folder.listFiles()?.forEach(File::delete)
    }

    private companion object {
        const val LOW_BYTES = 200_000_000L
    }
}

/** Waits until the content is on the disk and not only in the memory of the phone. */
fun File.settle() = RandomAccessFile(this, "rw").use { it.fd.sync() }
