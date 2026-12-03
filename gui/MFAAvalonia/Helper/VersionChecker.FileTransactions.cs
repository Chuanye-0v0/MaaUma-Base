using MFAAvalonia.Extensions.MaaFW;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;

namespace MFAAvalonia.Helper;

public static partial class VersionChecker
{
    private static async Task StopTaskersAndAgentsForUpdateAsync()
    {
        LoggerHelper.Info("程序更新前开始停止所有 MaaTasker 和 Agent 进程。");
        await Task.Run(() =>
        {
            foreach (var processor in MaaProcessor.Processors.ToList())
            {
                try
                {
                    processor.SetTasker(requireAllStopped: true);
                }
                catch (Exception ex)
                {
                    LoggerHelper.Error($"程序更新前清理实例失败：实例ID={processor.InstanceId}，原因={ex.Message}", ex);
                    throw;
                }
            }
        });
        LoggerHelper.Info("程序更新前所有 MaaTasker 和 Agent 进程已停止。");
    }

    private static void ApplyIncrementalDeletions(MirrorChangesJson? changes, UpdateFileTransaction updateTransaction)
    {
        DeleteIncrementalFiles(changes?.Deleted, "Deleted", updateTransaction);
        DeleteIncrementalFiles(changes?.Modified, "Modified", updateTransaction);

        var directories = (changes?.DeletedDirectories ?? [])
            .Select(relativePath =>
            {
                if (!TryGetSafeUpdateTargetPath(relativePath, out var fullPath))
                    throw new InvalidDataException($"增量更新包含越界删除目录：{relativePath}");
                return (relativePath, fullPath);
            })
            .Where(item => Directory.Exists(item.fullPath))
            .OrderByDescending(item => item.fullPath.Count(c => c == Path.DirectorySeparatorChar || c == Path.AltDirectorySeparatorChar));

        foreach (var (relativePath, fullPath) in directories)
        {
            LoggerHelper.Info($"准备删除增量更新中标记为 deleted_dir 的目录：相对路径={relativePath}，目录={fullPath}");
            DeleteDirectoryForUpdate(relativePath, fullPath);
        }

        foreach (var relativePath in changes?.AddedDirectories ?? [])
        {
            if (!TryGetSafeUpdateTargetPath(relativePath, out var fullPath))
                throw new InvalidDataException($"增量更新包含越界新增目录：{relativePath}");

            LoggerHelper.Info($"准备创建增量更新中标记为 added_dir 的目录：相对路径={relativePath}，目录={fullPath}");
            Directory.CreateDirectory(fullPath);
        }
    }

    private static void DeleteIncrementalFiles(IEnumerable<string>? relativePaths, string changeType, UpdateFileTransaction updateTransaction)
    {
        foreach (var relativePath in relativePaths ?? [])
        {
            if (!TryGetSafeUpdateTargetPath(relativePath, out var fullPath))
                throw new InvalidDataException($"增量更新包含越界{changeType}路径：{relativePath}");
            if (!File.Exists(fullPath))
                continue;

            LoggerHelper.Info($"准备删除增量更新中标记为 {changeType} 的文件：文件={fullPath}");
            updateTransaction.DeleteFile(fullPath);
            if (File.Exists(fullPath))
                throw new IOException($"无法删除或备份增量更新文件：{fullPath}");
        }
    }

    private static void DeleteDirectoryForUpdate(string relativePath, string directoryPath)
    {
        const int maxRetries = 5;
        for (var attempt = 1; attempt <= maxRetries; attempt++)
        {
            try
            {
                // deleted_dir entries are processed deepest-first after their files are removed.
                // Refuse to recursively delete unexpected contents so an incomplete manifest
                // cannot remove user files or files written later in the same update.
                Directory.Delete(directoryPath, recursive: false);
                return;
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                if (attempt == maxRetries)
                    break;
                LoggerHelper.Warning($"删除增量更新目录失败，准备重试：第 {attempt}/{maxRetries} 次，目录={directoryPath}，原因={ex.Message}");
                Thread.Sleep(500 * attempt);
            }
        }

        PendingUpdateDeletionHelper.EnqueueDirectory(relativePath);
        LoggerHelper.Warning($"删除增量更新目录失败，已加入下次启动待删除清单：相对路径={relativePath}，目录={directoryPath}");
    }

