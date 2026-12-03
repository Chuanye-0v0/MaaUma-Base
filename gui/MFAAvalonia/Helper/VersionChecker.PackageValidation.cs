using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;

namespace MFAAvalonia.Helper;

public static partial class VersionChecker
{
    public class MirrorChangesJson
    {
        [JsonProperty("modified")] public List<string>? Modified;
        [JsonProperty("deleted")] public List<string>? Deleted;
        [JsonProperty("added")] public List<string>? Added;
        [JsonProperty("deleted_dir")] public List<string>? DeletedDirectories;
        [JsonProperty("added_dir")] public List<string>? AddedDirectories;
        [JsonExtensionData]
        public Dictionary<string, object>? AdditionalData { get; set; } = new();
    }

    private static bool ValidateExtractedResourcePackage(
        string tempExtractDir,
        bool isIncrementalPackage,
        out string originPath,
        out string interfacePath,
        out string resourceDirPath,
        out string validationMessage)
    {
        var candidateRoots = GetResourcePackageCandidateRoots(tempExtractDir);

        originPath = tempExtractDir;
        interfacePath = Path.Combine(tempExtractDir, "interface.json");
        resourceDirPath = Path.Combine(tempExtractDir, "resource");
        validationMessage = string.Empty;

        if (!isIncrementalPackage
            && TryFindFullResourcePackageRoot(tempExtractDir, out var fullPackageRoot,
                out var fullPackageInterfacePath, out var fullPackageResourcePath))
        {
            originPath = fullPackageRoot;
            interfacePath = fullPackageInterfacePath;
            resourceDirPath = fullPackageResourcePath;
        }
        else foreach (var candidateRoot in candidateRoots)
        {
            var candidateInterfacePath = Path.Combine(candidateRoot, "interface.json");
            var candidateResourcePath = Path.Combine(candidateRoot, "resource");
            var hasInterface = File.Exists(candidateInterfacePath);
            var hasResourceDir = Directory.Exists(candidateResourcePath);
            var hasChanges = File.Exists(Path.Combine(candidateRoot, "changes.json"));
            var hasPatchFiles = Directory.Exists(candidateRoot)
                && Directory.EnumerateFiles(candidateRoot, "*", SearchOption.AllDirectories)
                    .Any(file => !Path.GetFileName(file).Equals("changes.json", StringComparison.OrdinalIgnoreCase));

            if (hasInterface || hasResourceDir || hasChanges || hasPatchFiles)
            {
                originPath = candidateRoot;
                interfacePath = candidateInterfacePath;
                resourceDirPath = candidateResourcePath;
                break;
            }
        }

        if (!Directory.Exists(originPath))
        {
            validationMessage = $"资源包目录不存在: {originPath}";
            return false;
        }

        if (!isIncrementalPackage && !File.Exists(interfacePath))
        {
            validationMessage = "资源包缺少 interface.json";
            return false;
        }

        if (!isIncrementalPackage && !Directory.Exists(resourceDirPath))
        {
            validationMessage = "资源包缺少 resource 目录";
            return false;
        }

        if (File.Exists(interfacePath))
        {
            try
            {
                _ = JObject.Parse(File.ReadAllText(interfacePath), new JsonLoadSettings
                {
                    CommentHandling = CommentHandling.Ignore,
                    LineInfoHandling = LineInfoHandling.Load
                });
            }
            catch (Exception ex)
            {
                validationMessage = $"资源包中的 interface.json 无法解析: {ex.Message}";
                return false;
            }
        }

        if (isIncrementalPackage)
        {
            bool hasResourceDir = Directory.Exists(resourceDirPath);
            bool hasInterface = File.Exists(interfacePath);
            bool hasPatchFiles = Directory.EnumerateFiles(originPath, "*", SearchOption.AllDirectories)
                .Any(file => !Path.GetFileName(file).Equals("changes.json", StringComparison.OrdinalIgnoreCase));

            if (!hasResourceDir && !hasInterface && !hasPatchFiles)
            {
                validationMessage = "增量资源包不包含可应用的更新内容";
                return false;
            }
        }

        return true;
    }

