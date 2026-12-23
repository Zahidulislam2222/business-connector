package com.mehzsolution.businessconnector.data

import android.content.Context
import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.PrimaryKey
import androidx.room.Query
import androidx.room.Room
import androidx.room.RoomDatabase
import androidx.room.TypeConverter
import androidx.room.TypeConverters
import androidx.room.Update
import androidx.room.Upsert
import com.mehzsolution.businessconnector.rules.Waiting
import com.mehzsolution.businessconnector.rules.wire
import kotlinx.coroutines.flow.Flow

/** The server's copy of one record. `copy` tells the copy in use from a new one that is still being loaded. */
@Entity(tableName = "records", primaryKeys = ["copy", "kind", "id"])
data class RecordRow(
    val copy: Int,
    val kind: String,
    val id: String,
    val version: Int,
    val change: Long,
    val body: String,
)

/** The owner's own version of a record while an entry about it waits in the outbox. Screens show this one. */
@Entity(tableName = "mine", primaryKeys = ["kind", "id"])
data class MineRow(val kind: String, val id: String, val body: String, val removed: Boolean)

/** One thing that still has to reach the server. */
@Entity(tableName = "outbox")
data class Entry(
    @PrimaryKey(autoGenerate = true) val seq: Long = 0,
    override val record: String,
    override val op: String,
    val method: String,
    val path: String,
    val body: String?,
    /** The version this was made on. Null: the address takes none. */
    val base: Int?,
    /** What the answer is: a kind of record, or empty. */
    val gives: String,
    override val creates: Boolean = false,
    override val needs: Set<String> = emptySet(),
    override val after: Set<String> = emptySet(),
    override val parked: Boolean = false,
    override val maybeArrived: Boolean = false,
    override val notBefore: Long = 0,
    val tries: Int = 0,
    override val code: String = "",
    val words: String = "",
    /** The server's copy at the moment of a conflict. */
    val theirs: String? = null,
) : Waiting

/** A photo or a recording that is still on this phone. */
@Entity(tableName = "files")
data class FileRow(
    @PrimaryKey val id: String,
    val kind: String,
    val name: String,
    val sha256: String,
    val size: Long,
    val sent: Boolean = false,
)

/** A note that is not saved yet. It is written with every change, so that closing the app loses nothing. */
@Entity(tableName = "unsaved_notes")
data class UnsavedNote(
    @PrimaryKey val id: String,
    val startedAt: String,
    val text: String = "",
    val customerId: String? = null,
    val voiceId: String? = null,
    val photoIds: List<String> = emptyList(),
)

/** Single values: the cursor, cached answers, and small choices of the owner. */
@Entity(tableName = "single_values")
data class ValueRow(@PrimaryKey val name: String, val value: String)

class Converters {
    @TypeConverter
    fun setToText(value: Set<String>): String = value.joinToString("\n")

    @TypeConverter
    fun textToSet(value: String): Set<String> = value.split("\n").filter(String::isNotEmpty).toSet()

    @TypeConverter
    fun listToText(value: List<String>): String = wire.encodeToString(value)

    @TypeConverter
    fun textToList(value: String): List<String> = wire.decodeFromString(value)
}

@Dao
interface RecordsDao {
    @Query("SELECT * FROM records WHERE kind = :kind AND copy = $COPY_IN_USE ORDER BY change DESC")
    fun watch(kind: String): Flow<List<RecordRow>>

    @Query("SELECT * FROM records WHERE kind = :kind AND id = :id AND copy = $COPY_IN_USE")
    fun watchOne(kind: String, id: String): Flow<RecordRow?>

    @Query("SELECT * FROM records WHERE kind = :kind AND id = :id AND copy = :copy")
    suspend fun find(copy: Int, kind: String, id: String): RecordRow?

    @Query("SELECT * FROM records WHERE copy = :copy")
    suspend fun all(copy: Int): List<RecordRow>

    @Upsert
    suspend fun put(row: RecordRow)

    @Query("DELETE FROM records WHERE copy = :copy AND kind = :kind AND id = :id")
    suspend fun remove(copy: Int, kind: String, id: String)

    @Query("DELETE FROM records WHERE copy = :copy")
    suspend fun clear(copy: Int)

