using MFAAvalonia.Helper;
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;

namespace MFAAvalonia.Extensions.MaaFW;

public static partial class AgentHelper
{
    /// <summary>
    /// 停止所有 Agent 的输出流读取
    /// </summary>
    public static void StopAllReadStreams(List<AgentContext> contexts)
    {
        foreach (var ctx in contexts)
            StopReadStreams(ctx);
    }

    private static CancellationTokenSource ResetReadCancellation(AgentContext ctx)
    {
        lock (ctx.ReadLock)
        {
            ctx.ReadCancellationTokenSource?.Cancel();
            ctx.ReadCancellationTokenSource?.Dispose();
            ctx.ReadCancellationTokenSource = new CancellationTokenSource();
            return ctx.ReadCancellationTokenSource;
        }
    }

    private static void StopReadStreams(AgentContext ctx)
    {
        lock (ctx.ReadLock)
        {
            if (ctx.ReadCancellationTokenSource == null) return;
            ctx.ReadCancellationTokenSource.Cancel();
            ctx.ReadCancellationTokenSource.Dispose();
            ctx.ReadCancellationTokenSource = null;
        }
    }

    private static void HandleOutputLine(string? line, MaaProcessor processor, string streamKind)
    {
        if (string.IsNullOrEmpty(line)) return;

        var outData = line;
        try { outData = Regex.Replace(outData, @"\x1B\[[0-9;]*[a-zA-Z]", ""); }
        catch (RegexMatchTimeoutException ex)
        {
            LoggerHelper.Debug($"清理 Agent 输出中的控制字符超时，保留原文：{ex.Message}");
        }
        outData = DecodeUnicodeEscapes(outData);

        // Some Agent implementations prefix MFA's severity protocol with '*'
        // (for example "*info: message"). Accept that established form while
        // preserving the existing desktop-compatible "info: message" syntax.
        if (outData.StartsWith('*')
            && outData.Length > 1
            && MaaProcessor.CheckShouldLog(outData[1..]))
        {
            outData = outData[1..];
        }

        DispatcherHelper.PostOnMainThread(() =>
        {
            if (MaaProcessor.CheckShouldLog(outData))
                processor.AddLog(outData, (Avalonia.Media.IBrush?)null, useMarkdown: true);
            else
            {
                using var _ = PushAgentLogContext(processor, streamKind);
                LoggerHelper.Info(outData);
            }
        });
    }

    private static string DecodeProcessLine(byte[] buffer)
    {
        return TryDecode(Utf8Strict)
            ?? TryDecode(Gb18030Encoding.Value)
            ?? TryDecode(GbkEncoding.Value)
            ?? Big5Encoding.Value.GetString(buffer);

        string? TryDecode(Encoding encoding)
        {
            try
            {
                return encoding.GetString(buffer);
            }
            catch (DecoderFallbackException)
            {
                // The byte sequence is invalid for this encoding. Try the next one.
                return null;
            }
        }
    }

    private static string DecodeUnicodeEscapes(string text)
    {
        if (string.IsNullOrEmpty(text) || text.IndexOf(@"\u", StringComparison.OrdinalIgnoreCase) < 0)
            return text;

        try
        {
            var decoded = UnicodeSurrogatePairRegex.Replace(text, match =>
            {
                var high = Convert.ToInt32(match.Groups[1].Value, 16);
                var low = Convert.ToInt32(match.Groups[2].Value, 16);
                return char.ConvertFromUtf32(char.ConvertToUtf32((char)high, (char)low));
            });

            return UnicodeEscapeRegex.Replace(decoded, match =>
            {
                var codePoint = Convert.ToInt32(match.Groups[1].Value, 16);
                return ((char)codePoint).ToString();
            });
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"解码 Agent Unicode 转义失败：{ex.Message}");
            return text;
        }
    }

    internal static async Task ReadProcessStreamAsync(Stream stream, Action<string> onLine, CancellationToken token)
    {
        Encoding.RegisterProvider(CodePagesEncodingProvider.Instance);
        var readBuffer = new byte[4096];
        var lineBuffer = new List<byte>();

        while (!token.IsCancellationRequested)
        {
            int bytesRead;
            try { bytesRead = await stream.ReadAsync(readBuffer.AsMemory(0, readBuffer.Length), token); }
            catch (OperationCanceledException) { break; }
            if (bytesRead <= 0) break;

            for (int i = 0; i < bytesRead; i++)
            {
                var value = readBuffer[i];
                if (value == (byte)'\n')
                {
                    if (lineBuffer.Count > 0 && lineBuffer[^1] == (byte)'\r')
                        lineBuffer.RemoveAt(lineBuffer.Count - 1);
                    onLine(lineBuffer.Count > 0 ? DecodeProcessLine(lineBuffer.ToArray()) : string.Empty);
                    lineBuffer.Clear();
                }
                else
                {
                    lineBuffer.Add(value);
                }
            }
        }

        if (lineBuffer.Count > 0)
            onLine(DecodeProcessLine(lineBuffer.ToArray()));
    }
}
