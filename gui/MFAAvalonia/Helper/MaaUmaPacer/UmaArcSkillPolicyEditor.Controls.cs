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
        PacerPolishTheme.Secondary(loadPackPresetBtn);
        loadPackPresetBtn.Height = 32;
        loadPackPresetBtn.MinHeight = 32;
        loadPackPresetBtn.FontSize = PacerPolishTheme.HintSize;
        loadPackPresetBtn.Margin = new Thickness(8, 0, 0, 0);
        presetRow.Children.Add(loadPackPresetBtn);
        packPresetBar.Children.Add(Note("攻略预设（载入后可在下方直接增删或调顺位）"));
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
                Margin = new Thickness(0, 0, 6, 6),
                Content = Buckets[i].Title,
            };
            PacerPolishTheme.Secondary(btn);
            btn.Height = 30;
            btn.MinHeight = 30;
            btn.FontSize = PacerPolishTheme.HintSize;
            btn.Padding = new Thickness(10, 3);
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
                Note("技能清单（点标签切换分组；在下方搜索即可添加）"),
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
        orderWrap.Children.Add(Field("同组购买顺序", withinOrderPicker));
        orderWrap.Children.Add(Field("清单外技能", unlistedPolicyPicker));
        var ruleChecks = new StackPanel { Spacing = 6, Children = { orderWrap, allowLowerFallback } };

        var gwRow = new WrapPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
        gwRow.Children.Add(Field("最少触发技能数", gwMinSources));
        var gwPanel = new StackPanel { Spacing = 4, Children = { gwEnabled, gwRow, gwReliablePair } };

        var staRow = new WrapPanel { Orientation = Orientation.Horizontal };
        staRow.Children.Add(Field("目标耐力下限", staBoostMin));
        var staPanel = new StackPanel { Spacing = 4, Children = { staBoostEnabled, staRow, staBoostHpGate } };

        var greenRow = new WrapPanel { Orientation = Orientation.Horizontal };
        greenRow.Children.Add(Field("目标绿技能数", greenQuotaMinCount));
        var greenPanel = new StackPanel { Spacing = 4, Children = { greenQuotaEnabled, greenRow } };

        var rulesExpander = new Expander
        {
            Name = "ArcLadderRulesExpander",
            Content = new StackPanel { Spacing = 10, Children = { ruleChecks, gwPanel, staPanel, greenPanel } },
        };
        PacerPolishTheme.StyleContentExpander(rulesExpander, "更多学习规则");
        ladderPanel.Children.Add(rulesExpander);

        // 4. Stage & evolution policy
        var classicWrap = new WrapPanel();
        classicWrap.Children.Add(Field("经典年买法", classicModePicker));
        classicWrap.Children.Add(Field("经典年保留 Pt", classicReservePt));
        classicWrap.Children.Add(Field("经典年最低折扣 %", classicMinDiscount));

        var seniorWrap = new WrapPanel();
        seniorWrap.Children.Add(Field("资深年凯旋门前买法", seniorModePicker));
        seniorWrap.Children.Add(Field("资深年最多买几个", seniorMaxSkills));
        seniorWrap.Children.Add(Field("资深年保留 Pt", seniorReservePt));

        var evoWrap = new WrapPanel();
        evoWrap.Children.Add(Field("进化分支偏好", evoBranchPicker));

        var stageEvoExpander = new Expander
        {
            Name = "ArcLadderStageEvoExpander",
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
        };
        PacerPolishTheme.StyleContentExpander(stageEvoExpander, "凯旋门赛前买法与技能进化");
        ladderPanel.Children.Add(stageEvoExpander);

        // 5. Preserved combo summary & advanced JSON import/export
        ladderPanel.Children.Add(preservedRulesSummary);
        var jsonBtnRow = new WrapPanel { Orientation = Orientation.Horizontal };
        jsonBtnRow.Children.Add(refreshJsonBtn);
        jsonBtnRow.Children.Add(applyJsonBtn);
        var jsonExpander = new Expander
        {
            Name = "ArcLadderJsonExpander",
            Content = new StackPanel
            {
                Spacing = 6,
                Children = { jsonBtnRow, jsonStatus, jsonBox },
            },
        };
        PacerPolishTheme.StyleContentExpander(jsonExpander, "导入 / 导出技能表（JSON）");
        if (!StrategyPackCatalog.IsSessionLaunch) ladderPanel.Children.Add(jsonExpander);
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

    private static Button ActionBtn(string name, string label)
    {
        var btn = new Button
        {
            Name = name,
            Content = label,
            Margin = new Thickness(0, 0, 5, 4),
        };
        PacerPolishTheme.Secondary(btn);
        btn.Height = 30;
        btn.MinHeight = 30;
        btn.FontSize = PacerPolishTheme.HintSize;
        btn.Padding = new Thickness(10, 3);
        return btn;
    }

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
        advancedExpander.IsVisible = on && !tiered;
        if (!on) advancedExpander.IsExpanded = false;

        autoCmSection.IsVisible = !tiered;
        ladderPanel.IsVisible = tiered;
        ladderPanel.IsEnabled = on && tiered;

        stylePicker.IsEnabled = on && (tiered || cmOn);
        midReserve.IsEnabled = on;
        minMidDiscount.IsEnabled = on;
        SyncPresetDistanceState();

        var modeChoice = PolicyModes[Math.Clamp(modePicker.SelectedIndex, 0, PolicyModes.Length - 1)];
        ToolTip.SetTip(modePicker, $"{modeChoice.Label}\n· 按赛道自动挑选：根据目标赛道和跑法自动挑选合适技能\n· 按技能清单学习：支持载入攻略预设，并手动编辑必学 / 不买清单");
        var presetChoice = SelectedPreset;
        ToolTip.SetTip(presetPicker, presetChoice.Label);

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
            ? $"资深年赛前只买直接提速技能，不买回复或走位技；上限 {SeniorSpeedSpendCap} Pt。"
            : "";
        if ((speedOnly || SeniorModeKey == "t0_only") && preservedSeniorSkillAllowlist is JArray seniorScope)
            seniorScopeNote.Text += $" 已保留高级白名单（{seniorScope.Count} 项）。";

        RefreshBucketTabs();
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
