using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Avalonia.Controls;
using Avalonia.Media;
using Avalonia.Media.Imaging;
using Avalonia.Platform;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

/// <summary>The desktop library and all assignment views use the same CN skill identity.</summary>
public static class SharedSkillAssets
{
    private static Stream Open(string file) => AssetLoader.Open(new Uri("avares://MFAAvalonia.Core/Assets/SkillLibrary/" + file));
    private static readonly Lazy<JArray> Rows = new(() =>
    {
        using var reader = new StreamReader(Open("catalog.json"));
        return JArray.Parse(reader.ReadToEnd());
    });
    public static JArray Catalog => Rows.Value;
    private static readonly Lazy<Dictionary<string, JObject>> Index = new(() =>
        Catalog.OfType<JObject>().ToDictionary(row => (string)row["i"]!, StringComparer.Ordinal));
    private static readonly Dictionary<string, Bitmap> Images = new(StringComparer.Ordinal);
    public static string Name(string id) => Index.Value.TryGetValue(id, out var row) ? (string)row["n"]! : id;
    public static Image Icon(string id, double size)
    {
        var image = new Image { Width = size, Height = size, Stretch = Stretch.Uniform, IsHitTestVisible = false };
        if (Index.Value.TryGetValue(id, out var row) && (string?)row["icon"] is string icon)
        {
            if (!Images.TryGetValue(icon, out var bitmap))
            {
                using var source = Open(icon + ".png");
                Images[icon] = bitmap = new Bitmap(source);
            }
            image.Source = bitmap;
        }
        return image;
    }
}
