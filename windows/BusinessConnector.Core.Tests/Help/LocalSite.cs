using System.Net;
using System.Reflection;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace BusinessConnector.Core.Tests.Help;

/// <summary>The real server on this PC (manual-tests/run_apps.py) and a browser for it that is only an HTTP client.
/// The account is a test account of that server, read from .local/app-accounts.json. BC_TEST_SITE and BC_TEST_ACCOUNTS
/// name another local server and its accounts.</summary>
internal static partial class LocalSite
{
    public static string Origin { get; } = AppSettings.CheckedServer(Environment.GetEnvironmentVariable("BC_TEST_SITE") ?? "http://localhost:8400") is { IsLoopback: true } site
        ? site.GetLeftPart(UriPartial.Authority) : throw new InvalidOperationException("Test accounts are typed only into a server on this PC.");

    private static readonly SemaphoreSlim OneSignIn = new(1, 1);
    private static long _lastStep;

    public static string Root { get; } = Path.GetFullPath(typeof(LocalSite).Assembly.GetCustomAttributes<AssemblyMetadataAttribute>().Single(a => a.Key == "ProjectRoot").Value!);

    public static async Task<bool> IsRunningAsync()
    {
        try
        {
            using var web = new HttpClient { Timeout = TimeSpan.FromSeconds(10) };
            return File.Exists(Accounts) && (await web.GetAsync(Origin + "/healthz")).IsSuccessStatusCode;
        }
        catch (Exception problem) when (problem is HttpRequestException or OperationCanceledException)
        {
            return false;
        }
    }

    private static string Accounts => Environment.GetEnvironmentVariable("BC_TEST_ACCOUNTS") ?? Path.Combine(Root, ".local", "app-accounts.json");

    public static HttpClient Browser()
    {
        var web = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false, CookieContainer = new CookieContainer() }) { BaseAddress = new Uri(Origin) };
        web.DefaultRequestHeaders.Add("Origin", Origin);
        return web;
    }

    /// <summary>What the owner does in the browser when the app opened it: password, code, "Allow this device".</summary>
    public static async Task AllowAsync(Uri page, string email)
    {
        using var web = Browser();
        var sent = await web.GetAsync(page);
        var form = await web.GetAsync(sent.Headers.Location);
        var allow = await SignInAsync(web, form, "/app/signin", email);
        Assert.Contains("Allow this device", await allow.Content.ReadAsStringAsync());
        var done = await PostAsync(web, allow, "/app/allow", new() { ["choice"] = "allow" });
        var link = WebUtility.HtmlDecode(Link().Match(await done.Content.ReadAsStringAsync()).Groups[1].Value);
        using var back = new HttpClient();
        Assert.IsTrue((await back.GetAsync(link)).IsSuccessStatusCode);
    }

    /// <summary>A browser that is signed in at the web pages.</summary>
    public static async Task<HttpClient> SignedInAsync(string email)
    {
        var web = Browser();
        var done = await SignInAsync(web, await web.GetAsync("/signin"), "/signin", email);
        Assert.AreEqual(HttpStatusCode.Redirect, done.StatusCode);
        return web;
    }

    public static async Task<HttpResponseMessage> PostAsync(HttpClient web, HttpResponseMessage page, string path, Dictionary<string, string> fields)
    {
        foreach (Match hidden in Hidden().Matches(await page.Content.ReadAsStringAsync()))
        {
            fields.TryAdd(hidden.Groups[1].Value, WebUtility.HtmlDecode(hidden.Groups[2].Value));
        }
        return await web.PostAsync(path, new FormUrlEncodedContent(fields));
    }

    private static async Task<HttpResponseMessage> SignInAsync(HttpClient web, HttpResponseMessage page, string path, string email)
    {
        var account = JsonDocument.Parse(await File.ReadAllTextAsync(Accounts)).RootElement.GetProperty(email);
        await OneSignIn.WaitAsync();
        try
        {
            for (var tries = 0; ; tries++)
            {
                // One code works once, so wait for a code that this run has not used.
                while (Step() <= _lastStep)
                {
                    await Task.Delay(500);
                }
                _lastStep = Step();
                var answer = await PostAsync(web, page, path, new()
                {
                    ["email"] = email, ["password"] = account.GetProperty("password").GetString()!, ["code"] = Code(account.GetProperty("totp_secret").GetString()!, _lastStep),
                });
                if (answer.StatusCode != HttpStatusCode.Unauthorized || tries == 2)
                {
                    return answer;
                }
            }
        }
        finally
        {
            OneSignIn.Release();
        }
    }

    private static long Step() => DateTimeOffset.UtcNow.ToUnixTimeSeconds() / 30;

    /// <summary>The six digits of an authenticator app (RFC 6238).</summary>
    private static string Code(string secret, long step)
    {
        const string letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
        List<byte> key = [];
        int bits = 0, value = 0;
        foreach (var letter in secret.TrimEnd('='))
        {
            value = (value << 5) | letters.IndexOf(letter, StringComparison.Ordinal);
            if ((bits += 5) >= 8)
            {
                key.Add((byte)(value >> (bits -= 8)));
                value &= (1 << bits) - 1;
            }
        }
        var time = BitConverter.GetBytes(step);
        Array.Reverse(time);
        var hash = HMACSHA1.HashData(key.ToArray(), time);
        var place = hash[^1] & 15;
        var number = ((hash[place] & 127) << 24) | (hash[place + 1] << 16) | (hash[place + 2] << 8) | hash[place + 3];
        return (number % 1_000_000).ToString("D6", System.Globalization.CultureInfo.InvariantCulture);
    }

    [GeneratedRegex("type=\"hidden\" name=\"(\\w+)\" value=\"([^\"]*)\"")]
    private static partial Regex Hidden();

    [GeneratedRegex("class=\"button\" href=\"([^\"]+)\"")]
    private static partial Regex Link();
}