    private sealed class UpdateFileTransaction : IDisposable
    {
        private sealed record FileChange(string TargetPath, string? BackupPath);

        private readonly string _backupRoot;
        private readonly List<FileChange> _changes = [];
        private int _nextBackupId;
        private bool _committed;

        public UpdateFileTransaction(string tempRoot)
        {
            _backupRoot = Path.Combine(tempRoot, $"update_rollback_{Guid.NewGuid():N}");
            Directory.CreateDirectory(_backupRoot);
        }

        public void DeleteFile(string targetPath)
        {
            if (!File.Exists(targetPath))
                return;

            var backupPath = NextBackupPath();
            File.SetAttributes(targetPath, FileAttributes.Normal);
            File.Move(targetPath, backupPath);
            _changes.Add(new FileChange(targetPath, backupPath));
        }

        public void ReplaceFile(string sourcePath, string targetPath, CancellationToken cancellationToken)
        {
            cancellationToken.ThrowIfCancellationRequested();
            var targetDirectory = Path.GetDirectoryName(targetPath);
            if (!string.IsNullOrWhiteSpace(targetDirectory))
                Directory.CreateDirectory(targetDirectory);

            var pendingPath = targetPath + ".pending_update";
            try
            {
                File.Copy(sourcePath, pendingPath, overwrite: true);
                cancellationToken.ThrowIfCancellationRequested();

                string? backupPath = null;
                if (File.Exists(targetPath))
                {
                    backupPath = NextBackupPath();
                    File.SetAttributes(targetPath, FileAttributes.Normal);
                    File.Move(targetPath, backupPath);
                }

                // Record the change before publishing the new file so rollback also covers a
                // failure between moving the old target and moving the pending file into place.
                _changes.Add(new FileChange(targetPath, backupPath));
                File.Move(pendingPath, targetPath, overwrite: true);
            }
            catch
            {
                if (File.Exists(pendingPath))
                    File.Delete(pendingPath);
                throw;
            }
        }

        public void WriteAllText(string targetPath, string content)
        {
            var stagedPath = Path.Combine(_backupRoot, $"staged_{Guid.NewGuid():N}.tmp");
            File.WriteAllText(stagedPath, content);
            ReplaceFile(stagedPath, targetPath, CancellationToken.None);
        }

        public void TrackReplacement(string targetPath, string backupPath)
        {
            _changes.Add(new FileChange(targetPath, backupPath));
        }

        public void Commit()
        {
            _committed = true;
            TryDeleteBackupRoot();
        }

        public void Dispose()
        {
            if (!_committed)
            {
                if (Rollback())
                    TryDeleteBackupRoot();
                return;
            }

            TryDeleteBackupRoot();
        }

        private string NextBackupPath() =>
            Path.Combine(_backupRoot, $"{_nextBackupId++:D8}.bak");

        private bool Rollback()
        {
            var succeeded = true;
            LoggerHelper.Warning($"更新未完成，开始回滚已修改文件：数量={_changes.Count}");
            for (var index = _changes.Count - 1; index >= 0; index--)
            {
                var change = _changes[index];
                try
                {
                    if (File.Exists(change.TargetPath))
                    {
                        File.SetAttributes(change.TargetPath, FileAttributes.Normal);
                        File.Delete(change.TargetPath);
                    }

                    if (change.BackupPath != null && File.Exists(change.BackupPath))
                    {
                        var targetDirectory = Path.GetDirectoryName(change.TargetPath);
                        if (!string.IsNullOrWhiteSpace(targetDirectory))
                            Directory.CreateDirectory(targetDirectory);
                        File.Move(change.BackupPath, change.TargetPath, overwrite: true);
                    }
                }
                catch (Exception ex)
                {
                    succeeded = false;
                    LoggerHelper.Error($"回滚更新文件失败：目标={change.TargetPath}，备份={change.BackupPath}，原因={ex.Message}", ex);
                }
            }

            if (!succeeded)
                LoggerHelper.Error($"部分更新文件回滚失败，已保留回滚目录供手动恢复：目录={_backupRoot}");
            return succeeded;
        }

