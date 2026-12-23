using System.Text.Json;
using BusinessConnector.Core.Wire;

namespace BusinessConnector.Core.Net;

/// <summary>No answer came. The request may or may not have arrived, so only a safe repeat is allowed.</summary>
public sealed class NoSignalException(string what, Exception? inner = null) : Exception(what, inner);

/// <summary>This device has to sign in again. Local data and unsent work stay.</summary>
public sealed class SignedOutException() : Exception("signed out");

/// <summary>This version is too old for the server. Nothing is sent, everything stays.</summary>
public sealed class UpdateNeededException() : Exception("update needed");

/// <summary>The token could not be renewed for a reason that is not about the request itself. The request was never
/// looked at, so nothing may be concluded about it.</summary>
public sealed class RenewalException(Problem problem) : Exception(problem.Code)
{
    public Problem Problem { get; } = problem;
}

/// <summary>The server answered with a problem.</summary>
public sealed class RefusedException(Problem problem) : Exception(problem.Code)
{
    public Problem Problem { get; } = problem;
}

/// <summary>What the server said is wrong: a stable code, plain words and sometimes more.</summary>
public sealed class Problem
{
    private readonly JsonElement _all;

    public Problem(int status, string body)
    {
        Status = status;
        try
        {
            _all = JsonSerializer.Deserialize<JsonElement>(body);
        }
        catch (JsonException)
        {
            _all = default;
        }
        Code = Text("error") ?? $"http_{status}";
        Message = Text("message") ?? "";
    }

    public int Status { get; }
    public string Code { get; }
    public string Message { get; }

    /// <summary>Trying the same again later can help.</summary>
    public bool IsForLater => Status >= 500 || Status == 429 || Code == "bad_proof";

    public string? Fingerprint => Text("fingerprint");
    public string? Page => Text("page");
    public string? Line => Text("line");
    public string? Reason => Text("reason");
    public long? ServerTime => _all.ValueKind == JsonValueKind.Object && _all.TryGetProperty("server_time", out var t) && t.TryGetInt64(out var n) ? n : null;
    public IReadOnlyList<string> Missing => Words("missing");

    /// <summary>Names of the fields that are not right, or that need the approval.</summary>
    public IReadOnlyList<string> Fields => Words("fields");

    /// <summary>The server's copy, when two versions met.</summary>
    public Change? Current
    {
        get
        {
            try
            {
                return _all.ValueKind == JsonValueKind.Object && _all.TryGetProperty("current", out var c) && c.ValueKind == JsonValueKind.Object
                    ? Json.Read<Change>(c)
                    : null;
            }
            catch (JsonException)
            {
                return null;
            }
        }
    }

    private string? Text(string name) =>
        _all.ValueKind == JsonValueKind.Object && _all.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String
            ? value.GetString()
            : null;

    private List<string> Words(string name)
    {
        if (_all.ValueKind != JsonValueKind.Object || !_all.TryGetProperty(name, out var list) || list.ValueKind != JsonValueKind.Array)
        {
            return [];
        }
        return [.. list.EnumerateArray()
            .Select(x => x.ValueKind switch
            {
                JsonValueKind.String => x.GetString(),
                JsonValueKind.Object when x.TryGetProperty("field", out var f) => f.GetString(),
                _ => null,
            })
            .OfType<string>()];
    }
}
