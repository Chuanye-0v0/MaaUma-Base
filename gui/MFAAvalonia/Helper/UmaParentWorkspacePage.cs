using System;
using System.Collections.Generic;
using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Avalonia.Styling;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed class UmaParentWorkspacePage : UserControl
{
    private readonly Func<Control> createLibrary;
    private readonly Func<Control>? createPlanner;
    private readonly Func<Action<string>, UmaParentPlannerView.WorkspaceSections>? createSections;
    private readonly Func<Control> createToolbox;
    private Control? library, planner, toolbox;
    private UmaParentPlannerView.WorkspaceSections? sections;
    private string toolboxSelection = "toolbox:search";

    private readonly Grid host = new() { Name = "ParentWorkspaceContent", ClipToBounds = true };
    private readonly Border sidebar = new()
    {
        Name = "ParentWorkspaceTabs", Width = 228, Padding = new Thickness(10, 14, 10, 12),
        BorderThickness = new Thickness(0, 0, 1, 0)
    };
    private readonly Button collapseBtn = new()
    {
        Name = "WorkspaceSidebarToggle", Width = 26, Height = 26, MinHeight = 0,
        Padding = new Thickness(0), VerticalAlignment = VerticalAlignment.Center
    };
    private readonly StackPanel footer = new() { Spacing = 2 };
    private readonly List<Control> expandedLabels = new();
    private readonly Dictionary<string, Button> buttons = new();
    private readonly Dictionary<string, Button> workflowPills = new();
    private bool? narrow;
    private bool collapsed;

    public UmaParentWorkspacePage() : this(null) { }

    private UmaParentWorkspacePage(object? _)
    {
        createLibrary = () => new UmaParentLibraryPage(AssignParentFromLibrary);
        createSections = nav => UmaParentPlannerPage.CreateDetachedWorkspaceSections(nav, OpenToolboxContext);
        createPlanner = null;
        createToolbox = () => new UmaKnowledgeToolsPage();
        BuildWorkspaceUi();
    }

    internal UmaParentWorkspacePage(Func<Control> createLibrary, Func<Control> createPlanner, Func<Control>? createToolbox = null)
        : this(createLibrary, null, createPlanner, createToolbox) { }

    internal UmaParentWorkspacePage(Func<Control> createLibrary,
        Func<Action<string>, UmaParentPlannerView.WorkspaceSections> createSections, Func<Control>? createToolbox = null)
        : this(createLibrary, createSections, null, createToolbox) { }

    private UmaParentWorkspacePage(Func<Control> createLibrary,
        Func<Action<string>, UmaParentPlannerView.WorkspaceSections>? createSections,
        Func<Control>? createPlanner, Func<Control>? createToolbox)
    {
        this.createLibrary = createLibrary;
        this.createSections = createSections;
        this.createPlanner = createPlanner;
        this.createToolbox = createToolbox ?? (() => new UmaKnowledgeToolsPage());
        BuildWorkspaceUi();
    }

    private void BuildWorkspaceUi()
    {
        PacerPolishTheme.Install(this);
        PacerPolishTheme.Bind(this, BackgroundProperty, PacerPolishTheme.Bg);
        InstallNavStyles();

        var title = PacerPolishTheme.TextBlock("资料与规划", 22);
        title.FontWeight = FontWeight.Bold;
        var titleBlock = new StackPanel { Spacing = 2, Children = { title,
            PacerPolishTheme.TextBlock("种马 · 配队 · 配种 · 配卡", 12, PacerPolishTheme.Sub) } };
        expandedLabels.Add(titleBlock);
        var header = new Grid { ColumnDefinitions = new("*,Auto"), Children = { titleBlock, collapseBtn } };
        Grid.SetColumn(collapseBtn, 1);
        collapseBtn.Click += (_, _) => SetCollapsed(!collapsed);

        var nav = new StackPanel { Spacing = 2 };
        AddGroupHeader(nav, "种马与配种主线");
        AddNavItem(nav, "library", "▦", "① 我的种马库", "浏览、筛选与扫描成品");
        AddNavItem(nav, "team", "★", "② 大赛团队规划", "定比赛目标、配队与配卡");
        AddNavItem(nav, "compat", "☍", "③ 配种与相性", "自动配对、红星与追S");
        AddNavItem(nav, "materials", "◎", "④ 按因子找素材", "填目标技能/因子找种马");
        nav.Children.Add(Divider());
        AddGroupHeader(nav, "本机资料与计算");
        AddNavItem(nav, "toolbox:sp", "▤", "SP 与配卡反推", "技能费用与白因子反推种马卡");
        AddNavItem(nav, "toolbox:simulation", "▶", "赛道收益模拟", "批量技能马身差与性价比");
        AddNavItem(nav, "toolbox:search", "⌕", "资料与技能查", "技能条件、角色与支援卡");
        AddNavItem(nav, "toolbox:chat", "✎", "打字问工具箱", "直接提问查资料与缺星");
        footer.Children.Add(Divider());
        AddNavItem(footer, "skills", "◈", "离线技能速查");
        AddNavItem(footer, "author_tools", "↗", "外部工具 (umDNA/614/吗哩)");

        var scroll = new ScrollViewer { Content = nav, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled };
        var navArea = new Grid { RowDefinitions = new("*,Auto"), Children = { scroll, footer } };
        Grid.SetRow(footer, 1);
        sidebar.Child = new Grid { RowDefinitions = new("Auto,*"), RowSpacing = 12, Children = { header, navArea } };
        Grid.SetRow(navArea, 1);
        PacerPolishTheme.Bind(sidebar, Border.BackgroundProperty, PacerPolishTheme.Side);
        PacerPolishTheme.Bind(sidebar, Border.BorderBrushProperty, PacerPolishTheme.Line);

        var workflowStrip = BuildWorkflowStrip();
        var mainArea = new Grid { RowDefinitions = new("Auto,*"), Children = { workflowStrip, host } };
        Grid.SetRow(host, 1);
        Content = new Grid { ColumnDefinitions = new("Auto,*"), Children = { sidebar, mainArea } };
        Grid.SetColumn(mainArea, 1);

        SetCollapsed(false);
        SizeChanged += (_, e) =>
        {
            var width = e.NewSize.Width;
            if (width <= 0) return;
            // Leave a 24 px deadband before expanding again.
            var nextNarrow = width < (narrow == true ? 984 : 960);
            if (narrow == nextNarrow) return;
            narrow = nextNarrow;
            SetCollapsed(nextNarrow);
        };
        Loaded += (_, _) =>
        {
            if (host.Children.Count == 0) OpenSection("library");
        };
    }

    private Control BuildWorkflowStrip()
    {
        var row = new WrapPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
        var steps = new[]
        {
            ("library", "① 种马库选马"),
            ("team", "② 大赛配队"),
            ("compat", "③ 配种与自动配对"),
            ("toolbox:sp", "④ 配卡反推 / SP 预算"),
        };
        for (var i = 0; i < steps.Length; i++)
        {
            var (key, label) = steps[i];
            var pill = new Button
            {
                Name = "WorkflowStrip_" + key.Replace(':', '_'),
                Content = label,
                FontSize = 12,
                MinHeight = 28,
                Padding = new Thickness(10, 3),
                CornerRadius = new CornerRadius(14),
                Margin = new Thickness(0, 2, 0, 2),
                VerticalContentAlignment = VerticalAlignment.Center,
            };
            pill.Classes.Add("workspace-nav-btn");
            pill.Click += (_, _) => OpenSection(key);
            workflowPills[key] = pill;
            row.Children.Add(pill);
            if (i + 1 < steps.Length)
            {
                var arrow = PacerPolishTheme.TextBlock("→", 12, PacerPolishTheme.Mute);
                arrow.VerticalAlignment = VerticalAlignment.Center;
                arrow.Margin = new Thickness(6, 0);
                row.Children.Add(arrow);
            }
        }
        var strip = PacerPolishTheme.Card(row, 8);
        strip.Name = "WorkspaceWorkflowStrip";
        strip.Padding = new Thickness(10, 4);
        strip.Margin = new Thickness(12, 8, 12, 0);
        return strip;
    }

    private void AddGroupHeader(StackPanel parent, string text)
    {
        var label = PacerPolishTheme.TextBlock(text, 11, PacerPolishTheme.Sub);
        label.FontWeight = FontWeight.SemiBold;
        label.Margin = new Thickness(8, 2, 0, 3);
        expandedLabels.Add(label);
        parent.Children.Add(label);
    }

    private static Border Divider()
    {
        var line = new Border { Height = 1, Margin = new Thickness(4, 6) };
        PacerPolishTheme.Bind(line, Border.BackgroundProperty, PacerPolishTheme.Line);
        return line;
    }

    private void AddNavItem(StackPanel parent, string key, string glyph, string title, string? subtitle = null)
    {
        var icon = new TextBlock { Text = glyph, Width = 20, FontSize = 16,
            VerticalAlignment = VerticalAlignment.Center, TextAlignment = TextAlignment.Center };
        var labels = new StackPanel { VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(8, 0, 0, 0) };
        labels.Children.Add(new TextBlock { Text = title, FontSize = subtitle == null ? 12 : 13.5 });
        if (subtitle != null)
        {
            var hint = PacerPolishTheme.TextBlock(subtitle, 11, PacerPolishTheme.Sub);
            hint.FontWeight = FontWeight.Normal;
            labels.Children.Add(hint);
        }
        expandedLabels.Add(labels);
        var row = new Grid { ColumnDefinitions = new("Auto,*"), Children = { icon, labels } };
        Grid.SetColumn(labels, 1);
        var button = new Button
        {
            Name = "WorkspaceNav_" + key.Replace(':', '_'), Content = row, MinHeight = 0,
            CornerRadius = new CornerRadius(8), Transitions = null,
            HorizontalAlignment = HorizontalAlignment.Stretch, VerticalContentAlignment = VerticalAlignment.Center
        };
        button.Classes.Add("workspace-nav-btn");
        ToolTip.SetTip(button, subtitle == null ? title : $"{title} · {subtitle}");
        AutomationProperties.SetName(button, title);
        button.Click += (_, _) => OpenSection(key);
        buttons.Add(key, button);
        parent.Children.Add(button);
    }

    private void SetCollapsed(bool value)
    {
        collapsed = value;
        sidebar.Width = collapsed ? 60 : 228;
        collapseBtn.Content = collapsed ? "▶" : "◀";
        Grid.SetColumn(collapseBtn, collapsed ? 0 : 1);
        collapseBtn.HorizontalAlignment = collapsed ? HorizontalAlignment.Center : HorizontalAlignment.Right;
        var toggleLabel = collapsed ? "展开导航" : "收起导航";
        ToolTip.SetTip(collapseBtn, toggleLabel);
        AutomationProperties.SetName(collapseBtn, toggleLabel);
        foreach (var label in expandedLabels)
            label.IsVisible = !collapsed;
        foreach (var (key, button) in buttons)
        {
            button.Height = key is "skills" or "author_tools" ? 32 : collapsed ? 38 : 44;
            button.Padding = new Thickness(collapsed ? 0 : 8, 0);
            button.HorizontalContentAlignment = collapsed ? HorizontalAlignment.Center : HorizontalAlignment.Left;
        }
    }

    private void EnsureSections()
    {
        if (sections != null || planner != null) return;
        if (createSections != null)
            sections = createSections(OpenSection);
        else
        {
            planner = createPlanner!();
            if (planner is UmaParentPlannerPage page)
                sections = page.CreateWorkspaceSections(OpenSection);
            else
            {
                foreach (var key in new[] { "materials", "compat", "skills", "author_tools" })
                    buttons[key].IsVisible = false;
                footer.IsVisible = false;
            }
        }
    }

    public void OpenSection(string section)
    {
        if (section == "toolbox") section = toolboxSelection;
        if (section is "materials" or "compat" or "team" or "skills" or "author_tools")
            EnsureSections();

        Control content;
        switch (section)
        {
            case "materials" when sections != null: content = sections.MaterialFinderView; break;
            case "compat" when sections != null: content = sections.CompatibilityView; break;
            case "team": content = sections?.TeamView ?? planner!; break;
            case "skills" when sections != null: content = sections.SkillReferenceView; break;
            case "author_tools" when sections != null: content = sections.AuthorToolsView; break;
            case "toolbox:search" or "toolbox:sp" or "toolbox:simulation" or "toolbox:chat":
                toolboxSelection = section;
                var page = section["toolbox:".Length..];
                if (toolbox == null)
                {
                    toolbox = createToolbox();
                    if (toolbox is UmaKnowledgeToolsPage tools)
                        tools.SetEmbeddedMode(true, page, hidePageTabs: true);
                }
                else if (toolbox is UmaKnowledgeToolsPage tools)
                    tools.SelectToolboxPage(page);
                content = toolbox;
                break;
            default:
                section = "library";
                content = library ??= createLibrary();
                break;
        }

        foreach (var (key, button) in buttons)
            button.Classes.Set("workspace-active", key == section);
        foreach (var (key, pill) in workflowPills)
            pill.Classes.Set("workspace-active", key == section);
        if (host.Children.Count == 0 || !ReferenceEquals(host.Children[0], content))
        {
            host.Children.Clear();
            host.Children.Add(content);
        }

        if (sections != null)
        {
            if (section is "materials" or "skills" or "compat" or "author_tools")
                _ = sections.EnsureCatalogLoadedAsync();
            if (section == "team")
                _ = sections.RefreshTeamAccountsAsync();
        }
    }

    public void OpenToolboxContext(string page, string contextId)
    {
        var targetPage = page is "search" or "sp" or "simulation" or "chat" ? page : "sp";
        OpenSection("toolbox:" + targetPage);
        if (toolbox is UmaKnowledgeToolsPage tools)
            tools.OpenContext(targetPage, contextId);
    }

    public void AssignParentFromLibrary(int side, string entryId, string entryTitle)
    {
        if (string.IsNullOrWhiteSpace(entryId)) return;
        OpenSection("compat");
        if (sections?.CompatibilityView is UmaParentCompatibilityView compat)
            _ = compat.AssignParentEntryAsync(side, entryId, entryTitle);
    }

    private void InstallNavStyles()
    {
        Styles.Add(new Style(x => x.OfType<Button>().Class("workspace-nav-btn"))
        {
            Setters = { new Setter(Button.FontWeightProperty, FontWeight.Normal) }
        });
        Styles.Add(new Style(x => x.OfType<Button>().Class("workspace-nav-btn").Not(s => s.Class("workspace-active"))
            .Not(s => s.Class(":pointerover")).Not(s => s.Class(":focus")))
        {
            Setters =
            {
                new Setter(Button.BackgroundProperty, Brushes.Transparent),
                new Setter(Button.BorderBrushProperty, Brushes.Transparent),
                new Setter(Button.BorderThicknessProperty, new Thickness(0)),
                new Setter(Button.ForegroundProperty, new DynamicResourceExtension(PacerPolishTheme.Sub))
            }
        });
        Styles.Add(new Style(x => x.OfType<Button>().Class("workspace-nav-btn").Class("workspace-active"))
        {
            Setters =
            {
                new Setter(Button.BackgroundProperty, new DynamicResourceExtension(PacerPolishTheme.AccentSoft)),
                new Setter(Button.BorderBrushProperty, new DynamicResourceExtension(PacerPolishTheme.Accent)),
                new Setter(Button.BorderThicknessProperty, new Thickness(1)),
                new Setter(Button.ForegroundProperty, new DynamicResourceExtension(PacerPolishTheme.Text)),
                new Setter(Button.FontWeightProperty, FontWeight.SemiBold)
            }
        });
    }
}
