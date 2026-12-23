package com.mehzsolution.businessconnector.media

import android.content.Context
import android.database.sqlite.SQLiteException
import android.media.MediaCodec
import android.media.MediaFormat
import android.media.MediaMuxer
import android.media.MediaRecorder
import android.os.Build
import com.mehzsolution.businessconnector.data.FileRow
import com.mehzsolution.businessconnector.data.Store
import com.mehzsolution.businessconnector.rules.Adts
import com.mehzsolution.businessconnector.rules.hex
import com.mehzsolution.businessconnector.rules.sha256
import java.io.File
import java.io.IOException
import java.nio.ByteBuffer
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

data class Recording(val note: String, val seconds: Int, val level: Float)

/**
 * Records while the app is on screen. The sound goes to the disk as it is spoken, in a form that stays readable when
 * the app is killed, and becomes an M4A file when the recording ends or at the next start.
 */
class Recorder(
    private val context: Context,
    private val scope: CoroutineScope,
    private val store: Store,
) {
    private val state = MutableStateFlow<Recording?>(null)
    val recording: StateFlow<Recording?> = state.asStateFlow()
    private val finishing = Mutex()
    private val left = MutableStateFlow<Map<String, Boolean>>(emptyMap())

    /** Notes whose recording is not part of them yet. False: it did not work, for example on a full phone. */
    val unfinished: StateFlow<Map<String, Boolean>> = left.asStateFlow()
    private var recorder: MediaRecorder? = null
    private var meter: Job? = null

    private fun raw(note: String) = store.files.note("$note$RAW")

    /** False when the microphone is taken or does not answer. */
    fun start(note: String, longestSeconds: Int, longestBytes: Long): Boolean {
        if (recorder != null) return true
        if (raw(note).exists()) {
            // The last one is still on its way into the note, and a new one would be written over it.
            finishSoon(note)
            return true
        }
        val new = newRecorder()
        try {
            new.setAudioSource(MediaRecorder.AudioSource.MIC)
            new.setOutputFormat(MediaRecorder.OutputFormat.AAC_ADTS)
            new.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
            new.setAudioSamplingRate(RATE)
            new.setAudioEncodingBitRate(BITS)
            new.setAudioChannels(1)
            new.setMaxFileSize(longestBytes - SPARE_BYTES)
            new.setOutputFile(raw(note).path)
            new.setOnErrorListener { _, _, _ -> stop() }
            new.setOnInfoListener { _, what, _ ->
                if (what == MediaRecorder.MEDIA_RECORDER_INFO_MAX_FILESIZE_REACHED) stop()
            }
            new.prepare()
            new.start()
        } catch (_: IOException) {
            new.release()
            return false
        } catch (_: IllegalStateException) {
            new.release()
            return false
        }
        recorder = new
        state.value = Recording(note, 0, 0f)
        meter = scope.launch { measure(note, longestSeconds - SPARE_SECONDS) }
        return true
    }

    private suspend fun measure(note: String, longest: Int) {
        val started = System.nanoTime()
        var settled = 0
        while (scope.isActive) {
            delay(METER_MILLIS)
            val seconds = ((System.nanoTime() - started) / 1_000_000_000L).toInt()
            val level = try {
                (recorder ?: return).maxAmplitude / Short.MAX_VALUE.toFloat()
            } catch (_: IllegalStateException) {
                0f
            }
            state.value = Recording(note, seconds, level.coerceIn(0f, 1f))
            if (seconds >= longest) return stop()
            if (seconds >= settled + SETTLE_SECONDS) {
                settled = seconds
                withContext(Dispatchers.IO) { raw(note).takeIf { it.exists() }?.settle() }
            }
        }
    }

    fun stop() {
        val old = recorder ?: return
        val note = state.value?.note
        recorder = null
        meter?.cancel()
        try {
            old.stop()
        } catch (_: RuntimeException) {
            // Stopped in the first moment: there is no sound yet. What was written is looked at below.
        }
        old.release()
        state.value = null
        if (note != null) finishSoon(note)
    }

    private fun finishSoon(note: String) {
        left.update { it + (note to true) }
        scope.launch { finish(note) }
    }

    /** Waits until a recording that just stopped is part of its note. False: it is kept, but not in the note yet. */
    suspend fun finish(note: String): Boolean = finishing.withLock {
        if (state.value?.note == note) return@withLock false
        val done = withContext(Dispatchers.IO) { putIntoNote(note) }
        left.update { if (done) it - note else it + (note to false) }
        done
    }

    private suspend fun putIntoNote(note: String): Boolean {
        val raw = raw(note)
        if (!raw.exists()) return true
        val id = Store.newId()
        val target = store.files.note("$id.m4a")
        val problem = try {
            if (toM4a(raw, target)) {
                target.settle()
                val file = FileRow(id, "voice", target.name, hex(sha256(target.readBytes())), target.length())
                store.addFile(file, { it.copy(voiceId = id) }, note)
            } else {
                target.delete()
            }
            raw.delete()
            null
        } catch (full: IOException) {
            full
        } catch (full: IllegalStateException) {
            full // so the media writer names a disk that is full
        } catch (full: SQLiteException) {
            full
        }
        if (problem != null) target.delete()
        return problem == null
    }

    /** After a start: recordings that ended with the app. */
    suspend fun recover() {
        val names = store.files.notes.list { _, name -> name.endsWith(RAW) }.orEmpty().map { it.removeSuffix(RAW) }
        left.update { before -> before + names.associateWith { true } }
        for (name in names) finish(name)
    }

    @Suppress("DEPRECATION")
    private fun newRecorder() =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) MediaRecorder(context) else MediaRecorder()

    companion object {
        const val RATE = 44_100
        private const val RAW = ".aac"
        /** So much of a recording is lost at most when the battery dies while speaking. */
        private const val SETTLE_SECONDS = 5
        const val BITS = 64_000
        private const val SPARE_BYTES = 200_000L
        private const val SPARE_SECONDS = 2
        private const val METER_MILLIS = 100L

        /** The same sound in the M4A box that the server takes. False when there is no sound in the file. */
        fun toM4a(raw: File, target: File): Boolean {
            val bytes = raw.readBytes()
            val (sound, frames) = Adts.read(bytes) ?: return false
            if (frames.isEmpty()) return false
            val format = MediaFormat.createAudioFormat("audio/mp4a-latm", sound.sampleRate, sound.channels)
            format.setByteBuffer("csd-0", ByteBuffer.wrap(sound.config))
            val muxer = MediaMuxer(target.path, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
            try {
                val track = muxer.addTrack(format)
                muxer.start()
                val content = ByteBuffer.wrap(bytes)
                val about = MediaCodec.BufferInfo()
                for ((at, frame) in frames.withIndex()) {
                    about.set(frame.start, frame.size, sound.timeOf(at), MediaCodec.BUFFER_FLAG_KEY_FRAME)
                    muxer.writeSampleData(track, content, about)
                }
                muxer.stop()
            } finally {
                muxer.release()
            }
            return true
        }
    }
}
