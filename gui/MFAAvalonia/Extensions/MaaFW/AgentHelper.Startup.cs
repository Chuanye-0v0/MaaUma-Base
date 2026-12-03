using MaaFramework.Binding;
using MFAAvalonia.Configuration;
using MFAAvalonia.Helper;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using MaaTasker = MaaFramework.Binding.MaaTasker;

namespace MFAAvalonia.Extensions.MaaFW;

public static partial class AgentHelper
{
    /// <summary>
    /// 启动单个 Agent
    /// </summary>
    private static async Task<AgentContext?> StartSingleAgentAsync(
        MaaTasker tasker,
        MaaInterface.MaaInterfaceAgent agentConfig,
        InstanceConfiguration instanceConfig,
        MaaProcessor processor,
        CancellationToken token)
    {
        var ctx = new AgentContext
        {
            Config = agentConfig
        };

        var chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789";
        var baseIdentifier = string.IsNullOrWhiteSpace(agentConfig.Identifier)
            ? new string(Enumerable.Repeat(chars, 8).Select(c => c[Random.Next(c.Length)]).ToArray())
            : agentConfig.Identifier;
        // Append instance ID to prevent socket name collision when multiple instances share the same config identifier.
        var identifier = string.IsNullOrWhiteSpace(agentConfig.Identifier)
            ? baseIdentifier
            : $"{baseIdentifier}_{processor.InstanceId}";
        LoggerHelper.Info($"Agent 标识符：{identifier}");

        ctx.Client = CreateAgentClient(tasker, instanceConfig, identifier, retryOnFirstArgumentException: false);

        var timeOut = agentConfig.Timeout ?? -1;
        if (timeOut > 0)
            ctx.Client.SetTimeout(TimeSpan.FromSeconds(timeOut));
        else if (OperatingSystem.IsAndroid())
            // This is only the observation interval for the p4a service's terminal
            // startup event, not the criterion for declaring startup failed.
            ctx.Client.SetTimeout(TimeSpan.FromSeconds(1));
        ctx.Client.Releasing += (_, _) =>
        {
            LoggerHelper.Info("Agent 进程已退出。");
            ctx.Client = null;
        };

        LoggerHelper.Info($"Agent 客户端哈希：{ctx.Client?.GetHashCode()}");

        if (!Directory.Exists(AppPaths.DataRoot))
            Directory.CreateDirectory(AppPaths.DataRoot);

        var program = MaaInterface.ReplacePlaceholder(agentConfig.ChildExec, AppPaths.DataRoot, true);
        if (IsPathLike(program))
            program = Path.GetFullPath(program, AppPaths.DataRoot);

        var rawArgs = agentConfig.ChildArgs ?? [];
        var platformArgs = MaaInterface.ReplacePlaceholder(rawArgs, AppPaths.DataRoot, true)
            .Select(arg =>
            {
                if (IsPathLike(arg))
                {
                    try { return Path.GetFullPath(arg, AppPaths.DataRoot); }
                    catch (Exception) { return arg; }
                }
                return arg;
            })
            .ToList();

        if (PlatformAgentFactory.Start != null)
        {
            return await StartPlatformAgentAsync(
                ctx,
                tasker,
                program,
                platformArgs,
                processor,
                token);
        }

        if (OperatingSystem.IsAndroid())
        {
            throw new PlatformNotSupportedException(
                "This Android APK does not contain a platform Agent runtime. "
                + "Build the resource APK with the python-for-android AAR enabled in workflows/install.yml.");
        }

        var replacedArgs = platformArgs.Select(ConvertPath).ToList();

        var executablePath = PathFinder.FindPath(program);

        if (!File.Exists(executablePath))
        {
            var errorMsg = LangKeys.AgentExecutableNotFound.ToLocalizationFormatted(false, executablePath);
            throw new FileNotFoundException(errorMsg, executablePath);
        }

        var isPythonProcess = IsPythonProcess(program, executablePath, replacedArgs);
        var shouldAddUnbufferedFlag = isPythonProcess
            && replacedArgs.Any(arg => arg.EndsWith(".py", StringComparison.OrdinalIgnoreCase))
            && !replacedArgs.Any(arg => string.Equals(arg, "-u", StringComparison.OrdinalIgnoreCase));

        var startInfo = new ProcessStartInfo
        {
            FileName = executablePath,
            WorkingDirectory = AppPaths.DataRoot,
            Arguments = $"{(shouldAddUnbufferedFlag ? "-u " : "")}{string.Join(" ", replacedArgs)} {ctx.Client.Id}",
            UseShellExecute = false,
            RedirectStandardError = true,
            RedirectStandardOutput = true,
            StandardErrorEncoding = Encoding.UTF8,
            StandardOutputEncoding = Encoding.UTF8,
            WindowStyle = ProcessWindowStyle.Hidden,
            CreateNoWindow = true
        };

        startInfo.Environment["MFA_INSTANCE_ID"] = processor.InstanceId;
        startInfo.Environment["MFA_INSTANCE_NAME"] =
            MaaProcessorManager.Instance.GetInstanceName(processor.InstanceId) ?? string.Empty;
        ApplyChildProcessEncodingEnvironmentVariables(startInfo, isPythonProcess);
        ApplyPiEnvironmentVariables(startInfo, processor);

        LoggerHelper.Info(
            $"Agent 启动命令：{program} {(shouldAddUnbufferedFlag ? "-u " : "")}{string.Join(" ", replacedArgs)} {ctx.Client.Id} "
            + $"socket_id={ctx.Client.Id} instance_id={startInfo.Environment["MFA_INSTANCE_ID"]} instance_name={startInfo.Environment["MFA_INSTANCE_NAME"]}");

        IMaaAgentClient.AgentServerStartupMethod method = (s, directory) =>
        {
            ctx.Process = System.Diagnostics.Process.Start(startInfo);
            if (ctx.Process == null)
                LoggerHelper.Error("Agent 启动失败。");
            else
            {
                ctx.Process.Exited += (_, _) =>
                {
                    LoggerHelper.Info("Agent 进程已退出。");
                    StopReadStreams(ctx);
                    ctx.Process = null;
                };

                BindProcessLifetime(ctx);

                var readToken = ResetReadCancellation(ctx).Token;
                _ = TaskManager.RunTaskAsync(() => ReadProcessStreamAsync(ctx.Process.StandardOutput.BaseStream,
                    line => HandleOutputLine(line, processor, "Stdout"), readToken), token: readToken, noMessage: true);
                _ = TaskManager.RunTaskAsync(() => ReadProcessStreamAsync(ctx.Process.StandardError.BaseStream,
                    line => HandleOutputLine(line, processor, "StdErr"), readToken), token: readToken, noMessage: true);

                _ = TaskManager.RunTaskAsync(async () => await ctx.Process.WaitForExitAsync(token), token: token, name: "Agent程序启动");
            }
            return ctx.Process;
        };

        // 重连逻辑
        const int maxRetries = 3;
        bool linkStartSuccess = false;
        Exception? lastException = null;

        for (int retryCount = 0; retryCount < maxRetries && !linkStartSuccess && !token.IsCancellationRequested; retryCount++)
        {
            try
            {
                token.ThrowIfCancellationRequested();

                if (retryCount > 0)
                {
                    LoggerHelper.Info($"Agent LinkStart 重试：第 {retryCount + 1}/{maxRetries} 次。");
                    processor.AddLog(LangKeys.AgentConnectionRetry.ToLocalizationFormatted(false, $"{retryCount + 1}/{maxRetries}"),
                        Avalonia.Media.Brushes.Orange, changeColor: false);
                    await Task.Delay(1000 * retryCount, token);

                    if (ctx.Process != null && !ctx.Process.HasExited)
                    {
                        try
                        {
                            ctx.Process.Kill(true);
                            ctx.Process.WaitForExit(3000);
                        }
                        catch (Exception killEx)
                        {
                            LoggerHelper.Warning($"结束 Agent 进程失败：{killEx.Message}");
                        }
                        ctx.Process.Dispose();
                        ctx.Process = null;
                    }
                }

                linkStartSuccess = ctx.Client.LinkStart(method, token);
            }
            catch (OperationCanceledException)
            {
                LoggerHelper.Info("用户已取消 Agent LinkStart。");
                throw;
            }
            catch (SEHException sehEx)
            {
                lastException = sehEx;
                LoggerHelper.Warning($"Agent LinkStart 发生 SEHException（第 {retryCount + 1} 次）：{sehEx.Message}");

                if (retryCount < maxRetries - 1)
                {
                    if (token.IsCancellationRequested)
                    {
                        LoggerHelper.Info("用户已取消 Agent 重试。");
                        token.ThrowIfCancellationRequested();
                    }

                    KillSingleAgent(ctx);

                    try
                    {
                        ctx.Client = CreateAgentClient(tasker, instanceConfig, identifier, retryOnFirstArgumentException: true);
                        timeOut = agentConfig.Timeout ?? -1;
                        if (timeOut > 0)
                            ctx.Client.SetTimeout(TimeSpan.FromSeconds(timeOut));
                        ctx.Client.Releasing += (_, _) => LoggerHelper.Info("Agent 进程已退出。");
                    }
                    catch (Exception recreateEx)
                    {
                        LoggerHelper.Error($"重建 AgentClient 失败：{recreateEx.Message}");
                        throw;
                    }
                }
            }
            catch (Exception ex)
            {
                lastException = ex;
                LoggerHelper.Warning($"Agent LinkStart 发生异常（第 {retryCount + 1} 次）：{ex.Message}");
                break;
            }
        }

        if (token.IsCancellationRequested && !linkStartSuccess)
        {
            LoggerHelper.Info("Agent LinkStart 循环因取消而退出。");
            token.ThrowIfCancellationRequested();
        }

        if (!linkStartSuccess)
        {
            var errorMessage = lastException?.Message ?? "Failed to LinkStart agentClient!";
            var agentProcess = ctx.Process;
            if (agentProcess != null)
            {
                try
                {
                    var errorDetails = new StringBuilder();
                    errorDetails.AppendLine(errorMessage);

                    if (agentProcess.HasExited)
                    {
                        var exitCode = agentProcess.ExitCode;
                        var stderr = await agentProcess.StandardError.ReadToEndAsync(token);
                        var stdout = await agentProcess.StandardOutput.ReadToEndAsync(token);
                        errorDetails.AppendLine($"Agent 进程退出码：{exitCode}");
                        if (!string.IsNullOrWhiteSpace(stderr))
                        {
                            errorDetails.AppendLine($"标准错误输出：{stderr}");
                            using (PushAgentLogContext(processor, "StdErr"))
                                LoggerHelper.Error(stderr);
                            processor.AddLog($"Agent Error: {stderr}", Avalonia.Media.Brushes.OrangeRed, changeColor: false,
                                useMarkdown: true);
                        }
                        if (!string.IsNullOrWhiteSpace(stdout))
                        {
                            errorDetails.AppendLine($"标准输出：{stdout}");
                            using (PushAgentLogContext(processor, "Stdout"))
                                LoggerHelper.Info(stdout);
                        }
                        errorMessage = errorDetails.ToString();
                    }
                    else
                    {
                        if (agentProcess.WaitForExit(3000))
                        {
                            var exitCode = agentProcess.ExitCode;
                            var stderr = await agentProcess.StandardError.ReadToEndAsync(token);
                            var stdout = await agentProcess.StandardOutput.ReadToEndAsync(token);
                            errorDetails.AppendLine($"Agent 进程退出码：{exitCode}");
                            if (!string.IsNullOrWhiteSpace(stderr))
                            {
                                errorDetails.AppendLine($"标准错误输出：{stderr}");
                                using (PushAgentLogContext(processor, "StdErr"))
                                    LoggerHelper.Error(stderr);
                                processor.AddLog($"Agent Error: {stderr}", Avalonia.Media.Brushes.OrangeRed, changeColor: false,
                                    useMarkdown: true);
                                if (!string.IsNullOrWhiteSpace(stdout))
                                {
                                    errorDetails.AppendLine($"标准输出：{stdout}");
                                    using (PushAgentLogContext(processor, "Stdout"))
                                        LoggerHelper.Info(stdout);
                                    errorMessage = errorDetails.ToString();
                                }
                            }
                        }
                    }
                }
                catch (Exception readEx)
                {
                    LoggerHelper.Warning($"读取 Agent 进程输出失败：{readEx.Message}");
                }
            }
            throw lastException == null
                ? new InvalidOperationException(errorMessage)
                : new InvalidOperationException(errorMessage, lastException);
        }

        return ctx;
    }

