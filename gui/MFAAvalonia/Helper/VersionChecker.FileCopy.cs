using Avalonia.Controls;
using MFAAvalonia.Configuration;
using MFAAvalonia.ViewModels.Windows;
using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;

namespace MFAAvalonia.Helper;

public static partial class VersionChecker
{
    /// <summary>
    /// 将源目录（newPath）的所有内容复制到目标目录（oldPath）
    /// 1. 缺失的目标目录自动创建
    /// 2. 目标文件已存在时，先调用 DeleteFileWithBackup 备份删除
    /// 3. 复制后设置目标文件为普通属性（Normal）
    /// 4. 支持进度显示、公告文件特殊处理、取消操作
    /// </summary>
    /// <param name="newPath">源目录路径（要复制的目录）</param>
    /// <param name="oldPath">目标目录路径（复制到的目录）</param>
    /// <param name="progressBar">进度条控件（用于显示复制进度）</param>
    /// <param name="saveAnnouncement">是否启用公告文件特殊处理</param>
    /// <param name="cancellationToken">取消令牌（用于中断复制操作）</param>
    public async static Task CopyAndDelete(
        string newPath,
        string oldPath,
        ProgressBar? progressBar = null,
        bool saveAnnouncement = false,
        CancellationToken cancellationToken = default,
        bool skipCoreApplicationFiles = false)
    {
        // 1. 参数合法性验证（保持原有逻辑，空路径/源目录不存在直接返回）
        if (string.IsNullOrWhiteSpace(newPath) || string.IsNullOrWhiteSpace(oldPath) || !Directory.Exists(newPath))
            return;

        // 2. 统计源目录总文件数（用于进度条初始化）
        int totalFileCount = Directory.EnumerateFiles(newPath, "*", SearchOption.AllDirectories)
            .Count(file => !skipCoreApplicationFiles
                           || !IsCoreApplicationFile(Path.GetRelativePath(newPath, file)));

        // 3. 初始化进度条（UI操作需通过 Invoke 确保线程安全）
        DispatcherHelper.PostOnMainThread(() =>
        {
            progressBar?.Maximum = 100;
            progressBar?.Value = 0;
            progressBar?.IsVisible = true;
        });

        // 4. 进度计数器（递归中共享进度状态，避免线程安全问题）
        var progressCounter = new ProgressCounter()
        {
            Total = totalFileCount
        };

        try
        {
            // 5. 递归复制目录（核心逻辑，异步支持）
            await CopyDirectoryRecursively(
                newPath, oldPath, newPath, progressBar, saveAnnouncement, cancellationToken, progressCounter, skipCoreApplicationFiles);
        }
        catch (OperationCanceledException)
        {
            // 取消操作时可添加日志或后续处理
            DispatcherHelper.PostOnMainThread(() => progressBar?.IsVisible = false);
            throw; // 如需上层处理取消异常，可抛出；否则直接捕获忽略
        }

        // 6. 复制完成隐藏进度条
        DispatcherHelper.PostOnMainThread(() => progressBar?.IsVisible = false);
    }

