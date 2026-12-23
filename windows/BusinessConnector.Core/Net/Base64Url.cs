namespace BusinessConnector.Core.Net;

public static class Base64Url
{
    public static string Write(ReadOnlySpan<byte> value) => System.Buffers.Text.Base64Url.EncodeToString(value);

    public static byte[] Read(string text) => System.Buffers.Text.Base64Url.DecodeFromChars(text);
}
