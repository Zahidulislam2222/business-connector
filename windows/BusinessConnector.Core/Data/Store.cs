using System.Globalization;
using BusinessConnector.Core.Wire;
using Microsoft.Data.Sqlite;

namespace BusinessConnector.Core.Data;

public static class EntryStates
{
    /// <summary>Waits for its turn.</summary>
    public const string Waiting = "waiting";

    /// <summary>The server said no; only the owner can decide.</summary>
    public const string Parked = "parked";

    /// <summary>Saved here, but not complete enough to be sent.</summary>
    public const string Unfinished = "unfinished";
}

/// <summary>What an outbox entry asks the server for.</summary>
public static class Asks
{
    public const string Put = "put", Remove = "remove", Mark = "mark", Invoice = "invoice", Credit = "credit";
    public const string Wrong = "wrong", Pdf = "pdf", Again = "again", Stop = "stop", Write = "write", Shared = "shared";
    public const string Ai = "ai", LostDocument = "lost_document", LostMark = "lost_mark";
}

/// <summary>One change that the server has not confirmed. Entries are sent in the order of <see cref="Number"/>.</summary>
public sealed record Entry
{
    public long Number { get; init; }
    public required string Kind { get; init; }
    public required Guid Id { get; init; }
    public required string Ask { get; init; }

    /// <summary>The document in the address, when it is another one than <see cref="Id"/>.</summary>
    public Guid? Target { get; init; }

    public string Body { get; init; } = "{}";

    /// <summary>The version this change was made on; 0 creates.</summary>
    public int Base { get; init; }

    /// <summary>What the owner saw when the change was made. When the server's copy still says the same, a new
    /// version number alone is no conflict.</summary>
    public string? Before { get; init; }

    public string State { get; init; } = EntryStates.Waiting;

    /// <summary>Times it was sent without a clear answer. From the first one on, its body never changes.</summary>
    public int Tries { get; init; }

    public DateTimeOffset NotBefore { get; init; }

    /// <summary>No pause is longer than the longest one. A time further ahead means that the clock of this PC was set back.</summary>
    public bool IsDue(DateTimeOffset now, TimeSpan longest) => NotBefore <= now || NotBefore > now + longest;
    public string Problem { get; init; } = "";
    public string Words { get; init; } = "";
}

/// <summary>One record: the server's copy and, while a change waits, the owner's own version beside it.</summary>
public sealed record Row(string Kind, Guid Id, long? Change, string? Body, string? Mine, bool Hidden)
{
    public string? Shown => Hidden ? null : Mine ?? Body;
    public bool Waits => Mine is not null || Hidden;
}

/// <summary>Only on this PC: details that the server lost and that count again only after the owner approves them.</summary>
public sealed record LostDetails(string LegalName, string TaxNumber, string PaymentWords);

/// <summary>The local database: a copy of the server's records plus the outbox. One connection, used by one thread
/// at a time; an edit and its outbox entry are always written in one transaction.</summary>
public sealed class Store : IDisposable
{
    private const int Version = 1;
    private const string Schema = """
        CREATE TABLE kept (name TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
        CREATE TABLE record (
            kind TEXT NOT NULL, id TEXT NOT NULL, change INTEGER, body TEXT, mine TEXT, hidden INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (kind, id)) WITHOUT ROWID;
        CREATE TABLE fresh (
            kind TEXT NOT NULL, id TEXT NOT NULL, change INTEGER NOT NULL, body TEXT NOT NULL,
            PRIMARY KEY (kind, id)) WITHOUT ROWID;
        CREATE TABLE outbox (
            number INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, id TEXT NOT NULL, ask TEXT NOT NULL,
            target TEXT, body TEXT NOT NULL, base INTEGER NOT NULL, before TEXT, state TEXT NOT NULL,
            tries INTEGER NOT NULL DEFAULT 0, not_before INTEGER NOT NULL DEFAULT 0,
            problem TEXT NOT NULL DEFAULT '', words TEXT NOT NULL DEFAULT '');
        CREATE INDEX outbox_record ON outbox (kind, id);
        """;

    private readonly SqliteConnection _connection;
    private readonly Lock _lock = new();

