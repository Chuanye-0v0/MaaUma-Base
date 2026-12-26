using System;
using System.Collections.Generic;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Media.Imaging;
using Avalonia.Platform;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed class MaaUmaPacerGettingStartedView : UserControl
{
    private static readonly Dictionary<string, Bitmap> Images = new();
    private readonly record struct Mark(double X, double Y, double Width, double Height, string Number);

    public MaaUmaPacerGettingStartedView(
        Action? openOverview = null,
        Action? openConfig = null,
        Action? openStrategy = null,
        Action? openPlanning = null)
    {
        Name = "PacerGettingStarted";
        PacerPolishTheme.Install(this);

        var heading = new DockPanel { LastChildFill = true };
        if (openOverview != null)
        {
            var button = NavigationButton("PacerGuideOpenOverview", "去运行总览开始", openOverview, primary: true);
            button.HorizontalAlignment = HorizontalAlignment.Right;
            button.VerticalAlignment = VerticalAlignment.Center;
            button.Margin = new Thickness(12, 0, 0, 0);
            DockPanel.SetDock(button, Dock.Right);
            heading.Children.Add(button);
        }
        heading.Children.Add(new StackPanel
        {
            Spacing = 4,
            Children =
            {
                Text("新手快速上手", PacerPolishTheme.TitleSize, true),
                MutedText("先选剧本，再从常规育成、历战种马分组中选择方案。UAF 可在育成配置页核对马娘、卡组与赛程，按单局运行。"),
            },
        });

        var callout = PacerPolishTheme.Card(
            Text("核心口诀：游戏停在凯旋门育成主页 → 「育成配置」选方案点保存 → 「运行总览」点「按当前配置开始」。",
                PacerPolishTheme.BodySize, true), 12);
        PacerPolishTheme.Bind(callout, Border.BackgroundProperty, PacerPolishTheme.AccentSoft);
        PacerPolishTheme.Bind(callout, Border.BorderBrushProperty, PacerPolishTheme.Accent);

        var steps = CardGrid(3, 200,
            StepCard("① 准备模拟器", "720×1280 竖屏 · 与本软件同为管理员权限 · 到「系统设置 → 模拟器连接」绑定。"),
            StepCard("② 选好配置", "在「育成配置」选培养方案与默认策略，改过的项会亮黄点；改完记得点保存。"),
            StepCard("③ 一键开跑", "游戏留在育成主页（含首回合\"?\"）或选好种马停首页，回「运行总览」点开始。"));

        var navigation = CardGrid(2, 290,
            NavCard("▶ 运行总览", "接管当前局或从主页自动开局；支持本局临时暂停点、进度监控与停机诊断。",
                "PacerGuideNavOverview", "前往运行总览 →", openOverview),
            NavCard("☷ 育成配置", "历战种马在「赛程与跑法」指定加赛，在「育成条件与因子」选择重抽方式。修改后在底部统一保存。",
                "PacerGuideNavConfig", "前往育成配置 →", openConfig),
            NavCard("◇ 高级工具", "进阶微调评分权重、分年阶段策略与 AI 决策；日常用推荐默认策略即可，随时可一键「恢复官方纯净」。",
                "PacerGuideNavStrategy", "前往高级工具 →", openStrategy),
            NavCard("▦ 资料与规划", "左侧主栏合并入口：种马库扫描筛选、团队配种规划、配种相性、本机技能 / SP / 赛道收益计算。",
                "PacerGuideNavPlanning", "前往资料与规划 →", openPlanning));

        var hasAnyBitmap = TryLoadGuideBitmap("career-home.png") != null
            || TryLoadGuideBitmap("race-day-skill-entry.png") != null
            || TryLoadGuideBitmap("skill-selection.png") != null;
        var skills = new StackPanel
        {
            Name = "PacerGuideSkillsSteps",
            Spacing = 8,
            Children =
            {
                NumberedHint("1", hasAnyBitmap ? "等状态变为「已暂停」再操作"
                    : "等状态变为「已暂停」再操作；点技能入口（普通育成主界面右下角「技能」，比赛日界面左下角「技能」）"),
                NumberedHint("2", hasAnyBitmap ? "右侧点绿「+」选技能后点「确定」"
                    : "顶部看剩余 Pt，右侧点绿色「+」勾选想学的技能，再点底部「确定」并确认购买"),
                NumberedHint("3", hasAnyBitmap ? "务必点左下角「返回」回育成主页"
                    : "买完务必点左下角「返回」，回到凯旋门育成主界面"),
                NumberedHint("4", hasAnyBitmap ? "面板点「继续」"
                    : "切回 Maa 面板点「继续」（若停在技能交接点，点「技能已学完，继续本局」）"),
            },
        };
        if (hasAnyBitmap)
            skills.Children.Add(Pictures());

        var faq = new StackPanel
        {
            Spacing = 8,
            Children =
            {
                StepCard("Q1 搜不到模拟器 / 连接丢失", "确认 MuMu 与本软件均为「以管理员身份运行」，分辨率设 720×1280 竖屏后在设置重刷设备。"),
                StepCard("Q2 如何导入 / 导出配置", "「育成配置」顶栏点「管理配置 → 导入配置 / 导出当前配置」，支持 .json 与 .zip 配置包。"),
                StepCard("Q3 停在「画面尚未识别」", "若误点了游戏自带「自主训练中（倒计时）」请点取消退回主页；临时弹窗清掉后点「继续当前局」。"),
                StepCard("Q4 提示「角色与配置不一致」", "中途接管请在「马娘与卡组」选「沿用当前角色」；主页新开局需选对目标角色与衣装。"),
                StepCard("Q5 同设备冲突 / TP 不足", "同一台模拟器同时只跑日活或育成其一；默认不自动吃药/花钻，TP 不足会安全停机等你手动补充。"),
                StepCard("Q6 遇到疑难停机怎么反馈", "点「查看并提交停止报告」预览脱敏文字。可勾选停机截图，先检查隐私再提交。提交成功后复制 BF 单号，发给奇宝子即可查询。"),
            },
        };

        var guide = new StackPanel
        {
            Spacing = 12,
            Margin = new Thickness(18),
            MaxWidth = 1080,
            HorizontalAlignment = HorizontalAlignment.Stretch,
            Children =
            {
                PacerPolishTheme.Card(new StackPanel { Spacing = 12, Children = { heading, callout, steps } }, 16),
                PacerPolishTheme.Card(new StackPanel
                {
                    Spacing = 10,
                    Children = { Text("功能导航", PacerPolishTheme.SectionSize, true), navigation },
                }, 16),
                CollapsedSection("PacerGuideSkillsExpander", "手动学技能：4 步口诀", skills),
                CollapsedSection("PacerGuideFaqExpander", "高频排障速查（6 条）", faq),
            },
        };
        var scroll = new ScrollViewer
        {
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            HorizontalContentAlignment = HorizontalAlignment.Stretch,
            Content = guide,
        };
        PacerPolishTheme.Bind(scroll, ScrollViewer.BackgroundProperty, PacerPolishTheme.Bg);
        Content = scroll;
    }

    private static Button NavigationButton(string name, string caption, Action callback, bool primary = false)
    {
        var button = new Button
        {
            Name = name,
            Content = caption,
            CornerRadius = new CornerRadius(8),
            HorizontalAlignment = HorizontalAlignment.Left,
        };
        if (primary)
            PacerPolishTheme.Primary(button);
        else
            PacerPolishTheme.Secondary(button);
        button.Click += (_, _) => callback();
        return button;
    }

    // Equal-width cards wrap into fewer columns when the sidebar leaves less space.
    private static Grid CardGrid(int maxColumns, double minCardWidth, params Control[] cards)
    {
        const double gap = 10;
        var grid = new Grid { ColumnSpacing = gap, RowSpacing = gap };
        var columns = 0;
        void ArrangeCards(int count)
        {
            if (columns == count) return;
            columns = count;
            grid.ColumnDefinitions.Clear();
            grid.RowDefinitions.Clear();
            for (var i = 0; i < columns; i++)
                grid.ColumnDefinitions.Add(new ColumnDefinition(GridLength.Star));
            for (var i = 0; i < (cards.Length + columns - 1) / columns; i++)
                grid.RowDefinitions.Add(new RowDefinition(GridLength.Auto));
            for (var i = 0; i < cards.Length; i++)
            {
                Grid.SetColumn(cards[i], i % columns);
                Grid.SetRow(cards[i], i / columns);
            }
        }

        ArrangeCards(maxColumns);
        foreach (var card in cards) grid.Children.Add(card);
        grid.SizeChanged += (_, args) =>
        {
            if (args.NewSize.Width <= 0) return;
            ArrangeCards(Math.Clamp((int)((args.NewSize.Width + gap) / (minCardWidth + gap)), 1, maxColumns));
        };
        return grid;
    }

    private static Border SubCard(Control content, double padding = 12)
    {
        var card = PacerPolishTheme.Card(content, padding);
        PacerPolishTheme.Bind(card, Border.BackgroundProperty, PacerPolishTheme.Panel2);
        return card;
    }

    private static Border StepCard(string title, string description) => SubCard(new StackPanel
    {
        Spacing = 4,
        Children = { Text(title, PacerPolishTheme.BodySize, true), MutedText(description) },
    });

    private static Border NavCard(string title, string description, string name, string caption, Action? callback)
    {
        var grid = new Grid { RowDefinitions = new RowDefinitions("*,Auto"), RowSpacing = 8 };
        grid.Children.Add(new StackPanel
        {
            Spacing = 4,
            Children = { Text(title, PacerPolishTheme.SectionSize, true), MutedText(description) },
        });
        if (callback != null)
        {
            var button = NavigationButton(name, caption, callback);
            Grid.SetRow(button, 1);
            grid.Children.Add(button);
        }
        return SubCard(grid);
    }

    private static Border CollapsedSection(string name, string title, Control content) =>
        PacerPolishTheme.Card(new Expander
        {
            Name = name,
            Header = Text(title, PacerPolishTheme.SectionSize, true),
            IsExpanded = false,
            HorizontalAlignment = HorizontalAlignment.Stretch,
            HorizontalContentAlignment = HorizontalAlignment.Stretch,
            Content = content,
        }, 8);

    private static Control NumberedHint(string number, string hint)
    {
        var label = PacerPolishTheme.TextBlock(number, PacerPolishTheme.HintSize, PacerPolishTheme.Accent);
        label.FontWeight = FontWeight.SemiBold;
        label.HorizontalAlignment = HorizontalAlignment.Center;
        var pill = new Border
        {
            Width = 23,
            Height = 23,
            CornerRadius = new CornerRadius(12),
            BorderThickness = new Thickness(1),
            VerticalAlignment = VerticalAlignment.Top,
            Child = label,
            Margin = new Thickness(0, 0, 8, 0),
        };
        PacerPolishTheme.Bind(pill, Border.BackgroundProperty, PacerPolishTheme.AccentSoft);
        PacerPolishTheme.Bind(pill, Border.BorderBrushProperty, PacerPolishTheme.Accent);
        DockPanel.SetDock(pill, Dock.Left);
        return new DockPanel { Children = { pill, MutedText(hint) } };
    }

    private static Control Pictures() => CardGrid(3, 210,
        Picture("career-home.png", "A. 凯旋门育成主页",
            new[] { ("1", "位置：普通育成主界面右下角「技能」") },
            new Mark(509, 934, 186, 121, "1")),
        Picture("race-day-skill-entry.png", "B. 比赛日技能入口",
            new[] { ("1", "位置：比赛日界面左下角「技能」") },
            new Mark(26, 1025, 188, 120, "1")),
        Picture("skill-selection.png", "C. 选技能 → 确定 → 返回",
            new[] { ("1", "顶部看剩余 Pt"), ("2", "右侧点绿色「+」"), ("3", "底部点「确定」"), ("4", "左下角点「返回」回主界面") },
            new Mark(273, 396, 417, 52, "1"), new Mark(626, 836, 52, 53, "2"),
            new Mark(216, 1040, 288, 83, "3"), new Mark(22, 1190, 125, 85, "4")));

    private static Border Picture(string file, string title, (string Number, string Hint)[] hints, params Mark[] marks)
    {
        var content = new StackPanel { Spacing = 6 };
        content.Children.Add(Text(title, PacerPolishTheme.BodySize, true));
        var bitmap = TryLoadGuideBitmap(file);
        if (bitmap != null)
        {
            var button = new Button
            {
                Name = "PacerGuideImage_" + file.Replace('-', '_').Replace('.', '_'),
                Padding = new Thickness(0),
                Background = Brushes.Transparent,
                BorderThickness = new Thickness(0),
                HorizontalAlignment = HorizontalAlignment.Center,
                Content = new Viewbox { MaxWidth = 260, Stretch = Stretch.Uniform, Child = AnnotatedImage(file, bitmap, marks) },
            };
            ToolTip.SetTip(button, "点击查看原生大小图示");
            button.Click += (_, _) =>
            {
                var zoom = new Window
                {
                    Title = title + " · 按钮位置图示",
                    Width = 780,
                    Height = 920,
                    WindowStartupLocation = WindowStartupLocation.CenterOwner,
                    Content = new ScrollViewer
                    {
                        Content = AnnotatedImage(file, bitmap, marks),
                        HorizontalScrollBarVisibility = ScrollBarVisibility.Auto,
                        VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
                    },
                };
                PacerPolishTheme.Install(zoom);
                PacerPolishTheme.Bind(zoom, Window.BackgroundProperty, PacerPolishTheme.Bg);
                if (TopLevel.GetTopLevel(button) is Window owner && owner.IsVisible)
                    _ = zoom.ShowDialog(owner);
                else
                    zoom.Show();
            };
            content.Children.Add(button);
            content.Children.Add(MutedText("点图可放大查看"));
        }

        // Without a bitmap, only the compact, theme-aware positional hints remain.
        foreach (var (number, hint) in hints)
            content.Children.Add(NumberedHint(number, hint));
        return SubCard(content);
    }

    private static Bitmap? TryLoadGuideBitmap(string file)
    {
        lock (Images)
        {
            if (Images.TryGetValue(file, out var cached))
                return cached;
            try
            {
                var uri = new Uri("avares://MFAAvalonia.Core/Assets/MaaUmaPacerGuide/" + file);
                if (!AssetLoader.Exists(uri))
                    return null;
                using var stream = AssetLoader.Open(uri);
                var bitmap = new Bitmap(stream);
                Images.Add(file, bitmap);
                return bitmap;
            }
            catch
            {
                return null;
            }
        }
    }

    private static Canvas AnnotatedImage(string file, Bitmap bitmap, Mark[] marks)
    {
        var canvas = new Canvas { Width = 720, Height = 1280, ClipToBounds = true };
        canvas.Children.Add(new Image
        {
            Name = "PacerGuideBitmap_" + file.Replace('-', '_').Replace('.', '_'),
            Source = bitmap,
            Width = 720,
            Height = 1280,
            Stretch = Stretch.Fill,
        });
        foreach (var mark in marks)
        {
            var outline = new Border
            {
                Width = mark.Width,
                Height = mark.Height,
                BorderThickness = new Thickness(6),
                BorderBrush = new SolidColorBrush(Color.Parse("#E3344F")),
                CornerRadius = new CornerRadius(9),
                IsHitTestVisible = false,
            };
            Canvas.SetLeft(outline, mark.X);
            Canvas.SetTop(outline, mark.Y);
            canvas.Children.Add(outline);

            var badge = new Border
            {
                Width = 52,
                Height = 52,
                CornerRadius = new CornerRadius(26),
                Background = new SolidColorBrush(Color.Parse("#D82441")),
                IsHitTestVisible = false,
                Child = new TextBlock
                {
                    Text = mark.Number,
                    FontSize = 36,
                    FontWeight = FontWeight.Bold,
                    Foreground = Brushes.White,
                    HorizontalAlignment = HorizontalAlignment.Center,
                    VerticalAlignment = VerticalAlignment.Center,
                },
            };
            Canvas.SetLeft(badge, mark.X);
            Canvas.SetTop(badge, Math.Max(2, mark.Y - 58));
            canvas.Children.Add(badge);
        }
        return canvas;
    }

    private static TextBlock Text(string text, double size, bool bold = false)
    {
        var block = PacerPolishTheme.TextBlock(text, size);
        block.FontWeight = bold ? FontWeight.SemiBold : FontWeight.Normal;
        block.LineHeight = size * 1.4;
        return block;
    }

    private static TextBlock MutedText(string text)
    {
        var block = PacerPolishTheme.TextBlock(text, PacerPolishTheme.HintSize, PacerPolishTheme.Sub);
        block.LineHeight = PacerPolishTheme.HintSize * 1.4;
        return block;
    }
}
