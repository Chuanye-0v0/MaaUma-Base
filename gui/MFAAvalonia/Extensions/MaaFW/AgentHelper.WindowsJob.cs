using MFAAvalonia.Helper;
using System;
using System.Runtime.InteropServices;
using System.Runtime.Versioning;

namespace MFAAvalonia.Extensions.MaaFW;

public static partial class AgentHelper
{
    private static void BindProcessLifetime(AgentContext ctx)
    {
        if (!OperatingSystem.IsWindows()) return;
        TryBindProcessToJob(ctx);
    }

    private static void DisposeJob(AgentContext ctx)
    {
        if (!OperatingSystem.IsWindows()) return;
        lock (ctx.JobLock)
        {
            if (ctx.JobHandle == null) return;
            ctx.JobHandle.Dispose();
            ctx.JobHandle = null;
        }
    }

    [SupportedOSPlatform("windows")]
    private static void TryBindProcessToJob(AgentContext ctx)
    {
        if (ctx.Process == null) return;

        lock (ctx.JobLock)
        {
            if (ctx.JobHandle == null || ctx.JobHandle.IsInvalid)
            {
                ctx.JobHandle = CreateJobObject(IntPtr.Zero, null);
                if (ctx.JobHandle == null || ctx.JobHandle.IsInvalid)
                {
                    LoggerHelper.Warning($"CreateJobObject 失败：{Marshal.GetLastWin32Error()}");
                    ctx.JobHandle = null;
                    return;
                }

                var info = new JOBOBJECT_EXTENDED_LIMIT_INFORMATION
                {
                    BasicLimitInformation = new JOBOBJECT_BASIC_LIMIT_INFORMATION
                    {
                        LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                    }
                };

                if (!SetInformationJobObject(ctx.JobHandle, JOBOBJECTINFOCLASS.JobObjectExtendedLimitInformation,
                        ref info, (uint)Marshal.SizeOf<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>()))
                {
                    LoggerHelper.Warning($"SetInformationJobObject 失败：{Marshal.GetLastWin32Error()}");
                    ctx.JobHandle.Dispose();
                    ctx.JobHandle = null;
                    return;
                }
            }

            if (!AssignProcessToJobObject(ctx.JobHandle, ctx.Process.Handle))
                LoggerHelper.Warning($"AssignProcessToJobObject 失败：{Marshal.GetLastWin32Error()}");
        }
    }

    [SupportedOSPlatform("windows")]
    private enum JOBOBJECTINFOCLASS
    {
        JobObjectExtendedLimitInformation = 9
    }

    [SupportedOSPlatform("windows")]
    [StructLayout(LayoutKind.Sequential)]
    private struct IO_COUNTERS
    {
        public ulong ReadOperationCount, WriteOperationCount, OtherOperationCount;
        public ulong ReadTransferCount, WriteTransferCount, OtherTransferCount;
    }

    [SupportedOSPlatform("windows")]
    [StructLayout(LayoutKind.Sequential)]
    private struct JOBOBJECT_BASIC_LIMIT_INFORMATION
    {
        public long PerProcessUserTimeLimit, PerJobUserTimeLimit;
        public uint LimitFlags;
        public UIntPtr MinimumWorkingSetSize, MaximumWorkingSetSize;
        public uint ActiveProcessLimit;
        public UIntPtr Affinity;
        public uint PriorityClass, SchedulingClass;
    }

    [SupportedOSPlatform("windows")]
    [StructLayout(LayoutKind.Sequential)]
    private struct JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    {
        public JOBOBJECT_BASIC_LIMIT_INFORMATION BasicLimitInformation;
        public IO_COUNTERS IoInfo;
        public UIntPtr ProcessMemoryLimit, JobMemoryLimit, PeakProcessMemoryUsed, PeakJobMemoryUsed;
    }

    [SupportedOSPlatform("windows")] private const uint JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000;

    [SupportedOSPlatform("windows")]
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern AgentContext.SafeJobHandle CreateJobObject(IntPtr lpJobAttributes, string? lpName);

    [SupportedOSPlatform("windows")]
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetInformationJobObject(AgentContext.SafeJobHandle hJob,
        JOBOBJECTINFOCLASS infoClass,
        ref JOBOBJECT_EXTENDED_LIMIT_INFORMATION info,
        uint cbJobObjectInfoLength);

    [SupportedOSPlatform("windows")]
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool AssignProcessToJobObject(AgentContext.SafeJobHandle hJob, IntPtr hProcess);

    [SupportedOSPlatform("windows")]
    [DllImport("kernel32.dll", SetLastError = true)]
    internal static extern bool CloseHandle(IntPtr hObject);
}
