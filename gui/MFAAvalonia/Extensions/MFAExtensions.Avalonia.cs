using Avalonia;
using Avalonia.Input;
using Avalonia.Media;
using Avalonia.Media.Imaging;
using MaaFramework.Binding.Buffers;
using MFAAvalonia.Helper;
using SukiUI;
using System;
using System.IO;
using System.Linq;
using Bitmap = Avalonia.Media.Imaging.Bitmap;

namespace MFAAvalonia.Extensions;

public static partial class MFAExtensions
{
    public static Bitmap? ToBitmap(this MaaImageBuffer buffer)
    {
        if (buffer.IsInvalid || buffer.IsEmpty || !buffer.TryGetEncodedData(out Stream encodedDataStream)) return null;

        try
        {

            encodedDataStream.Seek(0, SeekOrigin.Begin);
            return new Bitmap(encodedDataStream);

        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"Bitmap 创建失败: {ex.Message}");
            // 确保异常情况下也释放 Stream
            encodedDataStream?.Dispose();
            return null;
        }
    }
    // public static System.Drawing.Bitmap? ToDrawingBitmap(this Bitmap? bitmap)
    // {
    //     if (bitmap == null)
    //         return null;
    //
    //     using var memory = new MemoryStream();
    //
    //     bitmap.Save(memory);
    //     memory.Position = 0;
    //
    //     return new System.Drawing.Bitmap(memory);
    // }
    public static Bitmap DrawRectangle(this Bitmap sourceBitmap, MaaRectBuffer rect, IBrush color, double thickness = 1.5)
    {
        return sourceBitmap.DrawRectangle(new Rect(rect.X, rect.Y, rect.Width, rect.Height), color, thickness);
    }

    public static Bitmap DrawRectangle(this Bitmap sourceBitmap, Rect rect, IBrush color, double thickness = 1.5)
    {
        if (sourceBitmap == null)
            throw new ArgumentNullException(nameof(sourceBitmap));

        var bitmapSize = sourceBitmap.Size;
        var pixelSize = sourceBitmap.PixelSize;
        var dpi = sourceBitmap.Dpi;

        var renderBitmap = new RenderTargetBitmap(pixelSize, dpi);

        try
        {
            // 使用 DrawingContext 绘制（同步执行，避免异步导致的资源释放问题）
            using var context = renderBitmap.CreateDrawingContext();

            // 1. 绘制原始图像作为背景
            context.DrawImage(sourceBitmap, new Rect(bitmapSize));

            // 2. 创建抗锯齿画笔
            var pen = new Avalonia.Media.Pen(color, thickness)
            {
                LineJoin = PenLineJoin.Round,
                LineCap = PenLineCap.Round
            };

            // 3. 绘制矩形边框
            context.DrawRectangle(pen, rect);
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"DrawRectangle 绘制失败: {ex.Message}");
        }

        return renderBitmap;
    }


    // public static Bitmap? ToAvaloniaBitmap(this System.Drawing.Bitmap? bitmap)
    // {
    //     if (bitmap == null)
    //         return null;
    //     var bitmapTmp = new System.Drawing.Bitmap(bitmap);
    //     var bd = bitmapTmp.LockBits(new Rectangle(0, 0, bitmapTmp.Width, bitmapTmp.Height), ImageLockMode.ReadWrite, PixelFormat.Format32bppArgb);
    //     var bitmap1 = new Bitmap(Avalonia.Platform.PixelFormat.Bgra8888, Avalonia.Platform.AlphaFormat.Premul,
    //         bd.Scan0,
    //         new Avalonia.PixelSize(bd.Width, bd.Height),
    //         new Avalonia.Vector(96, 96),
    //         bd.Stride);
    //     bitmapTmp.UnlockBits(bd);
    //     bitmapTmp.Dispose();
    //     return bitmap1;
    // }

    public static bool TryGetText(this IDataTransfer dataTransfer, out string? result)
    {
        result = null;
        var textFormat = DataFormat.Text;
        if (!dataTransfer.Formats.Contains(textFormat))
            return false;

        var rawData = dataTransfer.TryGetText();

        result = rawData;
        return true;
    }

    /// <summary>
    /// 专为 SukiUI 适配：精准查找 Light/Dark.axaml 中的主题资源
    /// </summary>
    public static T? FindSukiUiResource<T>(object resourceKey) where T : struct
    {

        // 1. 直接通过 SukiUI 提供的 GetInstance() 获取 SukiTheme 实例（最靠谱）
        var sukiTheme = SukiTheme.GetInstance();
        var currentThemeVariant = sukiTheme.ActiveBaseTheme; // 当前主题（Light/Dark）
        var sukiResources = sukiTheme.Resources; // SukiTheme 自身的资源字典（包含 ThemeDictionaries）

        return sukiResources.TryGetResource(resourceKey, currentThemeVariant, out var value) && value is T t ? t : null;
    }
}
