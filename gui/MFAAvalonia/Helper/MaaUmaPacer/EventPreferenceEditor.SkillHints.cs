using System;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

namespace UmaCutPanel;

public sealed partial class EventPreferenceEditor
{
    private readonly ComboBox hintMode = new()
    {
        Name = "EventSkillHintMode", ItemsSource = new[] { "自动判断", "跟随技能清单", "自定义" },
        MinWidth = 162, HorizontalAlignment = HorizontalAlignment.Right
    };
    private readonly SharedSkillSelector hintList = new("events", "选择技能清单…");
    private readonly TextBlock hintExplanation = PacerPolishTheme.TextBlock("",13,PacerPolishTheme.Sub);
    private readonly TextBlock ignoredSummary = PacerPolishTheme.TextBlock("",13,PacerPolishTheme.Sub);
    private readonly StackPanel hintFields = new() { Name="EventHintListFields", Spacing=7 };
    private readonly Grid customHints = new() { Name="EventCustomHints", ColumnSpacing=12, RowSpacing=12 };
    private Func<JObject?>? readHints;
    private Action<JObject?>? writeHints;
    private JObject? savedHints, chosenHintList;
    private string initialMode = "auto";
    private bool readingHints;

    // The named build owns this selection. In particular the list snapshot must
    // never be copied into the shared fallback or either manual skill picker.
    public void BindWorkflowSkillHints(Func<JObject?> read, Action<JObject?> write)
    {
        readHints = read;
        writeHints = write;
        LoadHints();
    }

    private string HintMode => hintMode.SelectedIndex switch { 1 => "list", 2 => "custom", _ => "auto" };
    private string LegacyHintMode => targets.Count + ignored.Count > 0 ? "custom" : "auto";

    private void LoadHints()
    {
        readingHints = true;
        try
        {
            savedHints = readHints?.Invoke()?.DeepClone() as JObject;
            chosenHintList = savedHints?["list"]?.DeepClone() as JObject;
            initialMode = (string?)savedHints?["mode"] ?? LegacyHintMode;
            hintMode.IsVisible = writeHints != null;
            hintMode.SelectedIndex = writeHints == null ? 2 : initialMode switch { "list" => 1, "custom" => 2, _ => 0 };
            hintList.Load(chosenHintList);
            RenderHints();
        }
        finally { readingHints = false; }
    }

    private void HintSelectionChanged()
    {
        if (readingHints || updating || writeHints == null) return;
        RenderHints();
        JObject? binding = new() { ["mode"] = HintMode };
        if (HintMode == "list" && chosenHintList != null) binding["list"] = chosenHintList.DeepClone();
        // Returning to the unconfigured state should not turn browsing into
        // a migration. An explicit auto choice must still mask manual entries.
        if (savedHints == null && HintMode == initialMode && HintMode == LegacyHintMode) binding = null;
        writeHints(binding);
        PreferencesChanged?.Invoke();
    }

    private void RenderHints()
    {
        var follow = HintMode == "list";
        hintFields.IsVisible = follow;
        customHints.IsVisible = HintMode == "custom";
        hintExplanation.Text = HintMode switch
        {
            "custom" when writeHints == null => "按下方名单挑选事件提示，不改变技能购买清单。",
            "custom" => "按下方名单挑选事件提示。切换模式会保留自定义内容。",
            "list" when hintList.Selected == null => "还没有可用清单，按普通事件收益判断。",
            "list" => "优先获取所选档及之前各档的技能提示。禁买项在事件中视为“本次不需要”。",
            _ when !useLarcEvents => "终局按清单学技时，自动跟随终局清单的截止档和禁买项。没有启用清单时，按事件收益判断。",
            _ => "根据事件收益自动判断，不额外偏好或忽略指定技能。"
        };
        var avoid = (hintList.Selected?["avoid"] as JArray)?.Values<string>().OfType<string>().ToArray() ?? [];
        ignoredSummary.IsVisible = follow && avoid.Length > 0;
        ignoredSummary.Text = "本次不需要　" + string.Join("、", avoid.Take(6).Select(SharedSkillAssets.Name)) +
                              (avoid.Length > 6 ? $" 等 {avoid.Length} 项" : "");
        ToolTip.SetTip(ignoredSummary, string.Join("、", avoid.Select(SharedSkillAssets.Name)));
    }

    private StackPanel BuildHintSettings(StackPanel eventColumn, Border priorityCard, Border ignoredCard)
    {
        var heading = PacerPolishTheme.TextBlock("技能提示", 17);
        heading.FontWeight = FontWeight.SemiBold;
        var row = new Grid { ColumnDefinitions = new("*,Auto"), ColumnSpacing = 8 };
        row.Children.Add(heading);
        Grid.SetColumn(hintMode, 1);
        row.Children.Add(hintMode);
        hintFields.Children.Add(hintList);
        hintFields.Children.Add(ignoredSummary);
        var body = new StackPanel { Spacing = 9, Children = { row, hintExplanation, hintFields } };
        var hintCard=PacerPolishTheme.Card(body,16);
        eventColumn.Children.Add(hintCard);
        priorityCard.VerticalAlignment = ignoredCard.VerticalAlignment = VerticalAlignment.Top;
        customHints.ColumnDefinitions = new("*,*");
        Grid.SetColumn(ignoredCard, 1);
        customHints.Children.Add(priorityCard);
        customHints.Children.Add(ignoredCard);
        bool? wasNarrow = null;
        customHints.SizeChanged += (_, _) =>
        {
            if (customHints.Bounds.Width <= 0) return;
            var narrow = PacerLayoutGuard.NextNarrow(customHints.Bounds.Width, 850, wasNarrow, 24);
            if (wasNarrow == narrow) return;
            wasNarrow = narrow;
            customHints.ColumnDefinitions = new(narrow ? "*" : "*,*");
            customHints.RowDefinitions = new(narrow ? "Auto,Auto" : "Auto");
            Grid.SetRow(ignoredCard, narrow ? 1 : 0);
            Grid.SetColumn(ignoredCard, narrow ? 0 : 1);
        };
        hintMode.SelectionChanged += (_, _) => HintSelectionChanged();
        hintList.Refreshed += RenderHints;
        hintList.Changed += value =>
        {
            chosenHintList = value?.DeepClone() as JObject;
            HintSelectionChanged();
        };
        LoadHints();
        return new StackPanel
        {
            Name = "EventAutomaticBody", Spacing = 12,
            Children = { customHints }
        };
    }
}
