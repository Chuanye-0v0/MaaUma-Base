using System;
using System.Collections.Generic;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>Right slide-over drawer displaying L0..L4 purity breakdown, diff table, and 1-click official restore.</summary>
public sealed class PacerPurityDrawer : Grid
{
    private readonly Border backdrop = new()
    {
        Name = "PacerPurityDrawerBackdrop",
        Background = new SolidColorBrush(Color.FromArgb(115, 0, 0, 0)),
        HorizontalAlignment = HorizontalAlignment.Stretch,
        VerticalAlignment = VerticalAlignment.Stretch
    };
    private readonly Border panel = new()
    {
        Name = "PacerPurityDrawerPanel",
        Width = 490,
        MaxWidth = 540,
        HorizontalAlignment = HorizontalAlignment.Right,
        VerticalAlignment = VerticalAlignment.Stretch,
        BorderThickness = new Thickness(1, 0, 0, 0),
        Padding = new Thickness(22)
    };
    private readonly TextBlock subtitleText = new()
    {
        Name = "PacerPurityDrawerSubtitle",
        FontSize = PacerPolishTheme.HintSize,
        TextWrapping = TextWrapping.Wrap
    };
    private readonly Border summaryBanner = new()
    {
        CornerRadius = new CornerRadius(12),
        BorderThickness = new Thickness(1),
        Padding = new Thickness(16)
    };
    private readonly TextBlock summaryTitle = new() { FontSize = PacerPolishTheme.BodySize, FontWeight = FontWeight.SemiBold, TextWrapping = TextWrapping.Wrap };
    private readonly TextBlock summaryDesc = PacerPolishTheme.TextBlock("", PacerPolishTheme.HintSize, PacerPolishTheme.Sub);
    private readonly StackPanel itemsPanel = new() { Name = "PacerPurityDrawerItems", Spacing = 8 };
    private readonly Button editWeightsBtn = new()
    {
        Name = "PacerPurityDrawerEditWeights",
        Content = "在「高级工具 → 评分权重与基础倍率」中编辑",
        Height = 34,
        Padding = new Thickness(12, 0),
        VerticalContentAlignment = VerticalAlignment.Center
    };
    private readonly Button purifyBtn = new()
    {
        Name = "PacerPurityDrawerPurify",
        Content = "✓ 已是官方纯净",
        Height = 34,
        Padding = new Thickness(14, 0),
        FontWeight = FontWeight.SemiBold,
        VerticalContentAlignment = VerticalAlignment.Center
    };

    public event Action? EditWeightsRequested;
    public event Action? PurifyRequested;
    public int DisplayedItemCount { get; private set; }

    public PacerPurityDrawer()
    {
        Name = "PacerPurityDrawer";
        IsVisible = false;
        HorizontalAlignment = HorizontalAlignment.Stretch;
        VerticalAlignment = VerticalAlignment.Stretch;

        PacerPolishTheme.Install(this);
        PacerPolishTheme.Bind(panel, Border.BackgroundProperty, PacerPolishTheme.Bg);
        PacerPolishTheme.Bind(panel, Border.BorderBrushProperty, PacerPolishTheme.Line);
        PacerPolishTheme.Bind(subtitleText, TextBlock.ForegroundProperty, PacerPolishTheme.Sub);
        PacerPolishTheme.Secondary(editWeightsBtn);
        PacerPolishTheme.Primary(purifyBtn);

        backdrop.PointerPressed += (_, _) => Close();
        panel.PointerPressed += (_, e) => e.Handled = true;

        var closeBtn = new Button
        {
            Name = "PacerPurityDrawerClose",
            Content = "关闭",
            Height = 30,
            Padding = new Thickness(12, 0),
            VerticalAlignment = VerticalAlignment.Top,
            VerticalContentAlignment = VerticalAlignment.Center
        };
        PacerPolishTheme.Secondary(closeBtn);
        closeBtn.Click += (_, _) => Close();

        var heading = PacerPolishTheme.TextBlock("当前生效策略与覆盖明细", PacerPolishTheme.SectionSize);
        heading.FontWeight = FontWeight.SemiBold;
        var headerLeft = new StackPanel
        {
            Spacing = 4,
            Children =
            {
                heading,
                subtitleText
            }
        };
        var header = new Grid
        {
            ColumnDefinitions = new("*,Auto"),
            ColumnSpacing = 12,
            Margin = new Thickness(0, 0, 0, 12)
        };
        header.Children.Add(headerLeft);
        Grid.SetColumn(closeBtn, 1);
        header.Children.Add(closeBtn);

        summaryBanner.Child = new StackPanel { Spacing = 4, Children = { summaryTitle, summaryDesc } };

        var itemsHeading = PacerPolishTheme.TextBlock("分层覆盖检查清单", PacerPolishTheme.SectionSize);
        itemsHeading.FontWeight = FontWeight.SemiBold;
        var bodyStack = new StackPanel
        {
            Spacing = 12,
            Children =
            {
                summaryBanner,
                itemsHeading,
                PacerPolishTheme.TextBlock("合并读取 options 层与 larc_policy 回退层", PacerPolishTheme.HintSize, PacerPolishTheme.Sub),
                itemsPanel
            }
        };
        var bodyScroll = new ScrollViewer
        {
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            Content = bodyStack
        };

        var footer = new StackPanel
        {
            Spacing = 8,
            Margin = new Thickness(0, 14, 0, 0)
        };
        editWeightsBtn.HorizontalAlignment = HorizontalAlignment.Stretch;
        editWeightsBtn.HorizontalContentAlignment = HorizontalAlignment.Center;
        purifyBtn.HorizontalAlignment = HorizontalAlignment.Stretch;
        purifyBtn.HorizontalContentAlignment = HorizontalAlignment.Center;
        footer.Children.Add(editWeightsBtn);
        footer.Children.Add(purifyBtn);

        editWeightsBtn.Click += (_, _) =>
        {
            Close();
            EditWeightsRequested?.Invoke();
        };
        purifyBtn.Click += (_, _) =>
        {
            Close();
            PurifyRequested?.Invoke();
        };

        var shell = new Grid { RowDefinitions = new("Auto,*,Auto") };
        shell.Children.Add(header);
        Grid.SetRow(bodyScroll, 1);
        shell.Children.Add(bodyScroll);
        Grid.SetRow(footer, 2);
        shell.Children.Add(footer);
        panel.Child = shell;

        Children.Add(backdrop);
        Children.Add(panel);
    }

