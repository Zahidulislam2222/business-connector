using System.Security.Cryptography;
using System.Text;
using BusinessConnector.Core.Keys;

namespace BusinessConnector.Core.Net;

/// <summary>Opens a page in the system's own browser. Tests put their own in place.</summary>
public interface IBrowser
{
    Task OpenAsync(Uri page);
}

public enum SignInResult
{
    Done,
    Refused,
    Expired,
}

/// <summary>The sign-in of docs/apps.md: keys, system browser with PKCE, the way back, tokens.</summary>
public sealed class SignIn(AppSettings settings, TokenAddress tokens, Session session, IKeyring keys, IBrowser browser, ServerClock clock)
{
    public async Task<SignInResult> RunAsync(string deviceName, bool withApproval, CancellationToken stop)
    {
        var name = "BusinessConnector-" + Guid.NewGuid().ToString("N");
        var old = session.Data?.KeyName;
        var done = false;
        try
        {
            var key = keys.MakeRequestKey(name);
            var approval = withApproval ? await keys.MakeApprovalKeyAsync(name) : null;
            var verifier = Base64Url.Write(RandomNumberGenerator.GetBytes(48));
            var state = Base64Url.Write(RandomNumberGenerator.GetBytes(24));

            using var back = new Loopback(settings.BackPath);
            using var limit = CancellationTokenSource.CreateLinkedTokenSource(stop);
            limit.CancelAfter(settings.SignInTime);
            await browser.OpenAsync(Address(key, approval, verifier, state, back.Address, deviceName)); // on the window's thread, which may have to say that no browser opened
            IReadOnlyDictionary<string, string> answer;
            try
            {
                answer = await back.WaitAsync(state, limit.Token).ConfigureAwait(false);
            }
            catch (OperationCanceledException) when (!stop.IsCancellationRequested)
            {
                return SignInResult.Expired;
            }
            if (!answer.TryGetValue("code", out var code))
            {
                return SignInResult.Refused;
            }
            var given = await tokens.SwapAsync(key, code, verifier, back.Address, stop).ConfigureAwait(false);
            if (given is null)
            {
                return SignInResult.Expired;
            }
            session.Begin(
                new SessionData(name, given.AccessToken, clock.Local.AddSeconds(given.ExpiresIn), given.RefreshToken, given.DeviceId, approval is not null),
                key);
            done = true;
            return SignInResult.Done;
        }
        finally
        {
            // A sign-in that did not finish leaves no key behind; one that did replaces the earlier keys.
            if ((done ? old : name) is { } unused)
            {
                await keys.RemoveAsync(unused).ConfigureAwait(false);
            }
        }
    }

    private Uri Address(IRequestKey key, IApprovalKey? approval, string verifier, string state, string back, string deviceName)
    {
        List<(string Name, string Value)> asked =
        [
            ("client_id", settings.Client),
            ("response_type", "code"),
            ("redirect_uri", back),
            ("code_challenge", Base64Url.Write(SHA256.HashData(Encoding.ASCII.GetBytes(verifier)))),
            ("code_challenge_method", "S256"),
            ("state", state),
            ("dpop_jkt", Dpop.Thumbprint(key)),
            ("device_name", deviceName),
        ];
        if (approval is not null)
        {
            asked.Add(("approval_key", Base64Url.Write(approval.PublicKey)));
        }
        var query = string.Join('&', asked.Select(a => $"{a.Name}={Uri.EscapeDataString(a.Value)}"));
        return new Uri($"{settings.Origin}/app/authorize?{query}");
    }
}
