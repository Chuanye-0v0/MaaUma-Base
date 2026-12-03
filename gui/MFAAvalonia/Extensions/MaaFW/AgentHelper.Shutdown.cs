using MFAAvalonia.Helper;
using System;
using System.Collections.Generic;
using MaaTasker = MaaFramework.Binding.MaaTasker;

namespace MFAAvalonia.Extensions.MaaFW;

public static partial class AgentHelper
{
    /// <summary>
    /// 终止所有 Agent 进程并释放资源
    /// </summary>
    public static bool KillAllAgents(List<AgentContext> contexts, MaaTasker? taskerToDispose = null)
    {
        var allProcessesExited = true;
        AgentContext[] contextsToStop;
        lock (contexts)
        {
            contextsToStop = contexts.ToArray();
            contexts.Clear();
        }

        foreach (var ctx in contextsToStop)
        {
            allProcessesExited &= KillSingleAgent(ctx, taskerToDispose);
        }
        _hasPreviousAgentClient = false;

        // 只在最后处理一次 tasker
        if (taskerToDispose != null)
        {
            DisposeMaaTasker(taskerToDispose);
        }

        return allProcessesExited;
    }

    /// <summary>
    /// 终止单个 Agent（不处理 MaaTasker）
    /// </summary>
    public static bool KillSingleAgent(AgentContext ctx, MaaTasker? taskerToDispose = null)
    {
        var agentClient = ctx.Client;
        var agentProcess = ctx.Process;
        var platformSession = ctx.PlatformSession;
        var processExited = true;

        StopReadStreams(ctx);

        ctx.Client = null;
        ctx.Process = null;
        ctx.PlatformSession = null;

        // 步骤 1: 停止 AgentClient
        if (agentClient != null)
        {
            LoggerHelper.Info("正在停止 AgentClient 连接。");
            try
            {
                bool shouldStop;
                try { shouldStop = !agentClient.IsStateless && !agentClient.IsInvalid; }
                catch (ObjectDisposedException)
                {
                    // A disposed client no longer has a link to stop.
                    shouldStop = false;
                }

                if (shouldStop)
                {
                    try
                    {
                        _ = PlatformAgentFactory.LinkStop?.Invoke(agentClient)
                            ?? agentClient.LinkStop();
                        LoggerHelper.Info("AgentClient LinkStop 成功。");
                    }
                    catch (Exception e)
                    {
                        LoggerHelper.Warning($"AgentClient LinkStop 失败：{e.Message}");
                    }
                }
            }
            catch (Exception e)
            {
                LoggerHelper.Warning($"检查 AgentClient LinkStop 状态失败：{e.Message}");
            }
        }

        // 步骤 2: 终止进程
        if (agentProcess != null)
        {
            LoggerHelper.Info("正在终止 Agent 进程。");
            try
            {
                bool hasExited;
                try { hasExited = agentProcess.HasExited; }
                catch (InvalidOperationException)
                {
                    // No associated process remains to terminate.
                    hasExited = true;
                }
                catch (Exception ex)
                {
                    LoggerHelper.Warning($"检查 Agent 进程是否退出失败：{ex.Message}");
                    hasExited = false;
                }

                if (!hasExited)
                {
                    try
                    {
                        LoggerHelper.Info($"正在结束 Agent 进程：{agentProcess.ProcessName}");
                        agentProcess.Kill(true);
                        processExited = agentProcess.WaitForExit(5000);
                        if (processExited)
                            LoggerHelper.Info("Agent 进程已成功结束。");
                        else
                            LoggerHelper.Error("结束 Agent 进程超时：等待 5 秒后进程仍未退出。");
                    }
                    catch (Exception ex)
                    {
                        LoggerHelper.Warning($"结束 Agent 进程失败：{ex.Message}");
                        processExited = false;
                    }
                }
                else
                {
                    LoggerHelper.Info("Agent 进程已提前退出。");
                }
            }
            catch (Exception e)
            {
                LoggerHelper.Error($"处理 Agent 进程时发生错误：{e.Message}");
                processExited = false;
            }
            finally
            {
                DisposeJob(ctx);
                if (!processExited)
                {
                    try
                    {
                        // Closing the Windows job object may terminate the process tree. Verify
                        // once more before reporting the update environment as safe.
                        processExited = agentProcess.WaitForExit(1000);
                    }
                    catch (Exception ex)
                    {
                        LoggerHelper.Warning($"再次确认 Agent 进程退出状态失败：{ex.Message}");
                    }
                }
                try { agentProcess.Dispose(); }
                catch (Exception e) { LoggerHelper.Warning($"释放 Agent 进程对象失败：{e.Message}"); }
            }
        }
        else
        {
            DisposeJob(ctx);
        }

        if (platformSession != null)
        {
            try
            {
                platformSession.Dispose();
                LoggerHelper.Info("Platform Agent service stopped.");
            }
            catch (Exception ex)
            {
                LoggerHelper.Warning($"Failed to stop the platform Agent service: {ex.Message}");
                processExited = false;
            }
        }

        return processExited;
    }

    private static void DisposeMaaTasker(MaaTasker maaTasker)
    {
        if (maaTasker.IsRunning && !maaTasker.IsStopping)
        {
            LoggerHelper.Info("释放前正在停止 MaaTasker。");
            try
            {
                var stopResult = maaTasker.Stop().Wait();
                LoggerHelper.Info($"MaaTasker 停止结果：{stopResult}");
            }
            catch (ObjectDisposedException) { LoggerHelper.Info("停止 MaaTasker 时对象已被释放。"); }
            catch (Exception e) { LoggerHelper.Warning($"停止 MaaTasker 失败：{e.Message}"); }
        }

        LoggerHelper.Info("正在释放 MaaTasker。");
        try
        {
            maaTasker.Dispose();
            LoggerHelper.Info("MaaTasker 已成功释放。");
        }
        catch (ObjectDisposedException) { LoggerHelper.Info("MaaTasker 已提前释放。"); }
        catch (Exception e) { LoggerHelper.Warning($"释放 MaaTasker 失败：{e.Message}"); }
    }
}