    public void Open(string contextSubtitle, IReadOnlyList<PurityReport> reports)
    {
        subtitleText.Text = contextSubtitle;
        var (agg, _, _) = PacerPurity.SummarizeDocument(reports);
        var revs = string.Join(" / ", reports.Select(r => string.IsNullOrWhiteSpace(r.Revision) ? "默认" : r.Revision).Distinct());
        var totalEff = reports.Sum(r => r.EffectiveCount);
        var isPure = agg is PurityState.Pure or PurityState.EquivalentPure;

        if (agg == PurityState.Stale)
        {
            var hasMissingRev = reports.Any(r => r.Items.Any(i => i.Layer == PurityLayer.L0Revision));
            SetSummaryTone(PacerPolishTheme.Warn, PacerPolishTheme.WarnSoft);
            summaryTitle.Text = hasMissingRev
                ? "🟠 当前方案使用了历史策略版本"
                : $"🟠 检测到旧版策略覆盖（{totalEff} 项）";
            var staleLine = reports.Select(r => r.StaleReason).FirstOrDefault(s => !string.IsNullOrWhiteSpace(s));
            summaryDesc.Text = (staleLine ?? "旧版方案参数与当前内置策略可能存在差异。") + " 建议点击下方「✦ 恢复官方策略」切换为当前标准策略（不会改动马娘、卡组与五维目标）。";
        }
        else if (agg == PurityState.Custom)
        {
            SetSummaryTone(PacerPolishTheme.Warn, PacerPolishTheme.WarnSoft);
            summaryTitle.Text = $"🟠 当前策略含 {totalEff} 项自定义覆盖（基准：{revs}）";
            summaryDesc.Text = "仅下表列出的自定义层生效，其余参数跟随官方 preset；恢复官方策略不会改动五维培养目标、马娘卡组或事件配置。";
        }
        else if (agg == PurityState.Unknown)
        {
            SetSummaryTone(PacerPolishTheme.Sub, PacerPolishTheme.Panel2, PacerPolishTheme.Line);
            summaryTitle.Text = "⚪ 历史 / 继承策略状态";
            summaryDesc.Text = "当前步骤未锁定具体的 baseline revision，将沿用原配置默认值。";
        }
        else
        {
            SetSummaryTone(PacerPolishTheme.Ok, PacerPolishTheme.OkSoft);
            summaryTitle.Text = agg == PurityState.EquivalentPure
                ? $"🟢 等效官方纯净（基准：{revs}，含未改分数的空壳）"
                : $"🟢 100% 官方纯净策略（基准：{revs}）";
            summaryDesc.Text = "L1 五维偏好、L2 基础倍率、L3 细调/公式、L4 分年策略全部为官方出厂设定（调整五维培养目标不破坏纯净度）。";
        }

        itemsPanel.Children.Clear();
        var count = 0;
        foreach (var report in reports)
        {
            if (reports.Count > 1)
            {
                var stepHead = PacerPolishTheme.TextBlock($"{report.Emoji} 步骤：{report.StepLabel}（策略：{report.Revision ?? "继承"}）", PacerPolishTheme.BodySize);
                stepHead.FontWeight = FontWeight.SemiBold;
                stepHead.Margin = new Thickness(0, 4, 0, 0);
                itemsPanel.Children.Add(stepHead);
            }
            if (report.Items.Count == 0) continue;
            foreach (var item in report.Items)
            {
                count++;
                itemsPanel.Children.Add(BuildItemRow(item));
            }
        }
        DisplayedItemCount = count;

        if (count == 0)
        {
            var emptyBox = PacerPolishTheme.Card(PacerPolishTheme.TextBlock("✓ 无任何覆盖或残留壳，L0–L4 全量纯净。",
                PacerPolishTheme.HintSize, PacerPolishTheme.Ok));
            itemsPanel.Children.Add(emptyBox);
        }

        var canPurify = !isPure || agg == PurityState.EquivalentPure;
        purifyBtn.IsEnabled = canPurify;
        if (canPurify)
        {
            var revSingle = reports.Select(r => r.Revision).FirstOrDefault(r => !string.IsNullOrWhiteSpace(r));
            purifyBtn.Content = agg == PurityState.EquivalentPure
                ? "✦ 清理空壳恢复纯正默认"
                : (string.IsNullOrEmpty(revSingle) ? "✦ 恢复官方策略" : $"✦ 恢复 {revSingle} 官方策略");
        }
        else
        {
            purifyBtn.Content = "✓ 已是官方纯净";
        }

        IsVisible = true;
    }