    @Query("SELECT * FROM mine WHERE kind = :kind")
    fun watchMine(kind: String): Flow<List<MineRow>>

    @Query("SELECT * FROM mine WHERE kind = :kind AND id = :id")
    fun watchMineOne(kind: String, id: String): Flow<MineRow?>

    @Query("SELECT * FROM mine WHERE kind = :kind AND id = :id")
    suspend fun findMine(kind: String, id: String): MineRow?

    @Query("SELECT * FROM mine")
    suspend fun allMine(): List<MineRow>

    @Upsert
    suspend fun putMine(row: MineRow)

    @Query("DELETE FROM mine WHERE kind = :kind AND id = :id")
    suspend fun removeMine(kind: String, id: String)

    private companion object {
        const val COPY_IN_USE = "(SELECT COALESCE((SELECT value FROM single_values WHERE name = 'copy'), '0') + 0)"
    }
}

@Dao
interface OutboxDao {
    @Query("SELECT * FROM outbox ORDER BY seq")
    fun watch(): Flow<List<Entry>>

    @Query("SELECT * FROM outbox ORDER BY seq")
    suspend fun all(): List<Entry>

    @Query("SELECT * FROM outbox WHERE record = :record ORDER BY seq")
    suspend fun about(record: String): List<Entry>

    @Query("SELECT * FROM outbox WHERE seq = :seq")
    suspend fun find(seq: Long): Entry?

    @Insert
    suspend fun add(entry: Entry): Long

    @Update
    suspend fun update(entry: Entry)

    @Query("DELETE FROM outbox WHERE seq = :seq")
    suspend fun remove(seq: Long)
}

@Dao
interface NotesDao {
    @Query("SELECT * FROM unsaved_notes ORDER BY startedAt DESC")
    fun watch(): Flow<List<UnsavedNote>>

    @Query("SELECT * FROM unsaved_notes WHERE id = :id")
    fun watchOne(id: String): Flow<UnsavedNote?>

    @Query("SELECT * FROM unsaved_notes WHERE id = :id")
    suspend fun find(id: String): UnsavedNote?

    @Query("SELECT * FROM unsaved_notes")
    suspend fun all(): List<UnsavedNote>

    @Upsert
    suspend fun put(note: UnsavedNote)

    @Query("DELETE FROM unsaved_notes WHERE id = :id")
    suspend fun remove(id: String)

    @Query("SELECT * FROM files WHERE id = :id")
    suspend fun file(id: String): FileRow?

    @Query("SELECT * FROM files")
    suspend fun files(): List<FileRow>

    @Upsert
    suspend fun putFile(file: FileRow)

    @Query("DELETE FROM files WHERE id = :id")
    suspend fun removeFile(id: String)
}

@Dao
interface ValuesDao {
    @Query("SELECT value FROM single_values WHERE name = :name")
    fun watch(name: String): Flow<String?>

    @Query("SELECT value FROM single_values WHERE name = :name")
    suspend fun get(name: String): String?

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun put(row: ValueRow)

    @Query("DELETE FROM single_values WHERE name = :name")
    suspend fun remove(name: String)
}

/**
 * Unsent work lives only here, so a new version of these tables always comes with a migration. There is no
 * destructive fallback: an app that cannot read its tables stops instead of emptying them.
 */
@Database(
    entities = [
        RecordRow::class, MineRow::class, Entry::class, FileRow::class, UnsavedNote::class, ValueRow::class,
    ],
    version = AppDatabase.VERSION,
)
@TypeConverters(Converters::class)
abstract class AppDatabase : RoomDatabase() {
    abstract fun records(): RecordsDao

    abstract fun outbox(): OutboxDao

    abstract fun notes(): NotesDao

    abstract fun values(): ValuesDao

    companion object {
        const val VERSION = 1
        private const val NAME = "copy.db"

        /**
         * Every save is on the disk before the app says "saved", also when the battery dies a second later. The usual
         * write-ahead mode is faster but may lose the last seconds then.
         */
        fun open(context: Context, name: String = NAME): AppDatabase =
            Room.databaseBuilder(context, AppDatabase::class.java, name).setJournalMode(JournalMode.TRUNCATE).build()
    }
}
