using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using SharpCompress.Archives;
using System;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;

namespace MFAAvalonia.Helper;

public static partial class VersionChecker
{
    public sealed record LocalResourcePackageInspection(
        bool HasInterface,
        bool IsValid,
        string ResourceName,
        string CurrentVersion,
        string PackageVersion,
        string ErrorMessage);

    public static bool IsSupportedLocalResourcePackage(string packagePath)
    {
        if (string.IsNullOrWhiteSpace(packagePath))
            return false;

        var fileName = Path.GetFileName(packagePath);
        return fileName.EndsWith(".zip", StringComparison.OrdinalIgnoreCase)
               || fileName.EndsWith(".tar", StringComparison.OrdinalIgnoreCase)
               || fileName.EndsWith(".tar.gz", StringComparison.OrdinalIgnoreCase)
               || fileName.EndsWith(".tgz", StringComparison.OrdinalIgnoreCase)
               || fileName.EndsWith(".rar", StringComparison.OrdinalIgnoreCase);
    }

    public static Task<LocalResourcePackageInspection> InspectLocalResourcePackageAsync(string packagePath) =>
        Task.Run(() => InspectLocalResourcePackage(packagePath));

    private static LocalResourcePackageInspection InspectLocalResourcePackage(string packagePath)
    {
        var currentName = MaaProcessor.Interface?.Name?.Trim() ?? string.Empty;
        var currentRid = MaaProcessor.Interface?.RID?.Trim() ?? string.Empty;
        var currentVersion = MaaProcessor.Interface?.Version?.Trim() ?? string.Empty;

        try
        {
            if (!File.Exists(packagePath) || !IsSupportedLocalResourcePackage(packagePath))
                return new(false, false, string.Empty, currentVersion, string.Empty, string.Empty);

            using var archive = ArchiveFactory.Open(packagePath);
            var entries = archive.Entries
                .Where(entry => !entry.IsDirectory)
                .Select(entry => new
                {
                    Entry = entry,
                    Path = NormalizeArchiveEntryPath(entry.Key)
                })
                .Where(item => !string.IsNullOrWhiteSpace(item.Path))
                .ToList();

            var interfaceEntry = entries
                .Where(item => IsSupportedPackageInterfacePath(item.Path))
                .OrderBy(item => item.Path.Count(character => character == '/'))
                .FirstOrDefault();
            if (interfaceEntry == null)
                return new(false, false, string.Empty, currentVersion, string.Empty, string.Empty);

            var packageRoot = interfaceEntry.Path[..^"interface.json".Length];
            var hasResourceContent = entries.Any(item =>
                item.Path.StartsWith($"{packageRoot}resource/", StringComparison.OrdinalIgnoreCase));
            var hasIncrementalManifest = entries.Any(item =>
                item.Path.Equals($"{packageRoot}changes.json", StringComparison.OrdinalIgnoreCase));
            if (!hasResourceContent && !hasIncrementalManifest)
            {
                return new(true, false, string.Empty, currentVersion, string.Empty,
                    LangKeys.DroppedResourcePackageInvalid.ToLocalization());
            }

            JObject packageInterface;
            try
            {
                using var entryStream = interfaceEntry.Entry.OpenEntryStream();
                using var reader = new StreamReader(entryStream, Encoding.UTF8, true);
                packageInterface = JObject.Parse(reader.ReadToEnd(), new JsonLoadSettings
                {
                    CommentHandling = CommentHandling.Ignore,
                    LineInfoHandling = LineInfoHandling.Load
                });
            }
            catch (Exception ex)
            {
                LoggerHelper.Warning($"拖拽资源包 interface.json 解析失败：文件={packagePath}，原因={ex.Message}");
                return new(true, false, string.Empty, currentVersion, string.Empty,
                    LangKeys.DroppedResourcePackageInvalid.ToLocalization());
            }

            var packageName = packageInterface["name"]?.ToString().Trim() ?? string.Empty;
            var packageRid = packageInterface["mirrorchyan_rid"]?.ToString().Trim() ?? string.Empty;
            var packageVersion = packageInterface["version"]?.ToString().Trim() ?? string.Empty;
            var displayName = !string.IsNullOrWhiteSpace(packageName)
                ? packageName
                : !string.IsNullOrWhiteSpace(currentName)
                    ? currentName
                    : packageRid;

            if (!string.IsNullOrWhiteSpace(currentRid) && !string.IsNullOrWhiteSpace(packageRid))
            {
                if (!packageRid.Equals(currentRid, StringComparison.OrdinalIgnoreCase))
                {
                    return new(true, false, displayName, currentVersion, packageVersion,
                        LangKeys.DroppedResourceRidMismatch.ToLocalizationFormatted(false, packageRid, currentRid));
                }
            }
            else if (string.IsNullOrWhiteSpace(currentName)
                     || string.IsNullOrWhiteSpace(packageName)
                     || !packageName.Equals(currentName, StringComparison.OrdinalIgnoreCase))
            {
                return new(true, false, displayName, currentVersion, packageVersion,
                    LangKeys.DroppedResourceNameMismatch.ToLocalizationFormatted(false, packageName, currentName));
            }

            if (!TryCompareVersions(packageVersion, currentVersion, out var versionComparison))
            {
                return new(true, false, displayName, currentVersion, packageVersion,
                    LangKeys.DroppedResourcePackageInvalid.ToLocalization());
            }

            if (versionComparison < 0)
            {
                return new(true, false, displayName, currentVersion, packageVersion,
                    LangKeys.DroppedResourceVersionTooLow.ToLocalizationFormatted(false, packageVersion, currentVersion));
            }

            // TODO: Use the currently loaded MaaFramework to preflight package resources and agents.
            return new(true, true, displayName, currentVersion, packageVersion, string.Empty);
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"检查拖拽资源包失败：文件={packagePath}，原因={ex.Message}", ex);
            return new(false, false, string.Empty, currentVersion, string.Empty, string.Empty);
        }
    }

    private static string NormalizeArchiveEntryPath(string entryPath) =>
        (entryPath ?? string.Empty).Replace('\\', '/').TrimStart('/');

    private static bool IsSupportedPackageInterfacePath(string entryPath)
    {
        var segments = entryPath.Split('/', StringSplitOptions.RemoveEmptyEntries);
        if (segments.Length == 1)
            return segments[0].Equals("interface.json", StringComparison.OrdinalIgnoreCase);
        if (segments.Length == 2)
            return segments[1].Equals("interface.json", StringComparison.OrdinalIgnoreCase);
        return segments.Length == 3
               && segments[1].Equals("assets", StringComparison.OrdinalIgnoreCase)
               && segments[2].Equals("interface.json", StringComparison.OrdinalIgnoreCase);
    }

    private static bool IsEnvEnabled(string envName)
    {
        var value = Environment.GetEnvironmentVariable(envName);
        if (string.IsNullOrWhiteSpace(value))
            return false;
        return value == "1"
            || value.Equals("true", StringComparison.OrdinalIgnoreCase)
            || value.Equals("yes", StringComparison.OrdinalIgnoreCase)
            || value.Equals("on", StringComparison.OrdinalIgnoreCase);
    }

    private static void LogResourceUpdateDebugSummary(
        string stage,
        string latestVersion,
        string localVersion,
        string tempZipFilePath,
        string tempExtractDir,
        string originPath,
        string targetRoot,
        bool isGithub,
        bool isFull,
        bool isIncrementalPackage,
        bool debugEnabled,
        bool dryRun)
    {
        if (!debugEnabled)
            return;

        LoggerHelper.Info(
            $"[UpdateResourceDebug] stage={stage}, localVersion={localVersion}, latestVersion={latestVersion}, " +
            $"source={(isGithub ? "GitHub" : "Mirror")}, mode={(isFull ? "Full" : "Incremental")}, " +
            $"incrementalPackage={isIncrementalPackage}, dryRun={dryRun}, tempZip={tempZipFilePath}, " +
            $"tempExtractDir={tempExtractDir}, originPath={originPath}, targetRoot={targetRoot}");
    }

    private static void WriteResourceUpdateDebugManifest(
        string tempPath,
        string latestVersion,
        string localVersion,
        string downloadUrl,
        string tempZipFilePath,
        string tempExtractDir,
        string originPath,
        string interfacePath,
        bool isGithub,
        bool isFull,
        bool isIncrementalPackage,
        bool debugEnabled,
        bool dryRun)
    {
        if (!debugEnabled)
            return;

        try
        {
            var manifestPath = Path.Combine(tempPath, "update-resource-debug.json");
            var manifest = new
            {
                createdAt = DateTime.Now,
                localVersion,
                latestVersion,
                source = isGithub ? "GitHub" : "Mirror",
                mode = isFull ? "Full" : "Incremental",
                isIncrementalPackage,
                dryRun,
                dataRoot = AppPaths.DataRoot,
                resourceRoot = AppPaths.ResourceDirectory,
                agentRoot = AppPaths.AgentDirectory,
                downloadUrl,
                tempZipFilePath,
                tempExtractDir,
                originPath,
                interfacePath
            };

            File.WriteAllText(manifestPath, JsonConvert.SerializeObject(manifest, Formatting.Indented));
            LoggerHelper.Info($"[UpdateResourceDebug] 已写入调试清单：{manifestPath}");
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"[UpdateResourceDebug] 写入调试清单失败：{ex.Message}");
        }
    }

    private static string GetLocalPackageExtractDirectory(string localPackagePath)
    {
        var normalizedPackagePath = Path.GetFullPath(localPackagePath);
        var pathHash = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(normalizedPackagePath)))[..12]
            .ToLowerInvariant();
        return Path.Combine(AppPaths.TempResourceDirectory, $"local_package_{pathHash}_extracted");
    }

    private static async Task UpdateResourceFromLocalPackageCoreAsync(string packagePath, string currentVersion)
    {
        var extractDirectory = GetLocalPackageExtractDirectory(packagePath);
        try
        {
            await UpdateResource(
                    false,
                    currentVersion: currentVersion,
                    localPackagePath: packagePath)
                .ConfigureAwait(false);
        }
        finally
        {
            CleanupLocalPackageExtractDirectory(extractDirectory);
        }
    }

    private static void CleanupLocalPackageExtractDirectory(string extractDirectory)
    {
        try
        {
            if (!Directory.Exists(extractDirectory))
                return;

            Directory.Delete(extractDirectory, true);
            LoggerHelper.Info($"已清理本地资源包解压目录：目录={extractDirectory}");
        }
        catch (Exception ex)
        {
            // App startup also clears temp_res, so a locked directory is cleaned on the next launch.
            LoggerHelper.Warning($"清理本地资源包解压目录失败，将在下次启动时重试：目录={extractDirectory}，原因={ex.Message}");
        }
    }
}
