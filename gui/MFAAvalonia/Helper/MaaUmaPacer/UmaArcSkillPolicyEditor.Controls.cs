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
        packPresetBar.Children.Add(Note("载入预设会替换共用清单和清单规则，保留比赛条件和各阶段设置。"));
        packPresetBar.Children.Add(presetRow);
        packPresetBar.Children.Add(packPresetSummary);
        legacyListTools.Children.Add(packPresetBar);
        legacyListTools.Children.Add(noPackNotice);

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
                Note("选择分组后搜索添加。购买上位技能时会连同必要的下位技能一起购买。禁买优先，回复和绿技偏好只调整清单内技能的顺序。"),
                bucketTabs,
                skillSearch,
                skillResults,
                skillSearchStatus,
                searchActions,
                bucketItemsList,
                listActions,
            },
        };
        legacyListTools.Children.Add(editorBox);
        ladderPanel.Children.Add(legacyListTools);

        // 3. Ladder compilation rules
        var orderWrap = new WrapPanel();
        orderWrap.Children.Add(Field("同组购买顺序", withinOrderPicker));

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
            Content = new StackPanel { Spacing = 10, Children = { orderWrap, gwPanel, staPanel, greenPanel } },
        };
        PacerPolishTheme.StyleContentExpander(rulesExpander, "更多学习规则");
        ladderPanel.Children.Add(rulesExpander);


        // Preserved combo summary and advanced JSON import/export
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
        if (!StrategyPackCatalog.IsSessionLaunch) legacyListTools.Children.Add(jsonExpander);
    }

    private void WireEvents()
    {
        terminalModePicker.SelectionChanged += (_, _) => Notify();
        terminalSpendDown.IsCheckedChanged += (_, _) => Notify();
        classicMaxSkills.ValueChanged += (_, _) => Notify();
        mergeClassic.Click += (_, _) => ResolveClassicList(merge: true);
        clearClassic.Click += (_, _) => ResolveClassicList(merge: false);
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
        seniorModePicker.SelectionChanged += (_, _) => {
            if(!loading && useShared && SeniorModeKey=="t0_only" && seniorList.SelectedId is string id
                && (int?)seniorList.Selected?["through"]>1)seniorList.Apply(id,1);
            Notify();
        };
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

    private void RefreshUiState()
    {
        RefreshStages();

        gwMinSources.IsEnabled = gwEnabled.IsChecked == true;
        gwReliablePair.IsEnabled = gwEnabled.IsChecked == true;
        staBoostMin.IsEnabled = staBoostEnabled.IsChecked == true;
        staBoostHpGate.IsEnabled = staBoostEnabled.IsChecked == true;
        greenQuotaMinCount.IsEnabled = greenQuotaEnabled.IsChecked == true;
        RefreshEvolutionState();
        var speedOnly = SeniorModeKey == "speed_only";
        ApplySeniorModeBounds();
        seniorAllowRecovery.IsEnabled = !speedOnly;
        seniorScopeNote.Text = speedOnly
            ? $"只学清单中的直接提速技能，最多用 {SeniorSpeedSpendCap} Pt，至少保留 400 Pt。"
            : "";
        if ((speedOnly || SeniorModeKey == "t0_only") && seniorList.SelectedId==null)
        {
            seniorScopeNote.Text += $" 可用分组 {TierNames(SeniorAllowedTiers)}。";
            if (preservedSeniorSkillAllowlist is JArray seniorScope)
                seniorScopeNote.Text += $" 另有限定清单（{seniorScope.Count} 项）。";
        }
        seniorScopeNote.IsVisible = !string.IsNullOrEmpty(seniorScopeNote.Text);
        RefreshBucketTabs();
        RefreshPreservedSummary();
    }

    private void Notify()
    {
        if (loading) return;
        RefreshUiState();
        Changed?.Invoke();
    }
}
