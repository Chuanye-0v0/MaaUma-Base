using Avalonia.Controls;
using MaaFramework.Binding;
using MaaFramework.Binding.Custom;
using MFAAvalonia.Configuration;
using MFAAvalonia.Helper;
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using Brushes = Avalonia.Media.Brushes;
using MaaController = MaaFramework.Binding.MaaController;
using MaaResource = MaaFramework.Binding.MaaResource;
using MaaTasker = MaaFramework.Binding.MaaTasker;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class MaaProcessor
{
    #region 属性

    public MaaTasker? GetTasker(CancellationToken token = default)
    {
        var task = GetTaskerAsync(token);
        task.Wait(token);
        return task.Result;
    }

    private bool HasReusableMainTasker()
    {
        var tasker = MaaTasker;
        if (tasker == null)
            return false;

        try
        {
            var controller = tasker.Controller;
            if (controller == null)
                return false;

            if (tasker.IsRunning || tasker.IsStopping)
                return true;

            return controller.IsConnected;
        }
        catch (ObjectDisposedException)
        {
            return false;
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"检查主任务执行器状态失败：{ex.Message}");
            return false;
        }
    }

    public async Task<MaaTasker?> GetTaskerAsync(CancellationToken token = default)
    {
        if (MaaTasker != null && !HasReusableMainTasker())
        {
            LoggerHelper.Warning("检测到主任务执行器已断连或不可用，准备重新初始化。");
            SetTasker();
        }

        if (MaaTasker == null)
        {
            var initializedTasker = (await InitializeMaaTasker(token)).Item1;
            if (initializedTasker != null)
            {
                MaaTasker = initializedTasker;
                // Ensure screenshot tasker is recreated from this processor's latest connection context.
                DetachScreenshotTasker();
                ResetScreencapFailureLogFlags();
                await PrewarmScreenshotTaskerAsync(token);
            }
        }
        return MaaTasker;
    }

    public async Task<(MaaTasker?, bool, bool)> GetTaskerAndBoolAsync(CancellationToken token = default)
    {
        if (MaaTasker != null && !HasReusableMainTasker())
        {
            LoggerHelper.Warning("检测到主任务执行器已断连或不可用，连接前将重新创建。");
            SetTasker();
        }

        var tuple = MaaTasker != null ? (MaaTasker, false, true) : await InitializeMaaTasker(token);
        if (MaaTasker == null && tuple.Item1 != null)
        {
            MaaTasker = tuple.Item1;
            // Ensure screenshot tasker is recreated from this processor's latest connection context.
            DetachScreenshotTasker();
            ResetScreencapFailureLogFlags();
            await PrewarmScreenshotTaskerAsync(token);
        }
        return (MaaTasker, tuple.Item2, tuple.Item3);
    }

    #endregion

    #region MaaTasker初始化

    async private Task<(MaaTasker?, bool, bool)> InitializeMaaTasker(CancellationToken token) // 添加 async 和 token
    {
        var InvalidResource = false;
        var ShouldRetry = true;
        AutoInitDictionary.Clear();
        LoggerHelper.Info(LangKeys.LoadingResources.ToLocalization());

        if (Design.IsDesignMode)
        {
            return (null, false, false);
        }
        try
        {
            _dailyAttempt?.At("pretask_failed");
            var preTaskExecuted = await RunPreTasksAsync(token);
            if (preTaskExecuted && ViewModel?.CurrentController != MaaControllerTypes.PlayCover && ViewModel?.CurrentDevice == null)
            {
                await Task.Run(() => ViewModel.AutoDetectDevice(token, showToast: false), token);
            }
        }
        catch (OperationCanceledException) { throw; }
        catch (Exception ex)
        {
            _dailyAttempt?.At("pretask_failed", ex);
            LoggerHelper.Error("执行 PI pretask 失败", ex);
            AddLog($"pretask failed: {ex.Message}", Brushes.OrangeRed, changeColor: false);
            return (null, true, false);
        }
        MaaResource maaResource = null;
        try
        {
            _dailyAttempt?.At("resource_load_failed");
            var currentResource = ViewModel?.CurrentResources
                .FirstOrDefault(c => c.Name == ViewModel?.CurrentResource);
            // 优先使用 ResolvedPath（运行时路径），如果没有则使用 Path
            var resources = currentResource?.ResolvedPath ?? currentResource?.Path ?? [];
            resources = resources.Select(Path.GetFullPath).ToList();

            // PI v2.6.0 要求 hash 只基于 resource.path，必须在 attach_resource_path 之前校验。
            if (!string.IsNullOrWhiteSpace(currentResource?.Hash))
            {
                using var hashResource = new MaaResource(resources);
                var actualHash = hashResource.Hash;
                if (!string.Equals(actualHash, currentResource.Hash, StringComparison.OrdinalIgnoreCase))
                {
                    var message = $"资源完整性校验不匹配：expected={currentResource.Hash}, actual={actualHash}";
                    LoggerHelper.Warning(message);
                    AddLog(message, Brushes.OrangeRed, changeColor: false);
                    ToastHelper.Warn(message);
                }
            }

            var controllerType = ViewModel?.CurrentController ?? MaaControllerTypes.Adb;
            var controllerName = controllerType.ToJsonKey();
            var controllerConfig = Interface?.Controller?.FirstOrDefault(c =>
                c.Type != null && c.Type.Equals(controllerName, StringComparison.OrdinalIgnoreCase));

            if (controllerConfig?.AttachResourcePath != null)
            {
                var attachedPaths = MaaInterface.ReplacePlaceholder(controllerConfig.AttachResourcePath, AppPaths.DataRoot);
                if (attachedPaths != null)
                {
                    resources.AddRange(attachedPaths.Select(Path.GetFullPath));
                }
            }

            LoggerHelper.Info($"资源路径：{string.Join(",", resources)}");


            maaResource = await TaskManager.RunTaskAsync(() =>
            {
                token.ThrowIfCancellationRequested();
                return new MaaResource(resources);
            }, token: token, name: "资源检测", catchException: true, shouldLog: false, handleError: exception =>
            {
                HandleInitializationError(exception, LangKeys.LoadResourcesFailed.ToLocalization(), LangKeys.LoadResourcesFailedDetail.ToLocalization());
                AddLog(LangKeys.LoadResourcesFailed.ToLocalization(), Brushes.OrangeRed, changeColor: false);
                InvalidResource = true;
                throw exception;
            });

            Instances.PerformanceUserControlModel.ChangeGpuOption(maaResource, Instances.PerformanceUserControlModel.GpuOption);

            LoggerHelper.Info(
                $"GPU acceleration: {(Instances.PerformanceUserControlModel.GpuOption.IsDirectML ? Instances.PerformanceUserControlModel.GpuOption.Adapter.AdapterName : Instances.PerformanceUserControlModel.GpuOption.Device.ToString())}{(Instances.PerformanceUserControlModel.GpuOption.IsDirectML ? $",Adapter Id: {Instances.PerformanceUserControlModel.GpuOption.Adapter.AdapterId}" : "")}");

        }
        catch (OperationCanceledException)
        {
            ShouldRetry = false;
            LoggerHelper.Warning("资源加载已取消。");
            return (null, InvalidResource, ShouldRetry);
        }
        catch (MaaJobStatusException ex)
        {
            ShouldRetry = false;
            TelemetryService.RecordTaskFailure(InstanceId, "resource_initialization_failed", "resource_load", ex);
            return (null, InvalidResource, ShouldRetry);
        }
        catch (Exception e)
        {
            ShouldRetry = false;
            LoggerHelper.Error("资源初始化失败", e);
            TelemetryService.RecordTaskFailure(InstanceId, "resource_initialization_failed", "resource_load", e);
            return (null, InvalidResource, ShouldRetry);
        }

        // 初始化控制器部分同理
        MaaController controller = null;
        try
        {
            _dailyAttempt?.At("controller_init_failed");
            controller = await TaskManager.RunTaskAsync(() =>
            {
                token.ThrowIfCancellationRequested();
                return InitializeController(ViewModel?.CurrentController ?? MaaControllerTypes.Adb, logConfig: true);
            }, token: token, name: "控制器检测", catchException: true, shouldLog: false, handleError: exception => HandleInitializationError(exception,
                LangKeys.ConnectingEmulatorOrWindow.ToLocalization()
                    .FormatWith((ViewModel?.CurrentController ?? MaaControllerTypes.Adb) == MaaControllerTypes.Adb
                        ? LangKeys.Emulator.ToLocalization()
                        : LangKeys.Window.ToLocalization()), true,
                LangKeys.InitControllerFailed.ToLocalization(),
                showToast: !_suppressConnectionAttemptErrorToast));

            if (controller == null)
            {
                LoggerHelper.Warning("控制器初始化结果为空，已中止本次连接尝试。");
                TelemetryService.RecordTaskFailure(InstanceId, "controller_initialization_failed", "controller", "null_result");
                return (null, InvalidResource, ShouldRetry);
            }

            var displayShortSide = Interface?.Controller?.Find(c => c.Type != null && c.Type.Equals(ViewModel?.CurrentController.ToJsonKey(), StringComparison.OrdinalIgnoreCase))?.DisplayShortSide;

            var displayLongSide = Interface?.Controller?.Find(c => c.Type != null && c.Type.Equals(ViewModel?.CurrentController.ToJsonKey(), StringComparison.OrdinalIgnoreCase))?.DisplayLongSide;
            var displayRaw = Interface?.Controller?.Find(c => c.Type != null && c.Type.Equals(ViewModel?.CurrentController.ToJsonKey(), StringComparison.OrdinalIgnoreCase))?.DisplayRaw;
            if (displayLongSide != null && displayShortSide == null && displayRaw == null)
                controller.SetOption_ScreenshotTargetLongSide(Convert.ToInt32(displayLongSide.Value));
            if (displayShortSide != null && displayLongSide == null && displayRaw == null)
                controller.SetOption_ScreenshotTargetShortSide(Convert.ToInt32(displayShortSide.Value));
            if (displayRaw != null && displayShortSide == null && displayLongSide == null)
                controller.SetOption_ScreenshotUseRawSize(displayRaw.Value);
        }
        catch (OperationCanceledException)
        {
            LoggerHelper.Warning("控制器初始化已取消。");
            return (null, InvalidResource, ShouldRetry);
        }
        catch (MaaException ex)
        {
            TelemetryService.RecordTaskFailure(InstanceId, "controller_initialization_failed", "controller", ex);
            return (null, InvalidResource, ShouldRetry); // 控制器异常可以重试
        }
        catch (Exception e)
        {
            LoggerHelper.Error("控制器初始化失败", e);
            TelemetryService.RecordTaskFailure(InstanceId, "controller_initialization_failed", "controller", e);
            return (null, InvalidResource, ShouldRetry); // 控制器错误可以重试
        }

        try
        {
            token.ThrowIfCancellationRequested();


            var tasker = new MaaTasker
            {
                Controller = controller,
                Resource = maaResource,
                Toolkit = Toolkit,
                Global = Global,
                DisposeOptions = DisposeOptions.All,
            };

            // 尝试连接控制器，验证连接是否成功
            // 这对于 Win32 控制器特别重要，因为当 HWnd 为 IntPtr.Zero 时，
            // MaaWin32Controller 创建成功但LinkStart 会失败
            MaaJobStatus? linkStatus;
            try
            {
                _dailyAttempt?.At("controller_link_failed");
                linkStatus = tasker.Controller?.LinkStart().Wait();
            }
            catch (OperationCanceledException)
            {
                throw;
            }
            catch (Exception ex)
            {
                TelemetryService.RecordTaskFailure(InstanceId, "controller_link_start_failed", "controller", ex);
                throw;
            }
            if (linkStatus != MaaJobStatus.Succeeded)
            {
                LoggerHelper.Warning($"控制器 LinkStart 失败：状态={linkStatus}");
                tasker.Dispose();
                TelemetryService.RecordTaskFailure(InstanceId, "controller_link_start_failed", "controller", linkStatus.ToString());
                return (null, InvalidResource, ShouldRetry);
            }

            tasker.Releasing += (_, _) =>
            {
                tasker.Callback -= HandleCallBack;
            };

            try
            {
                var tempMFADir = AppPaths.TempMfaDirectory;
                if (Directory.Exists(tempMFADir))
                    Directory.Delete(tempMFADir, true);

                var tempMaaDir = AppPaths.TempMaaFwDirectory;
                if (Directory.Exists(tempMaaDir))
                    Directory.Delete(tempMaaDir, true);

                var tempResDir = AppPaths.TempResourceDirectory;
                if (Directory.Exists(tempResDir))
                    Directory.Delete(tempResDir, true);
            }
            catch (Exception e)
            {
                LoggerHelper.Error($"清理临时目录失败：reason={e.Message}", e);
            }

            // 获取代理配置并启动 Agent（支持多 Agent）
            var agentConfigs = Interface?.Agent;
            if (AgentHelper.HasAgentConfigs(agentConfigs) && !_agentStarted)
            {
                try
                {
                    AgentHelper.KillAllAgents(_agentContexts);
                    _dailyAttempt?.At("agent_start_failed");
                    _agentContexts = await AgentHelper.StartAgentsAsync(tasker, agentConfigs!, InstanceConfiguration, this, token);
                    if (_agentContexts.Count == 0 && agentConfigs!.Any(a => a.ChildExec != null))
                    {
                        // A configured Agent that produces no context is a failure even without an exception.
                        ShouldRetry = false;
                        TelemetryService.RecordTaskFailure(InstanceId, "agent_start_failed", "agent", "no_agent_context");
                        return (null, InvalidResource, ShouldRetry);
                    }
                    _agentStarted = true;
                }
                catch (OperationCanceledException)
                {
                    LoggerHelper.Info("用户已取消 Agent 初始化。");
                    AgentHelper.KillAllAgents(_agentContexts);
                    throw;
                }
                catch (Exception ex)
                {
                    AddLogByKey(LangKeys.AgentStartFailed, Brushes.OrangeRed, changeColor: false);
                    _dailyAttempt?.At("agent_start_failed", ex);
                    LoggerHelper.Error($"启动 Agent 失败：reason={ex.Message}", ex);
                    var isNullReference = ex is NullReferenceException
                        || ex.Message.Contains("Object reference not set to an instance of an object.", StringComparison.OrdinalIgnoreCase);
                    if (isNullReference)
                        ToastHelper.Error(LangKeys.AgentStartFailed.ToLocalization());
                    else
                        ToastHelper.Error(LangKeys.AgentStartFailed.ToLocalization(), ex.Message);
                    AgentHelper.KillAllAgents(_agentContexts);
                    ShouldRetry = false;
                    TelemetryService.RecordTaskFailure(InstanceId, "agent_start_failed", "agent", ex);
                    return (null, InvalidResource, ShouldRetry);
                }
            }
            _dailyAttempt?.At("queue_execution_failed");
            RegisterCustomRecognitionsAndActions(tasker);
            ViewModel?.SetConnected(true);
            //  tasker.Utility.SetOption_Recording(ConfigurationManager.Maa.GetValue(ConfigurationKeys.Recording, false));
            tasker.Global.SetOption_SaveDraw(ConfigurationManager.Maa.GetValue(ConfigurationKeys.SaveDraw, false));
            tasker.Global.SetOption(GlobalOption.SaveOnError, ConfigurationManager.Maa.GetValue(ConfigurationKeys.SaveOnError, true));
            tasker.Global.SetOption_DebugMode(ConfigurationManager.Maa.GetValue(ConfigurationKeys.ShowHitDraw, false));
            ApplyNativeScreenshotArchivePolicy(tasker.Global);
            LoggerHelper.Info("MaaFW 调试模式：" + ConfigurationManager.Maa.GetValue(ConfigurationKeys.ShowHitDraw, false));
            // The Android native task runner invokes node callbacks while its action
            // lock is held. Crossing that callback into Mono can suspend the Avalonia
            // process before StartApp/touch reaches the controller, even when the
            // managed handler immediately queues its work. Android gets task state
            // from the queued MaaJob and video from the Shizuku display backend, so it
            // must not subscribe to this synchronous native callback stream.
            if (!OperatingSystem.IsAndroid())
                tasker.Callback += HandleCallBack;
            ResetScreencapFailureLogFlags();
            return (tasker, InvalidResource, ShouldRetry);
        }
        catch (OperationCanceledException)
        {
            LoggerHelper.Warning("任务执行器初始化已取消。");
            return (null, InvalidResource, ShouldRetry);
        }
        catch (MaaException ex)
        {
            TelemetryService.RecordTaskFailure(InstanceId, "tasker_initialization_failed", "tasker", ex);
            return (null, InvalidResource, ShouldRetry);
        }
        catch (Exception e)
        {
            LoggerHelper.Error("任务执行器初始化失败", e);
            TelemetryService.RecordTaskFailure(InstanceId, "tasker_initialization_failed", "tasker", e);
            return (null, InvalidResource, ShouldRetry);
        }

    }

    private void HandleInitializationError(Exception e,
        string message,
        bool hasWarning = false,
        string waringMessage = "",
        bool showToast = true)
    {
        if (showToast)
            ToastHelper.Error(message);
        if (hasWarning)
            LoggerHelper.Warning(waringMessage);
        LoggerHelper.Error($"初始化控制器失败：message={message}, reason={e.Message}", e);
    }

    private void HandleInitializationError(Exception e,
        string title,
        string message,
        bool hasWarning = false,
        string waringMessage = "",
        bool showToast = true)
    {
        if (showToast)
            ToastHelper.Error(title, message);
        if (hasWarning)
            LoggerHelper.Warning(waringMessage);
        LoggerHelper.Error($"初始化控制器失败：title={title}, message={message}, reason={e.Message}", e);
    }

    #endregion

    #region 自定义识别和动作注册

    /// <summary>
    /// 注册自定义识别器和动作
    /// </summary>
    /// <param name="tasker">MaaTasker 实例</param>
    private void RegisterCustomRecognitionsAndActions(MaaTasker tasker)
    {
        if (Interface == null) return;

        try
        {
            // 注册内置特殊任务 Action
            tasker.Resource.Register(new Custom.CountdownAction());
            tasker.Resource.Register(new Custom.TimedWaitAction());
            tasker.Resource.Register(new Custom.SystemNotificationAction());
            tasker.Resource.Register(new Custom.CustomProgramAction());
            tasker.Resource.Register(new Custom.KillProcessAction());
            tasker.Resource.Register(new Custom.ComputerOperationAction());
            tasker.Resource.Register(new Custom.WebhookAction());
            tasker.Resource.Register(new Custom.HeiLiuAction((content, color) => AddLog(content, color)));
            tasker.Resource.Register(new Custom.SwitchInstanceAction(this));
            LoggerHelper.Info("已注册内置特殊任务动作。");

            // 获取当前资源的自定义目录
            var currentResource = ViewModel?.CurrentResources
                .FirstOrDefault(c => c.Name == ViewModel?.CurrentResource);
            var originalPaths = currentResource?.ResolvedPath ?? currentResource?.Path;

            if (originalPaths == null || originalPaths.Count == 0)
            {
                LoggerHelper.Info("未找到资源路径，跳过自定义类加载。");
                return;
            }

            // 创建副本，避免修改原始列表
            var resourcePaths = new List<string>(originalPaths);
            // LoggerHelper.Info(LangKeys.RegisteringCustomRecognizer.ToLocalization());
            // LoggerHelper.Info(LangKeys.RegisteringCustomAction.ToLocalization());
            resourcePaths.Add(AppPaths.ResourceDirectory);
            // 遍历所有资源路径，查找 custom 目录
            foreach (var resourcePath in resourcePaths)
            {
                var customDir = Path.Combine(resourcePath, "custom");
                if (!Directory.Exists(customDir))
                {
                    LoggerHelper.Info($"未找到自定义目录：{customDir}");
                    continue;
                }

                var customClasses = CustomClassLoader.GetCustomClasses(customDir, new[]
                {
                    nameof(IMaaCustomRecognition),
                    nameof(IMaaCustomAction)
                });

                foreach (var customClass in customClasses)
                {
                    try
                    {
                        if (customClass.Value is IMaaCustomRecognition recognition)
                        {
                            tasker.Resource.Register(recognition);
                            LoggerHelper.Info($"已注册自定义识别器：{customClass.Name}");
                        }
                        else if (customClass.Value is IMaaCustomAction action)
                        {
                            tasker.Resource.Register(action);
                            LoggerHelper.Info($"已注册自定义动作：{customClass.Name}");
                        }
                    }
                    catch (Exception ex)
                    {
                        LoggerHelper.Error($"注册自定义类失败：{customClass.Name}，原因：{ex.Message}");
                    }
                }
            }
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"注册自定义识别器或动作时发生错误：{ex.Message}");
        }
    }

    #endregion
}
