using Avalonia.Controls;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Runtime.InteropServices;
using System.Threading.Tasks;

namespace MFAAvalonia.Helper;

public static partial class VersionChecker
{
    [Obsolete("旧的外部更新器探测逻辑，已废弃；不要在新的本地二合一更新链路中使用。")]
    private static string GetVersionFromCommand(string filePath)
    {
        try
        {
            LoggerHelper.Info($"目标更新器路径：文件={filePath}，存在={File.Exists(filePath)}");
            using var process = Process.Start(new ProcessStartInfo
            {
                WorkingDirectory = AppContext.BaseDirectory,
                FileName = filePath,
                Arguments = "--version",
                RedirectStandardOutput = true,
                UseShellExecute = false,
                CreateNoWindow = true
            });

            if (process != null)
            {
                process.WaitForExit();
                var output = process.StandardOutput.ReadToEnd().Trim();
                LoggerHelper.Info("获取到的版本信息: " + output);
                return Version.TryParse(output, out var version) ? version.ToString() : "";
            }
            return "";
        }
        catch
        {
            return "";
        }
    }
    #region 增强型更新核心方法

    async private static Task<(bool, string)> DownloadWithRetry(
        string url,
        string savePath,
        ProgressBar? progress,
        int retries,
        TextBlock? downloadSizeTextBlock = null,
        TextBlock? downloadSpeedTextBlock = null)
    {
        for (int i = 0; i < retries; i++)
        {
            try
            {
                return await DownloadFileAsync(url, savePath, progress, downloadSizeTextBlock, downloadSpeedTextBlock);
            }
            catch (WebException ex) when (i < retries - 1)
            {
                LoggerHelper.Warning($"下载失败，准备重试：第 {i + 1}/{retries} 次，状态={ex.Status}");
                await Task.Delay(2000 * (i + 1));
            }
        }
        return (false, savePath);
    }

    private static string BuildArguments(string source, string target, string oldName, string newName)
    {
        var args = new List<string>
        {
            EscapeArgument(source),
            EscapeArgument(target)
        };

        if (!string.IsNullOrWhiteSpace(oldName))
            args.Add(EscapeArgument(oldName));

        if (!string.IsNullOrWhiteSpace(newName))
            args.Add(EscapeArgument(newName));

        return string.Join(" ", args);
    }