    public void Close() => IsVisible = false;

    private void SetSummaryTone(string foreground, string background, string? border = null)
    {
        PacerPolishTheme.Bind(summaryTitle, TextBlock.ForegroundProperty, foreground);
        PacerPolishTheme.Bind(summaryBanner, Border.BackgroundProperty, background);
        PacerPolishTheme.Bind(summaryBanner, Border.BorderBrushProperty, border ?? foreground);
    }

    private static Control BuildItemRow(PurityItem item)
    {
        var layerTag = item.Layer switch
        {
            PurityLayer.L0Revision => "L0",
            PurityLayer.L1Attribute => "L1",
            PurityLayer.L2Base => "L2",
            PurityLayer.L3Tuning => "L3",
            PurityLayer.L4Workflow => "L4",
            _ => "--"
        };
        var badgeText = PacerPolishTheme.TextBlock(layerTag, PacerPolishTheme.HintSize, PacerPolishTheme.Sub);
        badgeText.FontFamily = new FontFamily("Cascadia Mono, Consolas");
        badgeText.FontWeight = FontWeight.SemiBold;
        var layerBadge = new Border
        {
            CornerRadius = new CornerRadius(5),
            Padding = new Thickness(6, 2),
            VerticalAlignment = VerticalAlignment.Top,
            Child = badgeText
        };
        PacerPolishTheme.Bind(layerBadge, Border.BackgroundProperty, PacerPolishTheme.Panel2);
        var label = PacerPolishTheme.TextBlock(item.Label);
        label.FontWeight = FontWeight.SemiBold;
        var titleRow = new Grid { ColumnDefinitions = new("Auto,*"), ColumnSpacing = 8 };
        titleRow.Children.Add(layerBadge);
        Grid.SetColumn(label, 1);
        titleRow.Children.Add(label);
        var pathText = new TextBlock
        {
            Text = item.Path,
            FontSize = PacerPolishTheme.HintSize,
            FontFamily = new FontFamily("Cascadia Mono, Consolas"),
            TextWrapping = TextWrapping.Wrap
        };
        PacerPolishTheme.Bind(pathText, TextBlock.ForegroundProperty, PacerPolishTheme.Mute);

        var left = new StackPanel { Spacing = 3, Children = { titleRow, pathText } };

        var actualText = new TextBlock
        {
            Text = item.ActualText,
            FontSize = PacerPolishTheme.HintSize,
            FontFamily = new FontFamily("Cascadia Mono, Consolas"),
            FontWeight = FontWeight.SemiBold,
            TextAlignment = TextAlignment.Right,
            TextWrapping = TextWrapping.Wrap
        };
        PacerPolishTheme.Bind(actualText, TextBlock.ForegroundProperty, item.Effective ? PacerPolishTheme.Warn : PacerPolishTheme.Sub);
        var defText = new TextBlock
        {
            Text = "默认 " + item.DefaultText,
            FontSize = PacerPolishTheme.HintSize,
            FontFamily = new FontFamily("Cascadia Mono, Consolas"),
            TextAlignment = TextAlignment.Right,
            TextWrapping = TextWrapping.Wrap
        };
        PacerPolishTheme.Bind(defText, TextBlock.ForegroundProperty, PacerPolishTheme.Sub);

        var right = new StackPanel
        {
            Spacing = 2,
            HorizontalAlignment = HorizontalAlignment.Stretch,
            VerticalAlignment = VerticalAlignment.Center,
            Children = { actualText, defText }
        };

        var grid = new Grid { ColumnDefinitions = new("3*,2*"), ColumnSpacing = 12 };
        grid.Children.Add(left);
        Grid.SetColumn(right, 1);
        grid.Children.Add(right);

        return PacerPolishTheme.Card(grid, 12);
    }
}