        private void TryDeleteBackupRoot()
        {
            try
            {
                if (Directory.Exists(_backupRoot))
                    Directory.Delete(_backupRoot, recursive: true);
            }
            catch (Exception ex)
            {
                LoggerHelper.Warning($"清理更新回滚目录失败：目录={_backupRoot}，原因={ex.Message}");
            }
        }
    }

    static void DeleteFileWithBackup(string filePath)
    {
        if (IsCurrentProcessExecutable(filePath))
        {
            LoggerHelper.Warning($"已阻止将当前正在运行的主程序文件改名为 backupMFA：文件={filePath}");
            return;
        }

        try
        {
            File.Delete(filePath);
        }
        catch (Exception e)
        {
            LoggerHelper.Error($"删除文件失败，准备尝试备份：文件={filePath}，原因={e.Message}");
            int index = 0;
            string currentDate = DateTime.Now.ToString("yyyyMMddHHmm");
            string backupFilePath = $"{filePath}.{currentDate}.{index}.backupMFA";

            while (File.Exists(backupFilePath))
            {
                index++;
                backupFilePath = $"{filePath}.{currentDate}.{index}.backupMFA";
            }

            try
            {
                File.Move(filePath, backupFilePath);
                LoggerHelper.Info($"文件备份成功：源文件={filePath}，备份文件={backupFilePath}");
            }
            catch (Exception e1)
            {
                // 文件被锁定时，记录错误但不抛出异常，让更新流程继续
                LoggerHelper.Warning($"移动文件到备份位置失败，已跳过该文件：源文件={filePath}，目标文件={backupFilePath}，原因={e1.Message}");
            }
        }
    }