    /// <param name="path">The file, or ":memory:".</param>
    public Store(string path)
    {
        _connection = new SqliteConnection(new SqliteConnectionStringBuilder { DataSource = path, Pooling = false }.ToString());
        try
        {
            _connection.Open();
            // A saved note must survive a power cut, so every commit goes to the disk.
            Run(null, "PRAGMA journal_mode = WAL; PRAGMA synchronous = FULL; PRAGMA secure_delete = ON;");
            var found = Convert.ToInt32(Scalar(null, "PRAGMA user_version"), CultureInfo.InvariantCulture);
            if (found > Version)
            {
                throw new InvalidOperationException("This copy was made by a newer version of the app.");
            }
            if (found == 0)
            {
                using var step = _connection.BeginTransaction();
                Run(step, Schema + $"PRAGMA user_version = {Version};");
                step.Commit();
            }
        }
        catch
        {
            _connection.Dispose();
            throw;
        }
    }

    /// <summary>Something changed. Raised on the thread that wrote, after the transaction.</summary>
    public event Action? Changed;

    public T Read<T>(Func<Work, T> work)
    {
        lock (_lock)
        {
            using var step = _connection.BeginTransaction(deferred: true);
            return work(new Work(this, step));
        }
    }

    public void Write(Action<Work> work) => Write<object?>(w =>
    {
        work(w);
        return null;
    });

    public T Write<T>(Func<Work, T> work)
    {
        T result;
        lock (_lock)
        {
            using var step = _connection.BeginTransaction();
            result = work(new Work(this, step));
            step.Commit();
        }
        Changed?.Invoke();
        return result;
    }

    /// <summary>The local copy could not be read or written, for example because the disk is full.</summary>
    public static bool IsStorageProblem(Exception problem) => problem is SqliteException or IOException or UnauthorizedAccessException;

    public static bool IsFull(Exception problem) => problem is SqliteException { SqliteErrorCode: 13 }
        || (problem is IOException && (problem.HResult & 0xFFFF) is 0x70 or 0x27);

    /// <summary>Another business signs in: nothing of the earlier one stays in the file.</summary>
    public void RemoveEverything()
    {
        lock (_lock)
        {
            using (var step = _connection.BeginTransaction())
            {
                Run(step, "DELETE FROM kept; DELETE FROM record; DELETE FROM fresh; DELETE FROM outbox;");
                step.Commit();
            }
            Run(null, "VACUUM; PRAGMA wal_checkpoint(TRUNCATE);");
        }
        Changed?.Invoke();
    }

    /// <summary>For tests: the file may not grow any more, as on a full disk.</summary>
    internal void LimitPages(bool isFull)
    {
        lock (_lock)
        {
            Run(null, $"PRAGMA max_page_count = {(isFull ? Convert.ToInt64(Scalar(null, "PRAGMA page_count"), CultureInfo.InvariantCulture) : uint.MaxValue - 1)}");
        }
    }

    public void Dispose()
    {
        lock (_lock)
        {
            _connection.Dispose();
        }
    }

    private SqliteCommand Command(SqliteTransaction? step, string text, (string Name, object? Value)[] values)
    {
        var command = _connection.CreateCommand();
        command.Transaction = step;
        // Texts are constants of this file; every value travels as a parameter.
        command.CommandText = text;
        foreach (var (name, value) in values)
        {
            command.Parameters.AddWithValue(name, value ?? DBNull.Value);
        }
        return command;
    }

    private int Run(SqliteTransaction? step, string text, params (string, object?)[] values)
    {
        using var command = Command(step, text, values);
        return command.ExecuteNonQuery();
    }

    private object? Scalar(SqliteTransaction? step, string text, params (string, object?)[] values)
    {
        using var command = Command(step, text, values);
        return command.ExecuteScalar() is { } value and not DBNull ? value : null;
    }

    /// <summary>What can be done inside one transaction.</summary>
    public sealed class Work
    {
        private const string EntryColumns = "number, kind, id, ask, target, body, base, before, state, tries, not_before, problem, words";
        private readonly Store _store;
        private readonly SqliteTransaction _step;

