using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
using BusinessConnector.Core.Wire;

namespace BusinessConnector.Core.Net;

/// <summary>Everything under /api/v1. Each request is signed anew, a token is renewed when needed, and a wrong
/// clock is corrected once.</summary>
/// <param name="isClaimed">Whether the copy on this PC belongs to the business that is signed in.</param>
public sealed class Api(AppSettings settings, HttpClient http, Session session, ServerClock clock, Func<bool> isClaimed)
{
    private const string Start = "/api/v1";

    /// <summary>The server said 426. From then on nothing is sent until the app is started again.</summary>
    public bool UpdateNeeded { get; private set; }

    /// <summary>For the few questions that find out whose copy this is. Everything else waits for the answer, so that
    /// words of one business never reach another.</summary>
    public async Task<string> BeforeClaimAsync(HttpMethod method, string path, CancellationToken stop = default) =>
        await SendAsync(method, path, null, needsClaim: false, stop).ConfigureAwait(false);

    public async Task<T> GetAsync<T>(string path, CancellationToken stop = default) =>
        Json.Read<T>(await SendAsync(HttpMethod.Get, path, null, stop).ConfigureAwait(false));

    public async Task<T> SendAsync<T>(HttpMethod method, string path, object? body, CancellationToken stop = default) =>
        Json.Read<T>(await SendAsync(method, path, body is null ? null : Json.Object(body).ToJsonString(Json.Options), stop).ConfigureAwait(false));

    /// <summary>Sends JSON and gives the JSON of the answer. A problem is thrown.</summary>
    public Task<string> SendAsync(HttpMethod method, string path, string? json, CancellationToken stop) =>
        SendAsync(method, path, json, needsClaim: true, stop);

    private async Task<string> SendAsync(HttpMethod method, string path, string? json, bool needsClaim, CancellationToken stop)
    {
        CheckClaim(needsClaim);
        string? refused = null;
        bool clockFixed = false, proofAgain = false;
        while (true)
        {
            using var request = await RequestAsync(method, path, refused, stop).ConfigureAwait(false);
            var token = request.Headers.Authorization!.Parameter!;
            if (json is not null)
            {
                request.Content = new StringContent(json, Encoding.UTF8, new MediaTypeHeaderValue("application/json"));
            }
            var (status, body) = await Http.AskAsync(http, request, settings.RequestTime, stop).ConfigureAwait(false);
            if (status == 200)
            {
                return body;
            }
            var problem = new Problem(status, body);
            switch (problem.Code)
            {
                case "clock_is_off" when !clockFixed && problem.ServerTime is { } serverTime:
                    clock.Learn(serverTime);
                    clockFixed = true;
                    continue;
                case "sign_in_again" when refused is null:
                    refused = token;
                    continue;
                case "sign_in_again":
                    session.End();
                    throw new SignedOutException();
                case "bad_proof" when !proofAgain:
                    proofAgain = true;
                    continue;
                case "update_needed":
                    UpdateNeeded = true;
                    throw new UpdateNeededException();
                default:
                    throw new RefusedException(problem);
            }
        }
    }

    /// <summary>Saves a file under <paramref name="target"/>, only when all of it arrived.</summary>
    public async Task DownloadAsync(string path, string target, CancellationToken stop = default)
    {
        CheckClaim(needsClaim: true);
        var part = target + ".part";
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(stop);
        limit.CancelAfter(settings.FileTime);
        try
        {
            string? refused = null;
            for (var tries = 0; ; tries++)
            {
                using var request = await RequestAsync(HttpMethod.Get, path, refused, stop).ConfigureAwait(false);
                using var answer = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, limit.Token).ConfigureAwait(false);
                if ((int)answer.StatusCode == 200)
                {
                    await KeepAsync(answer, part, limit.Token).ConfigureAwait(false);
                    File.Move(part, target, overwrite: true);
                    return;
                }
                var problem = new Problem((int)answer.StatusCode, await answer.Content.ReadAsStringAsync(limit.Token).ConfigureAwait(false));
                if (tries < 2 && problem.ServerTime is { } serverTime)
                {
                    clock.Learn(serverTime);
                }
                else if (tries < 2 && problem.Code == "sign_in_again")
                {
                    refused = request.Headers.Authorization!.Parameter;
                }
                else
                {
                    UpdateNeeded |= problem.Code == "update_needed";
                    throw UpdateNeeded ? (Exception)new UpdateNeededException() : new RefusedException(problem);
                }
            }
        }
        catch (Exception problem) when (Http.IsSilence(problem, stop))
        {
            throw new NoSignalException("the file did not arrive", problem);
        }
        finally
        {
            File.Delete(part);
        }
    }

    private void CheckClaim(bool needsClaim)
    {
        if (needsClaim && session.SignedIn && !isClaimed())
        {
            throw new SignedOutException();
        }
    }

    private static async Task KeepAsync(HttpResponseMessage answer, string part, CancellationToken stop)
    {
        var file = File.Create(part);
        await using (file.ConfigureAwait(false))
        {
            await answer.Content.CopyToAsync(file, stop).ConfigureAwait(false);
            if (answer.Content.Headers.ContentLength is { } size && size != file.Length)
            {
                throw new IOException("only a part arrived");
            }
            if (answer.Headers.TryGetValues("X-Content-SHA256", out var sums))
            {
                file.Position = 0;
                var found = Convert.ToHexStringLower(await SHA256.HashDataAsync(file, stop).ConfigureAwait(false));
                if (found != sums.First())
                {
                    throw new IOException("the file is damaged");
                }
            }
        }
    }

    private async Task<HttpRequestMessage> RequestAsync(HttpMethod method, string path, string? refused, CancellationToken stop)
    {
        if (UpdateNeeded)
        {
            throw new UpdateNeededException();
        }
        var token = await session.TokenAsync(refused, stop).ConfigureAwait(false);
        var address = settings.Origin + Start + path;
        var request = new HttpRequestMessage(method, address);
        request.Headers.Authorization = new AuthenticationHeaderValue("DPoP", token);
        request.Headers.Add("DPoP", Dpop.Proof(session.Key, method.Method, address.Split('?')[0], clock.Now, token));
        request.Headers.Add("X-App-Version", $"{settings.Client}/{settings.VersionNumber}");
        return request;
    }
}