    private async static Task CopyUpdatePayload(
        string sourceRoot,
        ProgressBar? progressBar = null,
        bool saveAnnouncement = false,
        CancellationToken cancellationToken = default,
        bool copyDataFiles = true,
        bool copyInstallFiles = true,
        string? installTargetRootOverride = null,
        bool continueOnCopyFailure = false,
        bool skipRunningExecutable = false,
        UpdateFileTransaction? updateTransaction = null)
    {
        if (string.IsNullOrWhiteSpace(sourceRoot) || !Directory.Exists(sourceRoot))
            return;

        var files = Directory.EnumerateFiles(sourceRoot, "*", SearchOption.AllDirectories)
            .Select(file => new
            {
                SourceFile = file,
                RelativePath = Path.GetRelativePath(sourceRoot, file)
            })
            .Where(item =>
            {
                var isDataFile = IsDataRootRelativePath(item.RelativePath);
                return (copyDataFiles && isDataFile) || (copyInstallFiles && !isDataFile);
            })
            .ToList();

        DispatcherHelper.PostOnMainThread(() =>
        {
            progressBar?.Maximum = 100;
            progressBar?.Value = 0;
            progressBar?.IsVisible = true;
        });

        var progressCounter = new ProgressCounter
        {
            Total = files.Count
        };

        foreach (var item in files)
        {
            cancellationToken.ThrowIfCancellationRequested();

            var isDataFile = IsDataRootRelativePath(item.RelativePath);
            var targetRoot = isDataFile
                ? AppPaths.DataRoot
                : installTargetRootOverride ?? AppPaths.InstallRoot;
            var targetFile = Path.Combine(targetRoot, item.RelativePath);
            var currentProcessPath = Process.GetCurrentProcess().MainModule?.FileName ?? string.Empty;
            if (skipRunningExecutable
                && !string.IsNullOrWhiteSpace(currentProcessPath)
                && string.Equals(
                    Path.GetFullPath(targetFile),
                    Path.GetFullPath(currentProcessPath),
                    StringComparison.OrdinalIgnoreCase))
            {
                var replacement = await TryReplaceRunningExecutableAsync(item.SourceFile, targetFile, cancellationToken);
                if (!replacement.replaced)
                {
                    if (!continueOnCopyFailure)
                        throw new IOException($"替换当前正在运行的同名主程序失败：{targetFile}");

                    LoggerHelper.Warning($"替换当前正在运行的同名主程序失败，已按继续模式跳过：文件={targetFile}");
                    progressCounter.Current++;
                    DispatcherHelper.PostOnMainThread(() =>
                    {
                        if (progressBar == null || progressCounter.Total <= 0)
                            return;

                        var percentage = Math.Round((progressCounter.Current * 100.0) / progressCounter.Total, 1);
                        progressBar.Value = Math.Min(percentage, 100);
                    });
                    continue;
                }

                if (updateTransaction != null && replacement.backupPath != null)
                    updateTransaction.TrackReplacement(targetFile, replacement.backupPath);

                progressCounter.Current++;
                DispatcherHelper.PostOnMainThread(() =>
                {
                    if (progressBar == null || progressCounter.Total <= 0)
                        return;

                    var percentage = Math.Round((progressCounter.Current * 100.0) / progressCounter.Total, 1);
                    progressBar.Value = Math.Min(percentage, 100);
                });
                continue;
            }

            var targetDir = Path.GetDirectoryName(targetFile);
            if (!string.IsNullOrWhiteSpace(targetDir) && !Directory.Exists(targetDir))
                Directory.CreateDirectory(targetDir);

            if (saveAnnouncement
                && targetFile.Contains(AnnouncementViewModel.AnnouncementFolder, StringComparison.OrdinalIgnoreCase)
                && Path.GetExtension(item.SourceFile).Equals(".md", StringComparison.OrdinalIgnoreCase))
            {
                await HandleAnnouncementFile(item.SourceFile, targetFile, cancellationToken);
            }

            var maxRetries = 5;
            var copySuccess = false;
            for (var i = 0; i < maxRetries; i++)
            {
                try
                {
                    await Task.Run(() =>
                    {
                        cancellationToken.ThrowIfCancellationRequested();
                        if (updateTransaction != null)
                        {
                            updateTransaction.ReplaceFile(item.SourceFile, targetFile, cancellationToken);
                        }
                        else
                        {
                            var tempTarget = targetFile + ".pending_update";
                            try
                            {
                                File.Copy(item.SourceFile, tempTarget, overwrite: true);
                            }
                            catch
                            {
                                if (File.Exists(tempTarget)) File.Delete(tempTarget);
                                throw;
                            }
                            if (File.Exists(targetFile))
                                DeleteFileWithBackup(targetFile);
                            File.Move(tempTarget, targetFile, overwrite: true);
                        }
                    }, cancellationToken);

                    File.SetAttributes(targetFile, FileAttributes.Normal);
                    copySuccess = true;
                    break;
                }
                catch (IOException ex) when (!cancellationToken.IsCancellationRequested)
                {
                    LoggerHelper.Warning($"复制文件失败，准备重试：第 {i + 1}/{maxRetries} 次，源文件={item.SourceFile}，目标文件={targetFile}，原因={ex.Message}");
                    await Task.Delay(1000, cancellationToken);
                }
                catch (UnauthorizedAccessException ex)
                {
                    LoggerHelper.Warning($"复制文件被拒绝，准备重试：第 {i + 1}/{maxRetries} 次，源文件={item.SourceFile}，目标文件={targetFile}，原因={ex.Message}");
                    await Task.Delay(1000, cancellationToken);
                }
            }

            if (!copySuccess)
            {
                if (continueOnCopyFailure)
                {
                    LoggerHelper.Warning($"复制文件失败，已按继续模式跳过：源文件={item.SourceFile}，目标文件={targetFile}");
                    progressCounter.Current++;
                    DispatcherHelper.PostOnMainThread(() =>
                    {
                        if (progressBar == null || progressCounter.Total <= 0)
                            return;

                        var percentage = Math.Round((progressCounter.Current * 100.0) / progressCounter.Total, 1);
                        progressBar.Value = Math.Min(percentage, 100);
                    });
                    continue;
                }

                throw new IOException($"Failed to copy file after {maxRetries} attempts: {item.SourceFile} -> {targetFile}");
            }

            progressCounter.Current++;
            DispatcherHelper.PostOnMainThread(() =>
            {
                if (progressBar == null || progressCounter.Total <= 0)
                    return;

                var percentage = Math.Round((progressCounter.Current * 100.0) / progressCounter.Total, 1);
                progressBar.Value = Math.Min(percentage, 100);
            });
        }

        DispatcherHelper.PostOnMainThread(() => progressBar?.IsVisible = false);
    }

