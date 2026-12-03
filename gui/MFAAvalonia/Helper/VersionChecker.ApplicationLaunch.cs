using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Threading.Tasks;

namespace MFAAvalonia.Helper;

public static partial class VersionChecker
{
    /// <summary>
    /// 跨平台重启应用（仅 macOS 处理权限和启动逻辑，Windows/Linux 保留原有逻辑）
    /// </summary>
    /// <param name="exeName">应用可执行文件路径</param>
    public async static Task RestartApplicationAsync(string exeName)
    {
        LoggerHelper.Info($"准备重新启动应用：可执行文件={exeName}");
        LoggerHelper.Info("当前 MFA 进程即将退出。");
        LoggerHelper.DisposeLogger();
        if (OperatingSystem.IsAndroid())
        {
            if (PlatformApplicationRestart.RestartAsync != null)
            {
                await PlatformApplicationRestart.RestartAsync();
            }
            else
            {
                Instances.ShutdownApplication(forceStop: true);
            }
            return;
        }

        if (OperatingSystem.IsMacOS())
        {
            // ==== 仅 macOS 执行专属逻辑 ====
            try
            {
                // 1. 自动赋予执行权限（解决 Permission denied）
                await GrantMacOSExecutePermissionAsync(exeName);

                // 2. macOS 专属启动方式
                StartMacOSApplication(exeName);
                // 3. 短暂延迟确保新进程启动，再关闭当前应用
                await Task.Delay(1000);
                Instances.ShutdownApplication();
            }
            catch (Exception ex)
            {
                Console.WriteLine($"macOS 启动应用失败：{ex.Message}");
                throw;
            }
        }
        else
        {
            // ==== Windows/Linux 完全保留原有逻辑 ====
            Process.Start(exeName);
            Instances.ShutdownApplication();
        }
    }

    /// <summary>
    /// macOS 专属：给文件赋予执行权限（chmod +x）
    /// </summary>
    async private static Task GrantMacOSExecutePermissionAsync(string filePath)
    {
        if (!File.Exists(filePath))
        {
            // 处理 .app 应用包（macOS 标准格式，无需赋予权限，直接用 open 启动）
            if (Directory.Exists(filePath) && Path.GetExtension(filePath).Equals(".app", StringComparison.OrdinalIgnoreCase))
            {
                return;
            }
            throw new FileNotFoundException("macOS 目标可执行文件不存在", filePath);
        }

        // 执行 chmod +x 命令（转义路径中的单引号，避免空格/特殊字符报错）
        string escapedPath = filePath.Replace("'", "\\'");
        ProcessStartInfo chmodInfo = new ProcessStartInfo
        {
            FileName = "/bin/bash",
            Arguments = $"-c \"chmod +x '{escapedPath}'\"",
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardError = true
        };

        using Process chmodProcess = Process.Start(chmodInfo)!;
        string error = await chmodProcess.StandardError.ReadToEndAsync();
        await chmodProcess.WaitForExitAsync();

        if (chmodProcess.ExitCode != 0)
        {
            throw new InvalidOperationException($"赋予 macOS 执行权限失败：{error}");
        }
    }

    /// <summary>
    /// macOS 专属：启动应用（兼容二进制文件和 .app 包）
    /// </summary>
    private static void StartMacOSApplication(string exePath)
    {
        ProcessStartInfo startInfo = new ProcessStartInfo();

        if (Directory.Exists(exePath) && Path.GetExtension(exePath).Equals(".app", StringComparison.OrdinalIgnoreCase))
        {
            // 启动 .app 应用包（使用系统 open 命令）
            startInfo.FileName = "/usr/bin/open";
            startInfo.Arguments = $"\"{exePath}\"";
        }
        else
        {
            // 启动普通二进制文件（已赋予执行权限，可直接启动）
            startInfo.FileName = exePath;
            startInfo.WorkingDirectory = Path.GetDirectoryName(exePath) ?? Environment.CurrentDirectory;
        }

        startInfo.UseShellExecute = false;
        startInfo.CreateNoWindow = true;
        Process.Start(startInfo);
    }

