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
    private void RefreshPreservedSummary()
    {
        var parts = new List<string>();
        if (preservedComboPromotions.Count > 0) parts.Add($"联动提档 combo_promotions：{preservedComboPromotions.Count} 条");
        if (preservedAccelGroupCaps.Count > 0) parts.Add($"加速组上限 accel_group_caps：{preservedAccelGroupCaps.Count} 条");
        if (preservedExtraTiers.Count > 0) parts.Add($"额外档位：{preservedExtraTiers.Count} 组");
        if (loaded.Obj("evolution_policy").Obj("overrides") is { Count: > 0 } overrides)
            parts.Add($"进化单技覆写：{overrides.Count} 项");
        preservedRulesSummary.IsVisible = parts.Count > 0;
        preservedRulesSummary.Text = "已保留高级规则 · " + string.Join(" · ", parts);
    }

    private void RefreshJsonEditorText()
    {
        jsonBox.Text = ReadCore(validate: false).ToString(Formatting.Indented);
        jsonStatus.Text = "已同步当前表单配置到 JSON。";
    }

    private void ApplyJsonEditorText()
    {
        var raw = jsonBox.Text ?? "";
        if (string.IsNullOrWhiteSpace(raw))
        {
            jsonStatus.Text = "JSON 为空，未应用。";
            return;
        }
        try
        {
            var parsed = JObject.Parse(raw);
            Load(parsed, TerminalSkills);
            jsonStatus.Text = "已将 JSON 规则应用到表单。";
            Notify();
        }
        catch (Exception ex)
        {
            jsonStatus.Text = "JSON 解析失败：" + ex.Message;
        }
    }

    private static void ReadStringArray(JToken? token, List<string> target)
    {
        target.Clear();
        if (token is not JArray arr) return;
        var seen = new HashSet<string>(StringComparer.Ordinal);
        foreach (var item in arr)
        {
            if (item.Type != JTokenType.String) continue;
            var s = ((string?)item ?? "").Trim();
            if (!string.IsNullOrEmpty(s) && seen.Add(s))
                target.Add(s);
        }
    }

    // Compare the visible projection rather than materializing defaults when a
    // workflow or the standalone panel saves an unrelated edit.
    private JToken? originalPolicy;
    private JToken? originalTerminal;
    private JObject? initialPolicy;

    internal void LoadOptions(JObject options)
    {
        originalPolicy = options["arc_policy"]?.DeepClone();
        originalTerminal = options["terminal_skills"]?.DeepClone();
        Load(originalPolicy, (bool?)originalTerminal != false);
        initialPolicy = ReadDraft();
    }

    internal bool WriteOptions(JObject options, bool validate = false)
    {
        var draft = ReadCore(validate);
        var policy = JToken.DeepEquals(initialPolicy, draft) ? originalPolicy : draft;
        // Evolution is independent of purchase rules. Editing just the branch
        // should not turn an existing legacy policy into a new skill ladder.
        if (ReferenceEquals(policy, draft) && originalPolicy is JObject old && initialPolicy != null
            && draft.Properties().All(p => p.Name == "evolution_policy" || JToken.DeepEquals(p.Value,initialPolicy[p.Name]))
            && initialPolicy.Properties().All(p => draft.ContainsKey(p.Name)))
        {
            policy = old.DeepClone();
            policy["evolution_policy"] = draft["evolution_policy"]!.DeepClone();
        }
        var terminal = ((bool?)originalTerminal != false) == TerminalSkills
            ? originalTerminal : new JValue(TerminalSkills);
        if (JToken.DeepEquals(options["arc_policy"], policy) && JToken.DeepEquals(options["terminal_skills"], terminal))
            return false;
        if (policy == null) options.Remove("arc_policy");
        else options["arc_policy"] = policy.DeepClone();
        if (terminal == null) options.Remove("terminal_skills");
        else options["terminal_skills"] = terminal.DeepClone();
        return true;
    }

    public void Load(JToken? value, bool terminalSkills = true)
    {
        loading = true;
        try
        {
            RefreshPackPresetCatalog();
            var obj = value as JObject;
            loaded = obj == null ? new JObject() : (JObject)obj.DeepClone();

            if (CourseHasOwnPage)
            {
                inlineCourse = null;
                courseHost.Content = Note("目标比赛条件请在「目标与策略」中设置。");
            }
            else
            {
                inlineCourse = new UmaCourseTargetEditor(obj, "Arc");
                inlineCourse.Changed += Notify;
                courseHost.Content = inlineCourse;
            }

            LoadLadderFields(obj, terminalSkills);
            RefreshBucketTabs();
            RenderBucketItems(-1);
            RefreshUiState();
            jsonBox.Text = ReadCore(validate: false).ToString(Formatting.Indented);
        }
        finally
        {
            loading = false;
        }
    }

    private void LoadLadderFields(JObject? obj, bool terminalSkills)
    {
        foreach (var list in tierLists) list.Clear();
        avoidList.Clear();
        staminaPromoList.Clear();
        greenPrimaryList.Clear();
        greenLastResortList.Clear();
        preservedExtraTiers.Clear();
        for (int i = 0; i < 4; i++)
            preservedTierMeta[i] = new JObject { ["id"] = DefaultTierDefs[i].Id, ["label"] = DefaultTierDefs[i].Label };

        var ladder = obj?["ladder"] as JObject;
        if (ladder != null)
        {
            if (ladder["tiers"] is JArray rawTiers)
            {
                for (int i = 0; i < rawTiers.Count; i++)
                {
                    if (rawTiers[i] is not JObject tObj) continue;
                    if (i < 4)
                    {
                        var meta = new JObject();
                        meta["id"] = !string.IsNullOrWhiteSpace((string?)tObj["id"]) ? (string?)tObj["id"] : DefaultTierDefs[i].Id;
                        meta["label"] = !string.IsNullOrWhiteSpace((string?)tObj["label"]) ? (string?)tObj["label"] : DefaultTierDefs[i].Label;
                        if (tObj["within_tier_order"] != null) meta["within_tier_order"] = tObj["within_tier_order"]!.DeepClone();
                        if (tObj["max_count"] != null) meta["max_count"] = tObj["max_count"]!.DeepClone();
                        preservedTierMeta[i] = meta;
                        ReadStringArray(tObj["skills"], tierLists[i]);
                    }
                    else
                    {
                        preservedExtraTiers.Add((JObject)tObj.DeepClone());
                    }
                }
            }
            ReadStringArray(ladder["avoid"], avoidList);
            withinOrderPicker.SelectedIndex = FindChoiceIndex(WithinTierOrders, (string?)ladder["within_tier_order"], 0);

            var gw = ladder["groundwork_gate"] as JObject;
            gwEnabled.IsChecked = (bool?)gw?["enabled"] != false;
            gwMinSources.Value = Math.Clamp((int?)gw?["min_sources"] ?? 3, 1, 6);
            gwReliablePair.IsChecked = (bool?)gw?["reliable_active_pair"] == true;

            var sta = ladder["stamina_gap_boost"] as JObject;
            staBoostEnabled.IsChecked = (bool?)sta?["enabled"] == true;
            staBoostMin.Value = Math.Clamp((int?)sta?["min_stamina"] ?? 1150, 0, 3000);
            staBoostHpGate.IsChecked = (bool?)sta?["use_hp_gate"] != false;
            ReadStringArray(sta?["promote_skills"], staminaPromoList);

            var gq = ladder["green_skill_quota"] as JObject;
            greenQuotaEnabled.IsChecked = (bool?)gq?["enabled"] == true;
            greenQuotaMinCount.Value = Math.Clamp((int?)gq?["min_count"] ?? 6, 1, 12);
            ReadStringArray(gq?["skills"], greenPrimaryList);
            ReadStringArray(gq?["last_resort_skills"], greenLastResortList);

            preservedComboPromotions = ladder["combo_promotions"] is JArray cp ? (JArray)cp.DeepClone() : new JArray();
            preservedAccelGroupCaps = ladder["accel_group_caps"] is JArray ac ? (JArray)ac.DeepClone() : new JArray();
        }
        else
        {
            withinOrderPicker.SelectedIndex = 0;
            gwEnabled.IsChecked = true;
            gwMinSources.Value = 3;
            gwReliablePair.IsChecked = false;
            staBoostEnabled.IsChecked = false;
            staBoostMin.Value = 1150;
            staBoostHpGate.IsChecked = true;
            greenQuotaEnabled.IsChecked = false;
            greenQuotaMinCount.Value = 6;
            preservedComboPromotions = new JArray();
            preservedAccelGroupCaps = new JArray();
        }

        var enabled = (bool?)obj?["enabled"] == true;
        var tiered = (string?)obj?["mode"] == "tiered_ladder"
            || (obj?["mode"] == null && !string.IsNullOrWhiteSpace((string?)obj?["ladder_preset_id"]));
        // Classic-only lists from the old automatic mode never grant permission at later stages.
        ReadStringArray(!tiered || (bool?)obj?["classic_only"] == true ? obj?["classic_allowlist"] : null, legacyClassic);
        var stage = obj?["stage_policy"] as JObject;
        var classic = stage?["classic_arc"] as JObject;
        var classicMode = (string?)classic?["mode"] ?? (tiered ? "stat_rescue" : "allowlist");
        classicModePicker.SelectedIndex = enabled && (tiered || legacyClassic.Count > 0)
            ? FindChoiceIndex(ClassicStageModes, classicMode, 1) : 1;
        var legacyReserve = legacyClassic.Count > 0 ? (int?)obj?["mid_reserve_pt"] : null;
        var legacyDiscount = legacyClassic.Count > 0 ? (int?)obj?["min_mid_discount_percent"] : null;
        classicReservePt.Value = Math.Clamp((int?)classic?["reserve_pt"] ?? legacyReserve ?? 360, 0, 2000);
        classicMinDiscount.Value = Math.Clamp((int?)classic?["min_discount_percent"] ?? legacyDiscount ?? (tiered || legacyClassic.Count > 0 ? 20 : 0), 0, 60);
        classicAllowRecovery.IsChecked = (bool?)classic?["allow_recovery"] != false;
        preservedClassicPreferWhite = (bool?)classic?["prefer_white"] != false;
        classicMaxSkills.Value = Math.Clamp((int?)classic?["max_skills"] ?? 2, 1, 5);
        preservedClassicSpeedThreshold = Math.Clamp((int?)classic?["speed_threshold"] ?? 900, 0, 3000);
        preservedClassicStaminaThreshold = Math.Clamp((int?)classic?["stamina_threshold"] ?? 600, 0, 3000);
        preservedClassicAllowedTiers = classic?["allowed_tiers"] is JArray cat ? (JArray)cat.DeepClone()
            : tiered ? new JArray("T0", "T1") : new JArray("T0", "T1", "T2", "T3");

        var senior = stage?["senior_arc"] as JObject;
        seniorModePicker.SelectedIndex = enabled && tiered
            ? FindChoiceIndex(SeniorStageModes, (string?)senior?["mode"], DefaultSeniorModeIndex) : 1;
        terminalSpendDown.IsChecked=(bool?)obj?["spend_down"] ?? true;
        terminalModePicker.SelectedIndex = !terminalSkills ? 2
            : enabled && tiered && (string?)stage?["terminal"]?["mode"] != "skip" ? 1 : 0;
        var speedOnly = SeniorModeKey == "speed_only";
        ApplySeniorModeBounds();
        seniorMaxSkills.Value = Math.Clamp((int?)senior?["max_skills"] ?? (speedOnly ? 8 : 5), 1, speedOnly ? 8 : 10);
        seniorReservePt.Value = Math.Clamp((int?)senior?["reserve_pt"] ?? 400, speedOnly ? 400 : 0, 2000);
        seniorAllowRecovery.IsChecked = !speedOnly && (bool?)senior?["allow_recovery"] != false;
        preservedSeniorAllowedTiersExplicit = senior?["allowed_tiers"] is JArray;
        preservedSeniorAllowedTiers = senior?["allowed_tiers"] is JArray sat ? (JArray)sat.DeepClone() : new JArray();
        preservedSeniorSkillAllowlist = senior?["skill_allowlist"]?.DeepClone();
        preservedSeniorMaxSpendPt = senior?["max_spend_pt"]?.DeepClone();

        LoadEvolution(obj?["evolution_policy"] as JObject);
    }

    public JObject ReadDraft() => ReadCore(validate: false);

    public JObject Read() => ReadCore(validate: true);

    private static int ReadInt(NumericUpDown control, int min, int max, int fallback, bool validate, string err)
    {
        var d = control.Value ?? fallback;
        if (validate && (d != decimal.Truncate(d) || d < min || d > max))
            throw new FormatException(err);
        return Math.Clamp((int)decimal.Truncate(d), min, max);
    }

    private JObject ReadCore(bool validate)
    {
        var result = new JObject
        {
            ["enabled"] = AnyStageEnabled,
            ["auto_cm"] = false,
        };

        if (inlineCourse?.Modified == true)
            inlineCourse.Write(result);
        else
        {
            // The dedicated page is authoritative. A skill edit restores the
            // original shape, including any omitted target keys.
            var original = CourseHasOwnPage ? originalPolicy as JObject : loaded;
            if (original?["preset_id"] is JToken preset) result["preset_id"] = preset.DeepClone();
            if (original?["final_target"] is JObject target) result["final_target"] = target.DeepClone();
            else if (!CourseHasOwnPage) result["final_target"] = new JObject();
        }
        result["classic_allowlist"] = new JArray(legacyClassic);
        if (legacyClassic.Count > 0) result["classic_only"] = true;
        result["mode"] = "tiered_ladder";
        result["spend_down"]=terminalSpendDown.IsChecked==true;

        var gwSourcesInt = ReadInt(gwMinSources, 1, 6, 3, validate, "磐石/地固最少触发源请填 1～6 的整数。");
        var staMinInt = ReadInt(staBoostMin, 0, 3000, 1150, validate, "最低耐力门槛请填 0～3000 的整数。");
        var greenMinInt = ReadInt(greenQuotaMinCount, 1, 12, 6, validate, "绿技凑满数量请填 1～12 的整数。");
        var classicResInt = ReadInt(classicReservePt, 0, 2000, 360, validate, "经典年阶段保留 Pt 请填 0～2000 的整数。");
        var classicDiscInt = ReadInt(classicMinDiscount, 0, 60, 20, validate, "经典年阶段最低折扣请填 0～60 的整数。");
        var classicMaxInt = ReadInt(classicMaxSkills, 1, 5, 2, validate, "第一次凯旋门前最多买技能数请填 1～5 的整数。");
        result["mid_reserve_pt"] = classicResInt;
        result["min_mid_discount_percent"] = classicDiscInt;
        var seniorMaxInt = ReadInt(seniorMaxSkills, 1, 10, SeniorModeKey == "speed_only" ? 8 : 5, validate, "资深年最多买技能数请填 1～10 的整数。");
        var seniorResInt = ReadInt(seniorReservePt, 0, 2000, 400, validate, "资深年阶段保留 Pt 请填 0～2000 的整数。");
        if (SeniorModeKey == "speed_only")
        {
            seniorMaxInt = Math.Min(seniorMaxInt, 8);
            seniorResInt = Math.Max(seniorResInt, 400);
        }

        var tiersArr = new JArray();
        for (int i = 0; i < 4; i++)
        {
            var meta = preservedTierMeta[i];
            var tierObj = new JObject
            {
                ["id"] = (string?)meta["id"] ?? DefaultTierDefs[i].Id,
                ["label"] = (string?)meta["label"] ?? DefaultTierDefs[i].Label,
                ["skills"] = new JArray(tierLists[i]),
            };
            if (meta["within_tier_order"] != null && meta["within_tier_order"]!.Type != JTokenType.Null)
                tierObj["within_tier_order"] = meta["within_tier_order"]!.DeepClone();
            if (meta["max_count"] != null && meta["max_count"]!.Type != JTokenType.Null)
                tierObj["max_count"] = meta["max_count"]!.DeepClone();
            tiersArr.Add(tierObj);
        }
        foreach (var extra in preservedExtraTiers)
            tiersArr.Add((JObject)extra.DeepClone());

        var withinKey = WithinTierOrders[Math.Clamp(withinOrderPicker.SelectedIndex, 0, WithinTierOrders.Length - 1)].Key!;

        result["ladder"] = new JObject
        {
            ["tiers"] = tiersArr,
            ["avoid"] = new JArray(avoidList),
            ["unlisted_policy"] = "skip",
            ["within_tier_order"] = withinKey,
            ["allow_lower_fallback"] = false,
            ["groundwork_gate"] = new JObject
            {
                ["enabled"] = gwEnabled.IsChecked == true,
                ["min_sources"] = gwSourcesInt,
                ["reliable_active_pair"] = gwReliablePair.IsChecked == true,
            },
            ["stamina_gap_boost"] = new JObject
            {
                ["enabled"] = staBoostEnabled.IsChecked == true,
                ["min_stamina"] = staMinInt,
                ["use_hp_gate"] = staBoostHpGate.IsChecked == true,
                ["promote_skills"] = new JArray(staminaPromoList),
            },
            ["green_skill_quota"] = new JObject
            {
                ["enabled"] = greenQuotaEnabled.IsChecked == true,
                ["min_count"] = greenMinInt,
                ["skills"] = new JArray(greenPrimaryList),
                ["last_resort_skills"] = new JArray(greenLastResortList),
            },
            ["accel_group_caps"] = (JArray)preservedAccelGroupCaps.DeepClone(),
            ["combo_promotions"] = (JArray)preservedComboPromotions.DeepClone(),
        };

        var seniorModeKey = SeniorModeKey;
        var speedOnly = seniorModeKey == "speed_only";
        var seniorStage = new JObject
        {
            ["mode"] = seniorModeKey,
            ["allowed_tiers"] = SeniorAllowedTiers,
            ["max_skills"] = seniorMaxInt,
            ["reserve_pt"] = seniorResInt,
            ["allow_recovery"] = !speedOnly && seniorAllowRecovery.IsChecked == true,
        };
        if (speedOnly || seniorModeKey == "t0_only")
        {
            if (preservedSeniorSkillAllowlist != null)
                seniorStage["skill_allowlist"] = preservedSeniorSkillAllowlist.DeepClone();
            if (speedOnly)
                seniorStage["max_spend_pt"] = SeniorSpeedSpendCap;
            else if (preservedSeniorMaxSpendPt != null)
                seniorStage["max_spend_pt"] = preservedSeniorMaxSpendPt.DeepClone();
        }
        result["stage_policy"] = new JObject
        {
            ["classic_arc"] = new JObject
            {
                ["mode"] = ClassicModeKey,
                ["speed_threshold"] = preservedClassicSpeedThreshold,
                ["stamina_threshold"] = preservedClassicStaminaThreshold,
                ["max_skills"] = classicMaxInt,
                ["allowed_tiers"] = (JArray)preservedClassicAllowedTiers.DeepClone(),
                ["min_discount_percent"] = classicDiscInt,
                ["reserve_pt"] = classicResInt,
                ["prefer_white"] = preservedClassicPreferWhite,
                ["allow_recovery"] = classicAllowRecovery.IsChecked == true,
            },
            ["senior_arc"] = seniorStage,
            ["terminal"] = new JObject { ["mode"] = LearnAtFinish ? "full_ladder" : "skip" },
        };

        result["evolution_policy"] = ReadEvolution();

        return result;
    }
}
