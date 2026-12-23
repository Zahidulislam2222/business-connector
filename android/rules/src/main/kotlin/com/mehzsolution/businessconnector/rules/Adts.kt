package com.mehzsolution.businessconnector.rules

/**
 * A recording is written as ADTS, a plain row of AAC frames, because such a file stays readable when the app is
 * killed in the middle. This finds the whole frames in it; a broken end is left out.
 */
class Adts private constructor(val sampleRate: Int, val channels: Int, private val objectType: Int) {
    /** Where one frame's sound begins and ends in the file. */
    data class Frame(val start: Int, val size: Int)

    /** The two bytes that an M4A file needs to describe the sound (AudioSpecificConfig). */
    val config: ByteArray
        get() {
            val value = (objectType shl 11) or (RATES.indexOf(sampleRate) shl 7) or (channels shl 3)
            return byteArrayOf((value shr 8).toByte(), value.toByte())
        }

    fun timeOf(frame: Int): Long = frame * SAMPLES * 1_000_000L / sampleRate

    companion object {
        const val SAMPLES = 1024L
        private val RATES =
            listOf(96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000, 7350)

        fun read(file: ByteArray): Pair<Adts, List<Frame>>? {
            fun at(place: Int) = file[place].toInt() and 0xFF
            var sound: Adts? = null
            val frames = mutableListOf<Frame>()
            var place = 0
            while (place + 7 <= file.size) {
                if (at(place) != 0xFF || at(place + 1) and 0xF6 != 0xF0) break
                val header = if (at(place + 1) and 1 == 1) 7 else 9
                val size = (at(place + 3) and 3 shl 11) or (at(place + 4) shl 3) or (at(place + 5) shr 5)
                if (size <= header || place + size > file.size) break
                if (sound == null) {
                    val rate = RATES.getOrNull(at(place + 2) shr 2 and 0xF) ?: return null
                    val channels = (at(place + 2) and 1 shl 2) or (at(place + 3) shr 6)
                    sound = Adts(rate, channels, (at(place + 2) shr 6) + 1)
                }
                frames += Frame(place + header, size - header)
                place += size
            }
            return sound?.let { it to frames }
        }
    }
}
