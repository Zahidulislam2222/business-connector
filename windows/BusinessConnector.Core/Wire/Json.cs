using System.Text.Json;
using System.Text.Json.Nodes;

namespace BusinessConnector.Core.Wire;

/// <summary>How values are written on the wire and in the local copy. Unknown fields are ignored, as the contract asks.</summary>
public static class Json
{
    public static readonly JsonSerializerOptions Options = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
    };

    public static string Write<T>(T value) => JsonSerializer.Serialize(value, Options);

    public static T Read<T>(string text) =>
        JsonSerializer.Deserialize<T>(text, Options) ?? throw new JsonException("empty value");

    public static T Read<T>(JsonElement value) =>
        value.Deserialize<T>(Options) ?? throw new JsonException("empty value");

    public static JsonObject Object<T>(T value) =>
        JsonSerializer.SerializeToNode(value, Options) as JsonObject ?? throw new JsonException("not an object");
}
