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
    private void BuildLadderPanel()
    {
        // 1. Strategy pack preset loader
        var presetRow = new WrapPanel { Orientation = Orientation.Horizontal };
        presetRow.Children.Add(packPresetPicker);
        loadPackPresetBtn.Margin = new Thickness(8, 0, 0, 0);
        presetRow.Children.Add(loadPackPresetBtn);
        packPresetBar.Children.Add(Note("策略包推荐梯队（载入后可直接在下方删改技能、调档或微调规则）"));
        packPresetBar.Children.Add(presetRow);
        packPresetBar.Children.Add(packPresetSummary);
        ladderPanel.Children.Add(packPresetBar);
        ladderPanel.Children.Add(noPackNotice);

        // 2. Multi-bucket skill editor
        for (int i = 0; i < Buckets.Length; i++)
        {
            var bucketId = i;
            var btn = new Button
            {
                Name = $"ArcLadderBucket_{bucketId}",
                Padding = new Thickness(9, 4),
                Margin = new Thickness(0, 0, 6, 6),
                Content = Buckets[i].Title,
            };
            btn.Click += (_, _) => SelectBucket(bucketId);
            bucketTabButtons[i] = btn;
            bucketTabs.Children.Add(btn);
        }

        skillResults.ItemTemplate = new FuncDataTemplate<SkillOption>((opt, _) =>
            new TextBlock { Text = opt?.DisplayLabel ?? "", TextWrapping = TextWrapping.Wrap });

        var searchActions = new WrapPanel { Orientation = Orientation.Horizontal };
        searchActions.Children.Add(addSelectedBtn);
        searchActions.Children.Add(addTypedBtn);

        var listActions = new WrapPanel { Orientation = Orientation.Horizontal };
        foreach (var b in new[] { moveUpBtn, moveDownBtn, promoteTierBtn, demoteTierBtn, removeItemBtn, clearBucketBtn })
            listActions.Children.Add(b);

        var editorBox = new StackPanel
        {
            Spacing = 6,
            Children =
            {
                Note("技能分组编排（点击切换 T0~T3、禁买、补耐或凑绿组）"),
                bucketTabs,
                skillSearch,
                skillResults,
                skillSearchStatus,
                searchActions,
                bucketItemsList,
                listActions,
            },
        };
        ladderPanel.Children.Add(editorBox);

        // 3. Ladder compilation rules
        var orderWrap = new WrapPanel();
        orderWrap.Children.Add(Field("同档内买法排序", withinOrderPicker));
        orderWrap.Children.Add(Field("未上榜技能处理", unlistedPolicyPicker));
        var ruleChecks = new StackPanel { Spacing = 6, Children = { orderWrap, allowLowerFallback } };

        var gwRow = new WrapPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
        gwRow.Children.Add(Field("最少开局触发源（min_sources）", gwMinSources));
        var gwPanel = new StackPanel { Spacing = 4, Children = { gwEnabled, gwRow, gwReliablePair } };

        var staRow = new WrapPanel { Orientation = Orientation.Horizontal };
        staRow.Children.Add(Field("最低目标耐力门槛（min_stamina）", staBoostMin));
        var staPanel = new StackPanel { Spacing = 4, Children = { staBoostEnabled, staRow, staBoostHpGate } };

        var greenRow = new WrapPanel { Orientation = Orientation.Horizontal };
        greenRow.Children.Add(Field("最少凑满绿技数量（min_count）", greenQuotaMinCount));
        var greenPanel = new StackPanel { Spacing = 4, Children = { greenQuotaEnabled, greenRow } };

        ladderPanel.Children.Add(new Expander
        {
            Name = "ArcLadderRulesExpander",
            Header = "梯队通用规则 · 磐石打包 / 缺耐补回 / 凑绿配额",
            Content = new StackPanel { Spacing = 10, Children = { ruleChecks, gwPanel, staPanel, greenPanel } },
        });

        // 4. Stage & evolution policy
        var classicWrap = new WrapPanel();
        classicWrap.Children.Add(Field("经典年买技模式", classicModePicker));
        classicWrap.Children.Add(Field("经典年保留 Pt", classicReservePt));
        classicWrap.Children.Add(Field("经典年最低折扣 %", classicMinDiscount));

        var seniorWrap = new WrapPanel();
        seniorWrap.Children.Add(Field("资深年凯旋门前模式", seniorModePicker));
        seniorWrap.Children.Add(Field("资深年最多买几个", seniorMaxSkills));
        seniorWrap.Children.Add(Field("资深年保留 Pt", seniorReservePt));

        var evoWrap = new WrapPanel();
        evoWrap.Children.Add(Field("进化分支偏好", evoBranchPicker));

        ladderPanel.Children.Add(new Expander
        {
            Name = "ArcLadderStageEvoExpander",
            Header = "凯旋门阶段买法与结算进化策略",
            Content = new StackPanel
            {
                Spacing = 10,
                Children =
                {
                    classicWrap,
                    classicAllowRecovery,
                    seniorWrap,
                    seniorAllowRecovery,
                    seniorScopeNote,
                    evoEnabled,
                    evoWrap,
                },
            },
        });

        // 5. Preserved combo summary & advanced JSON import/export
        ladderPanel.Children.Add(preservedRulesSummary);
        var jsonBtnRow = new WrapPanel { Orientation = Orientation.Horizontal };
        jsonBtnRow.Children.Add(refreshJsonBtn);
        jsonBtnRow.Children.Add(applyJsonBtn);
        ladderPanel.Children.Add(new Expander
        {
            Name = "ArcLadderJsonExpander",
            Header = "高级 JSON 导入 / 导出（可直接粘贴或微调完整规则，含联动提档）",
            Content = new StackPanel
            {
                Spacing = 6,
                Children = { jsonBtnRow, jsonStatus, jsonBox },
            },
        });
    }

    private void WireEvents()
    {
        enabled.IsCheckedChanged += (_, _) => Notify();
        modePicker.SelectionChanged += (_, _) => Notify();
        autoCm.IsCheckedChanged += (_, _) => Notify();
        presetPicker.SelectionChanged += (_, _) =>
        {
            if (!loading) SyncPresetDistanceState();
            Notify();
        };
        stylePicker.SelectionChanged += (_, _) => Notify();
        distancePicker.SelectionChanged += (_, _) => Notify();
        midReserve.ValueChanged += (_, _) => Notify();
        minMidDiscount.ValueChanged += (_, _) => Notify();

        packPresetPicker.SelectionChanged += (_, _) => UpdatePackPresetSummary();
        loadPackPresetBtn.Click += (_, _) => LoadSelectedPackPreset();

        skillSearch.TextChanged += (_, _) => FilterSearch();
        skillResults.SelectionChanged += (_, _) => UpdateListButtons();
        skillResults.DoubleTapped += (_, _) => AddSelectedSkill();
        bucketItemsList.SelectionChanged += (_, _) => UpdateListButtons();
        addSelectedBtn.Click += (_, _) => AddSelectedSkill();
        addTypedBtn.Click += (_, _) => AddTypedSkill();
        moveUpBtn.Click += (_, _) => MoveSelectedItem(-1);
        moveDownBtn.Click += (_, _) => MoveSelectedItem(1);
        promoteTierBtn.Click += (_, _) => ShiftSelectedTier(-1);
        demoteTierBtn.Click += (_, _) => ShiftSelectedTier(1);
        removeItemBtn.Click += (_, _) => RemoveSelectedItem();
        clearBucketBtn.Click += (_, _) => ClearCurrentBucket();

        withinOrderPicker.SelectionChanged += (_, _) => Notify();
        unlistedPolicyPicker.SelectionChanged += (_, _) => Notify();
        allowLowerFallback.IsCheckedChanged += (_, _) => Notify();
        gwEnabled.IsCheckedChanged += (_, _) => Notify();
        gwMinSources.ValueChanged += (_, _) => Notify();
        gwReliablePair.IsCheckedChanged += (_, _) => Notify();
        staBoostEnabled.IsCheckedChanged += (_, _) => Notify();
        staBoostMin.ValueChanged += (_, _) => Notify();
        staBoostHpGate.IsCheckedChanged += (_, _) => Notify();
        greenQuotaEnabled.IsCheckedChanged += (_, _) => Notify();
        greenQuotaMinCount.ValueChanged += (_, _) => Notify();

        classicModePicker.SelectionChanged += (_, _) => Notify();
        classicReservePt.ValueChanged += (_, _) => Notify();
        classicMinDiscount.ValueChanged += (_, _) => Notify();
        classicAllowRecovery.IsCheckedChanged += (_, _) => Notify();
        seniorModePicker.SelectionChanged += (_, _) => Notify();
        seniorMaxSkills.ValueChanged += (_, _) => Notify();
        seniorReservePt.ValueChanged += (_, _) => Notify();
        seniorAllowRecovery.IsCheckedChanged += (_, _) => Notify();
        evoEnabled.IsCheckedChanged += (_, _) => Notify();
        evoBranchPicker.SelectionChanged += (_, _) => Notify();

        refreshJsonBtn.Click += (_, _) => RefreshJsonEditorText();
        applyJsonBtn.Click += (_, _) => ApplyJsonEditorText();
    }

    private static TextBlock Note(string text) => new() { Text = text, FontSize = 12, TextWrapping = TextWrapping.Wrap };

    private static Button ActionBtn(string name, string label) => new()
    {
        Name = name,
        Content = label,
        Padding = new Thickness(10, 4),
        Margin = new Thickness(0, 0, 5, 4),
    };

    private static NumericUpDown IntBox(string name, decimal min, decimal max, decimal inc, decimal val) => new()
    {
        Name = name,
        Minimum = min,
        Maximum = max,
        Increment = inc,
        FormatString = "0",
        Value = val,
        MinWidth = 135,
    };

    private static Control Field(string label, Control field) =>
        new StackPanel { Spacing = 4, Margin = new Thickness(0, 0, 12, 6), Children = { Note(label), field } };

    private static int FindChoiceIndex(ChoiceItem[] choices, string? key, int fallback = 0)
    {
        var idx = Array.FindIndex(choices, c => string.Equals(c.Key, key, StringComparison.Ordinal));
        return idx >= 0 ? idx : fallback;
    }

    private void SyncPresetDistanceState()
    {
        var preset = SelectedPreset;
        if (preset.Id != null)
        {
            var idx = Array.FindIndex(Distances, d => d.Key == preset.DistanceType);
            if (idx >= 0) distancePicker.SelectedIndex = idx;
        }
        var targetEnabled = enabled.IsChecked == true && (IsTieredLadderMode || autoCm.IsChecked == true);
        distancePicker.IsEnabled = targetEnabled && preset.Id == null;
    }

    private void RefreshUiState()
    {
        var on = enabled.IsChecked == true;
        var tiered = IsTieredLadderMode;
        var cmOn = autoCm.IsChecked == true;

        modeRow.IsEnabled = on;
        presetRow.IsEnabled = on && (tiered || cmOn);
        modePicker.IsEnabled = on;
        presetPicker.IsEnabled = on && (tiered || cmOn);
        childrenContainer.Opacity = on ? 1.0 : 0.52;
        advancedExpander.IsVisible = on;
        if (!on) advancedExpander.IsExpanded = false;

        autoCmSection.IsVisible = !tiered;
        ladderPanel.IsVisible = tiered;
        ladderPanel.IsEnabled = on && tiered;

        stylePicker.IsEnabled = on && (tiered || cmOn);
        midReserve.IsEnabled = on;
        minMidDiscount.IsEnabled = on;
        SyncPresetDistanceState();

        var modeChoice = PolicyModes[Math.Clamp(modePicker.SelectedIndex, 0, PolicyModes.Length - 1)];
        ToolTip.SetTip(modePicker, $"{modeChoice.Label}（内部值：{modeChoice.Key}）\n· CM 大赛自动编译：按目标赛道与跑法自动计算优先级\n· 自定义技能梯队：按自定义 T0~T3 梯队与规则购买");
        var presetChoice = SelectedPreset;
        ToolTip.SetTip(presetPicker, presetChoice.Id != null
            ? $"{presetChoice.Label}（预设 ID：{presetChoice.Id}）"
            : $"{presetChoice.Label}（自动识别赛道）");
        var styleLabel = SelectedStyle.Key == null ? "通用跑法" : SelectedStyle.Label.Split('（')[0];
        advancedHeader.Text = tiered
            ? $"梯队编排与阶段规则 · {styleLabel} · T0 ({tierLists[0].Count}) · T1 ({tierLists[1].Count}) · T2 ({tierLists[2].Count}) · T3 ({tierLists[3].Count})"
            : $"跑法与阶段预算参数 · {styleLabel} · 经典年留 {midReserve.Value ?? 360} Pt";

        gwMinSources.IsEnabled = gwEnabled.IsChecked == true;
        gwReliablePair.IsEnabled = gwEnabled.IsChecked == true;
        staBoostMin.IsEnabled = staBoostEnabled.IsChecked == true;
        staBoostHpGate.IsEnabled = staBoostEnabled.IsChecked == true;
        greenQuotaMinCount.IsEnabled = greenQuotaEnabled.IsChecked == true;
        evoBranchPicker.IsEnabled = evoEnabled.IsChecked == true;
        var speedOnly = SeniorModeKey == "speed_only";
        ApplySeniorModeBounds();
        seniorAllowRecovery.IsEnabled = !speedOnly;
        seniorScopeNote.Text = speedOnly
            ? $"只提前学习本方案 {string.Join("/", SeniorAllowedTiers.Values<string>())} 中的直接/即时速度技，不买回复、横向走位或其他技能；整阶段上限 {SeniorSpeedSpendCap} Pt。"
            : "";
        if ((speedOnly || SeniorModeKey == "t0_only") && preservedSeniorSkillAllowlist is JArray seniorScope)
            seniorScopeNote.Text += $" 已保留本配置显式白名单（{seniorScope.Count} 项，可在高级 JSON 修改）。";

        RefreshPreservedSummary();
        status.Text = Summary;
    }

    private void Notify()
    {
        if (loading) return;
        RefreshUiState();
        Changed?.Invoke();
    }
}
