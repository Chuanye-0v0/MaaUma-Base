using System.IO;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

/// <summary>Read named children only from JSON objects. Missing and explicit null values both return null.</summary>
internal static class JTokenSafeExtensions
{
    public static JToken? Val(this JToken? token, string? key) =>
        token is JObject obj && key is not null && obj[key] is { Type: not JTokenType.Null } child ? child : null;

    public static JObject? Obj(this JToken? token, string? key) => token.Val(key) as JObject;
    public static JArray? Arr(this JToken? token, string? key) => token.Val(key) as JArray;
    public static string? Str(this JToken? token, string? key) => (string?)(token.Val(key) as JValue);

    public static bool? Bool(this JToken? token, string? key) => token.Val(key) switch
    {
        JValue { Type: JTokenType.Boolean or JTokenType.Integer or JTokenType.Float } value => (bool?)value,
        JValue { Value: string text } when bool.TryParse(text, out var value) => value,
        _ => null
    };

    // Editing a required container must fail before writing back an incomplete document.
    public static JObject RequireObj(this JToken? token, string? key) =>
        token.Obj(key) ?? throw new InvalidDataException($"缺少有效的 JSON 对象 {key}。");

    public static JArray RequireArr(this JToken? token, string? key) =>
        token.Arr(key) ?? throw new InvalidDataException($"缺少有效的 JSON 数组 {key}。");
}
