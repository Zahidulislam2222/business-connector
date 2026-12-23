using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;

namespace BusinessConnector.Core.Net;

/// <summary>The way back from the browser: http://127.0.0.1:(a free port)/back. It is open only during a sign-in and
/// answers only the request that carries this sign-in's own state.</summary>
public sealed class Loopback : IDisposable
{
    private const int LongestRequest = 16 * 1024;
    private readonly TcpListener _listener = new(IPAddress.Loopback, 0);
    private readonly string _path;

    public Loopback(string path)
    {
        _path = path;
        _listener.Start();
        Address = $"http://127.0.0.1:{((IPEndPoint)_listener.LocalEndpoint).Port}{path}";
    }

    public string Address { get; }

    /// <summary>The values that came back with the right state.</summary>
    public async Task<IReadOnlyDictionary<string, string>> WaitAsync(string state, CancellationToken stop)
    {
        while (true)
        {
            using var client = await _listener.AcceptTcpClientAsync(stop).ConfigureAwait(false);
            try
            {
                using var limit = CancellationTokenSource.CreateLinkedTokenSource(stop);
                limit.CancelAfter(TimeSpan.FromSeconds(5)); // a browser may open a connection and say nothing
                var stream = client.GetStream();
                var values = Read(await FirstLineAsync(stream, limit.Token).ConfigureAwait(false));
                var good = values is not null && IsSame(values.GetValueOrDefault("state", ""), state);
                await stream.WriteAsync(Answer(good, values?.ContainsKey("code") == true), limit.Token).ConfigureAwait(false);
                if (good)
                {
                    return values!;
                }
            }
            catch (Exception problem) when (problem is IOException or SocketException || (problem is OperationCanceledException && !stop.IsCancellationRequested))
            {
                // Not our browser, or it went away. Keep waiting.
            }
        }
    }

    public void Dispose() => _listener.Dispose();

    private Dictionary<string, string>? Read(string line)
    {
        var parts = line.Split(' ');
        if (parts.Length != 3 || parts[0] != "GET" || !parts[1].StartsWith(_path + "?", StringComparison.Ordinal))
        {
            return null;
        }
        Dictionary<string, string> values = [];
        foreach (var pair in parts[1][(_path.Length + 1)..].Split('&'))
        {
            var cut = pair.IndexOf('=', StringComparison.Ordinal);
            if (cut > 0)
            {
                values[Uri.UnescapeDataString(pair[..cut])] = Uri.UnescapeDataString(pair[(cut + 1)..].Replace('+', ' '));
            }
        }
        return values;
    }

    private static async Task<string> FirstLineAsync(NetworkStream stream, CancellationToken stop)
    {
        var buffer = new byte[LongestRequest];
        var size = 0;
        while (size < buffer.Length)
        {
            var more = await stream.ReadAsync(buffer.AsMemory(size), stop).ConfigureAwait(false);
            size += more;
            var text = Encoding.ASCII.GetString(buffer, 0, size);
            if (more == 0 || text.Contains("\r\n\r\n", StringComparison.Ordinal))
            {
                return text.Split("\r\n")[0];
            }
        }
        return "";
    }

    private static bool IsSame(string one, string two) =>
        CryptographicOperations.FixedTimeEquals(Encoding.UTF8.GetBytes(one), Encoding.UTF8.GetBytes(two));

    private static byte[] Answer(bool good, bool allowed)
    {
        var words = (good, allowed) switch
        {
            (true, true) => Words.BrowserDone,
            (true, false) => Words.BrowserRefused,
            _ => Words.BrowserUnknown,
        };
        var page = $"<!doctype html><html lang=\"en-GB\"><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width\">"
            + $"<title>{Words.AppName}</title><body style=\"font:1.1rem system-ui;margin:3rem\"><h1>{Words.AppName}</h1><p>{words}</p></body></html>";
        var body = Encoding.UTF8.GetBytes(page);
        var head = $"HTTP/1.1 {(good ? "200 OK" : "404 Not Found")}\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {body.Length}\r\n"
            + "Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\nX-Content-Type-Options: nosniff\r\n"
            + "Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'\r\nConnection: close\r\n\r\n";
        return [.. Encoding.ASCII.GetBytes(head), .. body];
    }
}