    /// <summary>
    /// 跨平台检测目录中是否包含 MFAAvalonia 可执行文件。
    /// 根据当前系统查找 .exe（Windows）或无后缀可执行文件（Linux/macOS），
    /// 通过 --identify 参数询问可执行文件是否为 MFAAvalonia。
    /// </summary>
    private static string FindMFAExecutableByAssemblyName(string directory, string targetIdentity = "MFAAvalonia")
    {
        if (string.IsNullOrEmpty(directory) || !Directory.Exists(directory))
            return string.Empty;

        try
        {
            var exeFiles = RuntimeInformation.IsOSPlatform(OSPlatform.Windows)
                ? Directory.EnumerateFiles(directory, "*.exe", SearchOption.AllDirectories)
                : Directory.EnumerateFiles(directory, "*", SearchOption.AllDirectories)
                    .Where(f => !Path.HasExtension(f) && IsExecutable(f));

            var excludeNames = new[] { "MFAUpdater", "createdump", "MaaPiCli", "CONTACT", "LICENSE" };

            foreach (var exeFile in exeFiles)
            {
                var baseName = Path.GetFileNameWithoutExtension(exeFile);
                if (excludeNames.Any(e => baseName.Equals(e, StringComparison.OrdinalIgnoreCase)))
                    continue;

                try
                {
                    using var process = Process.Start(new ProcessStartInfo
                    {
                        FileName = exeFile,
                        Arguments = "--identify",
                        RedirectStandardOutput = true,
                        UseShellExecute = false,
                        CreateNoWindow = true
                    });

                    if (process == null) continue;
                    var outputTask = process.StandardOutput.ReadToEndAsync();
                    if (!process.WaitForExit(3000))
                    {
                        try { process.Kill(); }
                        catch (Exception failure)
                        {
                            LoggerHelper.Warning($"Could not terminate the timed-out version check process: {failure.Message}");
                        }
                        LoggerHelper.Warning($"识别可执行文件超时：模式=--identify，文件={exeFile}，超时毫秒=3000");
                        continue;
                    }
                    outputTask.Wait(1000);
                    var output = outputTask.IsCompleted ? outputTask.Result.Trim() : string.Empty;

                    if (output.Equals(targetIdentity, StringComparison.OrdinalIgnoreCase))
                    {
                        LoggerHelper.Info($"已通过 --identify 识别到 MFAAvalonia 可执行文件：{exeFile}");
                        return exeFile;
                    }
                }
                catch (Exception ex)
                {
                    LoggerHelper.Warning($"识别可执行文件失败：文件={exeFile}，原因={ex.Message}");
                }
            }

            return string.Empty;
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"扫描 MFAAvalonia 可执行文件失败：根目录={directory}，原因={ex.Message}", ex);
            return string.Empty;
        }
    }

    /// <summary>
    /// 从目录中查找 MFAAvalonia 的可执行文件
    ///通过查找 MFAAvalonia.dll 或 MFAAvalonia.deps.json 来定位，因为这些文件名是固定的
    /// </summary>
    /// <param name="directory">要搜索的目录</param>
    /// <returns>找到的可执行文件路径，如果未找到则返回空字符串</returns>
    private static string FindMFAExecutableInDirectory(string directory)
    {
        if (string.IsNullOrEmpty(directory) || !Directory.Exists(directory))
            return string.Empty;

        try
        {
            // 方法1: 查找 MFAAvalonia.dll 所在目录，然后找同目录下的可执行文件
            var dllFiles = Directory.GetFiles(directory, "MFAAvalonia.dll", SearchOption.AllDirectories);
            if (dllFiles.Length > 0)
            {
                var dllDir = Path.GetDirectoryName(dllFiles[0]);
                if (!string.IsNullOrEmpty(dllDir))
                {
                    var exeFile = FindExecutableInSameDirectory(dllDir);
                    if (!string.IsNullOrEmpty(exeFile))
                    {
                        LoggerHelper.Info($"已通过 MFAAvalonia.dll 定位可执行文件：{exeFile}");
                        return exeFile;
                    }
                }
            }

            // 方法2: 查找 MFAAvalonia.deps.json 所在目录
            var depsFiles = Directory.GetFiles(directory, "MFAAvalonia.deps.json", SearchOption.AllDirectories);
            if (depsFiles.Length > 0)
            {
                var depsDir = Path.GetDirectoryName(depsFiles[0]);
                if (!string.IsNullOrEmpty(depsDir))
                {
                    var exeFile = FindExecutableInSameDirectory(depsDir);
                    if (!string.IsNullOrEmpty(exeFile))
                    {
                        LoggerHelper.Info($"已通过 MFAAvalonia.deps.json 定位可执行文件：{exeFile}");
                        return exeFile;
                    }
                }
            }

            // 方法3: 查找 MFAAvalonia.runtimeconfig.json 所在目录
            var runtimeConfigFiles = Directory.GetFiles(directory, "MFAAvalonia.runtimeconfig.json", SearchOption.AllDirectories);
            if (runtimeConfigFiles.Length > 0)
            {
                var configDir = Path.GetDirectoryName(runtimeConfigFiles[0]);
                if (!string.IsNullOrEmpty(configDir))
                {
                    var exeFile = FindExecutableInSameDirectory(configDir);
                    if (!string.IsNullOrEmpty(exeFile))
                    {
                        LoggerHelper.Info($"已通过 MFAAvalonia.runtimeconfig.json 定位可执行文件：{exeFile}");
                        return exeFile;
                    }
                }
            }

            LoggerHelper.Warning($"未在目录中找到 MFAAvalonia 可执行文件：目录={directory}");
            return string.Empty;
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"查找 MFAAvalonia 可执行文件失败：目录={directory}，原因={ex.Message}", ex);
            return string.Empty;
        }
    }

    /// <summary>
    /// 在指定目录中查找可执行文件（排除 MFAUpdater）
    /// </summary>
    private static string FindExecutableInSameDirectory(string directory)
    {
        if (string.IsNullOrEmpty(directory) || !Directory.Exists(directory))
            return string.Empty;

        // 获取目录中的所有可执行文件
        IEnumerable<string> exeFiles;
        if (RuntimeInformation.IsOSPlatform(OSPlatform.Windows))
        {
            exeFiles = Directory.GetFiles(directory, "*.exe", SearchOption.TopDirectoryOnly);
        }
        else
        {
            exeFiles = Directory.GetFiles(directory, "*", SearchOption.TopDirectoryOnly)
                .Where(f => !Path.HasExtension(f) && IsExecutable(f));
        }

        // 排除 MFAUpdater 和其他已知的非主程序可执行文件
        var excludeNames = new[]
        {
            "MFAUpdater",
            "createdump"
        };

        foreach (var exeFile in exeFiles)
        {
            var fileName = Path.GetFileNameWithoutExtension(exeFile);
            if (excludeNames.Any(e => fileName.Equals(e, StringComparison.OrdinalIgnoreCase))) continue;

            // 检查是否有对应的 .dll 文件（.NET 应用的特征）
            var correspondingDll = Path.Combine(directory, fileName + ".dll");
            if (File.Exists(correspondingDll))
            {
                return exeFile;
            }
        }

        // 如果没有找到有对应 DLL 的可执行文件，返回第一个非排除的可执行文件
        foreach (var exeFile in exeFiles)
        {
            var fileName = Path.GetFileNameWithoutExtension(exeFile);
            if (!excludeNames.Any(e => fileName.Equals(e, StringComparison.OrdinalIgnoreCase)))
            {
                return exeFile;
            }
        }

        return string.Empty;
    }

    /// <summary>
    /// 检查文件是否为可执行文件（用于非 Windows 系统）
    /// </summary>
    private static bool IsExecutable(string filePath)
    {
        try
        {
            if (RuntimeInformation.IsOSPlatform(OSPlatform.Windows))
                return filePath.EndsWith(".exe", StringComparison.OrdinalIgnoreCase);

            // 在 Unix 系统上，检查文件是否有执行权限或是 ELF/Mach-O 格式
            var fileInfo = new FileInfo(filePath);
            if (!fileInfo.Exists || fileInfo.Length < 4)
                return false;

            // 读取文件头来判断是否为可执行文件
            using var stream = File.OpenRead(filePath);
            var header = new byte[4];
            if (stream.Read(header, 0, 4) < 4)
                return false;

            // ELF 格式 (Linux)
            if (header[0] == 0x7F && header[1] == 'E' && header[2] == 'L' && header[3] == 'F')
                return true;

            // Mach-O 格式 (macOS)
            if ((header[0] == 0xCF && header[1] == 0xFA && header[2] == 0xED && header[3] == 0xFE)
                || // 64-bit
                (header[0] == 0xCE && header[1] == 0xFA && header[2] == 0xED && header[3] == 0xFE)
                || // 32-bit
                (header[0] == 0xFE && header[1] == 0xED && header[2] == 0xFA && header[3] == 0xCF)
                || // 64-bit reverse
                (header[0] == 0xFE && header[1] == 0xED && header[2] == 0xFA && header[3] == 0xCE)) // 32-bit reverse
                return true;

            return false;
        }
        catch
        {
            return false;
        }
    }
}
