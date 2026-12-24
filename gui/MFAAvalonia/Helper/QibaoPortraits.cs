using System;
using System.Collections.Concurrent;
using System.IO;
using Avalonia.Controls;
using Avalonia.Media.Imaging;
using Avalonia.Platform;

namespace MFAAvalonia.Helper;

/// <summary>Static poses from the desktop companion. One decoded source per used expression.</summary>
internal static class QibaoPortraits
{
    private static readonly ConcurrentDictionary<string,Bitmap> Poses = new(StringComparer.Ordinal);
    private static readonly Lazy<WindowIcon> PromptIcon = new(() =>
    {
        using var source = new MemoryStream(UmaIconRendering.WindowIconBytes(Get("idle")));
        return new WindowIcon(source);
    });

    internal static WindowIcon WindowIcon => PromptIcon.Value;

    internal static Bitmap Get(string expression) => Poses.GetOrAdd(expression, id =>
    {
        var uri = new Uri($"avares://MFAAvalonia.Core/Assets/Qibao/{id}.png");
        if(!AssetLoader.Exists(uri))return IconHelper.Icon;
        using var stream=AssetLoader.Open(uri);
        return new Bitmap(stream);
    });
}