    private static bool TryGetSafeUpdateTargetPath(string baseDirectory, string relativePath, out string fullPath)
    {
        fullPath = string.Empty;
        if (string.IsNullOrWhiteSpace(baseDirectory) || string.IsNullOrWhiteSpace(relativePath))
            return false;

        try
        {
            var normalizedBaseDirectory = Path.GetFullPath(baseDirectory)
                .TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar)
                + Path.DirectorySeparatorChar;
            fullPath = Path.GetFullPath(Path.Combine(baseDirectory, relativePath));
            return fullPath.StartsWith(normalizedBaseDirectory, StringComparison.OrdinalIgnoreCase);
        }
        catch
        {
            fullPath = string.Empty;
            return false;
        }
    }

    private static void TryRenameExecutableToBackup(string executablePath, bool allowCurrentProcessExecutable = false)
    {
        if (string.IsNullOrWhiteSpace(executablePath))
            return;

        if (!allowCurrentProcessExecutable && IsCurrentProcessExecutable(executablePath))
        {
            LoggerHelper.Warning($"已阻止将当前正在运行的主程序文件改名为 backupMFA：文件={executablePath}");
            return;
        }

        try
        {
            var fullExecutablePath = Path.GetFullPath(executablePath);
            if (!File.Exists(fullExecutablePath))
            {
                LoggerHelper.Warning($"准备将旧主程序改名为 backup 时未找到文件：文件={fullExecutablePath}");
                return;
            }

            var backupPath = fullExecutablePath + ".backupMFA";
            if (File.Exists(backupPath))
            {
                try
                {
                    File.SetAttributes(backupPath, FileAttributes.Normal);
                    File.Delete(backupPath);
                }
                catch (Exception ex)
                {
                    LoggerHelper.Warning($"删除已存在的旧主程序 backupMFA 失败：文件={backupPath}，原因={ex.Message}");
                    return;
                }
            }

            File.SetAttributes(fullExecutablePath, FileAttributes.Normal);
            File.Move(fullExecutablePath, backupPath);
            LoggerHelper.Info($"旧主程序已改名为 backupMFA：源文件={fullExecutablePath}，目标文件={backupPath}");
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"将旧主程序改名为 backupMFA 失败：文件={executablePath}，原因={ex.Message}");
        }
    }

    private static string GetBackupMfaPath(string filePath)
    {
        int index = 0;
        string currentDate = DateTime.Now.ToString("yyyyMMddHHmm");
        string backupFilePath = $"{filePath}.{currentDate}.{index}.backupMFA";

        while (File.Exists(backupFilePath))
        {
            index++;
            backupFilePath = $"{filePath}.{currentDate}.{index}.backupMFA";
        }

        return backupFilePath;
    }

    private static async Task<(bool replaced, string? backupPath)> TryReplaceRunningExecutableAsync(
        string sourceFile,
        string targetFile,
        CancellationToken cancellationToken)
    {
        var maxRetries = 5;
        string? backupPath = null;
        void RestoreBackupAfterFailure()
        {
            if (backupPath == null || !File.Exists(backupPath) || File.Exists(targetFile))
                return;

            try
            {
                File.Move(backupPath, targetFile);
                backupPath = null;
            }
            catch (Exception ex)
            {
                LoggerHelper.Error($"恢复替换失败的主程序失败：目标={targetFile}，备份={backupPath}，原因={ex.Message}", ex);
            }
        }

        for (var i = 0; i < maxRetries; i++)
        {
            try
            {
                await Task.Run(() =>
                {
                    cancellationToken.ThrowIfCancellationRequested();

                    if (backupPath == null)
                    {
                        backupPath = GetBackupMfaPath(targetFile);
                        File.SetAttributes(targetFile, FileAttributes.Normal);
                        File.Move(targetFile, backupPath);
                        LoggerHelper.Info($"当前运行中的旧主程序已改名为 backupMFA：源文件={targetFile}，备份文件={backupPath}");
                    }

                    File.Copy(sourceFile, targetFile, overwrite: false);
                    File.SetAttributes(targetFile, FileAttributes.Normal);
                    LoggerHelper.Info($"新的同名主程序已复制完成：源文件={sourceFile}，目标文件={targetFile}");
                }, cancellationToken);

                return (true, backupPath);
            }
            catch (IOException ex) when (!cancellationToken.IsCancellationRequested)
            {
                LoggerHelper.Warning($"替换当前运行中的同名主程序失败，准备重试：第 {i + 1}/{maxRetries} 次，源文件={sourceFile}，目标文件={targetFile}，原因={ex.Message}");
                try
                {
                    await Task.Delay(1000, cancellationToken);
                }
                catch
                {
                    RestoreBackupAfterFailure();
                    throw;
                }
            }
            catch (UnauthorizedAccessException ex)
            {
                LoggerHelper.Warning($"替换当前运行中的同名主程序被拒绝，准备重试：第 {i + 1}/{maxRetries} 次，源文件={sourceFile}，目标文件={targetFile}，原因={ex.Message}");
                try
                {
                    await Task.Delay(1000, cancellationToken);
                }
                catch
                {
                    RestoreBackupAfterFailure();
                    throw;
                }
            }
            catch
            {
                RestoreBackupAfterFailure();
                throw;
            }
        }

        RestoreBackupAfterFailure();

        return (false, backupPath);
    }

    private static bool HasExecutableFileNameChanged(string currentExecutablePath, string nextExecutablePath)
    {
        if (string.IsNullOrWhiteSpace(currentExecutablePath) || string.IsNullOrWhiteSpace(nextExecutablePath))
            return false;

        var currentFileName = Path.GetFileName(currentExecutablePath);
        var nextFileName = Path.GetFileName(nextExecutablePath);
        return !string.Equals(currentFileName, nextFileName, StringComparison.OrdinalIgnoreCase);
    }

    private static bool IsCurrentProcessExecutable(string filePath)
    {
        if (string.IsNullOrWhiteSpace(filePath))
            return false;

        try
        {
            var currentProcessPath = Process.GetCurrentProcess().MainModule?.FileName ?? string.Empty;
            if (string.IsNullOrWhiteSpace(currentProcessPath))
                currentProcessPath = Environment.ProcessPath ?? string.Empty;

            if (string.IsNullOrWhiteSpace(currentProcessPath))
                return false;

            return string.Equals(
                Path.GetFullPath(filePath),
                Path.GetFullPath(currentProcessPath),
                StringComparison.OrdinalIgnoreCase);
        }
        catch
        {
            return false;
        }
    }

    private static bool TryGetSafeUpdateTargetPath(string relativePath, out string fullPath)
    {
        var baseDirectory = IsDataRootRelativePath(relativePath) ? AppPaths.DataRoot : AppPaths.InstallRoot;
        return TryGetSafeUpdateTargetPath(baseDirectory, relativePath, out fullPath);
    }
}
