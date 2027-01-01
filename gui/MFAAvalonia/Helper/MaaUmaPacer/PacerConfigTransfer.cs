using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public static class PacerConfigTransfer
{
    public const string BuildConfigSchema = "uma.pacer_build_config.v1";

    private const int MaxZipFiles = 500;
    private const long MaxFallbackJsonBytes = 10L * 1024 * 1024;
    private static readonly string[] SecretKeys = { "api_key", "token", "secret" };

    // Only operate on detached file-transfer copies. Ordinary edits and local
    // duplicates have their own authorization and must not pass through here.
    private static JObject ClearTransferPermissions(JObject build)
    {
        FactorPlanPicker.ClearTransferSpend(build);
        // V2 stores opening refills in recipe.extra_options. Older templates
        // may carry the same fields in overrides, cut_params or cycle_budget.
        foreach (var field in build.Descendants().OfType<JProperty>().ToArray())
        {
            if (field.Name is "tp_items_enabled" or "carrots_enabled")
                field.Value = false;
            else if (field.Name is "max_tp_items" or "max_carrots" or "refill_operation_limit")
                field.Value = 0;
        }

        const string parent = "parent_career";
        if (UmaWorkflowLibraryModel.ImportedPurpose(build) == parent)
        {
            // A missing foreign factor ID must never fall through to this
            // machine's shared daily rerolls. Choosing a local plan clears this.
            if (build["mode_settings"] is not JObject modes)
                build["mode_settings"] = modes = new JObject();
            if (modes[parent] is not JObject settings)
                modes[parent] = settings = (JObject)UmaWorkflowLibraryModel.DefaultModeSettings()[parent]!.DeepClone();
            settings["factor_plan_disabled"] = true;
        }
        return build;
    }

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
        ClearTransferPermissions(cleanBuild);
        cleanBuild.Remove("id");
        cleanBuild.Remove("legacy_slots");
        // Finished horses are records in one local library. Do not share
        // either their snapshots or local keys through templates/overrides.
        foreach (var field in cleanBuild.Descendants().OfType<JProperty>()
                     .Where(p => p.Name is "parent_selection" or "parent_rotation").ToList())
            field.Remove();

        if (StrategyPackCatalog.IsSessionLaunch)
        {
            if (cleanBuild["recipe"]?["extra_options"] is JObject extra)
            {
                extra.Remove("uaf_strategy_id");
                extra.Remove("extra_races");
                UafAdvancedSettings.DropRaceSwitch(extra);
            }
            foreach (var policy in cleanBuild.Descendants().OfType<JProperty>()
                         .Where(p => p.Name == "larc_policy")
                         .Select(p => p.Value).OfType<JObject>())
            {
                if (policy["revision"]?.Type == JTokenType.String &&
                    !string.Equals((string?)policy["revision"], StrategyPackCatalog.BaselineDefaultRevision, StringComparison.Ordinal))
                    policy["revision"] = StrategyPackCatalog.BaselineDefaultRevision;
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
        if (obj.Property("entry") != null || schema is "maauma.strategy_pack.v1" or "maauma.component.v1")
            throw new InvalidOperationException("仅支持培养方案数据文件。");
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
            results.Add(ClearTransferPermissions(clone));
            return results;
        }

        if (obj["recipe"] is JObject)
        {
            var clone = (JObject)obj.DeepClone();
            if (string.IsNullOrWhiteSpace((string?)clone["name"]))
                clone["name"] = defaultName;
            results.Add(ClearTransferPermissions(clone));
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
                results.Add(ClearTransferPermissions(clone));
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
        // ZIP is a container for the same JSON configs as single-file import.
        // No destination is created and no executable data is extracted.
        using var archive = ZipFile.OpenRead(zipPath);
        if (archive.Entries.Count > MaxZipFiles)
            throw new InvalidOperationException($"压缩包内文件数量超过上限（{MaxZipFiles} 个）。");
        var builds = new List<JObject>();
        long read = 0;
        foreach (var entry in archive.Entries)
        {
            var path = entry.FullName.Replace('\\', '/');
            if (path.EndsWith("/", StringComparison.Ordinal)) continue;
            var name = Path.GetFileName(path);
            if (name == ".DS_Store" || path.StartsWith("__MACOSX/", StringComparison.OrdinalIgnoreCase)) continue;
            if (!name.EndsWith(".json", StringComparison.OrdinalIgnoreCase)
                || name.Equals("manifest.json", StringComparison.OrdinalIgnoreCase)
                || name.Equals("maauma-component-manifest.json", StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("压缩包只支持培养方案 JSON，请移除其他文件。");
            if (entry.Length > MaxFallbackJsonBytes - read)
                throw new InvalidOperationException("压缩包内 JSON 配置文件总大小超过 10 MB 上限。");
            using var input = entry.Open();
            using var content = new MemoryStream();
            var buffer = new byte[81920];
            int count;
            while ((count = input.Read(buffer)) > 0)
            {
                read += count;
                if (read > MaxFallbackJsonBytes)
                    throw new InvalidOperationException("压缩包内 JSON 配置文件总大小超过 10 MB 上限。");
                content.Write(buffer, 0, count);
            }
            builds.AddRange(ExtractBuildsFromJson(Encoding.UTF8.GetString(content.ToArray()),
                Path.GetFileNameWithoutExtension(name)));
        }
        if (builds.Count == 0)
            throw new InvalidOperationException("压缩包中没有培养方案。");
        return new ZipImportOutcome(Array.Empty<InstalledPackInfo>(), builds);
    }
}