        internal Work(Store store, SqliteTransaction step) => (_store, _step) = (store, step);

        // Small values

        public string? Kept(string name) => (string?)_store.Scalar(_step, "SELECT value FROM kept WHERE name = $n", ("$n", name));

        /// <summary>Whether this copy belongs to the sign-in with this key. Until that is known, nothing is sent.</summary>
        public bool IsClaimedBy(Net.SessionData? session) => session is not null && Kept(Sync.Names.ClaimedBy) == session.KeyName;

        public T? Kept<T>(string name)
            where T : class
        {
            var text = Kept(name);
            try
            {
                return text is null ? null : Json.Read<T>(text);
            }
            catch (System.Text.Json.JsonException)
            {
                return null; // written by another version; it is only a copy of an answer
            }
        }

        public long? KeptNumber(string name) =>
            long.TryParse(Kept(name), NumberStyles.Integer, CultureInfo.InvariantCulture, out var number) ? number : null;

        public void Keep(string name, string? value)
        {
            if (value is null)
            {
                _store.Run(_step, "DELETE FROM kept WHERE name = $n", ("$n", name));
            }
            else
            {
                _store.Run(_step, "INSERT INTO kept VALUES ($n, $v) ON CONFLICT (name) DO UPDATE SET value = $v", ("$n", name), ("$v", value));
            }
        }

        public void Keep(string name, long value) => Keep(name, value.ToString(CultureInfo.InvariantCulture));

        /// <summary>The versions from..to of this record were all made by this PC. An edit that was typed on one of them
        /// contains everything up to the last one, so it is no conflict.</summary>
        public (int From, int To)? Own(Guid id) =>
            Kept(Sync.Names.Own + Text(id))?.Split(',') is [var from, var to]
                ? (int.Parse(from, CultureInfo.InvariantCulture), int.Parse(to, CultureInfo.InvariantCulture)) : null;

        public void KeepOwn(Guid id, int madeOn, int version)
        {
            var from = Own(id) is { } own && own.To == madeOn ? own.From : madeOn;
            Keep(Sync.Names.Own + Text(id), string.Create(CultureInfo.InvariantCulture, $"{from},{version}"));
        }

        public void ForgetOwn() => _store.Run(_step, "DELETE FROM kept WHERE substr(name, 1, length($s)) = $s", ("$s", Sync.Names.Own));

        // Records

        public Row? Find(string kind, Guid id) => Rows("WHERE kind = $k AND id = $i", ("$k", kind), ("$i", Text(id))).FirstOrDefault();

        public IReadOnlyList<Row> All(string kind) => Rows("WHERE kind = $k", ("$k", kind));

        public IReadOnlyList<Row> All() => Rows("");

        public T? Shown<T>(string kind, Guid id)
            where T : class => Find(kind, id)?.Shown is { } text ? Json.Read<T>(text) : null;

        public IReadOnlyList<T> Shown<T>(string kind) => [.. All(kind).Select(r => r.Shown).OfType<string>().Select(Json.Read<T>)];

        public ProfileOut? Profile() => All(Kinds.Profile).Select(r => r.Shown).OfType<string>().Select(Json.Read<ProfileOut>).FirstOrDefault();

        public void Put(Row row) => _store.Run(
            _step,
            "INSERT INTO record VALUES ($k, $i, $c, $b, $m, $h) ON CONFLICT (kind, id) DO UPDATE SET change = $c, body = $b, mine = $m, hidden = $h",
            ("$k", row.Kind), ("$i", Text(row.Id)), ("$c", row.Change), ("$b", row.Body), ("$m", row.Mine), ("$h", row.Hidden ? 1 : 0));

        public void Drop(string kind, Guid id) =>
            _store.Run(_step, "DELETE FROM record WHERE kind = $k AND id = $i", ("$k", kind), ("$i", Text(id)));

        public void DropAll() => _store.Run(_step, "DELETE FROM record");

        // The new copy that is filled while everything is loaded again

        public void PutFresh(string kind, Guid id, long change, string body) => _store.Run(
            _step,
            "INSERT INTO fresh VALUES ($k, $i, $c, $b) ON CONFLICT (kind, id) DO UPDATE SET change = $c, body = $b",
            ("$k", kind), ("$i", Text(id)), ("$c", change), ("$b", body));

