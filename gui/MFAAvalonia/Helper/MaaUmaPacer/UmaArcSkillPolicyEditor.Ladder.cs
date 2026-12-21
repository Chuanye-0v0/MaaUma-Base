using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Templates;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaArcSkillPolicyEditor
{
    private void RefreshPackPresetCatalog()
    {
        packPresets = StrategyPackCatalog.SkillLadderPresets;
        packPresetBar.IsVisible = packPresets.Count > 0;
        noPackNotice.IsVisible = packPresets.Count == 0;
        if (packPresets.Count > 0)
        {
            packPresetPicker.ItemsSource = packPresets.Select(p => p.Name).ToArray();
            if (packPresetPicker.SelectedIndex < 0 || packPresetPicker.SelectedIndex >= packPresets.Count)
                packPresetPicker.SelectedIndex = 0;
        }
        else
        {
            packPresetPicker.ItemsSource = Array.Empty<string>();
        }
        UpdatePackPresetSummary();
    }

    private void UpdatePackPresetSummary()
    {
        var idx = packPresetPicker.SelectedIndex;
        if (idx >= 0 && idx < packPresets.Count)
            packPresetSummary.Text = packPresets[idx].Summary;
        else
            packPresetSummary.Text = "";
    }

    private void LoadSelectedPackPreset()
    {
        var idx = packPresetPicker.SelectedIndex;
        if (idx < 0 || idx >= packPresets.Count) return;
        try
        {
            var presetObj = JObject.Parse(packPresets[idx].PolicyJson);
            // This action replaces the common list, never the user's timing or
            // the old classic-only list. Explicit JSON import can edit both.
            var current = ReadDraft();
            current["ladder"] = presetObj["ladder"]?.DeepClone()
                ?? throw new FormatException("预设缺少技能清单。");
            // Replacing a purchase list never changes course, season or weather.
            Load(current, TerminalSkills);
            jsonStatus.Text = $"已载入预设「{packPresets[idx].Name}」，可在下方任意微调。";
            Notify();
        }
        catch (Exception ex)
        {
            jsonStatus.Text = "预设解析失败：" + ex.Message;
        }
    }

    private void LoadSkillCatalog()
    {
        var baseDir = AppContext.BaseDirectory;
        var appRoot = Path.GetFullPath(baseDir);
        if (string.Equals(Path.GetFileName(Path.TrimEndingDirectorySeparator(appRoot)), "pacer", StringComparison.OrdinalIgnoreCase))
            appRoot = Path.GetDirectoryName(Path.TrimEndingDirectorySeparator(appRoot)) ?? appRoot;

        foreach (var candidate in new[]
        {
            Path.Combine(appRoot, "pacer", "backend", "data", "skills", "cn_larc_end", "cn_skill_planner_catalog.json"),
            Path.Combine(appRoot, "backend", "data", "skills", "cn_larc_end", "cn_skill_planner_catalog.json"),
            Path.Combine(appRoot, "backend", "data", "skills", "cn-20260916", "cn_skill_planner_catalog.json"),
        })
        {
            if (!File.Exists(candidate)) continue;
            try
            {
                var doc = JObject.Parse(File.ReadAllText(candidate));
                if (doc["skills"] is JArray arr)
                {
                    var rows = new List<SkillOption>();
                    var seenIds = new HashSet<string>(StringComparer.Ordinal);
                    foreach (var item in arr.OfType<JObject>())
                    {
                        var sid = ((string?)item["skill_id"] ?? (string?)item["id"] ?? "").Trim();
                        var name = ((string?)item["name_zh_cn"] ?? (string?)item["name"] ?? "").Trim();
                        var rarity = ((string?)item["rarity"] ?? "").Trim();
                        var baseCost = (int?)item["base_cost"] ?? 0;
                        if (string.IsNullOrEmpty(sid) || string.IsNullOrEmpty(name)) continue;
                        if (string.Equals(rarity, "unique", StringComparison.OrdinalIgnoreCase) && baseCost == 0) continue;
                        if (!seenIds.Add(sid)) continue;
                        var dbId = item.Obj("external_truth").Val("db_id")?.ToString() ?? item.Obj("knowledge").Val("db_id")?.ToString() ?? "";
                        rows.Add(new SkillOption(sid, name, ((string?)item["type"] ?? "").Trim(), rarity, baseCost, dbId));
                    }
                    if (rows.Count > 0)
                    {
                        ApplySkillCatalog(rows);
                        LoadEvolutionCatalog(arr, Path.GetFullPath(Path.Combine(Path.GetDirectoryName(candidate)!, "..", "..")));
                        return;
                    }
                }
            }
            catch
            {
                // Fall back to next catalog source.
            }
        }

        var fallback = EventSkillPicker.LoadCatalog(baseDir, out _);
        if (fallback.Count > 0)
        {
            ApplySkillCatalog(fallback.Select(c => new SkillOption(c.Id, c.Name, "", "", 0, c.DbId)).ToList());
        }
    }

    private void ApplySkillCatalog(List<SkillOption> rows)
    {
        skillCatalog = rows;
        var map = new Dictionary<string, SkillOption>(StringComparer.Ordinal);
        foreach (var opt in rows)
        {
            map.TryAdd(opt.SkillId, opt);
            map.TryAdd(opt.Name, opt);
        }
        skillByKey = map;
        duplicateSkillNames = rows
            .GroupBy(r => r.Name, StringComparer.Ordinal)
            .Where(g => g.Select(r => r.SkillId).Distinct(StringComparer.Ordinal).Skip(1).Any())
            .Select(g => g.Key)
            .ToHashSet(StringComparer.Ordinal);
    }

    private string EntryForOption(SkillOption opt) =>
        duplicateSkillNames.Contains(opt.Name) ? opt.SkillId : opt.Name;

    private List<string> BucketList(int bucketId) => bucketId switch
    {
        >= 0 and <= 3 => tierLists[bucketId],
        4 => avoidList,
        5 => staminaPromoList,
        6 => greenPrimaryList,
        7 => greenLastResortList,
        _ => tierLists[0],
    };

    private string FormatSkillEntry(string entry)
    {
        if (skillByKey.TryGetValue(entry, out var opt))
            return string.IsNullOrEmpty(opt.Rarity) ? opt.Name : $"{opt.Name} ({opt.Rarity})";
        return entry;
    }

    private void SelectBucket(int bucketId)
    {
        activeBucketId = Math.Clamp(bucketId, 0, Buckets.Length - 1);
        RefreshBucketTabs();
        RenderBucketItems(-1);
    }

    private void RefreshBucketTabs()
    {
        var showStamina = staBoostEnabled.IsChecked == true || BucketList(5).Count > 0;
        var showGreen = greenQuotaEnabled.IsChecked == true || BucketList(6).Count > 0 || BucketList(7).Count > 0;
        for (int i = 0; i < Buckets.Length; i++)
        {
            var count = BucketList(i).Count;
            var btn = bucketTabButtons[i];
            btn.IsVisible = i switch
            {
                5 => showStamina,
                6 or 7 => showGreen,
                _ => true,
            };
            btn.Content = $"{Buckets[i].Title} ({count})";
            btn.FontWeight = i == activeBucketId ? FontWeight.Bold : FontWeight.Normal;
        }
        if (activeBucketId >= 5 && !bucketTabButtons[activeBucketId].IsVisible)
        {
            activeBucketId = 0;
            bucketTabButtons[0].FontWeight = FontWeight.Bold;
            RenderBucketItems(-1);
        }
    }

    private void RenderBucketItems(int selectIndex)
    {
        var list = BucketList(activeBucketId);
        bucketItemsList.ItemsSource = list.Select((e, i) => new LadderItemRow(i, e, FormatSkillEntry(e))).ToArray();
        bucketItemsList.SelectedIndex = selectIndex >= 0 && selectIndex < list.Count ? selectIndex : -1;
        UpdateListButtons();
    }

    private void FilterSearch()
    {
        var query = (skillSearch.Text ?? "").Trim();
        addTypedBtn.IsEnabled = query.Length > 0;
        if (query.Length == 0)
        {
            skillResults.ItemsSource = Array.Empty<SkillOption>();
            skillResults.IsVisible = false;
            skillSearchStatus.Text = skillCatalog.Count == 0
                ? "未在本地目录找到技能数据库；仍可输入准确技能名后点击“按输入名添加”。"
                : $"已加载 {skillCatalog.Count} 项技能；支持按技能名、编号或简称搜索。";
        }
        else
        {
            var aliasTargets = EventSkillPicker.Aliases
                .Where(kv => kv.Key.Contains(query, StringComparison.OrdinalIgnoreCase))
                .Select(kv => kv.Value)
                .ToHashSet(StringComparer.OrdinalIgnoreCase);
            var matches = skillCatalog.Where(opt =>
                (opt.Name + " " + opt.SkillId + " " + opt.DbId + " " + opt.Type)
                .Contains(query, StringComparison.OrdinalIgnoreCase)
                || aliasTargets.Contains(opt.Name)).ToArray();
            skillResults.ItemsSource = matches.Take(40).ToArray();
            skillResults.IsVisible = matches.Length > 0;
            skillResults.SelectedIndex = matches.Length > 0 ? 0 : -1;
            skillSearchStatus.Text = matches.Length == 0
                ? "词库未匹配到该关键词，可直接点“按输入名添加”。"
                : $"找到 {matches.Length} 项（显示前 {Math.Min(40, matches.Length)} 项），双击可直接加入当前组。";
        }
        UpdateListButtons();
    }

    private void UpdateListButtons()
    {
        var list = BucketList(activeBucketId);
        var idx = bucketItemsList.SelectedIndex;
        var hasSel = idx >= 0 && idx < list.Count;
        var isTier = Buckets[activeBucketId].IsTier;
        addSelectedBtn.IsEnabled = skillResults.SelectedItem is SkillOption;
        addTypedBtn.IsEnabled = !string.IsNullOrWhiteSpace(skillSearch.Text);
        moveUpBtn.IsEnabled = hasSel && idx > 0;
        moveDownBtn.IsEnabled = hasSel && idx < list.Count - 1;
        promoteTierBtn.IsEnabled = hasSel && isTier && activeBucketId > 0;
        demoteTierBtn.IsEnabled = hasSel && isTier && activeBucketId < 3;
        removeItemBtn.IsEnabled = hasSel;
        clearBucketBtn.IsEnabled = list.Count > 0;
    }

    private void AddEntryToCurrentBucket(string rawEntry)
    {
        var clean = rawEntry.Trim();
        if (string.IsNullOrEmpty(clean)) return;
        var list = BucketList(activeBucketId);
        var existingIdx = list.FindIndex(x => string.Equals(x, clean, StringComparison.Ordinal));
        if (existingIdx >= 0)
        {
            RenderBucketItems(existingIdx);
            return;
        }
        if (Buckets[activeBucketId].IsTier)
        {
            // Keep tier placement unique across T0..T3 so UI reflects backend resolution cleanly.
            for (int t = 0; t < 4; t++)
            {
                if (t != activeBucketId)
                    tierLists[t].RemoveAll(x => string.Equals(x, clean, StringComparison.Ordinal));
            }
        }
        list.Add(clean);
        RefreshBucketTabs();
        RenderBucketItems(list.Count - 1);
        Notify();
    }

    private void AddSelectedSkill()
    {
        if (skillResults.SelectedItem is not SkillOption opt) return;
        AddEntryToCurrentBucket(EntryForOption(opt));
    }

    private void AddTypedSkill()
    {
        var text = (skillSearch.Text ?? "").Trim();
        if (string.IsNullOrEmpty(text)) return;
        AddEntryToCurrentBucket(text);
    }

    private void MoveSelectedItem(int delta)
    {
        var list = BucketList(activeBucketId);
        var idx = bucketItemsList.SelectedIndex;
        var next = idx + delta;
        if (idx < 0 || next < 0 || next >= list.Count) return;
        (list[idx], list[next]) = (list[next], list[idx]);
        RenderBucketItems(next);
        Notify();
    }

    private void ShiftSelectedTier(int tierDelta)
    {
        if (!Buckets[activeBucketId].IsTier) return;
        var list = BucketList(activeBucketId);
        var idx = bucketItemsList.SelectedIndex;
        var targetBucket = activeBucketId + tierDelta;
        if (idx < 0 || idx >= list.Count || targetBucket < 0 || targetBucket > 3) return;
        var entry = list[idx];
        list.RemoveAt(idx);
        var dst = tierLists[targetBucket];
        if (!dst.Any(x => string.Equals(x, entry, StringComparison.Ordinal)))
            dst.Add(entry);
        RefreshBucketTabs();
        RenderBucketItems(Math.Min(idx, list.Count - 1));
        Notify();
    }

    private void RemoveSelectedItem()
    {
        var list = BucketList(activeBucketId);
        var idx = bucketItemsList.SelectedIndex;
        if (idx < 0 || idx >= list.Count) return;
        list.RemoveAt(idx);
        RefreshBucketTabs();
        RenderBucketItems(Math.Min(idx, list.Count - 1));
        Notify();
    }

    private void ClearCurrentBucket()
    {
        var list = BucketList(activeBucketId);
        if (list.Count == 0) return;
        list.Clear();
        RefreshBucketTabs();
        RenderBucketItems(-1);
        Notify();
    }
}
