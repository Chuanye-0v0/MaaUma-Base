using System;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>Compact 2x2 preflight summary and quick navigation card displayed on the Overview page.</summary>
public sealed class PacerOverviewPreflightCard : Border
{
    private readonly TextBlock modeProfileText = new() { Name = "PreflightModeProfile", FontSize = 15, FontWeight = FontWeight.SemiBold, TextWrapping = TextWrapping.Wrap };
    private readonly TextBlock equipmentBatchText = new() { Name = "PreflightEquipmentBatch", FontSize = 13, TextWrapping = TextWrapping.Wrap };
    private readonly TextBlock purityText = new() { Name = "PreflightPurityText", FontSize = 15, FontWeight = FontWeight.SemiBold, TextWrapping = TextWrapping.Wrap };
    private readonly TextBlock targetsText = new() { Name = "PreflightTargetsText", FontSize = 15, FontWeight = FontWeight.SemiBold, FontFamily = new FontFamily("Cascadia Mono, Consolas"), TextWrapping = TextWrapping.Wrap };
    private readonly TextBlock eventsHeadlineText = new() { Name = "PreflightEventsHeadline", FontSize = 13, FontWeight = FontWeight.SemiBold, TextWrapping = TextWrapping.Wrap };
    private readonly TextBlock withSummaryText = new() { Name = "PreflightWithSummary", FontSize = 13, TextWrapping = TextWrapping.Wrap };
    private readonly Grid tiles = new() { ColumnDefinitions = new("*,*"), RowDefinitions = new("Auto,Auto"), ColumnSpacing = 12, RowSpacing = 12 };

    public event Action? OpenStrategyRequested;
    public event Action? OpenEventsRequested;

    public PacerOverviewPreflightCard()
    {
        Name = "PacerOverviewPreflightCard";
        Padding = new Thickness(18);
        CornerRadius = new CornerRadius(14);
        BorderThickness=new Thickness(1);
        PacerPolishTheme.Bind(this,Border.BackgroundProperty,PacerPolishTheme.Panel);
        PacerPolishTheme.Bind(this,Border.BorderBrushProperty,PacerPolishTheme.Line);

        PacerPolishTheme.Bind(equipmentBatchText,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
        PacerPolishTheme.Bind(withSummaryText,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);

        var tile1 = Tile("模式 / 运行配置", modeProfileText, equipmentBatchText);

        var goStrategy = LinkButton("PreflightGoStrategy", "前往调整策略或恢复纯净 ›", () => OpenStrategyRequested?.Invoke());
        var tile2 = Tile("策略与纯净度", purityText, goStrategy);

        var tile3 = Tile("五维培养目标", targetsText);
        ToolTip.SetTip(tile3,"调整五维目标不计入定制权重覆盖。");

        var goEvents = LinkButton("PreflightGoEvents", "前往查看/定制事件偏好 ›", () => OpenEventsRequested?.Invoke());
        var tile4 = Tile("事件与赛程就绪摘要", eventsHeadlineText, withSummaryText, goEvents);

        tiles.Children.Add(tile1);
        Grid.SetColumn(tile2, 1); tiles.Children.Add(tile2);
        Grid.SetRow(tile3, 1); tiles.Children.Add(tile3);
        Grid.SetColumn(tile4, 1); Grid.SetRow(tile4, 1); tiles.Children.Add(tile4);

        var stack = new StackPanel
        {
            Spacing = 12,
            Children =
            {
                new TextBlock { Text = "开局配置摘要", FontSize = 18, FontWeight = FontWeight.SemiBold },
                tiles
            }
        };
        Child = stack;

        bool? lastNarrow = null;
        SizeChanged += (_, args) =>
        {
            if (args.NewSize.Width <= 0) return;
            var narrow = PacerLayoutGuard.NextNarrow(args.NewSize.Width, 520, lastNarrow, 24);
            if (lastNarrow == narrow) return;
            lastNarrow = narrow;
            tiles.ColumnDefinitions = new(narrow ? "*" : "*,*");
            tiles.RowDefinitions = new(narrow ? "Auto,Auto,Auto,Auto" : "Auto,Auto");
            Grid.SetColumn(tile2, narrow ? 0 : 1); Grid.SetRow(tile2, narrow ? 1 : 0);
            Grid.SetColumn(tile3, 0); Grid.SetRow(tile3, narrow ? 2 : 1);
            Grid.SetColumn(tile4, narrow ? 0 : 1); Grid.SetRow(tile4, narrow ? 3 : 1);
        };
    }

    public void Update(
        string modeProfile,
        string equipmentBatch,
        PurityState state,
        string puritySummary,
        string targets,
        string eventsHeadline,
        string? withSummary)
    {
        modeProfileText.Text = string.IsNullOrWhiteSpace(modeProfile) ? "未读取模式与配置" : modeProfile;
        equipmentBatchText.Text = string.IsNullOrWhiteSpace(equipmentBatch) ? "沿用当前角色 · 沿用当前卡组" : equipmentBatch;
        purityText.Text = string.IsNullOrWhiteSpace(puritySummary) ? "⚪ 策略待读取" : puritySummary;
        PacerPolishTheme.Bind(purityText,TextBlock.ForegroundProperty,state switch
        {
            PurityState.Stale => PacerPolishTheme.Bad,
            PurityState.Custom => PacerPolishTheme.Warn,
            PurityState.Unknown => PacerPolishTheme.Mute,
            _ => PacerPolishTheme.Ok
        });
        targetsText.Text = string.IsNullOrWhiteSpace(targets) ? "未设置目标" : targets;
        eventsHeadlineText.Text = string.IsNullOrWhiteSpace(eventsHeadline) ? "事件偏好 · 已就绪" : eventsHeadline;
        withSummaryText.IsVisible = withSummary != null;
        withSummaryText.Text = withSummary == null ? "" : string.IsNullOrWhiteSpace(withSummary) ? "同行角色优先：自动选择" : withSummary;
    }

    private static Control Tile(string caption, params Control[] children)
    {
        var cap = new TextBlock { Text = caption, FontSize = 13 };
        PacerPolishTheme.Bind(cap,TextBlock.ForegroundProperty,PacerPolishTheme.Mute);
        var stack = new StackPanel { Spacing = 4 };
        stack.Children.Add(cap);
        foreach (var child in children)
            stack.Children.Add(child);
        var border = new Border
        {
            CornerRadius = new CornerRadius(10),
            BorderThickness = new Thickness(1),
            Padding = new Thickness(12, 10),
            Child = stack
        };
        PacerPolishTheme.Bind(border,Border.BorderBrushProperty,PacerPolishTheme.Line);
        PacerPolishTheme.Bind(border,Border.BackgroundProperty,PacerPolishTheme.Panel2);
        return border;
    }

    private static Button LinkButton(string name, string text, Action click)
    {
        var btn = new Button
        {
            Name = name,
            Content = text,
            FontSize = 13,
            Padding = new Thickness(8, 3),
            Margin = new Thickness(0, 2, 0, 0),
            HorizontalAlignment = HorizontalAlignment.Left
        };
        PacerPolishTheme.Secondary(btn);btn.Padding=new Thickness(8,3);btn.FontSize=13;
        btn.Click += (_, _) => click();
        return btn;
    }
}
