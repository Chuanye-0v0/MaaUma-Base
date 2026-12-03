using MaaFramework.Binding;
using MaaFramework.Binding.Buffers;
using MaaFramework.Binding.Notification;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;
using System;
using System.Threading.Tasks;
using Bitmap = Avalonia.Media.Imaging.Bitmap;
using Brushes = Avalonia.Media.Brushes;
using MaaTasker = MaaFramework.Binding.MaaTasker;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class MaaProcessor
{
    #region MaaTasker初始化

// public void HandleControllerCallBack(object? sender, MaaCallbackEventArgs args)
// {
//     var message = args.Message;
//     if (message == MaaMsg.Controller.Action.Failed)
//     {
//         HandleScreencapFailure(true);
//     }
// }

    public void HandleCallBack(object? sender, MaaCallbackEventArgs args)
    {
        if (OperatingSystem.IsAndroid())
        {
            // MaaFramework invokes callbacks synchronously while some native action
            // locks are still held. Keep the Android native callback boundary free of
            // UI, telemetry, and reverse Tasker calls; otherwise Action.Starting can
            // deadlock the task thread and eventually ANR the Avalonia main thread.
            // MaaCallbackEventArgs owns managed strings, so copying it is sufficient.
            var copiedArgs = new MaaCallbackEventArgs(args.Message, args.Details, args.HandleType);
            var copiedSender = sender is MaaTasker ? sender : MaaTasker;
            _ = Task.Run(() =>
            {
                try
                {
                    HandleCallBackCore(copiedSender, copiedArgs);
                }
                catch (Exception ex)
                {
                    LoggerHelper.Warning($"处理 Android MaaFramework 回调时发生错误：{ex.Message}");
                }
            });
            return;
        }

        HandleCallBackCore(sender, args);
    }

    private void HandleCallBackCore(object? sender, MaaCallbackEventArgs args)
    {
        JObject jObject;
        try
        {
            jObject = JObject.Parse(args.Details);
        }
        catch
        {
            jObject = new JObject();
        }

        var callbackName = jObject["name"]?.ToString() ?? string.Empty;
        var shouldTraceNodeEvent = ShouldTraceNodeEvent(jObject, args.Message);
        if (CancellationTokenSource?.IsCancellationRequested != true
            && (shouldTraceNodeEvent || args.Message.Equals("Node.PipelineNode.Starting", StringComparison.Ordinal)))
        {
            TelemetryService.RecordNodeEvent(InstanceId, args.Message, args.Details, shouldTraceNodeEvent);
        }

        var showHitDraw = Instances.GameSettingsUserControlModel.ShowHitDraw;
        var hasFocus = jObject["focus"] is
            { Type: not JTokenType.Null and not JTokenType.Undefined };
        MaaTasker? tasker = sender as MaaTasker;
        if ((showHitDraw || hasFocus) && tasker == null)
        {
            // MaaContext.Tasker is a native reverse lookup. During Action.Starting,
            // MaaFramework still owns the action lock, so performing that lookup from
            // its callback re-enters the tasker and deadlocks before the controller
            // receives StartApp/touch calls. The processor already owns the exact
            // tasker for this run; use that managed reference instead.
            tasker = MaaTasker;
        }

        if (tasker != null && showHitDraw)
        {
            var name = jObject["name"]?.ToString() ?? string.Empty;
            if (args.Message.StartsWith(MaaMsg.Node.Recognition.Succeeded) || args.Message.StartsWith(MaaMsg.Node.Action.Succeeded))
            {
                if (jObject["reco_id"] != null)
                {
                    var recoId = Convert.ToInt64(jObject["reco_id"]?.ToString() ?? string.Empty);
                    if (recoId > 0)
                    {
                        Bitmap? bitmapToSet = null;
                        global::Avalonia.Rect? drawRect = null;
                        try
                        {
                            //使用 using 确保资源正确释放
                            using var rect = new MaaRectBuffer();
                            var imageBuffer = new MaaImageBuffer();
                            using var imageListBuffer = new MaaImageListBuffer();
                            tasker.GetRecognitionDetail(recoId, out string node,
                                out var algorithm,
                                out var hit,
                                rect,
                                out var detailJson,
                                imageBuffer, imageListBuffer);
                            var bitmap = imageBuffer.ToBitmap();
                            if (bitmap != null)
                            {
                                if (hit)
                                {
                                    drawRect = new global::Avalonia.Rect(rect.X, rect.Y, rect.Width, rect.Height);
                                }
                                bitmapToSet = bitmap;
                            }
                        }
                        catch (Exception ex)
                        {
                            LoggerHelper.Warning($"处理回调识别信息时发生错误：{ex.Message}");
                            bitmapToSet?.Dispose();
                            bitmapToSet = null;
                        }


                        if (bitmapToSet != null)
                        {
                            var finalBitmap = bitmapToSet;
                            var finalDrawRect = drawRect;
                            DispatcherHelper.PostOnMainThread(() =>
                            {
                                if (MaaProcessorManager.Instance.Current == this)
                                {
                                    var imageToSet = finalBitmap;
                                    if (finalDrawRect.HasValue)
                                    {
                                        var newBitmap = finalBitmap.DrawRectangle(finalDrawRect.Value, Brushes.LightGreen, 1.5f);
                                        // 如果 DrawRectangle 返回了新的 Bitmap，释放原始的
                                        if (!ReferenceEquals(newBitmap, finalBitmap))
                                        {
                                            finalBitmap.Dispose();
                                        }
                                        imageToSet = newBitmap;
                                    }

                                    // 释放旧的截图
                                    var oldImage = Instances.ScreenshotViewModel.ScreenshotImage;
                                    Instances.ScreenshotViewModel.ScreenshotImage = imageToSet;
                                    Instances.ScreenshotViewModel.TaskName = name;
                                    oldImage?.Dispose();
                                }
                                else
                                {
                                    finalBitmap.Dispose();
                                }
                            });
                        }
                    }
                }

                if (jObject["action_id"] != null)
                {
                    var actionId = Convert.ToInt64(jObject["action_id"]?.ToString() ?? string.Empty);
                    if (actionId > 0)
                    {
                        Bitmap? bitmapToSet = null;
                        global::Avalonia.Rect? drawRect = null;
                        try
                        {
                            // 使用 using 确保资源正确释放
                            using var rect = new MaaRectBuffer();
                            using var imageBuffer = new MaaImageBuffer();
                            tasker.GetCachedImage(imageBuffer);
                            var bitmap = imageBuffer.ToBitmap();
                            tasker.GetActionDetail(actionId, out _, out _, rect, out var isSucceeded, out _);
                            if (bitmap != null)
                            {
                                if (isSucceeded)
                                {
                                    drawRect = new global::Avalonia.Rect(rect.X, rect.Y, rect.Width, rect.Height);
                                }
                                bitmapToSet = bitmap;
                            }
                        }
                        catch (Exception ex)
                        {
                            LoggerHelper.Warning($"处理回调动作信息时发生错误：{ex.Message}");
                            bitmapToSet?.Dispose();
                            bitmapToSet = null;
                        }


                        if (bitmapToSet != null)
                        {
                            var finalBitmap = bitmapToSet;
                            var finalDrawRect = drawRect;
                            DispatcherHelper.PostOnMainThread(() =>
                            {
                                if (MaaProcessorManager.Instance.Current == this)
                                {
                                    var imageToSet = finalBitmap;
                                    if (finalDrawRect.HasValue)
                                    {
                                        var newBitmap = finalBitmap.DrawRectangle(finalDrawRect.Value, Brushes.LightGreen, 1.5f);
                                        // 如果 DrawRectangle 返回了新的 Bitmap，释放原始的
                                        if (!ReferenceEquals(newBitmap, finalBitmap))
                                        {
                                            finalBitmap.Dispose();
                                        }
                                        imageToSet = newBitmap;
                                    }

                                    // 释放旧的截图
                                    var oldImage = Instances.ScreenshotViewModel.ScreenshotImage;
                                    Instances.ScreenshotViewModel.ScreenshotImage = imageToSet;
                                    Instances.ScreenshotViewModel.TaskName = name;
                                    oldImage?.Dispose();
                                }
                                else
                                {
                                    finalBitmap.Dispose();
                                }
                            });
                        }
                    }
                }
            }
        }

        // MaaFramework includes `focus: null` in ordinary node callbacks. Treating
        // the mere presence of that field as an active focus makes Action.Starting
        // call back into GetCachedImage while the native action lock is held. The
        // Android tasker then deadlocks before StartApp reaches the controller.
        if (hasFocus)
        {
            _focusHandler ??= new FocusHandler(AutoInitDictionary, ViewModel!);
            _focusHandler.UpdateDictionary(AutoInitDictionary);

            // 获取当前截图用于新协议 {image} 占位符替换
            // 优先通过 GetRecognitionDetail 获取识别结果图片，失败后 fallback 到 GetCachedImage
            MaaImageBuffer? focusImageBuffer = null;
            if (tasker != null)
            {
                try
                {
                    // 先尝试通过 reco_id 获取识别结果图片
                    var recoIdToken = jObject["reco_id"];
                    if (recoIdToken != null)
                    {
                        var recoId = Convert.ToInt64(recoIdToken.ToString());
                        if (recoId > 0)
                        {
                            try
                            {
                                focusImageBuffer = new MaaImageBuffer();
                                using var imageListBuffer = new MaaImageListBuffer();
                                using var rect = new MaaRectBuffer();
                                var recoSuccess = tasker.GetRecognitionDetail(recoId, out _, out _, out _, rect, out _, focusImageBuffer, imageListBuffer);
                                if (!recoSuccess || focusImageBuffer.IsInvalid || focusImageBuffer.IsEmpty)
                                {
                                    focusImageBuffer.Dispose();
                                    focusImageBuffer = null;
                                }
                            }
                            catch (Exception ex)
                            {
                                LoggerHelper.Warning($"处理回调焦点识别详情时发生错误：{ex.Message}");
                                focusImageBuffer?.Dispose();
                                focusImageBuffer = null;
                            }
                        }
                    }

                    // fallback: 如果识别结果图片获取失败，使用 GetCachedImage
                    if (focusImageBuffer == null)
                    {
                        focusImageBuffer = new MaaImageBuffer();
                        if (!tasker.GetCachedImage(focusImageBuffer))
                        {
                            focusImageBuffer.Dispose();
                            focusImageBuffer = null;
                        }
                    }
                }
                catch (Exception ex)
                {
                    LoggerHelper.Warning($"处理回调焦点图像时发生错误：{ex.Message}");
                    focusImageBuffer?.Dispose();
                    focusImageBuffer = null;
                }
            }

            try
            {
                _focusHandler.DisplayFocus(jObject, args.Message, args.Details, focusImageBuffer);
            }
            finally
            {
                focusImageBuffer?.Dispose();
            }
        }
    }

    private static bool ShouldTraceNodeEvent(JObject details, string message)
    {
        var defaultValue = message.Equals("Node.PipelineNode.Failed", StringComparison.Ordinal);
        if (details["focus"] is not JObject focus
            || !focus.TryGetValue(message, StringComparison.Ordinal, out var template)
            || template is not JObject templateObject)
            return defaultValue;

        return templateObject["trace"]?.Value<bool?>() ?? defaultValue;
    }

    private void ResetActionFailedCount()
    {
        _screencapFailedCount = 0;
    }

    public void ResetScreencapFailureLogFlags()
    {
        lock (_screencapLogLock)
        {
            _screencapAbortLogPending = false;
            _screencapDisconnectedLogPending = false;
        }
    }

    public bool TryConsumeScreencapFailureLog(out bool shouldAbort, out bool shouldDisconnected)
    {
        lock (_screencapLogLock)
        {
            shouldAbort = _screencapAbortLogPending;
            shouldDisconnected = _screencapDisconnectedLogPending;
            _screencapAbortLogPending = false;
            _screencapDisconnectedLogPending = false;
            return shouldAbort || shouldDisconnected;
        }
    }

    public bool HandleScreencapStatus(MaaJobStatus status)
    {
        if (status == MaaJobStatus.Invalid || status == MaaJobStatus.Failed)
        {
            ++_screencapFailedCount;
        }

        if (status == MaaJobStatus.Succeeded)
        {
            _screencapFailedCount = 0;
        }

        return _screencapFailedCount >= ActionFailedLimit;
    }

    #endregion
}
