using System;
using System.Collections.Generic;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper.ValueType;
using Newtonsoft.Json.Linq;
using UmaCutPanel;
using Selection = MFAAvalonia.Extensions.MaaFW.MaaInterface.MaaInterfaceSelectOption;
using Definition = MFAAvalonia.Extensions.MaaFW.MaaInterface.MaaInterfaceOption;

namespace MFAAvalonia.Helper;

public partial class TaskOptionGenerator
{
    private bool AddHarvestSettings(StackPanel panel, DragItemViewModel task)
    {
        if (task.InterfaceItem?.Entry != "UmaHarvest") return false;
        var settings = HarvestLearning.From(MaaProcessor.Interface, task.InterfaceItem.Option);
        panel.Children.Add(UmaHarvestPresets.CreateControls(() => viewModel.IsRunning, settings, saveConfigurationAction));
        return settings != null;
    }
}

/// <summary>Use the original task options, including inactive children, as the only owner.</summary>
internal sealed class HarvestLearning
{
    private const string Learn = "技能学习", Flow = "技能学习流程", MinPt = "不复查PT阈值", Evolution = "结算技能进化";
    private readonly Selection root;
    private readonly Selection? evolution;
    private readonly Dictionary<string, Definition> definitions;

    private HarvestLearning(Selection root, Selection? evolution, Dictionary<string, Definition> definitions)
    {
        this.root = root;
        this.evolution = evolution;
        this.definitions = definitions;
    }

    internal static HarvestLearning? From(MaaInterface? schema, IEnumerable<Selection>? options)
    {
        var list = options?.ToArray() ?? Array.Empty<Selection>();
        var root = list.FirstOrDefault(x => x.Name == Learn);
        if (root == null || schema?.Option is not {} definitions) return null;
        foreach (var key in new[] { Learn, Flow, MinPt })
            if (!definitions.TryGetValue(key, out var def) || def.Cases is not { Count: > 0 }) return null;
        var evo = list.FirstOrDefault(x => x.Name == Evolution);
        if (evo != null && (!definitions.TryGetValue(Evolution, out var evoDef) || evoDef.Cases is not { Count: > 0 }))
            evo = null;
        var learning = new HarvestLearning(root, evo, definitions);
        foreach (var enabled in new[]{false, true})
            if (!Enumerable.Range(0, definitions[Learn].Cases!.Count)
                .Any(i => (bool?)learning.Value(Learn, i, "learn_skills") == enabled)) return null;
        return learning;
    }

    internal static bool Owns(string? name) => name is Learn or Flow or MinPt or Evolution;

    private int Index(string key, Selection? choice)
    {
        var def = definitions[key];
        if (choice?.Index is int i && i >= 0 && i < def.Cases!.Count) return i;
        return Math.Max(0, def.Cases!.FindIndex(c => c.Name == def.DefaultCase));
    }

    private JToken? Value(string key, int index, string field) =>
        definitions[key].Cases![index].PipelineOverride?.GetValueOrDefault("UmaHarvest")?["custom_action_param"]?[field];

    private static Selection? Child(Selection? parent, string key) =>
        parent?.SubOptions?.FirstOrDefault(x => x.Name == key);

    private Selection Ensure(Selection parent, string key)
    {
        // Old saved tasks can omit the parent's default index. A real child
        // edit must make that parent reachable by the normal queue serializer.
        parent.Index = Index(parent.Name!, parent);
        if (Child(parent, key) is {} child) return child;
        var created = new Selection { Name = key, Index = Index(key, null) };
        (parent.SubOptions ??= new()).Add(created);
        return created;
    }

    // A plant-only queue still uses the harvest settings of its own task list.
    internal JObject Snapshot()
    {
        var enabled = (bool?)Value(Learn, Index(Learn, root), "learn_skills") ?? false;
        var result = new JObject { ["learn_skills"] = enabled };
        if (evolution != null && definitions.TryGetValue(Evolution, out var evoDef) && evoDef.Cases is { Count: > 0 })
        {
            var mode = (string?)Value(Evolution, Index(Evolution, evolution), "skill_evolution");
            if (mode is "branch_1" or "branch_2" or "skip") result["skill_evolution"] = mode;
        }
        if (!enabled) return result;
        var flow = Child(root, Flow);
        var refine = (bool?)Value(Flow, Index(Flow, flow), "refine_skills") ?? false;
        result["refine_skills"] = refine;
        if (refine) result["skill_recheck_min_pt"] = (int?)Value(MinPt, Index(MinPt, Child(flow, MinPt)), "skill_recheck_min_pt") ?? 60;
        return result;
    }

