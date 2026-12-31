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
        Action? openPlanning = null,
        Action? openSkillSetup = null,
        Action? openConnection = null,
        Action? openTour = null)
    {
        Name = "PacerGettingStarted";
        PacerPolishTheme.Install(this);

        var heading = new DockPanel { LastChildFill = true };
        if (openTour != null)
        {
            var replay = NavigationButton("PacerGuideReplay", "重看功能引导", openTour);
            replay.Margin = new Thickness(12, 0, 0, 0);
            DockPanel.SetDock(replay, Dock.Right);
            heading.Children.Add(replay);
        }
        if (openOverview != null)
        {
            var button = NavigationButton("PacerGuideOpenOverview", "查看运行总览", openOverview);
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
                Text("第一次育成", PacerPolishTheme.TitleSize, true),
                MutedText("从游戏主页开局，或接着当前局继续。先选好模拟器，再选择剧本和方案。"),
            },
        });

        var callout = PacerPolishTheme.Card(
            Text("想让助手逐回合育成，选「育成配置」。想用游戏自带的自主训练，去日活勾选「开种」。",
                PacerPolishTheme.BodySize, true), 12);
        PacerPolishTheme.Bind(callout, Border.BackgroundProperty, PacerPolishTheme.AccentSoft);
        PacerPolishTheme.Bind(callout, Border.BorderBrushProperty, PacerPolishTheme.Accent);

        var steps = CardGrid(3, 230,
            NavCard("① 连接模拟器", "使用 720×1280 竖屏。日活和育成共用当前设备，已选好模拟器可跳过这一步。",
                "PacerGuideNavConnection", "选择模拟器", openConnection),
            NavCard("② 选择马娘和卡组", "在顶栏选剧本、用途和方案。新开局请核对衣装与支援卡，中途接管可沿用当前角色。",
                "PacerGuideNavConfig", "前往育成配置", openConfig),
            NavCard("③ 设置学技与收尾", "有技能清单 JSON 时点「导入并选用…」。确认截止档和补学设置，种马方案还可在本页设置因子重抽。",
                "PacerGuideNavSkills", "前往学技与收尾", openSkillSetup));

        var navigation = CardGrid(2, 290,
            NavCard("启动 UAF", "在「赛程与跑法」核对参赛计划、跑法和重赛闹钟。确认局数与消耗，保存后点「核对并启动 UAF」。暂停后请点「继续本轮」。",
                "PacerGuideNavOverview", "查看本轮进度", openOverview),
            StepCard("日活开种与收菜", "只跑一局时，打开「开种」设置，次数设为 1，勾选「新开 1 局，完成后自动收菜」并保存。已有自主育成时，另勾等待已有育成，它会计入第一局。单独勾「收菜」只检查一次。"),
            NavCard("高级工具", "需要进一步调整评分权重时再打开。新方案可以先使用默认策略。",
                "PacerGuideNavStrategy", "前往高级工具 →", openStrategy),
            NavCard("资料与规划", "查找已有种马、规划配种，或比较技能和赛道收益。",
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
                    : "买完点左下角「返回」，回到原来的育成页面"),
                NumberedHint("4", hasAnyBitmap ? "面板点「继续」"
                    : "回到运行总览，按当前暂停提示继续原局"),
            },
        };
        if (hasAnyBitmap)
            skills.Children.Add(Pictures());

        var faq = new StackPanel
        {
            Spacing = 8,
            Children =
            {
                StepCard("Q1 搜不到模拟器", "确认模拟器已启动并启用 ADB，到「系统设置 → 模拟器连接」刷新并选择设备。"),
                StepCard("Q2 如何分享培养方案", "在「育成配置 → 管理方案…」选「导出当前方案」生成 JSON。「导入配置」可读 JSON 或方案 ZIP。导入后请重新核对开局补给、因子方案和技能清单。"),
                StepCard("Q3 停在「画面尚未识别」", "若误点了游戏自带「自主训练中（倒计时）」请点取消退回主页；临时弹窗清掉后点「继续当前局」。"),
                StepCard("Q4 提示「角色与配置不一致」", "中途接管请在「马娘与卡组」选「沿用当前角色」；主页新开局需选对目标角色与衣装。"),
                StepCard("Q5 同设备冲突 / TP 不足", "同一台模拟器不能同时跑日活和育成。开局前核对本轮 TP 药和萝卜上限，无需自动补给时保持关闭。"),
                StepCard("Q6 遇到疑难停机怎么反馈", "点「查看并提交停止报告」预览脱敏文字。可勾选停机截图，先检查隐私再提交。提交成功后复制 BF 单号，发给奇宝子即可查询。"),
            },
        };

        var disclaimer = new StackPanel
        {
            Spacing = 8,
            Children =
            {
                StepCard("一、开源免费与日常减负定位", "100% 开源免费（GNU GPL v3），仅用于清日活、防爆体与攒日常垫脚种马。严禁二道贩子倒卖及商业代养/刷单盈利，凡花钱购买软件本体均属被骗。"),
                StepCard("二、纯外部视觉与白盒规则路线", "仅通过外部截屏识图 + 模拟普通点击运行，不抓包、不拦截或篡改网络通信、不读写游戏内存、不注入、不 Hook、无需 Root；内部为公开透明的本地白盒数学打分规则，无黑盒神经网络/强化学习模型，无运行时蒙特卡洛搜索（MCTS）。"),
                StepCard("三、使用边界与风险自担免责", "与游戏官方无任何关联；策略与出分不代表强于手操，不参与 96 冲榜、商业代养、刷切接单或社区引战；外部社区晒图被问及时请如实说明由辅助养成。不保证零 Bug 或永不封号，第三方辅助存在违反用户协议风险，请理性评估、自愿使用。"),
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
                    Children = { Text("启动与常用操作", PacerPolishTheme.SectionSize, true), navigation },
                }, 16),
                StepCard("技能清单怎么分享？", "在「技能清单」点「导出」保存 JSON。只想存进本机库时用「导入」，想让当前育成方案直接使用时，在「学技与收尾」点「导入并选用…」，选好档位后保存方案。"),
                CollapsedSection("PacerGuideSkillsExpander", "手动学技能：4 步口诀", skills),
                CollapsedSection("PacerGuideFaqExpander", "高频排障速查（6 条）", faq),
                CollapsedSection("PacerGuideDisclaimerExpander", "定位说明、技术边界与免责声明", disclaimer),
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