        public void DropFresh(string kind, Guid id) =>
            _store.Run(_step, "DELETE FROM fresh WHERE kind = $k AND id = $i", ("$k", kind), ("$i", Text(id)));

        public void DropAllFresh() => _store.Run(_step, "DELETE FROM fresh");

        public IReadOnlyList<Row> Fresh() => ReadRows("SELECT kind, id, change, body, NULL, 0 FROM fresh");

        // The outbox

        public IReadOnlyList<Entry> Entries() => ReadEntries("");

        public IReadOnlyList<Entry> Entries(string kind, Guid id) => ReadEntries("WHERE kind = $k AND id = $i", ("$k", kind), ("$i", Text(id)));

        public Entry? Entry(long number) => ReadEntries("WHERE number = $n", ("$n", number)).FirstOrDefault();

        public void Add(Entry entry) => _store.Run(
            _step,
            "INSERT INTO outbox (kind, id, ask, target, body, base, before, state, tries, not_before, problem, words)"
            + " VALUES ($kind, $id, $ask, $target, $body, $base, $before, $state, $tries, $not_before, $problem, $words)",
            Values(entry));

        public void Change(Entry entry) => _store.Run(
            _step,
            "UPDATE outbox SET kind = $kind, id = $id, ask = $ask, target = $target, body = $body, base = $base, before = $before,"
            + " state = $state, tries = $tries, not_before = $not_before, problem = $problem, words = $words WHERE number = $number",
            [.. Values(entry), ("$number", entry.Number)]);

        public void Done(long number) => _store.Run(_step, "DELETE FROM outbox WHERE number = $n", ("$n", number));

        public void DropAllEntries() => _store.Run(_step, "DELETE FROM outbox");

        private static (string, object?)[] Values(Entry e) =>
        [
            ("$kind", e.Kind), ("$id", Text(e.Id)), ("$ask", e.Ask), ("$target", e.Target is { } t ? Text(t) : null), ("$body", e.Body),
            ("$base", e.Base), ("$before", e.Before), ("$state", e.State), ("$tries", e.Tries),
            ("$not_before", e.NotBefore.ToUnixTimeMilliseconds()), ("$problem", e.Problem), ("$words", e.Words),
        ];

        private static string Text(Guid id) => id.ToString("D");

        private List<Row> Rows(string where, params (string, object?)[] values) =>
            ReadRows("SELECT kind, id, change, body, mine, hidden FROM record " + where, values);

        private List<Row> ReadRows(string text, params (string, object?)[] values)
        {
            using var command = _store.Command(_step, text, values);
            using var found = command.ExecuteReader();
            List<Row> rows = [];
            while (found.Read())
            {
                rows.Add(new Row(
                    found.GetString(0), Guid.Parse(found.GetString(1)), found.IsDBNull(2) ? null : found.GetInt64(2),
                    found.IsDBNull(3) ? null : found.GetString(3), found.IsDBNull(4) ? null : found.GetString(4), found.GetInt64(5) != 0));
            }
            return rows;
        }

        private List<Entry> ReadEntries(string where, params (string, object?)[] values)
        {
            using var command = _store.Command(_step, $"SELECT {EntryColumns} FROM outbox {where} ORDER BY number", values);
            using var found = command.ExecuteReader();
            List<Entry> entries = [];
            while (found.Read())
            {
                entries.Add(new Entry
                {
                    Number = found.GetInt64(0), Kind = found.GetString(1), Id = Guid.Parse(found.GetString(2)), Ask = found.GetString(3),
                    Target = found.IsDBNull(4) ? null : Guid.Parse(found.GetString(4)), Body = found.GetString(5), Base = found.GetInt32(6),
                    Before = found.IsDBNull(7) ? null : found.GetString(7), State = found.GetString(8), Tries = found.GetInt32(9),
                    NotBefore = DateTimeOffset.FromUnixTimeMilliseconds(found.GetInt64(10)), Problem = found.GetString(11), Words = found.GetString(12),
                });
            }
            return entries;
        }
    }
}
