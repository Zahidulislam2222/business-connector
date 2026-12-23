using System.Security.Cryptography;
using System.Text;
using BusinessConnector.Core.Keys;

namespace BusinessConnector.Core.Net;

/// <summary>A new signed proof for every request (RFC 9449).</summary>
public static class Dpop
{
    /// <summary>RFC 7638: the hash of the public key's members in a fixed order.</summary>
    public static string Thumbprint(IRequestKey key) => Base64Url.Write(SHA256.HashData(Encoding.ASCII.GetBytes(Jwk(key))));

    /// <param name="url">The whole address without the query.</param>
    /// <param name="token">The access token, or null for the token address itself.</param>
    public static string Proof(IRequestKey key, string method, string url, DateTimeOffset now, string? token)
    {
        var head = $$"""{"typ":"dpop+jwt","alg":"ES256","jwk":{{Jwk(key)}}}""";
        var ath = token is null ? "" : $",\"ath\":\"{Base64Url.Write(SHA256.HashData(Encoding.ASCII.GetBytes(token)))}\"";
        var id = Base64Url.Write(RandomNumberGenerator.GetBytes(16));
        var address = System.Text.Json.JsonEncodedText.Encode(url, System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping);
        var body = $$"""{"jti":"{{id}}","htm":"{{method}}","htu":"{{address}}","iat":{{now.ToUnixTimeSeconds()}}{{ath}}}""";
        var text = $"{Base64Url.Write(Encoding.UTF8.GetBytes(head))}.{Base64Url.Write(Encoding.UTF8.GetBytes(body))}";
        return $"{text}.{Base64Url.Write(key.Sign(Encoding.ASCII.GetBytes(text)))}";
    }

    private static string Jwk(IRequestKey key) =>
        $$"""{"crv":"P-256","kty":"EC","x":"{{Base64Url.Write(key.Public.X)}}","y":"{{Base64Url.Write(key.Public.Y)}}"}""";
}
