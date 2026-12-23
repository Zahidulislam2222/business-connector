using System.Net;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace BusinessConnector.Core.Tests.Help;

internal enum Lost
{
    /// <summary>The request never arrived.</summary>
    Before,

    /// <summary>The server did it, and the answer was lost.</summary>
    After,
}

internal sealed record Seen(string Method, string Path, string Body, HttpRequestMessage Request);

/// <summary>A small server in memory with the rules that the sync depends on: one counter, versions, removal marks,
/// ids that never come back. The real server is used in EndToEndTests.</summary>
internal sealed class FakeServer(TestTime time) : HttpMessageHandler
{
    private readonly Dictionary<Guid, (long Change, string Kind, JsonObject? Body)> _records = [];
    private readonly List<(Func<string, string, bool> Fits, object What)> _next = [];

    public List<Seen> Requests { get; } = [];
    public long Counter { get; private set; }
    public int Generation { get; set; } = 1;
    public long? RestoredCounter { get; set; }
    public int PageSize { get; set; } = 100;
    public bool IsDown { get; set; }

    /// <summary>Runs while a request is on its way, for what happens at the same moment.</summary>
    public Func<string, Task>? OnTheWay { get; set; }
    /// <summary>A new invoice draft names a quote that waits for the owner, so the answer has no quote yet.</summary>
    public bool HasNotTheQuoteYet { get; set; }
    public bool RefusesRenewal { get; set; }
    public int Renewals { get; private set; }
    public TimeSpan ClockDifference { get; set; }
    public string GoodToken { get; set; } = "token-0";
    public TimeSpan RenewalTakes { get; set; }

    public IEnumerable<Seen> Writes => Requests.Where(r => r.Method != "GET" && r.Path != "/app/token");

    /// <summary>The next matching request gets this answer instead of the usual one.</summary>
    public void Next(string method, string path, int status, string body) => _next.Add(((m, p) => m == method && p.StartsWith(path, StringComparison.Ordinal), (status, body)));

    public void Next(string method, string path, Lost lost) => _next.Add(((m, p) => m == method && p.StartsWith(path, StringComparison.Ordinal), lost));

    public JsonObject? Find(Guid id) => _records.TryGetValue(id, out var row) ? row.Body : null;

    /// <summary>Another device saved this.</summary>
    public void Put<T>(string kind, Guid id, T value)
    {
        var body = Json.Object(value);
        body["id"] = id.ToString("D");
        _records[id] = (++Counter, kind, body);
    }

    /// <summary>What a restored backup holds: an older state, with the number of its own time.</summary>
    public void PutOld(string kind, Guid id, object value)
    {
        var body = Json.Object(value);
        body["id"] = id.ToString("D");
        _records[id] = (Math.Max(1, RestoredCounter ?? 1), kind, body);
    }

    public void Remove(Guid id) => _records[id] = (++Counter, _records[id].Kind, null);

    /// <summary>As if a backup from the time of this counter was put in place.</summary>
    public void Restore(long counter)
    {
        foreach (var id in _records.Where(r => r.Value.Change > counter).Select(r => r.Key).ToList())
        {
            _records.Remove(id);
        }
        (Counter, RestoredCounter) = (counter, counter);
        Generation++;
    }

    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
    {
        var body = request.Content is null ? "" : await request.Content.ReadAsStringAsync(cancellationToken);
        var path = request.RequestUri!.PathAndQuery;
        var plain = path.StartsWith("/api/v1", StringComparison.Ordinal) ? path[7..] : path;
        var method = request.Method.Method;
        object? special = null;
        lock (_next)
        {
            Requests.Add(new Seen(method, plain, body, request));
            var place = _next.FindIndex(n => n.Fits(method, plain));
            if (place >= 0)
            {
                special = _next[place].What;
                _next.RemoveAt(place);
            }
        }
        if (IsDown || special is Lost.Before)
        {
            throw new HttpRequestException("no network");
        }
        if (OnTheWay is { } wait)
        {
            await wait($"{method} {plain}");
        }
        var (status, answer) = special is (int s, string b) ? (s, b) : await AnswerAsync(method, plain, body, request);
        if (special is Lost.After)
        {
            throw new HttpRequestException("the answer was lost");
        }
        return new HttpResponseMessage((HttpStatusCode)status) { Content = new StringContent(answer, Encoding.UTF8, "application/json") };
    }

