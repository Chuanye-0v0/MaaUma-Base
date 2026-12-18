using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Automation;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Avalonia.Platform.Storage;
using Avalonia.Styling;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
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
    private readonly ComboBox accountCombo = new()
    {
        Name = "WorkspaceAccountCombo",
        HorizontalAlignment = HorizontalAlignment.Stretch,
        FontSize = 12
    };
    private readonly Button manageAccountsBtn = new()
    {
        Name = "WorkspaceManageAccounts",
        Content = "管理",
        FontSize = 11.5,
        MinHeight = 26,
        Padding = new Thickness(6, 2),
        HorizontalAlignment = HorizontalAlignment.Stretch,
        HorizontalContentAlignment = HorizontalAlignment.Center
    };
    private readonly Button bundleIoBtn = new()
    {
        Name = "WorkspaceAccountBundleIo",
        Content = "导入/导出",
        FontSize = 11.5,
        MinHeight = 26,
        Padding = new Thickness(6, 2),
        HorizontalAlignment = HorizontalAlignment.Stretch,
        HorizontalContentAlignment = HorizontalAlignment.Center
    };
    private readonly TextBlock accountStatusText = PacerPolishTheme.TextBlock("", 11, PacerPolishTheme.Sub);
    private bool? narrow;
    private bool collapsed;
    private bool suppressAccountSelection;
    private bool accountBusy;
    private string? activeAccountId;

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
        AddGroupHeader(nav, "账号资产");
        nav.Children.Add(BuildAccountSwitcherCard());
        AddNavItem(nav, "library", "▦", "我的种马库", "名人堂成品筛选与扫描");
        AddNavItem(nav, "toolbox:box", "▣", "我的支援卡库", "大号/小号卡盒、突破与导入导出");
        AddNavItem(nav, "toolbox:umas", "◈", "我的马娘库", "持有马娘、星数、觉醒与扫描");
        nav.Children.Add(Divider());
        AddGroupHeader(nav, "大赛与备战规划");
        AddNavItem(nav, "team", "★", "大赛 / LOH 备战", "定比赛目标、配队与配卡");
        AddNavItem(nav, "compat", "☍", "种马系谱与配对", "自动配对、红星与追S");
        AddNavItem(nav, "materials", "◎", "按因子找素材", "按目标因子/技能找种马");
        AddNavItem(nav, "toolbox:sp", "▤", "配卡反推与 SP", "按当前卡盒反推 5+1 与预算");
        AddNavItem(nav, "toolbox:simulation", "▶", "赛道收益与体检", "121 赛道马身排行与耐力体检");
        footer.Children.Add(Divider());
        AddGroupHeader(footer, "图鉴与外部工具");
        AddNavItem(footer, "toolbox:search", "⌕", "图鉴速查 (技能/角色/卡)");
        AddNavItem(footer, "author_tools", "↗", "外部工具 (umDNA/614/吗哩)");

        var scroll = new ScrollViewer { Content = nav, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled };
        var navArea = new Grid { RowDefinitions = new("*,Auto"), Children = { scroll, footer } };
        Grid.SetRow(footer, 1);
        sidebar.Child = new Grid { RowDefinitions = new("Auto,*"), RowSpacing = 12, Children = { header, navArea } };
        Grid.SetRow(navArea, 1);
        PacerPolishTheme.Bind(sidebar, Border.BackgroundProperty, PacerPolishTheme.Side);
        PacerPolishTheme.Bind(sidebar, Border.BorderBrushProperty, PacerPolishTheme.Line);

        Content = new Grid { ColumnDefinitions = new("Auto,*"), Children = { sidebar, host } };
        Grid.SetColumn(host, 1);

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
            UmaProfileContext.Changed += ProfileChangedElsewhere;
            _ = LoadAccountsAsync();
        };
        Unloaded += (_, _) => UmaProfileContext.Changed -= ProfileChangedElsewhere;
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
            button.Height = key is "skills" or "author_tools" or "toolbox:search" ? 32 : collapsed ? 38 : 44;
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
                    if (buttons.TryGetValue(key, out var b)) b.IsVisible = false;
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
            case "toolbox:search" or "toolbox:box" or "toolbox:umas" or "toolbox:sp" or "toolbox:simulation":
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

    private Border BuildAccountSwitcherCard()
    {
        PacerPolishTheme.Secondary(manageAccountsBtn);
        PacerPolishTheme.Secondary(bundleIoBtn);

        var exportItem = new MenuItem { Header = "导出当前账号包 (.json)" };
        var importItem = new MenuItem { Header = "导入账号包 (.json)" };
        exportItem.Click += async (_, _) => await ExportAccountBundleAsync();
        importItem.Click += async (_, _) => await ImportAccountBundleAsync();
        bundleIoBtn.Flyout = new MenuFlyout { Items = { exportItem, importItem } };

        accountCombo.SelectionChanged += async (_, _) =>
        {
            if (suppressAccountSelection) return;
            if (accountCombo.SelectedItem is UmaAccountChoice choice)
                await SwitchAccountAsync(choice);
        };
        manageAccountsBtn.Click += async (_, _) => await OpenAccountManageDialogAsync();

        accountStatusText.IsVisible = false;
        accountStatusText.TextWrapping = TextWrapping.Wrap;

        var actionGrid = new Grid
        {
            ColumnDefinitions = new("*,*"),
            ColumnSpacing = 6,
            Children = { manageAccountsBtn, bundleIoBtn }
        };
        Grid.SetColumn(bundleIoBtn, 1);

        var card = PacerPolishTheme.Card(new StackPanel
        {
            Spacing = 6,
            Children =
            {
                PacerPolishTheme.TextBlock("当前账号", 11, PacerPolishTheme.Sub),
                accountCombo,
                actionGrid,
                accountStatusText
            }
        }, 8);
        card.Margin = new Thickness(4, 2, 4, 6);
        expandedLabels.Add(card);
        return card;
    }

    private void SetAccountStatus(string? message)
    {
        var hasText = !string.IsNullOrWhiteSpace(message);
        accountStatusText.Text = message ?? "";
        accountStatusText.IsVisible = hasText;
    }

    private async Task LoadAccountsAsync()
    {
        if (accountBusy) return;
        accountBusy = true;
        try
        {
            var result = await UmaAccountManageDialog.CallHubApiAsync(new JObject { ["action"] = "accounts.list" });
            var (activeId, accounts) = UmaAccountManageDialog.ParseAccounts(result);
            bool changedWhileHidden = activeAccountId!=null && activeId!=activeAccountId;
            activeAccountId = activeId;
            if(changedWhileHidden) RefreshAccountViews();

            suppressAccountSelection = true;
            try
            {
                accountCombo.ItemsSource = accounts;
                accountCombo.SelectedItem =
                    accounts.FirstOrDefault(x => x.AccountId == activeId)
                    ?? accounts.FirstOrDefault();
            }
            finally
            {
                suppressAccountSelection = false;
            }
            SetAccountStatus(null);
        }
        catch (Exception ex)
        {
            SetAccountStatus($"账号读取失败：{ex.Message}");
        }
        finally
        {
            accountBusy = false;
        }
    }

    private async Task SwitchAccountAsync(UmaAccountChoice choice)
    {
        if (accountBusy || string.Equals(choice.AccountId, activeAccountId, StringComparison.Ordinal))
            return;
        accountBusy = true;
        try
        {
            await UmaAccountManageDialog.CallHubApiAsync(new JObject
            {
                ["action"] = "accounts.switch",
                ["account_id"] = choice.AccountId
            });
            activeAccountId = choice.AccountId;
            SetAccountStatus(null);
            NotifyAccountChanged();
        }
        catch (Exception ex)
        {
            SetAccountStatus($"切换失败：{ex.Message}");
            accountBusy = false;
            await LoadAccountsAsync();
            return;
        }
        finally
        {
            accountBusy = false;
        }
        await LoadAccountsAsync();
    }

    private async Task OpenAccountManageDialogAsync()
    {
        if (TopLevel.GetTopLevel(this) is not Window owner) return;
        var dialog = new UmaAccountManageDialog();
        await dialog.ShowDialog(owner);
        if (dialog.Changed)
        {
            await LoadAccountsAsync();
            NotifyAccountChanged();
        }
    }

    private async Task ExportAccountBundleAsync()
    {
        if (accountBusy || TopLevel.GetTopLevel(this) is not TopLevel owner) return;
        var selected = accountCombo.SelectedItem as UmaAccountChoice;
        var safeName = string.IsNullOrWhiteSpace(selected?.Name) ? "account" : selected.Name;
        foreach (var ch in Path.GetInvalidFileNameChars())
            safeName = safeName.Replace(ch, '_');

        try
        {
            var file = await owner.StorageProvider.SaveFilePickerAsync(new FilePickerSaveOptions
            {
                Title = "导出账号数据包 (uma.account_bundle.v1)",
                SuggestedFileName = $"MaaUma-账号包-{safeName}.json",
                DefaultExtension = "json",
                FileTypeChoices = new[] { new FilePickerFileType("JSON") { Patterns = new[] { "*.json" } } }
            });
            if (file == null) return;

            accountBusy = true;
            var req = new JObject { ["action"] = "accounts.bundle.export" };
            if (!string.IsNullOrWhiteSpace(selected?.AccountId))
                req["account_id"] = selected.AccountId;
            var result = await UmaAccountManageDialog.CallHubApiAsync(req);
            var bundle = (result["bundle"] as JObject) ?? result;

            await using var stream = await file.OpenWriteAsync();
            stream.SetLength(0);
            await using var writer = new StreamWriter(stream);
            await writer.WriteAsync(bundle.ToString(Formatting.Indented));
            SetAccountStatus("账号包已导出。");
        }
        catch (Exception ex)
        {
            SetAccountStatus($"导出失败：{ex.Message}");
        }
        finally
        {
            accountBusy = false;
        }
    }

    internal static JObject BindAccountBundleImport(JObject bundle, JObject snapshot)
    {
        var (active, _) = UmaAccountManageDialog.ParseAccounts(snapshot);
        var revisions = new JObject();
        foreach (var row in (snapshot["accounts"] as JArray ?? new JArray()).OfType<JObject>())
        {
            var id = (string?)row["account_id"] ?? (string?)row["id"];
            if (string.IsNullOrWhiteSpace(id) || row["parent_revision"]?.Type != JTokenType.Integer)
                throw new InvalidOperationException("未读取到种马库版本，请刷新账号后再导入。");
            revisions[id] = row["parent_revision"]!.DeepClone();
        }
        if (string.IsNullOrWhiteSpace(active) || revisions[active] == null)
            throw new InvalidOperationException("未确认当前账号，请刷新后再导入。");
        // A bundle may name its own destination. Snapshot all revisions before
        // opening the picker and let the backend resolve that destination once.
        return new JObject
        {
            ["action"] = "accounts.bundle.import",
            ["expected_active_account_id"] = active,
            ["expected_parent_revisions"] = revisions,
            ["bundle"] = bundle
        };
    }

    private async Task ImportAccountBundleAsync()
    {
        if (accountBusy || TopLevel.GetTopLevel(this) is not TopLevel owner) return;
        accountBusy = true;
        try
        {
            var snapshot = await UmaAccountManageDialog.CallHubApiAsync(new JObject { ["action"] = "accounts.list" });
            var (active, _) = UmaAccountManageDialog.ParseAccounts(snapshot);
            if (!string.Equals(active, activeAccountId, StringComparison.Ordinal))
                throw new InvalidOperationException("当前账号已切换，请刷新账号后再导入。");
            var files = await owner.StorageProvider.OpenFilePickerAsync(new FilePickerOpenOptions
            {
                Title = "导入账号数据包 (uma.account_bundle.v1)",
                AllowMultiple = false,
                FileTypeFilter = new[] { new FilePickerFileType("账号包 JSON") { Patterns = new[] { "*.json" } } }
            });
            if (files.Count == 0) return;

            await using var stream = await files[0].OpenReadAsync();
            if (stream.CanSeek && stream.Length > 32 * 1024 * 1024)
                throw new InvalidDataException("账号包文件过大。");
            using var reader = new StreamReader(stream);
            var bundle = JObject.Parse(await reader.ReadToEndAsync());

            if (!string.Equals(active, activeAccountId, StringComparison.Ordinal))
                throw new InvalidOperationException("选取文件时账号已切换，请重新导入。");
            await UmaAccountManageDialog.CallHubApiAsync(BindAccountBundleImport(bundle, snapshot));
            accountBusy = false;
            await LoadAccountsAsync();
            NotifyAccountChanged();
            SetAccountStatus("账号包已导入。");
        }
        catch (InvalidOperationException ex) when (ex.Message is "parent_library_account_conflict" or "parent_library_revision_conflict")
        {
            SetAccountStatus("账号或种马库已更新，导入未覆盖任何资料。请刷新账号后重试。");
        }
        catch (Exception ex)
        {
            SetAccountStatus($"导入失败：{ex.Message}");
        }
        finally
        {
            accountBusy = false;
        }
    }

    private void NotifyAccountChanged()
    {
        RefreshAccountViews();
        UmaProfileContext.Changed -= ProfileChangedElsewhere;
        try { UmaProfileContext.Notify(); }
        finally { if(IsLoaded) UmaProfileContext.Changed += ProfileChangedElsewhere; }
    }

    private void ProfileChangedElsewhere()
    {
        if(accountBusy)return;
        if(UmaProfileContext.ActiveId==activeAccountId)RefreshAccountViews();
        _ = LoadAccountsAsync();
    }

    private void RefreshAccountViews()
    {
        (library as UmaParentLibraryPage)?.ReloadForActiveAccount();
        _ = (toolbox as UmaKnowledgeToolsPage)?.ReloadAccountAssetsAsync();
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