    internal Control Editor(Control list, Action save)
    {
        var selected = Snapshot();
        var enabled = new ToggleSwitch
        {
            Name = "HarvestLearnSkills", IsChecked = (bool)selected["learn_skills"]!,
            OnContent = "", OffContent = "", VerticalAlignment = VerticalAlignment.Center
        };
        var heading = new Grid { ColumnDefinitions = new("*,Auto"), ColumnSpacing = 10 };
        var title = PacerPolishTheme.TextBlock("收菜时学技", 16);
        title.FontWeight = Avalonia.Media.FontWeight.SemiBold;
        title.VerticalAlignment = VerticalAlignment.Center;
        heading.Children.Add(title);
        Grid.SetColumn(enabled, 1);
        heading.Children.Add(enabled);
        var flow = Child(root, Flow);
        var method = new ComboBox
        {
            Name = "HarvestLearningMethod", HorizontalAlignment = HorizontalAlignment.Stretch,
            ItemsSource = definitions[Flow].Cases!.Select((_, i) => (bool?)Value(Flow, i, "refine_skills") == true
                ? "多批 · 购买后复查" : "快速 · 只买一批").ToArray(),
            SelectedIndex = Index(Flow, flow)
        };
        var threshold = new ComboBox
        {
            Name = "HarvestRecheckMinimum", HorizontalAlignment = HorizontalAlignment.Stretch,
            ItemsSource = definitions[MinPt].Cases!.Select((_, i) => ((int?)Value(MinPt, i, "skill_recheck_min_pt") ?? 60) switch
            {
                0 => "不限剩余 Pt",
                var pt => $"剩余至少 {pt} Pt 时复查"
            }).ToArray(),
            SelectedIndex = Index(MinPt, Child(flow, MinPt))
        };
        var details = new StackPanel { Name = "HarvestLearningDetails", Spacing = 8, Children =
        {
            list, PacerPolishTheme.TextBlock("购买方式", 13, PacerPolishTheme.Sub), method, threshold
        }};
        var body = new StackPanel { Spacing = 8, Children = { heading, details } };
        if (evolution != null && definitions.TryGetValue(Evolution, out var evoDef) && evoDef.Cases is { Count: > 0 })
        {
            var evoPicker = new ComboBox
            {
                Name = "HarvestSkillEvolution", HorizontalAlignment = HorizontalAlignment.Stretch,
                ItemsSource = evoDef.Cases.Select(c => c.Name ?? "").ToArray(),
                SelectedIndex = Index(Evolution, evolution)
            };
            evoPicker.SelectionChanged += (_, _) =>
            {
                if (evoPicker.SelectedIndex < 0) return;
                evolution.Index = evoPicker.SelectedIndex;
                save();
            };
            body.Children.Add(PacerPolishTheme.TextBlock("结算技能进化", 13, PacerPolishTheme.Sub));
            body.Children.Add(evoPicker);
        }
        var hint = PacerPolishTheme.TextBlock("", 13, PacerPolishTheme.Sub);
        body.Children.Add(hint);
        void Refresh()
        {
            details.IsVisible = enabled.IsChecked == true;
            threshold.IsVisible = method.SelectedIndex >= 0 && (bool?)Value(Flow, method.SelectedIndex, "refine_skills") == true;
            hint.Text = details.IsVisible
                ? "清单为空时跳过。关闭补学后只买清单内技能，结算后剩余 Pt 作废。"
                : "不购买技能，直接结算。已选清单和档位会保留。";
        }
        enabled.IsCheckedChanged += (_, _) =>
        {
            var index = Enumerable.Range(0, definitions[Learn].Cases!.Count)
                .First(i => (bool?)Value(Learn, i, "learn_skills") == enabled.IsChecked);
            root.Index = index;
            Refresh();
            save();
        };
        method.SelectionChanged += (_, _) =>
        {
            if (method.SelectedIndex < 0) return;
            Ensure(root, Flow).Index = method.SelectedIndex;
            Refresh();
            save();
        };
        threshold.SelectionChanged += (_, _) =>
        {
            if (threshold.SelectedIndex < 0) return;
            Ensure(Ensure(root, Flow), MinPt).Index = threshold.SelectedIndex;
            save();
        };
        Refresh();
        return body;
    }
}