    /// <summary>
    /// 递归复制目录内容（核心异步逻辑）
    /// </summary>
    async private static Task CopyDirectoryRecursively(
        string sourceDir,
        string targetDir,
        string sourceRootDir,
        ProgressBar? progressBar,
        bool saveAnnouncement,
        CancellationToken cancellationToken,
        ProgressCounter progressCounter,
        bool skipCoreApplicationFiles)
    {
        // 响应取消请求
        cancellationToken.ThrowIfCancellationRequested();

        // 7. 自动创建目标目录（含所有父目录）
        if (!Directory.Exists(targetDir))
        {
            Directory.CreateDirectory(targetDir);
        }

        // 8. 遍历并复制当前目录下的所有文件
        foreach (string sourceFile in Directory.GetFiles(sourceDir))
        {
            cancellationToken.ThrowIfCancellationRequested();

            string fileName = Path.GetFileName(sourceFile);
            string relativePath = Path.GetRelativePath(sourceRootDir, sourceFile);
            if (skipCoreApplicationFiles && IsCoreApplicationFile(relativePath))
            {
                LoggerHelper.Warning($"已跳过复制核心程序文件到资源目录：相对路径={relativePath}");
                continue;
            }
            string targetFile = Path.Combine(targetDir, fileName);

            // 9. 公告文件特殊处理（仅当 saveAnnouncement 为 true 时执行）
            if (saveAnnouncement
                && targetFile.Contains(AnnouncementViewModel.AnnouncementFolder, StringComparison.OrdinalIgnoreCase)
                && Path.GetExtension(fileName).Equals(".md", StringComparison.OrdinalIgnoreCase))
            {
                await HandleAnnouncementFile(sourceFile, targetFile, cancellationToken);
            }

            // 10 & 11. 异步复制文件（含重试机制）
            int maxRetries = 5;
            bool copySuccess = false;
            for (int i = 0; i < maxRetries; i++)
            {
                try
                {
                    await Task.Run(() =>
                    {
                        cancellationToken.ThrowIfCancellationRequested();
                        var tempTarget = targetFile + ".pending_update";
                        try
                        {
                            File.Copy(sourceFile, tempTarget, overwrite: true);
                        }
                        catch
                        {
                            if (File.Exists(tempTarget)) File.Delete(tempTarget);
                            throw;
                        }
                        if (File.Exists(targetFile))
                            DeleteFileWithBackup(targetFile);
                        File.Move(tempTarget, targetFile, overwrite: true);
                    }, cancellationToken);

                    // 12. 设置目标文件为普通属性（清除只读/隐藏等限制）
                    File.SetAttributes(targetFile, FileAttributes.Normal);
                    copySuccess = true;
                    break;
                }
                catch (IOException ex) when (!cancellationToken.IsCancellationRequested)
                {
                    // 文件被锁定时，记录警告并重试
                    LoggerHelper.Warning($"复制文件失败，准备重试：第 {i + 1}/{maxRetries} 次，源文件={sourceFile}，目标文件={targetFile}，原因={ex.Message}");
                    await Task.Delay(1000, cancellationToken);
                }
                catch (UnauthorizedAccessException ex)
                {
                    // 权限不足时，记录警告并重试
                    LoggerHelper.Warning($"复制文件被拒绝，准备重试：第 {i + 1}/{maxRetries} 次，源文件={sourceFile}，目标文件={targetFile}，原因={ex.Message}");
                    await Task.Delay(1000, cancellationToken);
                }
            }

            if (!copySuccess)
            {
                throw new IOException($"Failed to copy file after {maxRetries} attempts: {sourceFile} -> {targetFile}");
            }

            // 13. 更新进度条（线程安全）
            progressCounter.Current++;
            DispatcherHelper.PostOnMainThread(() =>
            {
                double percentage = Math.Round((progressCounter.Current * 100.0) / progressCounter.Total, 1);
                // 确保百分比不超过100（防止极端情况下的计算误差）
                progressBar.Value = Math.Min(percentage, 100);
            });
        }

        // 14. 递归处理所有子目录
        foreach (string sourceSubDir in Directory.GetDirectories(sourceDir))
        {
            cancellationToken.ThrowIfCancellationRequested();

            string subDirName = Path.GetFileName(sourceSubDir);
            string targetSubDir = Path.Combine(targetDir, subDirName);

            await CopyDirectoryRecursively(
                sourceSubDir, targetSubDir, sourceRootDir, progressBar, saveAnnouncement, cancellationToken, progressCounter, skipCoreApplicationFiles);
        }
    }

    /// <summary>
    /// 公告文件特殊处理（内容对比 + 配置更新）
    /// </summary>
    async private static Task HandleAnnouncementFile(
        string sourceFile,
        string targetFile,
        CancellationToken cancellationToken)
    {
        if (File.Exists(targetFile))
        {
            // 异步读取文件内容（避免IO阻塞）
            string sourceContent = await File.ReadAllTextAsync(sourceFile, cancellationToken);
            string destContent = await File.ReadAllTextAsync(targetFile, cancellationToken);

            // 内容不一致时，重置公告不显示配置
            if (!string.Equals(sourceContent, destContent, StringComparison.Ordinal))
            {
                GlobalConfiguration.SetValue(ConfigurationKeys.DoNotShowAnnouncementAgain, bool.FalseString);
            }
        }
        else
        {
            // 目标文件不存在，直接重置配置
            GlobalConfiguration.SetValue(ConfigurationKeys.DoNotShowAnnouncementAgain, bool.FalseString);
        }
    }

    /// <summary>
    /// 进度计数器（用于递归中共享进度状态）
    /// </summary>
    private class ProgressCounter
    {
        public int Current { get; set; } = 0;
        public int Total { get; set; } = 0;
    }
}
