using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public static class PacerConfigTransfer
{
    public const string BuildConfigSchema = "uma.pacer_build_config.v1";

    private const int MaxZipFiles = 500;
    private const long MaxZipBytes = 50L * 1024 * 1024;
    private const long MaxFallbackJsonBytes = 10L * 1024 * 1024;
    private static readonly Regex PackIdRegex = new("^[A-Za-z0-9_-]{1,64}$", RegexOptions.Compiled);
    private static readonly string[] SecretKeys = { "api_key", "token", "secret" };

    public sealed record InstalledPackInfo(
        string PackId,
        string DisplayName,
        string Version,
        int BuildPresetCount,
        string TargetDir,
        string? BackupDir
    );

    public sealed record ZipImportOutcome(
        IReadOnlyList<InstalledPackInfo> InstalledPacks,
        IReadOnlyList<JObject> ImportedBuilds
    );

    public static string SanitizeFileName(string? name)
    {
        var raw = (name ?? "").Trim();
        if (raw.Length == 0)
            return "培养方案";
        var invalid = Path.GetInvalidFileNameChars();
        var cleaned = new string(raw.Where(c => Array.IndexOf(invalid, c) < 0).ToArray()).Trim().Trim('.');
        return cleaned.Length == 0 ? "培养方案" : cleaned;
    }

    public static JObject CreateExportEnvelope(JObject sourceBuild)
    {
        if (sourceBuild == null)
            throw new ArgumentNullException(nameof(sourceBuild));

        var cleanBuild = (JObject)sourceBuild.DeepClone();
        cleanBuild.Remove("id");
        cleanBuild.Remove("legacy_slots");

        if (cleanBuild["mode_settings"] is JObject modeSettings)
        {
            foreach (var modeProp in modeSettings.Properties())
            {
                if (modeProp.Value is not JObject modeObj)
                    continue;
                if (modeObj["cycle_budget"] is JObject cycleBudget)
                {
                    cycleBudget["max_tp_items"] = 0;
                    cycleBudget["max_carrots"] = 0;
                }
                if (modeObj["cut_params"] is JObject cutParams)
                {
                    cutParams["max_tp_items"] = 0;
                    cutParams["max_carrots"] = 0;
                }
            }
        }

        if (cleanBuild["recipe"] is JObject recipe && recipe["ai_options"] is JObject aiOptions)
            StripSecretKeys(aiOptions);

        var buildName = ((string?)cleanBuild["name"] ?? "").Trim();
        if (buildName.Length == 0)
            buildName = "培养方案";
        cleanBuild["name"] = buildName;

        return new JObject
        {
            ["schema_version"] = BuildConfigSchema,
            ["exported_at"] = DateTimeOffset.Now.ToString("O"),
            ["name"] = buildName,
            ["build"] = cleanBuild,
        };
    }

    private static void StripSecretKeys(JObject obj)
    {
        foreach (var key in SecretKeys)
            obj.Remove(key);
        foreach (var prop in obj.Properties())
        {
            if (prop.Value is JObject nested)
                StripSecretKeys(nested);
        }
    }

    public static IReadOnlyList<JObject> ExtractBuildsFromJson(string jsonText, string? fallbackName = null)
    {
        if (string.IsNullOrWhiteSpace(jsonText))
            throw new InvalidOperationException("配置文件内容为空，无法导入。");

        JObject obj;
        try
        {
            obj = JObject.Parse(jsonText.TrimStart('\uFEFF'));
        }
        catch (Exception ex)
        {
            throw new InvalidOperationException($"配置文件 JSON 格式无效：{ex.Message}");
        }

        var defaultName = string.IsNullOrWhiteSpace(fallbackName) ? "导入的配置" : fallbackName.Trim();
        var results = new List<JObject>();

        var schema = ((string?)obj["schema_version"] ?? "").Trim();
        if (string.Equals(schema, BuildConfigSchema, StringComparison.Ordinal))
        {
            if (obj["build"] is not JObject inner || inner["recipe"] is not JObject)
                throw new InvalidOperationException("导出配置包缺少有效的 build/recipe 结构。");
            var clone = (JObject)inner.DeepClone();
            if (string.IsNullOrWhiteSpace((string?)clone["name"]))
            {
                var envName = ((string?)obj["name"] ?? "").Trim();
                clone["name"] = envName.Length > 0 ? envName : defaultName;
            }
            results.Add(clone);
            return results;
        }

        if (obj["recipe"] is JObject)
        {
            var clone = (JObject)obj.DeepClone();
            if (string.IsNullOrWhiteSpace((string?)clone["name"]))
                clone["name"] = defaultName;
            results.Add(clone);
            return results;
        }

        if (obj["builds"] is JArray buildsArray)
        {
            foreach (var item in buildsArray.OfType<JObject>())
            {
                if (item["recipe"] is not JObject)
                    continue;
                var clone = (JObject)item.DeepClone();
                if (string.IsNullOrWhiteSpace((string?)clone["name"]))
                    clone["name"] = defaultName;
                results.Add(clone);
            }
        }

        if (results.Count == 0)
            throw new InvalidOperationException("未在文件中识别到有效的培养方案配置（缺少 recipe 结构）。");

        return results;
    }

    public static ZipImportOutcome ImportZip(string zipPath, string pacerRoot)
    {
        if (string.IsNullOrWhiteSpace(zipPath) || !File.Exists(zipPath))
            throw new InvalidOperationException("找不到指定的压缩包文件。");
        if (string.IsNullOrWhiteSpace(pacerRoot))
            throw new InvalidOperationException("未确定应用数据目录，无法解压配置包。");

        using var stream = File.OpenRead(zipPath);
        using var archive = new ZipArchive(stream, ZipArchiveMode.Read, leaveOpen: false);

        var packCandidates = new List<(ZipArchiveEntry Entry, string Prefix, JObject Manifest, string PackId)>();
        var seenPackIds = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        foreach (var entry in archive.Entries)
        {
            var norm = NormalizeEntryName(entry.FullName);
            if (norm.Length == 0 || IsIgnoredZipPath(norm))
                continue;
            if (!norm.Equals("manifest.json", StringComparison.OrdinalIgnoreCase)
                && !norm.EndsWith("/manifest.json", StringComparison.OrdinalIgnoreCase))
                continue;

            JObject manifest;
            try
            {
                using var reader = new StreamReader(entry.Open(), Encoding.UTF8, detectEncodingFromByteOrderMarks: true);
                manifest = JObject.Parse(reader.ReadToEnd().TrimStart('\uFEFF'));
            }
            catch
            {
                continue;
            }

            if (!string.Equals((string?)manifest["schema_version"], "maauma.strategy_pack.v1", StringComparison.Ordinal))
                continue;

            var slashIdx = norm.LastIndexOf('/');
            var prefix = slashIdx >= 0 ? norm[..(slashIdx + 1)] : "";
            var parentName = slashIdx > 0 ? norm[..slashIdx].Split('/').LastOrDefault() ?? "" : "";
            var rawPackId = ((string?)manifest["pack_id"] ?? "").Trim();
            if (rawPackId.Length == 0)
                rawPackId = parentName;
            if (!PackIdRegex.IsMatch(rawPackId))
                throw new InvalidOperationException($"配置包标识无效：「{rawPackId}」（仅允许字母、数字、下划线或连字符）。");
            if (!seenPackIds.Add(rawPackId))
                throw new InvalidOperationException($"压缩包内存在重复的配置包标识：「{rawPackId}」。");

            packCandidates.Add((entry, prefix, manifest, rawPackId));
        }

        if (packCandidates.Count > 0)
        {
            var packRootDir = Path.Combine(Path.GetFullPath(pacerRoot), "strategy_pack");
            Directory.CreateDirectory(packRootDir);
            var installed = new List<InstalledPackInfo>();
            var timestamp = DateTime.Now.ToString("yyyyMMdd-HHmmss-fffffff");

            foreach (var item in packCandidates)
            {
                var selected = new List<(ZipArchiveEntry Entry, string RelPath)>();
                long totalBytes = 0;

                foreach (var entry in archive.Entries)
                {
                    if (entry.FullName.EndsWith("/", StringComparison.Ordinal) || entry.FullName.EndsWith("\\", StringComparison.Ordinal))
                        continue;

                    var norm = NormalizeEntryName(entry.FullName);
                    if (norm.Length == 0 || IsIgnoredZipPath(norm))
                        continue;

                    if (item.Prefix.Length > 0 && !norm.StartsWith(item.Prefix, StringComparison.OrdinalIgnoreCase))
                        continue;

                    var rel = item.Prefix.Length > 0 ? norm[item.Prefix.Length..] : norm;
                    if (rel.Length == 0 || IsIgnoredZipPath(rel))
                        continue;

                    ValidateSafeRelativePath(rel);

                    if (selected.Count >= MaxZipFiles)
                        throw new InvalidOperationException($"配置包文件数量超过安全上限（{MaxZipFiles} 个）。");
                    if (entry.Length < 0)
                        throw new InvalidOperationException("配置包内存在无效文件大小记录。");
                    totalBytes += entry.Length;
                    if (totalBytes > MaxZipBytes)
                        throw new InvalidOperationException($"配置包解压总大小超过安全上限（{MaxZipBytes / (1024 * 1024)} MB）。");

                    selected.Add((entry, rel));
                }

                var stagingDir = Path.Combine(packRootDir, ".staging_" + Guid.NewGuid().ToString("N")[..12]);
                var stagingRootFull = Path.GetFullPath(stagingDir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar)
                    + Path.DirectorySeparatorChar;
                Directory.CreateDirectory(stagingDir);

                try
                {
                    long copiedTotal = 0;
                    foreach (var (entry, rel) in selected)
                    {
                        var destPath = Path.GetFullPath(Path.Combine(stagingDir, rel.Replace('/', Path.DirectorySeparatorChar)));
                        if (!destPath.StartsWith(stagingRootFull, StringComparison.OrdinalIgnoreCase))
                            throw new InvalidOperationException($"检测到非法压缩包路径：{rel}");

                        var destParent = Path.GetDirectoryName(destPath);
                        if (!string.IsNullOrEmpty(destParent))
                            Directory.CreateDirectory(destParent);

                        using var src = entry.Open();
                        using var dst = File.Create(destPath);
                        copiedTotal += CopyBounded(src, dst, MaxZipBytes - copiedTotal);
                    }

                    var targetFull = ResolveNonCollidingTargetDir(packRootDir, item.PackId);
                    var stagingFullNoSlash = Path.GetFullPath(stagingDir);
                    var pacerRootFull = Path.GetFullPath(pacerRoot);
                    var entryRel = ((string?)item.Manifest["entry"] ?? "").Trim();
                    // The backend defaults to pack.py when the manifest omits entry.
                    // A preset-only legacy archive must not replace an executable pack.
                    var expectedEntry = entryRel.Length == 0 ? "pack.py" : entryRel;
                    string? backupDir = null;

                    var matchingDirs = new List<(string FullPath, string FolderName, bool HasEntry)>();
                    foreach (var existingDir in Directory.GetDirectories(packRootDir))
                    {
                        var existingFull = Path.GetFullPath(existingDir);
                        var folderName = Path.GetFileName(existingFull);
                        if (string.Equals(existingFull, stagingFullNoSlash, StringComparison.OrdinalIgnoreCase)
                            || folderName.StartsWith(".staging_", StringComparison.OrdinalIgnoreCase)
                            || folderName.StartsWith(".merged_", StringComparison.OrdinalIgnoreCase)
                            || folderName.StartsWith(".rollback_", StringComparison.OrdinalIgnoreCase))
                            continue;

                        var existingManifestPath = Path.Combine(existingFull, "manifest.json");
                        if (!HasSamePackId(existingManifestPath, folderName, item.PackId))
                            continue;

                        var hasEntry = File.Exists(Path.Combine(existingFull, expectedEntry.Replace('/', Path.DirectorySeparatorChar)));
                        matchingDirs.Add((existingFull, folderName, hasEntry));
                    }

                    (string FullPath, string FolderName, bool HasEntry)? primaryExisting = matchingDirs
                        .OrderByDescending(m => m.HasEntry)
                        .ThenByDescending(m => string.Equals(m.FolderName, item.PackId, StringComparison.OrdinalIgnoreCase))
                        .Cast<(string FullPath, string FolderName, bool HasEntry)?>()
                        .FirstOrDefault();

                    var keepDefaultEntry = entryRel.Length == 0 && primaryExisting is { HasEntry: true }
                        && !File.Exists(Path.Combine(stagingDir, expectedEntry));
                    var isIncrementalOverlay = keepDefaultEntry || IsIncrementalOverlayPack(item.Manifest, stagingDir);
                    if (isIncrementalOverlay && primaryExisting is null)
                        throw new InvalidOperationException($"增量配置包「{item.PackId}」缺少匹配的基础配置包，无法单独导入。");

                    var finalTargetDir = primaryExisting?.FullPath ?? targetFull;
                    var mergedDir = Path.Combine(packRootDir, ".merged_" + Guid.NewGuid().ToString("N")[..12]);
                    try
                    {
                        if (isIncrementalOverlay && primaryExisting is { } primary)
                        {
                            CopyDirectoryRecursive(primary.FullPath, mergedDir);
                            CopyDirectoryRecursive(stagingDir, mergedDir);
                        }
                        else
                        {
                            Directory.Move(stagingDir, mergedDir);
                        }

                        ValidatePackDirectory(mergedDir, item.Manifest);
                        if (keepDefaultEntry && !File.Exists(Path.Combine(mergedDir, expectedEntry)))
                            throw new InvalidOperationException("合并后的配置包缺少已有的默认入口 pack.py。");

                        foreach (var match in matchingDirs)
                        {
                            var backupBase = Path.Combine(pacerRootFull, "backup", $"pre-config-pack-{timestamp}", match.FolderName);
                            CopyDirectoryRecursive(match.FullPath, backupBase);
                            backupDir ??= backupBase;
                        }

                        var movedOut = new List<(string OriginalPath, string DisplacedPath)>();
                        try
                        {
                            foreach (var match in matchingDirs)
                            {
                                var displacedPath = Path.Combine(
                                    packRootDir,
                                    ".rollback_" + Guid.NewGuid().ToString("N")[..12] + "_" + match.FolderName
                                );
                                Directory.Move(match.FullPath, displacedPath);
                                movedOut.Add((match.FullPath, displacedPath));
                            }
                            Directory.Move(mergedDir, finalTargetDir);
                        }
                        catch
                        {
                            for (var idx = movedOut.Count - 1; idx >= 0; idx--)
                            {
                                var (origPath, displacedPath) = movedOut[idx];
                                if (!Directory.Exists(origPath) && Directory.Exists(displacedPath))
                                    Directory.Move(displacedPath, origPath);
                            }
                            throw;
                        }

                        foreach (var (_, displacedPath) in movedOut)
                        {
                            try
                            {
                                if (Directory.Exists(displacedPath))
                                    Directory.Delete(displacedPath, recursive: true);
                            }
                            catch (Exception failure)
                            {
                                LoggerHelper.Warning($"Could not remove displaced configuration pack directory: {failure.Message}");
                            }
                        }
                    }
                    finally
                    {
                        try
                        {
                            if (Directory.Exists(mergedDir))
                                Directory.Delete(mergedDir, recursive: true);
                        }
                        catch (Exception failure)
                        {
                            LoggerHelper.Warning($"Could not remove the configuration import merge directory: {failure.Message}");
                        }
                    }

                    var displayName = ((string?)item.Manifest["display_name"] ?? item.PackId).Trim();
                    var version = ((string?)item.Manifest["version"] ?? "").Trim();
                    var presetCount = (item.Manifest["build_presets"] as JArray)?.Count ?? 0;
                    installed.Add(new InstalledPackInfo(item.PackId, displayName, version, presetCount, finalTargetDir, backupDir));
                }
                finally
                {
                    try
                    {
                        if (Directory.Exists(stagingDir))
                            Directory.Delete(stagingDir, recursive: true);
                    }
                    catch (Exception failure)
                    {
                        LoggerHelper.Warning($"Could not remove the configuration import staging directory: {failure.Message}");
                    }
                }
            }

            return new ZipImportOutcome(installed, Array.Empty<JObject>());
        }

        // Fallback: zip containing plain .json build configs
        var fallbackBuilds = new List<JObject>();
        long fallbackBytes = 0;
        foreach (var entry in archive.Entries)
        {
            if (entry.FullName.EndsWith("/", StringComparison.Ordinal) || entry.FullName.EndsWith("\\", StringComparison.Ordinal))
                continue;

            var norm = NormalizeEntryName(entry.FullName);
            if (norm.Length == 0 || IsIgnoredZipPath(norm))
                continue;
            ValidateSafeRelativePath(norm);

            var fileName = norm.Split('/').LastOrDefault() ?? norm;
            if (!fileName.EndsWith(".json", StringComparison.OrdinalIgnoreCase)
                || fileName.Equals("maauma-component-manifest.json", StringComparison.OrdinalIgnoreCase))
                continue;

            fallbackBytes += entry.Length;
            if (fallbackBytes > MaxFallbackJsonBytes)
                throw new InvalidOperationException("压缩包内 JSON 配置文件总大小超过 10 MB 上限。");

            try
            {
                using var reader = new StreamReader(entry.Open(), Encoding.UTF8, detectEncodingFromByteOrderMarks: true);
                var text = reader.ReadToEnd();
                var baseName = Path.GetFileNameWithoutExtension(fileName);
                fallbackBuilds.AddRange(ExtractBuildsFromJson(text, baseName));
            }
            catch (Exception failure)
            {
                LoggerHelper.Warning($"Could not read configuration archive entry {fileName}: {failure.Message}");
            }
        }

        if (fallbackBuilds.Count > 0)
            return new ZipImportOutcome(Array.Empty<InstalledPackInfo>(), fallbackBuilds);

        throw new InvalidOperationException("压缩包内未找到有效的配置文件（.json）或配置包清单（manifest.json）。");
    }

    private static string ResolveNonCollidingTargetDir(string packRootDir, string packId)
    {
        var candidate = Path.GetFullPath(Path.Combine(packRootDir, packId));
        if (!Directory.Exists(candidate) && !File.Exists(candidate))
            return candidate;
        for (var idx = 2; idx < 1000; idx++)
        {
            var alt = Path.GetFullPath(Path.Combine(packRootDir, $"{packId}_{idx}"));
            if (!Directory.Exists(alt) && !File.Exists(alt))
                return alt;
        }
        throw new InvalidOperationException($"配置包目录「{packId}」已被其他目录或文件占用。");
    }

    private static void ValidatePackDirectory(string packDir, JObject manifest)
    {
        var rootFull = Path.GetFullPath(packDir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar)
            + Path.DirectorySeparatorChar;
        var entryRel = ((string?)manifest["entry"] ?? "").Trim();
        if (!string.IsNullOrEmpty(entryRel))
        {
            var entryPath = Path.GetFullPath(Path.Combine(packDir, entryRel.Replace('/', Path.DirectorySeparatorChar)));
            if (!entryPath.StartsWith(rootFull, StringComparison.OrdinalIgnoreCase) || !File.Exists(entryPath))
                throw new InvalidOperationException($"配置包缺少入口文件：{entryRel}");
        }

        foreach (var key in new[] { "weight_presets", "skill_ladder_presets", "screening_presets", "build_presets" })
        {
            if (manifest[key] is not JArray arr)
                continue;
            foreach (var item in arr.OfType<JObject>())
            {
                if (item["file"] is JValue { Type: JTokenType.String } ft)
                {
                    var rel = (ft.Value<string>() ?? "").Trim();
                    if (string.IsNullOrEmpty(rel))
                        continue;
                    var full = Path.GetFullPath(Path.Combine(packDir, rel.Replace('/', Path.DirectorySeparatorChar)));
                    if (!full.StartsWith(rootFull, StringComparison.OrdinalIgnoreCase) || !File.Exists(full))
                        throw new InvalidOperationException($"配置包缺少引用文件：{rel}");
                }
            }
        }
    }

    private static bool IsIncrementalOverlayPack(JObject manifest, string stagingDir)
    {
        var entryRel = ((string?)manifest["entry"] ?? "").Trim();
        if (!string.IsNullOrEmpty(entryRel)
            && !File.Exists(Path.Combine(stagingDir, entryRel.Replace('/', Path.DirectorySeparatorChar))))
            return true;

        foreach (var key in new[] { "weight_presets", "skill_ladder_presets", "screening_presets", "build_presets" })
        {
            if (manifest[key] is not JArray arr)
                continue;
            foreach (var item in arr.OfType<JObject>())
            {
                if (item["file"] is JValue { Type: JTokenType.String } ft)
                {
                    var rel = (ft.Value<string>() ?? "").Trim();
                    if (!string.IsNullOrEmpty(rel)
                        && !File.Exists(Path.Combine(stagingDir, rel.Replace('/', Path.DirectorySeparatorChar))))
                        return true;
                }
            }
        }
        return false;
    }

    private static bool HasSamePackId(string manifestPath, string fallbackName, string expectedPackId)
    {
        if (!File.Exists(manifestPath))
            return false;
        try
        {
            var obj = JObject.Parse(File.ReadAllText(manifestPath, Encoding.UTF8).TrimStart('\uFEFF'));
            if (!string.Equals((string?)obj["schema_version"], "maauma.strategy_pack.v1", StringComparison.Ordinal))
                return false;
            var id = ((string?)obj["pack_id"] ?? "").Trim();
            if (id.Length == 0)
                id = fallbackName;
            return string.Equals(id, expectedPackId, StringComparison.OrdinalIgnoreCase);
        }
        catch
        {
            return false;
        }
    }

    private static string NormalizeEntryName(string raw)
    {
        var s = raw.Replace('\\', '/').TrimStart('/');
        return s.Trim();
    }

    private static bool IsIgnoredZipPath(string normalized)
    {
        var segments = normalized.Split('/', StringSplitOptions.RemoveEmptyEntries);
        foreach (var seg in segments)
        {
            if (seg.Equals("__MACOSX", StringComparison.OrdinalIgnoreCase)
                || seg.Equals("__pycache__", StringComparison.OrdinalIgnoreCase)
                || seg.Equals(".DS_Store", StringComparison.OrdinalIgnoreCase)
                || seg.Equals("desktop.ini", StringComparison.OrdinalIgnoreCase))
                return true;
        }
        return normalized.EndsWith(".pyc", StringComparison.OrdinalIgnoreCase);
    }

    private static void ValidateSafeRelativePath(string rel)
    {
        if (string.IsNullOrWhiteSpace(rel) || Path.IsPathRooted(rel) || rel.Contains(':'))
            throw new InvalidOperationException($"检测到不安全的相对路径：{rel}");
        var segments = rel.Split('/', StringSplitOptions.RemoveEmptyEntries);
        foreach (var seg in segments)
        {
            if (seg == "." || seg == "..")
                throw new InvalidOperationException($"检测到路径穿越片段：{rel}");
        }
    }

    private static long CopyBounded(Stream source, Stream destination, long remainingBudget)
    {
        var buffer = new byte[81920];
        long written = 0;
        int read;
        while ((read = source.Read(buffer, 0, buffer.Length)) > 0)
        {
            written += read;
            if (written > remainingBudget)
                throw new InvalidOperationException($"配置包解压总大小超过安全上限（{MaxZipBytes / (1024 * 1024)} MB）。");
            destination.Write(buffer, 0, read);
        }
        return written;
    }

    private static void CopyDirectoryRecursive(string sourceDir, string destinationDir)
    {
        Directory.CreateDirectory(destinationDir);
        foreach (var file in Directory.GetFiles(sourceDir))
            File.Copy(file, Path.Combine(destinationDir, Path.GetFileName(file)), overwrite: true);
        foreach (var subDir in Directory.GetDirectories(sourceDir))
            CopyDirectoryRecursive(subDir, Path.Combine(destinationDir, Path.GetFileName(subDir)));
    }
}