    private static bool TryCompareVersions(string leftVersion, string rightVersion, out int comparison)
    {
        comparison = 0;
        if (string.IsNullOrWhiteSpace(leftVersion) || string.IsNullOrWhiteSpace(rightVersion))
            return false;

        const string versionPattern = @"^[vV]?\d+(?:\.\d+)?(?:\.\d+)?(?:-[0-9a-zA-Z\-\.]+)?(?:\+[0-9a-zA-Z\-\.]+)?$";
        if (!Regex.IsMatch(leftVersion.Trim(), versionPattern)
            || !Regex.IsMatch(rightVersion.Trim(), versionPattern))
            return false;

        try
        {
            comparison = ParseAndNormalizeVersion(leftVersion).ComparePrecedenceTo(ParseAndNormalizeVersion(rightVersion));
            return true;
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"比较拖拽资源包版本失败：package={leftVersion}, current={rightVersion}, reason={ex.Message}");
            return false;
        }
    }

    private static IReadOnlyList<string> GetResourcePackageCandidateRoots(string extractDirectory)
    {
        var candidateRoots = new List<string>
        {
            extractDirectory,
            Path.Combine(extractDirectory, "assets")
        };

        try
        {
            var directChildDirectories = Directory.Exists(extractDirectory)
                ? Directory.GetDirectories(extractDirectory, "*", SearchOption.TopDirectoryOnly)
                : [];

            if (directChildDirectories.Length == 1)
            {
                candidateRoots.Add(directChildDirectories[0]);
                candidateRoots.Add(Path.Combine(directChildDirectories[0], "assets"));
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or System.Security.SecurityException)
        {
            LoggerHelper.Debug($"无法枚举资源包子目录，继续检查默认目录：{ex.Message}");
        }

        return candidateRoots
            .Where(path => !string.IsNullOrWhiteSpace(path))
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .ToList();
    }

    private static bool TryFindFullResourcePackageRoot(
        string extractDirectory,
        out string packageRoot,
        out string interfacePath,
        out string resourceDirectory)
    {
        foreach (var candidateRoot in GetResourcePackageCandidateRoots(extractDirectory))
        {
            var candidateInterface = Path.Combine(candidateRoot, "interface.json");
            var candidateResource = Path.Combine(candidateRoot, "resource");
            if (!File.Exists(candidateInterface) || !Directory.Exists(candidateResource))
                continue;

            packageRoot = candidateRoot;
            interfacePath = candidateInterface;
            resourceDirectory = candidateResource;
            return true;
        }

        packageRoot = extractDirectory;
        interfacePath = Path.Combine(extractDirectory, "interface.json");
        resourceDirectory = Path.Combine(extractDirectory, "resource");
        return false;
    }

    private static bool ContainsCoreApplicationFiles(string packageRoot)
    {
        if (string.IsNullOrWhiteSpace(packageRoot) || !Directory.Exists(packageRoot))
            return false;

        foreach (var file in Directory.EnumerateFiles(packageRoot, "*", SearchOption.AllDirectories))
        {
            var relativePath = Path.GetRelativePath(packageRoot, file);
            if (IsCoreApplicationFile(relativePath))
                return true;
        }

        return false;
    }

    private static bool IsDataRootRelativePath(string relativePath)
    {
        if (string.IsNullOrWhiteSpace(relativePath))
            return false;

        var normalized = relativePath.Replace('\\', '/').TrimStart('/');
        var fileName = Path.GetFileName(normalized);

        if (normalized.StartsWith("resource/", StringComparison.OrdinalIgnoreCase)
            || normalized.StartsWith("agent/", StringComparison.OrdinalIgnoreCase)
            || normalized.StartsWith("backup/", StringComparison.OrdinalIgnoreCase))
            return true;

        return fileName.Equals("interface.json", StringComparison.OrdinalIgnoreCase)
               || fileName.Equals("interface.jsonc", StringComparison.OrdinalIgnoreCase)
               || fileName.Equals("changes.json", StringComparison.OrdinalIgnoreCase);
    }

    private static bool IsCoreApplicationFile(string relativePath)
    {
        if (string.IsNullOrWhiteSpace(relativePath))
            return false;

        var normalized = relativePath.Replace('\\', '/').TrimStart('/');
        var fileName = Path.GetFileName(normalized);

        if (normalized.StartsWith("runtimes/", StringComparison.OrdinalIgnoreCase)
            || normalized.StartsWith("libs/", StringComparison.OrdinalIgnoreCase))
            return true;

        if (fileName.Equals("MFAAvalonia.dll", StringComparison.OrdinalIgnoreCase)
            || fileName.Equals("MFAAvalonia.deps.json", StringComparison.OrdinalIgnoreCase)
            || fileName.Equals("MFAAvalonia.runtimeconfig.json", StringComparison.OrdinalIgnoreCase)
            || IsCurrentProcessExecutableFileName(fileName)
            || fileName.Equals("MFAUpdater", StringComparison.OrdinalIgnoreCase)
            || fileName.Equals("MFAUpdater.exe", StringComparison.OrdinalIgnoreCase))
            return true;

        if (fileName.EndsWith(".exe", StringComparison.OrdinalIgnoreCase)
            && fileName.Contains("MFAAvalonia", StringComparison.OrdinalIgnoreCase))
            return true;

        return false;
    }

    private static bool IsCurrentProcessExecutableFileName(string fileName)
    {
        if (string.IsNullOrWhiteSpace(fileName))
            return false;

        try
        {
            var currentProcessPath = Process.GetCurrentProcess().MainModule?.FileName ?? string.Empty;
            if (string.IsNullOrWhiteSpace(currentProcessPath))
                currentProcessPath = Environment.ProcessPath ?? string.Empty;

            if (string.IsNullOrWhiteSpace(currentProcessPath))
                return false;

            return fileName.Equals(Path.GetFileName(currentProcessPath), StringComparison.OrdinalIgnoreCase);
        }
        catch
        {
            return false;
        }
    }
}