    private static async Task<AgentContext?> StartPlatformAgentAsync(
        AgentContext ctx,
        MaaTasker tasker,
        string program,
        IReadOnlyList<string> arguments,
        MaaProcessor processor,
        CancellationToken token)
    {
        var client = ctx.Client
            ?? throw new InvalidOperationException("Agent client was not created before platform startup.");
        var launcher = PlatformAgentFactory.Start
            ?? throw new PlatformNotSupportedException("The platform Agent launcher is unavailable.");

        var request = new PlatformAgentStartRequest(
            client.Id,
            program,
            arguments,
            AppPaths.DataRoot,
            processor.InstanceId,
            MaaProcessorManager.Instance.GetInstanceName(processor.InstanceId) ?? string.Empty,
            line => HandleOutputLine(line, processor, "Stdout"));

        try
        {
            ctx.PlatformSession = launcher(request)
                ?? throw new InvalidOperationException("The platform Agent launcher did not create a session.");

            LoggerHelper.Info(
                $"Platform Agent started: program={program}, socket_id={client.Id}, instance_id={processor.InstanceId}");

            // A python-for-android service first unpacks its private Python bundle in another
            // Android process. Keep attempting the native Agent connection while that happens.
            const int maxAttempts = 30;
            Exception? lastException = null;
            for (var attempt = 1; attempt <= maxAttempts; attempt++)
            {
                token.ThrowIfCancellationRequested();
                ThrowIfPlatformAgentStartupFailed(ctx.PlatformSession);
                try
                {
                    var connected = PlatformAgentFactory.LinkStart?.Invoke(client)
                                    ?? client.LinkStart();
                    if (connected)
                    {
                        if (ctx.PlatformSession is IPlatformAgentStartupStatus startupStatus)
                            startupStatus.CompleteStartup();
                        // Complete the bindings only after StartUpResponse has been
                        // consumed. This preserves normal Agent event forwarding while
                        // preventing Android preview events from racing the handshake.
                        // On Android the Agent client is created from Resource and its
                        // custom action/recognition callbacks already receive the native
                        // MaaContext for reverse calls. Registering Tasker additionally
                        // installs synchronous Tasker/Context event sinks. Those sinks
                        // can block MaaFramework inside Node.Action.Starting and prevent
                        // the controller action from ever running. Desktop keeps its
                        // established event-forwarding behavior.
                        if (!OperatingSystem.IsAndroid())
                            client.Tasker = tasker;
                        // Android's virtual-display preview continuously captures frames.
                        // Registering the controller sink forwards two Agent messages for
                        // every preview frame and can starve the request/response channel.
                        // Tasker reverse requests can still expose the bound controller, so
                        // the Android Agent keeps full context/controller functionality
                        // without forwarding this high-frequency event stream.
                        if (!OperatingSystem.IsAndroid())
                            client.Controller = tasker.Controller;
                        processor.AddLog(
                            "python-for-android Agent 已连接",
                            (Avalonia.Media.IBrush?)null);
                        LoggerHelper.Info("python-for-android Agent connected successfully.");
                        return ctx;
                    }
                }
                catch (Exception ex)
                {
                    ThrowIfPlatformAgentStartupFailed(ctx.PlatformSession);
                    lastException = ex;
                    LoggerHelper.Warning(
                        $"Platform Agent connection attempt {attempt}/{maxAttempts} failed: {ex.Message}");
                }

                if (attempt < maxAttempts)
                    await Task.Delay(TimeSpan.FromSeconds(1), token);
            }

            throw new InvalidOperationException(
                lastException?.Message ?? "The platform Agent did not connect within 30 seconds.",
                lastException);
        }
        catch
        {
            KillSingleAgent(ctx);
            throw;
        }
    }

    private static void ThrowIfPlatformAgentStartupFailed(IPlatformAgentSession? session)
    {
        if (session is IPlatformAgentStartupStatus { StartupFailure: { } failure })
            throw new InvalidOperationException($"Android Python Agent startup failed: {failure}");
    }

    private static string ConvertPath(string path)
    {
        if (Path.Exists(path) && !path.Contains("\""))
            return $"\"{path}\"";
        return path;
    }

    private static bool IsPathLike(string? input)
    {
        if (string.IsNullOrEmpty(input)) return false;
        bool hasPathSeparator = input.Contains(Path.DirectorySeparatorChar) || input.Contains(Path.AltDirectorySeparatorChar);
        bool isAbsolutePath = Path.IsPathRooted(input);
        bool isRelativePath = input.StartsWith("./") || input.StartsWith("../") || (hasPathSeparator && !input.StartsWith("-"));
        bool hasFileExtension = Path.HasExtension(input) && !input.StartsWith("-");
        return hasPathSeparator || isAbsolutePath || isRelativePath || hasFileExtension;
    }
}