    private async Task<(int, string)> AnswerAsync(string method, string path, string body, HttpRequestMessage request)
    {
        if (path == "/app/token")
        {
            await Task.Delay(RenewalTakes);
            if (RefusesRenewal)
            {
                return (400, """{"error":"invalid_grant"}""");
            }
            GoodToken = $"token-{++Renewals}";
            return (200, $$"""{"access_token":"{{GoodToken}}","refresh_token":"renewal","expires_in":600,"device_id":"{{Guid.Empty}}","token_type":"DPoP"}""");
        }
        var proof = JsonNode.Parse(Base64Url.Read(request.Headers.GetValues("DPoP").Single().Split('.')[1]))!;
        var now = (time.Now + ClockDifference).ToUnixTimeSeconds();
        if (Math.Abs(now - proof["iat"]!.GetValue<long>()) > 60)
        {
            return (401, $$"""{"error":"clock_is_off","message":"","server_time":{{now}}}""");
        }
        if (request.Headers.Authorization?.Parameter != GoodToken)
        {
            return (401, """{"error":"sign_in_again","message":""}""");
        }
        lock (_records)
        {
            return Answer(method, path, body);
        }
    }

    private (int, string) Answer(string method, string path, string body)
    {
        var parts = path.Split('?')[0].Trim('/').Split('/');
        var kinds = new Dictionary<string, string> { ["customers"] = Kinds.Customer, ["prices"] = Kinds.Price, ["tax-rates"] = Kinds.TaxRate, ["documents"] = Kinds.Document, ["captures"] = Kinds.Capture };
        if (parts[0] == "changes")
        {
            return (200, Changes(System.Web.HttpUtility.ParseQueryString(path[(path.IndexOf('?', StringComparison.Ordinal) + 1)..])));
        }
        if (parts.Length == 2 && method == "PUT" && kinds.TryGetValue(parts[0], out var kind))
        {
            return Save(kind, Guid.Parse(parts[1]), JsonNode.Parse(body)!.AsObject());
        }
        if (parts.Length == 2 && method == "GET" && kinds.ContainsKey(parts[0]) && Find(Guid.Parse(parts[1])) is { } found)
        {
            return (200, found.ToJsonString());
        }
        if (parts is [_, var text, "remove"])
        {
            var id = Guid.Parse(text);
            if (!_records.TryGetValue(id, out var row))
            {
                return (404, """{"error":"not_found","message":"This does not exist."}""");
            }
            if (row.Body is not null)
            {
                Remove(id);
            }
            return (200, """{"done":true}""");
        }
        if (parts is ["documents", var document, "mark"])
        {
            var id = Guid.Parse(document);
            var row = _records[id];
            row.Body!["state"] = Can.After(JsonNode.Parse(body)!["mark"]!.GetValue<string>());
            row.Body["version"] = row.Body["version"]!.GetValue<int>() + 1;
            _records[id] = (++Counter, row.Kind, row.Body);
            return (200, row.Body.ToJsonString());
        }
        return path switch
        {
            "/me" => (200, """{"email":"a@example.test","business":"Hill","timezone":"Europe/London","device":{"id":"00000000-0000-0000-0000-000000000001","name":"PC","platform":"windows","created_at":"2026-12-01T10:00:00Z","last_used":null,"this_one":true,"can_approve":true},"codes_left":3,"has_second_contact":true,"account_page":"http://localhost:8400/account","support_email":"help@example.test"}"""),
            "/config" => (200, """{"server_time":"2026-12-23T10:00:00Z","voice_max_bytes":1,"voice_max_seconds":1,"photo_max_bytes":1,"photos_per_note":8,"lines_max":60,"currencies":["GBP","EUR"],"uploads_open":true,"ai":{"ready":true,"why_not":"","speech_company":"Speech Co","writing_company":"Writing Co","calls_today":0,"calls_a_day":30},"privacy_page":"http://localhost:8400/privacy","help_page":"http://localhost:8400/help","removal_page":"http://localhost:8400/account/remove"}"""),
            "/reminders" => (200, """{"reminders":[],"marks_may_be_missing":false}"""),
            "/requests" => (200, """{"requests":[]}"""),
            "/restore" or "/restore/documents" or "/restore/marks" => (200, $$"""{"restored_counter":null,"checks_open":{{(RestoredCounter is null ? "false" : "true")}},"numbers":[],"checks":[]}"""),
            _ => (404, """{"error":"not_found","message":"This address does not exist."}"""),
        };
    }

