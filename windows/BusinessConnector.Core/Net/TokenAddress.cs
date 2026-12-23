using System.Text.Json;
using BusinessConnector.Core.Keys;
using BusinessConnector.Core.Wire;

namespace BusinessConnector.Core.Net;

/// <summary>POST /app/token: a sign-in code or a renewal code becomes tokens.</summary>
public sealed class TokenAddress(AppSettings settings, HttpClient http, ServerClock clock)
{
    public Task<TokenAnswer?> SwapAsync(IRequestKey key, string code, string verifier, string back, CancellationToken stop) =>
        AskAsync(key, new()
        {
            ["grant_type"] = "authorization_code", ["client_id"] = settings.Client, ["code"] = code,
            ["code_verifier"] = verifier, ["redirect_uri"] = back,
        }, stop);

    /// <summary>Null means `invalid_grant`: sign in again.</summary>
    public async Task<TokenAnswer?> RenewAsync(IRequestKey key, string refresh, CancellationToken stop)
    {
        try
        {
            return await AskAsync(key, new() { ["grant_type"] = "refresh_token", ["client_id"] = settings.Client, ["refresh_token"] = refresh }, stop).ConfigureAwait(false);
        }
        catch (RefusedException refused) when (!refused.Problem.IsForLater)
        {
            throw new RenewalException(refused.Problem);
        }
    }

    private async Task<TokenAnswer?> AskAsync(IRequestKey key, Dictionary<string, string> form, CancellationToken stop)
    {
        var address = settings.Origin + "/app/token";
        for (var again = false; ; again = true)
        {
            using var request = new HttpRequestMessage(HttpMethod.Post, address) { Content = new FormUrlEncodedContent(form) };
            request.Headers.Add("DPoP", Dpop.Proof(key, "POST", address, clock.Now, null));
            request.Headers.Add("X-App-Version", $"{settings.Client}/{settings.VersionNumber}");
            var (status, body) = await Http.AskAsync(http, request, settings.RequestTime, stop).ConfigureAwait(false);
            if (status == 200)
            {
                return Json.Read<TokenAnswer>(body);
            }
            var problem = new Problem(status, body);
            if (problem.ServerTime is { } serverTime && !again)
            {
                clock.Learn(serverTime);
                continue;
            }
            return problem.Code switch
            {
                "invalid_grant" => null,
                "update_needed" => throw new UpdateNeededException(),
                _ => throw new RefusedException(problem),
            };
        }
    }
}

internal static class Http
{
    /// <summary>One request and its whole answer. Every kind of silence becomes <see cref="NoSignalException"/>.</summary>
    public static async Task<(int Status, string Body)> AskAsync(
        HttpClient http, HttpRequestMessage request, TimeSpan time, CancellationToken stop)
    {
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(stop);
        limit.CancelAfter(time);
        try
        {
            using var answer = await http.SendAsync(request, limit.Token).ConfigureAwait(false);
            return ((int)answer.StatusCode, await answer.Content.ReadAsStringAsync(limit.Token).ConfigureAwait(false));
        }
        catch (Exception problem) when (IsSilence(problem, stop))
        {
            throw new NoSignalException("no answer", problem);
        }
    }

    public static bool IsSilence(Exception problem, CancellationToken stop) =>
        problem is HttpRequestException or IOException || (problem is OperationCanceledException && !stop.IsCancellationRequested);

    public static HttpClient Make(HttpMessageHandler handler) => new(handler)
    {
        Timeout = Timeout.InfiniteTimeSpan, // each request has its own limit
        MaxResponseContentBufferSize = 64 * 1024 * 1024,
    };

    public static HttpMessageHandler Handler() => new SocketsHttpHandler
    {
        AllowAutoRedirect = false,
        UseCookies = false,
        AutomaticDecompression = System.Net.DecompressionMethods.All,
        PooledConnectionLifetime = TimeSpan.FromMinutes(5),
        ConnectTimeout = TimeSpan.FromSeconds(15),
    };
}
