import Foundation
import GRDB

/// The server's copy of one record. `copy` tells the copy in use from a new one that is still being loaded.
struct RecordRow: Codable, FetchableRecord, PersistableRecord, Equatable, Sendable {
    static let databaseTableName = "records"
    static let persistenceConflictPolicy = PersistenceConflictPolicy(insert: .replace, update: .replace)

    var copy: Int
    var kind: String
    var id: String
    var version: Int
    var change: Int
    var body: String

    func read() throws -> Record? { try Kind(rawValue: kind)?.read(body) }
}

/// The owner's own version of a record while an entry about it waits in the outbox. Screens show this one.
struct MineRow: Codable, FetchableRecord, PersistableRecord, Equatable, Sendable {
    static let databaseTableName = "mine"
    static let persistenceConflictPolicy = PersistenceConflictPolicy(insert: .replace, update: .replace)

    var kind: String
    var id: String
    var body: String
    var removed: Bool
}

/// One thing that still has to reach the server.
struct Entry: Codable, FetchableRecord, MutablePersistableRecord, Equatable, Sendable, Identifiable, Waiting {
    static let databaseTableName = "outbox"

    var seq: Int?
    var record: String
    var op: String
    var method = "POST"
    var path: String
    var body: String?
    /// The version this was made on. Nil: the address takes none.
    var base: Int?
    /// What the answer is: a kind of record, or empty.
    var gives = ""
    var creates = false
    var needs: Set<String> = []
    var after: Set<String> = []
    var parked = false
    var maybeArrived = false
    var notBefore = 0
    var tries = 0
    var code = ""
    var words = ""
    /// The server's copy at the moment of a conflict.
    var theirs: String?

    var id: Int { seq ?? 0 }

    mutating func didInsert(_ inserted: InsertionSuccess) {
        seq = Int(inserted.rowID)
    }

    /// Free to go again.
    var ready: Entry {
        changed(self) {
            ($0.parked, $0.code, $0.words, $0.theirs, $0.notBefore, $0.tries) = (false, "", "", nil, 0, 0)
        }
    }
}

/// A photo or a recording that is still on this phone.
struct FileRow: Codable, FetchableRecord, PersistableRecord, Equatable, Sendable {
    static let databaseTableName = "files"
    static let persistenceConflictPolicy = PersistenceConflictPolicy(insert: .replace, update: .replace)

    var id: String
    var kind: String
    var name: String
    var sha256: String
    var size: Int
    var sent = false
}

/// A note that is not saved yet. It is written with every change, so that closing the app loses nothing.
struct UnsavedNote: Codable, FetchableRecord, PersistableRecord, Equatable, Sendable, Identifiable {
    static let databaseTableName = "unsaved_notes"
    static let persistenceConflictPolicy = PersistenceConflictPolicy(insert: .replace, update: .replace)

    var id: String
    var startedAt: String
    var text = ""
    var customerId: String?
    var voiceId: String?
    var photoIds: [String] = []

    var fileIds: [String] { (voiceId.map { [$0] } ?? []) + photoIds }
    var isEmpty: Bool { text.isBlank && fileIds.isEmpty }
}

/// Names of the single values: the cursor, cached answers, and small choices of the owner.
enum Values {
    static let copy = "copy"
    static let cursor = "cursor"
    static let generation = "generation"
    static let business = "business"
    static let me = "me"
    static let config = "config"
    static let devices = "devices"
    static let requests = "requests"
    static let activity = "activity"
    static let restore = "restore"
    /// What is here is of an unknown business.
    static let noOwner = "no_owner"
    /// Payment words, tax number and legal name that a restore of the server lost, until the owner decides.
    static let lostDetails = "lost_details"
    /// What the owner had said about documents that the server lost, until they are back there.
    static let lostMarks = "lost_marks"
    static let remindersAsked = "reminders_asked"

    static func message(_ id: String) -> String { "message:\(id)" }
    static func suggestion(_ id: String) -> String { "suggestion:\(id)" }
    static func saidWrong(_ id: String) -> String { "wrong:\(id)" }
}

/// Unsent work lives only here, so a new version of these tables always comes with a migration. An app that does not
/// know the tables it finds stops instead of emptying them.
enum Tables {
    struct FromNewerApp: Error {}

    static let all = ["records", "mine", "outbox", "files", "unsaved_notes", "single_values"]

    /// Every save is on the disk before the app says "saved", also when the battery dies a second later. The usual
    /// write-ahead mode is faster but may lose the last seconds then.
    static func open(_ place: URL) throws -> DatabaseQueue {
        var how = Configuration()
        how.prepareDatabase { db in
            try db.execute(sql: "PRAGMA journal_mode = TRUNCATE; PRAGMA synchronous = FULL; PRAGMA fullfsync = ON")
        }
        let queue = try DatabaseQueue(path: place.path, configuration: how)
        let versions = versions
        if try queue.read(versions.hasBeenSuperseded) { throw FromNewerApp() }
        try versions.migrate(queue)
        return queue
    }

    private static var versions: DatabaseMigrator {
        var versions = DatabaseMigrator()
        versions.registerMigration("1") { db in
            try db.execute(sql: """
                CREATE TABLE records (
                    copy INTEGER NOT NULL, kind TEXT NOT NULL, id TEXT NOT NULL, version INTEGER NOT NULL,
                    change INTEGER NOT NULL, body TEXT NOT NULL, PRIMARY KEY (copy, kind, id)
                );
                CREATE TABLE mine (
                    kind TEXT NOT NULL, id TEXT NOT NULL, body TEXT NOT NULL, removed BOOLEAN NOT NULL,
                    PRIMARY KEY (kind, id)
                );
                CREATE TABLE outbox (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, record TEXT NOT NULL, op TEXT NOT NULL,
                    method TEXT NOT NULL, path TEXT NOT NULL, body TEXT, base INTEGER, gives TEXT NOT NULL,
                    creates BOOLEAN NOT NULL, needs TEXT NOT NULL, after TEXT NOT NULL, parked BOOLEAN NOT NULL,
                    maybeArrived BOOLEAN NOT NULL, notBefore INTEGER NOT NULL, tries INTEGER NOT NULL,
                    code TEXT NOT NULL, words TEXT NOT NULL, theirs TEXT
                );
                CREATE TABLE files (
                    id TEXT PRIMARY KEY NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL, sha256 TEXT NOT NULL,
                    size INTEGER NOT NULL, sent BOOLEAN NOT NULL
                );
                CREATE TABLE unsaved_notes (
                    id TEXT PRIMARY KEY NOT NULL, startedAt TEXT NOT NULL, text TEXT NOT NULL, customerId TEXT,
                    voiceId TEXT, photoIds TEXT NOT NULL
                );
                CREATE TABLE single_values (name TEXT PRIMARY KEY NOT NULL, value TEXT NOT NULL);
                """)
        }
        return versions
    }
}