    private (int, string) Save(string kind, Guid id, JsonObject wanted)
    {
        var version = wanted["version"]?.GetValue<int>() ?? 0;
        wanted.Remove("version");
        if (_records.TryGetValue(id, out var row))
        {
            if (row.Body is not { } now)
            {
                return (410, """{"error":"removed_elsewhere","message":"This was removed on another device."}""");
            }
            var isSame = Contents.EditableOf(kind, now.ToJsonString()) == Contents.EditableOf(kind, Made(kind, id, 0, wanted, now).ToJsonString());
            if (isSame)
            {
                return (200, now.ToJsonString());
            }
            if (now["version"]!.GetValue<int>() != version)
            {
                var change = new JsonObject { ["change"] = row.Change, ["kind"] = kind, ["id"] = id.ToString("D"), ["removed"] = false, [kind] = now.DeepClone() };
                return (409, new JsonObject { ["error"] = "changed_elsewhere", ["message"] = "", ["current"] = change }.ToJsonString());
            }
            version = now["version"]!.GetValue<int>();
        }
        else if (version != 0)
        {
            return (404, """{"error":"not_found","message":"This does not exist."}""");
        }
        var body = Made(kind, id, version + 1, wanted, row.Body);
        _records[id] = (++Counter, kind, body);
        return (200, body.ToJsonString());
    }

    private JsonObject Made(string kind, Guid id, int version, JsonObject wanted, JsonObject? before)
    {
        if (kind == Kinds.Capture)
        {
            var note = wanted.Deserialize<CaptureIn>(Json.Options)!;
            return Json.Object(new CaptureOut(id, version, "kept", note.Text, note.RecordedAt, note.VoiceId, note.PhotoIds, [], note.CustomerId, "", "", null));
        }
        if (kind != Kinds.Document)
        {
            var made = (JsonObject)wanted.DeepClone();
            (made["id"], made["version"]) = (id.ToString("D"), version);
            return made;
        }
        var draft = (JsonObject)wanted.DeepClone();
        draft["version"] = version;
        var asked = draft.Deserialize<DocumentIn>(Json.Options)!;
        var old = before?.Deserialize<DocumentOut>(Json.Options) ?? Samples.Quote(id);
        return Json.Object(Totals.Recount(old with
        {
            Id = id, Version = version, Kind = asked.Kind, CustomerId = asked.CustomerId, About = asked.About, Notes = asked.Notes, Days = asked.Days, SupplyOn = asked.SupplyOn,
            Fingerprint = $"{version:x64}", CaptureId = asked.CaptureId, FromQuoteId = HasNotTheQuoteYet ? null : before is null ? asked.FromQuoteId : old.FromQuoteId,
            Lines = [.. asked.Lines.Select(l => new LineOut(l.Id, l.Name, l.Unit, l.Quantity, l.PriceFrom, l.Price ?? old.Lines.FirstOrDefault(o => o.Id == l.Id)?.Price ?? (l.PriceFrom == PriceFrom.List ? 100 : null), l.ItemId, l.TaxRateId, "", null, null, null, null))],
        }));
    }

    private string Changes(System.Collections.Specialized.NameValueCollection query)
    {
        var cursor = long.Parse(query["after"]!, System.Globalization.CultureInfo.InvariantCulture);
        var (isLoading, after) = (cursor <= 0, Math.Abs(cursor));
        var generation = query["generation"] is { } g ? int.Parse(g, System.Globalization.CultureInfo.InvariantCulture) : Generation;
        var answer = new JsonObject { ["generation"] = Generation, ["restored_counter"] = RestoredCounter };
        if (generation != Generation || after > Counter)
        {
            (answer["reload"], answer["cursor"], answer["more"], answer["changes"]) = (true, 0, false, new JsonArray());
            return answer.ToJsonString();
        }
        var found = _records.Where(r => r.Value.Change > after && (after > 0 || r.Value.Body is not null)).OrderBy(r => r.Value.Change).ToList();
        var page = found.Take(PageSize).ToList();
        var more = found.Count > page.Count;
        (answer["reload"], answer["more"], answer["cursor"]) = (false, more, more ? (isLoading ? -page[^1].Value.Change : page[^1].Value.Change) : Counter);
        answer["changes"] = new JsonArray([.. page.Select(r =>
        {
            var change = new JsonObject { ["change"] = r.Value.Change, ["kind"] = r.Value.Kind, ["id"] = r.Key.ToString("D"), ["removed"] = r.Value.Body is null };
            if (r.Value.Body is { } body)
            {
                change[r.Value.Kind] = body.DeepClone();
            }
            return change;
        })]);
        return answer.ToJsonString();
    }
}
