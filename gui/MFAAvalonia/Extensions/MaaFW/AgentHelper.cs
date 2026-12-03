using MFAAvalonia.Configuration;
using MFAAvalonia.Helper;
using Microsoft.Win32.SafeHandles;
using Newtonsoft.Json;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Runtime.Versioning;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using MaaAgentClient = MaaFramework.Binding.MaaAgentClient;
using MaaTasker = MaaFramework.Binding.MaaTasker;

namespace MFAAvalonia.Extensions.MaaFW;

/// <summary>
/// 单个 Agent 的运行时上下文
/// </summary>
public class AgentContext
{
    public MaaAgentClient? Client { get; set; }
    public Process? Process { get; set; }
    public IPlatformAgentSession? PlatformSession { get; set; }
    public CancellationTokenSource? ReadCancellationTokenSource { get; set; }
    public readonly Lock ReadLock = new();
    public SafeJobHandle? JobHandle { get; set; }
    public readonly Lock JobLock = new();
    public MaaInterface.MaaInterfaceAgent? Config { get; set; }

    [SupportedOSPlatform("windows")]
    public sealed class SafeJobHandle : SafeHandleZeroOrMinusOneIsInvalid
    {
        public SafeJobHandle() : base(true) { }
        protected override bool ReleaseHandle() => AgentHelper.CloseHandle(handle);
    }
}

/// <summary>
/// Agent 启动/停止/管理的静态辅助类，支持多 Agent 同时运行
/// </summary>
public static partial class AgentHelper
{
    private static readonly Random Random = new();
    private const string PiInterfaceVersion = "v2.5.0";
    /// <summary>
    /// 静态锁，防止多实例同时调用 MaaAgentClient.Create 导致内部字典键冲突
    /// </summary>
    private static readonly Lock AgentCreateLock = new();
    /// <summary>
    /// 标记是否有过 AgentClient 创建历史，用于键冲突重试
    /// </summary>
    private static volatile bool _hasPreviousAgentClient = false;
    private const int MaxAgentCreateAttempts = 2;
    private const string PiClientName = "MFAAvalonia";
    private static readonly JsonSerializerSettings CompactJsonSettings = new()
    {
        Formatting = Formatting.None,
        NullValueHandling = NullValueHandling.Ignore,
        DefaultValueHandling = DefaultValueHandling.Ignore
    };

    private static readonly Encoding Utf8Strict = new UTF8Encoding(false, true);
    private static readonly Regex UnicodeSurrogatePairRegex = new(
        @"\\u([dD][89abAB][0-9a-fA-F]{2})\\u([dD][cdefCDEF][0-9a-fA-F]{2})",
        RegexOptions.Compiled);
    private static readonly Regex UnicodeEscapeRegex = new(
        @"\\u([0-9a-fA-F]{4})",
        RegexOptions.Compiled);
    private static readonly Lazy<Encoding> GbkEncoding = new(() =>
    {
        Encoding.RegisterProvider(CodePagesEncodingProvider.Instance);
        return Encoding.GetEncoding(936);
    });
    private static readonly Lazy<Encoding> Gb18030Encoding = new(() =>
    {
        Encoding.RegisterProvider(CodePagesEncodingProvider.Instance);
        return Encoding.GetEncoding(54936);
    });
    private static readonly Lazy<Encoding> Big5Encoding = new(() =>
    {
        Encoding.RegisterProvider(CodePagesEncodingProvider.Instance);
        return Encoding.GetEncoding(950);
    });

    private static IDisposable PushAgentLogContext(MaaProcessor processor, string operation)
    {
        return LoggerHelper.PushContext(
            source: "Agent",
            operation: operation,
            instanceId: processor.InstanceId,
            instanceName: MaaProcessorManager.Instance.GetInstanceName(processor.InstanceId));
    }

    private static MaaAgentClient CreateAgentClient(
        MaaTasker tasker,
        InstanceConfiguration instanceConfig,
        string identifier,
        bool retryOnFirstArgumentException)
    {
        for (var attempt = 1; attempt <= MaxAgentCreateAttempts; attempt++)
        {
            try
            {
                lock (AgentCreateLock)
                {
                    // Android hosts python-for-android in a separate application process.
                    // MaaAgent's IPC transport works on AOSP but can never finish its
                    // cross-process handshake on vendor emulators such as MuMu. TCP uses
                    // an automatically selected loopback port and is supported natively by
                    // MaaAgentServer, so make it the Android default without changing Desktop.
                    var useTcp = OperatingSystem.IsAndroid()
                                 || instanceConfig.GetValue(ConfigurationKeys.AgentTcpMode, false);
                    // Do not register Android's continuously active controller/tasker
                    // event sinks before the startup handshake. The virtual-display
                    // preview emits screencap events immediately; with TCP those events
                    // can overtake StartUpResponse and keep MaaAgentClientConnect stuck
                    // draining ControllerEventResponse messages forever. Resource is the
                    // only binding required by MaaAgentClient::connect(). The remaining
                    // sinks are attached after the handshake succeeds below.
                    var client = useTcp && OperatingSystem.IsAndroid()
                        ? MaaAgentClient.CreateTcp(tasker.Resource)
                        : useTcp
                            ? MaaAgentClient.CreateTcp(tasker)
                            : MaaAgentClient.Create(identifier, tasker);
                    _hasPreviousAgentClient = true;
                    return client;
                }
            }
            catch (ArgumentException) when (attempt < MaxAgentCreateAttempts
                                             && (retryOnFirstArgumentException || _hasPreviousAgentClient))
            {
                LoggerHelper.Warning("AgentClient 创建失败，等待旧实例清理后重试一次...");
                GC.Collect();
                GC.WaitForPendingFinalizers();
                Thread.Sleep(1000);
            }
        }

        throw new InvalidOperationException("AgentClient 创建重试流程异常结束。");
    }

    /// <summary>
    /// 启动所有配置的 Agent
    /// </summary>
    public static async Task<List<AgentContext>> StartAgentsAsync(
        MaaTasker tasker,
        List<MaaInterface.MaaInterfaceAgent> agentConfigs,
        InstanceConfiguration instanceConfig,
        MaaProcessor processor,
        CancellationToken token)
    {
        var contexts = new List<AgentContext>();
        var validConfigs = agentConfigs.Where(a => a.ChildExec != null).ToList();
        if (validConfigs.Count == 0)
            return contexts;

        processor.AddLogByKey(LangKeys.StartingAgent, (Avalonia.Media.IBrush?)null);

        foreach (var agentConfig in validConfigs)
        {
            token.ThrowIfCancellationRequested();
            try
            {
                var ctx = await StartSingleAgentAsync(tasker, agentConfig, instanceConfig, processor, token);
                if (ctx != null)
                    contexts.Add(ctx);
            }
            catch (OperationCanceledException)
            {
                // 取消时清理已启动的 agent
                KillAllAgents(contexts);
                throw;
            }
            catch (Exception ex)
            {
                KillAllAgents(contexts);
                throw new InvalidOperationException(
                    $"Agent '{agentConfig.ChildExec}' failed to start: {ex.Message}",
                    ex);
            }
        }

        return contexts;
    }

    /// <summary>
    /// 检查是否有任何 Agent 配置需要启动
    /// </summary>
    public static bool HasAgentConfigs(List<MaaInterface.MaaInterfaceAgent>? agents)
    {
        return agents is { Count: > 0 } && agents.Any(a => a.ChildExec != null);
    }
}