    // 处理含空格的参数
    private static string EscapeArgument(string arg) => $"\"{arg.Replace("\"", "\\\"")}\"";

    [Obsolete("旧的外部更新器链路，已废弃；新的本地二合一更新不应再调用此方法。")]
    async private static Task ApplySecureUpdate(string source, string target, string oldName = "", string newName = "")
    {
        source = Path.GetFullPath(source).Replace('\\', Path.DirectorySeparatorChar);
        target = Path.GetFullPath(target).Replace('\\', Path.DirectorySeparatorChar);

        target = target.TrimEnd('\\', '/');
        source = source.TrimEnd('\\', '/');

        string updaterPath = FindUpdaterExecutablePath(AppContext.BaseDirectory);

        if (!File.Exists(updaterPath))
        {
            LoggerHelper.Error($"更新器文件不存在：目录={AppContext.BaseDirectory}");
            throw new FileNotFoundException("更新程序源文件未找到");
        }

        // 仅执行一次chmod（修复重复执行问题）
        if (!RuntimeInformation.IsOSPlatform(OSPlatform.Windows))
        {
            var chmodProcess = Process.Start("/bin/chmod", $"+x {updaterPath}");
            // 增强错误处理：检查进程是否启动成功
            if (chmodProcess == null)
            {
                LoggerHelper.Error("无法启动 chmod 进程，可能缺少权限。");
                throw new InvalidOperationException("设置更新器执行权限失败");
            }
            await chmodProcess.WaitForExitAsync();
            if (chmodProcess.ExitCode != 0)
            {
                LoggerHelper.Error($"chmod 执行失败：退出码={chmodProcess.ExitCode}");
                throw new InvalidOperationException("设置更新器执行权限失败");
            }
        }

        // 获取当前进程PID，传递给更新器（关键修改）
        var currentProcessId = Process.GetCurrentProcess().Id;

        // 构建命令参数
        var arguments = $"{BuildArguments(source, target, oldName, newName)} {EscapeArgument(currentProcessId.ToString())}";

        LoggerHelper.Info($"准备启动更新器：文件={updaterPath}，参数={arguments}");

        try
        {
            // 专门针对macOS系统的特殊处理
            if (RuntimeInformation.IsOSPlatform(OSPlatform.OSX))
            {
                // macOS: 使用nohup启动完全独立的后台进程
                var psi = new ProcessStartInfo
                {
                    FileName = "/bin/sh",
                    Arguments = $"-c \"cd '{AppContext.BaseDirectory}' && nohup '{updaterPath}' {arguments} > /dev/null 2>&1 &\"",
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = false,
                    RedirectStandardError = false
                };

                LoggerHelper.Info($"macOS shell 启动命令：/bin/sh \"cd '{AppContext.BaseDirectory}' && nohup '{updaterPath}' {arguments} > /dev/null 2>&1 &\"");

                using var shellProcess = Process.Start(psi);
                if (shellProcess?.HasExited == false)
                {
                    LoggerHelper.Info($"更新器已通过 macOS shell 启动：方式=nohup，进程ID={shellProcess.Id}");
                }
            }
            else
            {
                // 其他系统：保持原有逻辑

                var psi = new ProcessStartInfo
                {
                    WorkingDirectory = AppContext.BaseDirectory,
                    FileName = updaterPath, // 使用完整路径
                    Arguments = $"{BuildArguments(source, target, oldName, newName)} {EscapeArgument(currentProcessId.ToString())}",
                    CreateNoWindow = true,
                    WindowStyle = ProcessWindowStyle.Hidden
                };

                LoggerHelper.Info($"更新器启动命令：{updaterPath} {BuildArguments(source, target, oldName, newName)} {EscapeArgument(currentProcessId.ToString())}");

                using var updaterProcess = Process.Start(psi);
                if (updaterProcess?.HasExited == false)
                {
                    LoggerHelper.Info($"更新器已启动：进程ID={updaterProcess.Id}");
                }
            }
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"启动更新器失败：原因={ex.Message}", ex);
            throw;
        }
        finally
        {
            // 给更新器一些时间启动
            await Task.Delay(1000);
            DispatcherHelper.PostOnMainThread(Instances.RootView.BeforeClosed);
            Instances.ShutdownApplication();
        }
    }


    private static string CreateVersionBackup(string dir)
    {
        var backupPath = Path.Combine(AppContext.BaseDirectory, dir);

        Directory.CreateDirectory(backupPath);
        return backupPath;
    }

    async private static Task ReplaceFilesWithRetry(string sourceDir, string backupDir, int maxRetry = 3)
    {
        foreach (var file in Directory.EnumerateFiles(sourceDir, "*", SearchOption.AllDirectories))
        {
            var relativePath = Path.GetRelativePath(sourceDir, file);
            var targetPath = Path.Combine(AppContext.BaseDirectory, relativePath);
            var backupPath = Path.Combine(backupDir, relativePath);

            for (int i = 0; i < maxRetry; i++)
            {
                try
                {
                    if (File.Exists(targetPath))
                    {
                        Directory.CreateDirectory(Path.GetDirectoryName(backupPath));
                        File.Move(targetPath, backupPath, overwrite: true);
                    }
                    // 确保目标目录存在
                    var destDir = Path.GetDirectoryName(targetPath);
                    if (!Directory.Exists(destDir)) Directory.CreateDirectory(destDir);

                    File.Move(file, targetPath, overwrite: true);
                    break;
                }
                catch (IOException ex) when (i < maxRetry - 1)
                {
                    await Task.Delay(1000 * (i + 1));
                    LoggerHelper.Warning($"文件替换重试: {ex.Message}");
                }
            }
        }
    }

    #endregion

    [Obsolete("旧的外部更新器探测逻辑，已废弃；保留仅为兼容仍引用 ApplySecureUpdate 的旧流程。")]
    private static string FindUpdaterExecutablePath(string baseDirectory)
    {
        if (string.IsNullOrWhiteSpace(baseDirectory) || !Directory.Exists(baseDirectory))
            return string.Empty;

        var preferredNames = RuntimeInformation.IsOSPlatform(OSPlatform.Windows)
            ? new[] { "M9A.exe", "MFAUpdater.exe" }
            : new[] { "M9A", "MFAUpdater" };

        foreach (var preferredName in preferredNames)
        {
            var preferredPath = Path.Combine(baseDirectory, preferredName);
            if (File.Exists(preferredPath))
            {
                LoggerHelper.Info($"已按优先名称定位更新器：文件={preferredPath}");
                return preferredPath;
            }
        }

        try
        {
            var currentProcessPath = Process.GetCurrentProcess().MainModule?.FileName ?? string.Empty;
            var executableFiles = RuntimeInformation.IsOSPlatform(OSPlatform.Windows)
                ? Directory.EnumerateFiles(baseDirectory, "*.exe", SearchOption.TopDirectoryOnly)
                : Directory.EnumerateFiles(baseDirectory, "*", SearchOption.TopDirectoryOnly)
                    .Where(file => !Path.HasExtension(file) && IsExecutable(file));

            foreach (var executableFile in executableFiles)
            {
                if (!string.IsNullOrWhiteSpace(currentProcessPath)
                    && string.Equals(
                        Path.GetFullPath(executableFile),
                        Path.GetFullPath(currentProcessPath),
                        StringComparison.OrdinalIgnoreCase))
                    continue;

                try
                {
                    var versionInfo = FileVersionInfo.GetVersionInfo(executableFile);
                    var productName = versionInfo.ProductName ?? string.Empty;
                    var internalName = versionInfo.InternalName ?? string.Empty;
                    var originalFilename = versionInfo.OriginalFilename ?? string.Empty;
                    var fileDescription = versionInfo.FileDescription ?? string.Empty;

                    if (productName.Contains("MFAUpdater", StringComparison.OrdinalIgnoreCase)
                        || internalName.Contains("MFAUpdater", StringComparison.OrdinalIgnoreCase)
                        || originalFilename.Contains("MFAUpdater", StringComparison.OrdinalIgnoreCase)
                        || fileDescription.Contains("MFAUpdater", StringComparison.OrdinalIgnoreCase))
                    {
                        LoggerHelper.Info($"已按文件版本信息定位更新器：文件={executableFile}，OriginalFilename={originalFilename}");
                        return executableFile;
                    }
                }
                catch (Exception ex)
                {
                    LoggerHelper.Warning($"读取候选更新器版本信息失败：文件={executableFile}，原因={ex.Message}");
                }
            }
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"扫描更新器失败：目录={baseDirectory}，原因={ex.Message}");
        }

        return string.Empty;
    }

    private static void CopyFolder(string sourceFolder, string destinationFolder)
    {
        if (!Directory.Exists(destinationFolder))
        {
            Directory.CreateDirectory(destinationFolder);
        }
        var files = Directory.GetFiles(sourceFolder);
        foreach (string file in files)
        {
            string fileName = Path.GetFileName(file);
            string destinationFile = Path.Combine(destinationFolder, fileName);
            File.Copy(file, destinationFile, true);
        }
        var subDirectories = Directory.GetDirectories(sourceFolder);
        foreach (string subDirectory in subDirectories)
        {
            string subDirectoryName = Path.GetFileName(subDirectory);
            string destinationSubDirectory = Path.Combine(destinationFolder, subDirectoryName);
            CopyFolder(subDirectory, destinationSubDirectory);
        }
    }
}
