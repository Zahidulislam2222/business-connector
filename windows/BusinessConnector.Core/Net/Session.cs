using System.Security.Cryptography;
using System.Text;
using BusinessConnector.Core.Keys;
using BusinessConnector.Core.Wire;

namespace BusinessConnector.Core.Net;

/// <summary>What a sign-in left on this PC. An empty renewal code means: sign in again.</summary>
public sealed record SessionData(
    string KeyName, string Access, DateTimeOffset AccessEnds, string Refresh, Guid DeviceId, bool CanApprove,
    string Email = "", string Business = "");

public interface ISessionStore
{
    SessionData? Read();
    void Write(SessionData? session);
}

/// <summary>Tokens in a file that only this Windows user can open (DPAPI).</summary>
public sealed class ProtectedSessionStore(string path) : ISessionStore
{
    private static readonly byte[] Purpose = Encoding.UTF8.GetBytes("business-connector session v1");

    public SessionData? Read()
    {
        try
        {
            return Json.Read<SessionData>(Encoding.UTF8.GetString(
                ProtectedData.Unprotect(File.ReadAllBytes(path), Purpose, DataProtectionScope.CurrentUser)));
        }
        catch (Exception problem) when (problem is IOException or CryptographicException or System.Text.Json.JsonException or UnauthorizedAccessException)
        {
            return null; // not there, or from another user or PC: sign in again
        }
    }

    public void Write(SessionData? session)
    {
        if (session is null)
        {
            File.Delete(path);
            return;
        }
        var locked = ProtectedData.Protect(Encoding.UTF8.GetBytes(Json.Write(session)), Purpose, DataProtectionScope.CurrentUser);
        var next = path + ".new";
        File.WriteAllBytes(next, locked);
        File.Move(next, path, overwrite: true);
    }
}

/// <summary>Holds the tokens and renews them, one renewal at a time. The renewal code never changes, so a lost
/// answer is simply asked again.</summary>
public sealed class Session : IDisposable
{
    private readonly AppSettings _settings;
    private readonly ISessionStore _store;
    private readonly IKeyring _keys;
    private readonly TokenAddress _tokens;
    private readonly ServerClock _clock;
    private readonly SemaphoreSlim _one = new(1, 1);
    private IRequestKey? _key;

    public Session(AppSettings settings, ISessionStore store, IKeyring keys, TokenAddress tokens, ServerClock clock)
    {
        (_settings, _store, _keys, _tokens, _clock) = (settings, store, keys, tokens, clock);
        Data = store.Read();
        _key = Data is null ? null : keys.FindRequestKey(Data.KeyName);
        if (Data is not null && _key is null)
        {
            Data = Data with { Access = "", Refresh = "" };
        }
    }

    public event Action? Changed;

    public SessionData? Data { get; private set; }

    public bool SignedIn => Data is { Refresh.Length: > 0 } && _key is not null;

    public IRequestKey Key => _key ?? throw new SignedOutException();

    /// <summary>A token that should work. <paramref name="refused"/> is one that the server just did not accept.</summary>
    public async Task<string> TokenAsync(string? refused, CancellationToken stop)
    {
        await _one.WaitAsync(stop).ConfigureAwait(false);
        try
        {
            if (!SignedIn || Data is not { } now)
            {
                throw new SignedOutException();
            }
            if (now.Access.Length > 0 && now.Access != refused && _clock.Local < now.AccessEnds - _settings.RenewBefore)
            {
                return now.Access;
            }
            var answer = await _tokens.RenewAsync(Key, now.Refresh, stop).ConfigureAwait(false);
            if (answer is null)
            {
                End();
                throw new SignedOutException();
            }
            Keep(now with
            {
                Access = answer.AccessToken, Refresh = answer.RefreshToken,
                AccessEnds = _clock.Local.AddSeconds(answer.ExpiresIn),
            });
            return answer.AccessToken;
        }
        finally
        {
            _one.Release();
        }
    }

    public void Begin(SessionData session, IRequestKey key)
    {
        (_key as IDisposable)?.Dispose();
        _key = key;
        Keep(session);
        Changed?.Invoke();
    }

    public void Name(string email, string business)
    {
        if (Data is { } now && (now.Email, now.Business) != (email, business))
        {
            Keep(now with { Email = email, Business = business });
            Changed?.Invoke();
        }
    }

    /// <summary>The server does not know this device any more. The names stay, so the screen can say who was here.</summary>
    public void End()
    {
        if (Data is { } now)
        {
            Keep(now with { Access = "", Refresh = "" });
            Changed?.Invoke();
        }
    }

    /// <summary>The owner signed out: keys and tokens go.</summary>
    public async Task ForgetAsync()
    {
        var name = Data?.KeyName;
        (_key as IDisposable)?.Dispose();
        (_key, Data) = (null, null);
        _store.Write(null);
        if (name is not null)
        {
            await _keys.RemoveAsync(name).ConfigureAwait(false);
        }
        Changed?.Invoke();
    }

    public void Dispose()
    {
        (_key as IDisposable)?.Dispose();
        _one.Dispose();
    }

    private void Keep(SessionData data)
    {
        Data = data;
        _store.Write(data);
    }
}
