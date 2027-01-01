using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.CompilerServices;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Avalonia.Threading;
using Avalonia.VisualTree;
using MFAAvalonia.Helper;
using SukiUI.Controls;

namespace UmaCutPanel;

// Grouped 99/1 desktop IA around Suki controls + right-hand purity slide-over drawer.
internal sealed partial class PacerCenterLayout : Grid
{
    public SukiSideMenu Navigation { get; }
    public IReadOnlyList<SukiSideMenuItem> Pages { get; }
    private UmaWorkflowLibraryView? polishLibrary;
    private SharedSkillLibraryView? skillLibrary;
    private Action<string?>? showLibrary;
    internal Action<string> ShowTourSection { get; }
    internal void OpenSkillLibrary(string? id)=>showLibrary?.Invoke(id);
    private sealed class CloseGuard { public readonly List<PacerCenterLayout> Layouts=new(); public bool Confirming; }
    private static readonly ConditionalWeakTable<Window,CloseGuard> closeGuards=new();

    // Register at the real window before the existing bridge shutdown path.
    // This guard only resolves frontend drafts; it does not stop a run.
    internal static bool TryDelayClose(Window owner,Action retryClose)
    {
        if(!closeGuards.TryGetValue(owner,out var guard))return false;
        var pending=guard.Layouts.Select(x=>x.polishLibrary).Where(x=>x?.HasAnyPolishUnsavedChanges==true).Cast<UmaWorkflowLibraryView>().Distinct().ToArray();
        var edited=guard.Layouts.Where(x=>x.skillLibrary?.HasChanges==true).ToArray();
        if(pending.Length==0&&edited.Length==0)return false;
        if(guard.Confirming)return true;
        guard.Confirming=true;
        _=Resolve();return true;
        async Task Resolve()
        {
            var close=false;
            try {
                foreach(var lib in pending)if(!await lib.ConfirmPolishCloseAsync(owner))return;
                if(edited.Length!=0 && !await SharedSkillWorkspace.DiscardDraft(owner))return;
                close=true;
            } catch { close=false; } finally {guard.Confirming=false;}
            if(close)retryClose();
        }
    }

    public PacerCenterLayout(Control connection, Control status, UmaPacerView runtime,
        EventPreferenceEditor preferences, Control review, Control updates, Control? exchange,
        Control? parentLibrary = null, bool showConnectionBar = true)
    {
        Name = "PacerCenterRoot";
        PacerPolishTheme.Install(this);
        PacerPolishTheme.Bind(this,BackgroundProperty,PacerPolishTheme.Bg);
        ColumnDefinitions = new("Auto,*");

        var settings = runtime.SeparateSettingsPages();
        runtime.BindEventPreferencesEditor(preferences);
        if (exchange is ScoringExchangeView scoringExchange)
            runtime.BindExchangeView(scoringExchange);

        var libView = polishLibrary = runtime.WorkflowLibraryView;
        libView?.BindPolishSharedEvents(preferences);

        // Top utility + SelectorBar + Toast + PageContent
        var workspace = new Grid { RowDefinitions = new("Auto,Auto,Auto,*") };

        var connectionExpander = new Expander
        {
            Name = "PacerConnection",
            Header = showConnectionBar ? "模拟器连接与来源" : "请检查模拟器连接",
            IsExpanded = false,
            IsVisible = showConnectionBar,
            HorizontalAlignment = HorizontalAlignment.Stretch,
            Content = showConnectionBar ? new StackPanel { Children = { connection, status } } : connection
        };
        var connectionCard = new GlassCard
        {
            Margin = new Thickness(16, 10, 16, 0),
            Padding = new Thickness(10, 2),
            IsAnimated = false,
            IsOpaque = true,
            CornerRadius = new CornerRadius(10),
            IsVisible = showConnectionBar,
            Content = connectionExpander
        };
        workspace.Children.Add(connectionCard);
        // The embedded center normally defers to system settings. Expose its
        // existing shortcut only while the selection is absent or has failed.
        bool? previousNeed = null;
        void ConnectionHelp(bool needed)
        {
            if (previousNeed == needed) return; // Respect a manual collapse on refresh.
            previousNeed = needed;
            connectionCard.IsVisible = connectionExpander.IsVisible = showConnectionBar || needed;
            connectionExpander.IsExpanded = needed;
        }
        runtime.ConnectionHelpChanged += ConnectionHelp;
        ConnectionHelp(runtime.ConnectionHelpNeeded);

        var selectorBar = new Border
        {
            Name = "PacerSelectorWrapper",
            Padding = new Thickness(16, 10, 16, 0),
            Child = settings.Presets
        };
        Grid.SetRow(selectorBar, 1);
        workspace.Children.Add(selectorBar);

        var showToast = AddToastBanner(workspace, libView);

        var content = new ContentControl
        {
            Name = "PacerCenterContent",
            HorizontalContentAlignment = HorizontalAlignment.Stretch,
            VerticalContentAlignment = VerticalAlignment.Stretch,
            ClipToBounds = true
        };
        Grid.SetRow(content, 3);
        workspace.Children.Add(content);

        var (configHub, selectConfigTab) = BuildConfigurationHub(runtime, preferences, settings.MidSkills, libView);
        var (strategyHub, selectStrategyTab) = BuildStrategyHub(runtime, settings.Weights, settings.AI, exchange, libView);

        // Compatibility Navigation & Pages collection preserved for host bindings/tests
        var pages = new List<SukiSideMenuItem>();
        SukiSideMenuItem MakeCompatItem(string title, string icon, Control page)
        {
            var item = new SukiSideMenuItem
            {
                Header = title,
                Icon = new TextBlock { Text = icon, FontSize = 18 },
                PageContent = new Border(),
                IsContentMovable = false
            };
            pages.Add(item);
            return item;
        }
        var overviewItem = MakeCompatItem("运行总览", "▶", runtime);
        var configItem = MakeCompatItem("育成配置", "☷", configHub);
        var reviewItem = MakeCompatItem("复盘与反馈", "▤", review);
        var parentLibraryItem = parentLibrary != null ? MakeCompatItem("种马库", "▦", parentLibrary) : null;
        var strategyItem = MakeCompatItem("高级工具", "◇", strategyHub);
        var libraryItem=MakeCompatItem("技能清单","▦",new Border());
        Pages = pages;
        Navigation = new SukiSideMenu
        {
            Name = "PacerCenterNavigation",
            ItemsSource = pages,
            SelectedItem = overviewItem,
            IsContentVisible = false,
            IsVisible = false
        };
        var pageContents = new Dictionary<SukiSideMenuItem, Control>
        {
            [overviewItem] = runtime,
            [configItem] = configHub,
            [reviewItem] = review,
            [strategyItem] = strategyHub
        };
        if (parentLibraryItem != null) pageContents[parentLibraryItem] = parentLibrary!;

        // Custom Grouped Sidebar matching prototype layout
        var sidebarExpanded = true;
        var advMiniBadgeBorder = new Border
        {
            Name = "SidebarAdvMiniBadge",
            IsVisible = false,
            CornerRadius = new CornerRadius(5),
            Padding = new Thickness(6, 2),
            VerticalAlignment = VerticalAlignment.Center
        };
        var advMiniBadgeText = new TextBlock { FontSize = 11, FontWeight = FontWeight.SemiBold };
        advMiniBadgeBorder.Child = advMiniBadgeText;

        var navButtons = new Dictionary<SukiSideMenuItem, (Button Btn, TextBlock Label)>();
        Button MakeNavButton(SukiSideMenuItem item, string icon, string label, Border? badge = null)
        {
            var iconTxt = new TextBlock { Text = icon, FontSize = 15, Width = 22, TextAlignment = TextAlignment.Center, VerticalAlignment = VerticalAlignment.Center };
            var labelTxt = new TextBlock { Text = label, FontSize = 15, VerticalAlignment = VerticalAlignment.Center };
            PacerPolishTheme.Bind(labelTxt,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
            var row = new Grid { ColumnDefinitions = new("Auto,*,Auto"), ColumnSpacing = 8 };
            row.Children.Add(iconTxt);
            Grid.SetColumn(labelTxt, 1); row.Children.Add(labelTxt);
            if (badge != null) { Grid.SetColumn(badge, 2); row.Children.Add(badge); }
            var btn = new Button
            {
                Name = "Nav_" + label,
                Content = row,
                HorizontalAlignment = HorizontalAlignment.Stretch,
                HorizontalContentAlignment = HorizontalAlignment.Stretch,
                Height = 36,
                Padding = new Thickness(10, 0),
                CornerRadius = new CornerRadius(8),
                Background = Brushes.Transparent,
                BorderThickness = new Thickness(0)
            };
            ToolTip.SetTip(btn, label);
            navButtons[item] = (btn, labelTxt);
            return btn;
        }

        var btnOverview = MakeNavButton(overviewItem, "▶", "运行总览");
        var btnConfig = MakeNavButton(configItem, "☷", "育成配置");
        var btnLibrary=MakeNavButton(libraryItem,"▦","技能清单");
        var btnReview = MakeNavButton(reviewItem, "▤", "复盘与反馈");
        Button? btnParentLib = parentLibraryItem != null ? MakeNavButton(parentLibraryItem, "▦", "种马库") : null;
        var btnAdvanced = MakeNavButton(strategyItem, "◇", "高级工具", advMiniBadgeBorder);
        btnAdvanced.Name = "Nav_策略与权重"; // Stable automation id across the label change.

        var commonHeader = new TextBlock { Text = "常用（99% 日常路径）", FontSize = 11, FontWeight = FontWeight.SemiBold, Margin = new Thickness(8, 2, 0, 4) };
        commonHeader.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));
        var advHeader = new TextBlock { Text = "进阶（1% 炼丹与编排）", FontSize = 11, FontWeight = FontWeight.SemiBold, Margin = new Thickness(8, 4, 0, 4) };
        advHeader.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));
        var divider = new Border { Height = 1, Margin = new Thickness(4, 6) };
        divider.Bind(Border.BackgroundProperty, new DynamicResourceExtension("SukiControlBorderBrush"));

        var headerTitle = new TextBlock { Text = "MaaUma", FontSize = 26, FontWeight = FontWeight.Bold };
        PacerPolishTheme.Bind(headerTitle,TextBlock.ForegroundProperty,PacerPolishTheme.Text);
        var headerSub = new TextBlock { Text = "育成中心", FontSize = 12 };
        headerSub.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));
        var collapseBtn = new Button
        {
            Name = "PacerSidebarToggle",
            Content = "◀",
            Width = 26,
            Height = 26,
            MinHeight = 0,
            Padding = new Thickness(0),
            FontSize = 11,
            VerticalAlignment = VerticalAlignment.Top,
            HorizontalContentAlignment = HorizontalAlignment.Center,
            VerticalContentAlignment = VerticalAlignment.Center
        };
        var titleBlock = new StackPanel { Spacing = 2, Children = { headerTitle, headerSub } };
        var topHead = new Grid { ColumnDefinitions = new("*,Auto"), ColumnSpacing = 4, Margin = new Thickness(6, 4, 2, 10) };
        topHead.Children.Add(titleBlock);
        Grid.SetColumn(collapseBtn, 1);
        topHead.Children.Add(collapseBtn);

        var navStack = new StackPanel { Spacing = 4 };
        navStack.Children.Add(topHead);

        navStack.Children.Add(btnOverview);
        navStack.Children.Add(btnConfig);
        navStack.Children.Add(btnLibrary);
        navStack.Children.Add(btnReview);
        if (btnParentLib != null) navStack.Children.Add(btnParentLib);
        navStack.Children.Add(btnAdvanced);
        navStack.Children.Remove(btnReview);navStack.Children.Add(btnReview);

        var sidebarEquipment = new TextBlock { Name = "SidebarEquipmentSummary", FontSize = 11, TextWrapping = TextWrapping.Wrap, MaxLines = 3 };
        sidebarEquipment.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));
        var sidebarRunBtn = new Button
        {
            Name = "SidebarRunBtn",
            Content = "▶ 开始运行",
            Height = 36,
            Padding = new Thickness(8, 0),
            FontSize = 12.5,
            HorizontalAlignment = HorizontalAlignment.Stretch,
            HorizontalContentAlignment = HorizontalAlignment.Center,
            VerticalContentAlignment = VerticalAlignment.Center,
            CornerRadius = new CornerRadius(8),
            FontWeight = FontWeight.SemiBold,
            IsEnabled = false
        };
        var gettingStartedBtn = new Button
        {
            Name = "PacerGettingStartedTopBtn",
            Content = "? 新手指南",
            Height = 30,
            HorizontalAlignment = HorizontalAlignment.Stretch,
            HorizontalContentAlignment = HorizontalAlignment.Center,
            VerticalContentAlignment = VerticalAlignment.Center,
            CornerRadius = new CornerRadius(8),
            FontSize = 12
        };

        var footerSep = new Border { Height = 1, Margin = new Thickness(0, 6, 0, 8) };
        footerSep.Bind(Border.BackgroundProperty, new DynamicResourceExtension("SukiControlBorderBrush"));
        var footerStack = new StackPanel
        {
            Spacing = 8,
            Children = { gettingStartedBtn }
        };

        var sidebarGrid = new Grid { RowDefinitions = new("*,Auto") };
        var navScroll = new ScrollViewer
        {
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            Content = navStack
        };
        sidebarGrid.Children.Add(navScroll);
        Grid.SetRow(footerStack, 1);
        sidebarGrid.Children.Add(footerStack);

        var sidebarContainer = new Border
        {
            Name = "PacerGroupedSidebar",
            Width = 218,
            BorderThickness = new Thickness(0, 0, 1, 0),
            Padding = new Thickness(10, 14, 10, 12),
            Child = sidebarGrid
        };
        PacerPolishTheme.Bind(sidebarContainer,Border.BorderBrushProperty,PacerPolishTheme.Line);
        PacerPolishTheme.Bind(sidebarContainer,Border.BackgroundProperty,PacerPolishTheme.Side);
        sidebarRunBtn.IsVisible=false;sidebarEquipment.IsVisible=false;
        Children.Add(sidebarContainer);

        void ApplySidebarCollapsed(bool expanded)
        {
            sidebarExpanded = expanded;
            sidebarContainer.Width = expanded ? 218 : 60;
            Navigation.IsMenuExpanded = expanded;
            titleBlock.IsVisible = expanded;
            commonHeader.IsVisible = expanded;
            advHeader.IsVisible = expanded;
            sidebarEquipment.IsVisible = false;
            advMiniBadgeBorder.IsVisible = expanded && advMiniBadgeText.Text?.Length > 0;
            collapseBtn.Content = expanded ? "◀" : "▶";
            sidebarRunBtn.Content = expanded ? (sidebarRunBtn.Tag as string ?? "▶ 开始运行") : "▶";
            gettingStartedBtn.Content = expanded ? "? 新手指南" : "?";
            foreach (var pair in navButtons.Values)
                pair.Label.IsVisible = expanded;
        }
        collapseBtn.Click += (_, _) => ApplySidebarCollapsed(!sidebarExpanded);

        var showingGettingStarted = false;
        MaaUmaPacerGettingStartedView? gettingStartedView = null;

        var sidebarBackgroundBindings=new Dictionary<Button,IDisposable>();
        void UpdateSidebarVisuals()
        {
            var sel = Navigation.SelectedItem as SukiSideMenuItem;
            foreach (var (item, pair) in navButtons)
            {
                var active = !showingGettingStarted && ReferenceEquals(item, sel);
                if(sidebarBackgroundBindings.Remove(pair.Btn,out var oldBackgroundBinding))oldBackgroundBinding.Dispose();
                pair.Btn.ClearValue(Button.BackgroundProperty);
                if (active)
                {
                    pair.Label.FontWeight = FontWeight.SemiBold;
                    sidebarBackgroundBindings[pair.Btn]=pair.Btn.Bind(Button.BackgroundProperty,new DynamicResourceExtension(PacerPolishTheme.AccentSoft));
                    PacerPolishTheme.Bind(pair.Label,TextBlock.ForegroundProperty,PacerPolishTheme.Text);
                }
                else
                {
                    pair.Btn.Classes.Remove("Accent");
                    pair.Label.FontWeight = FontWeight.Normal;
                    pair.Btn.Background = Brushes.Transparent;
                    PacerPolishTheme.Bind(pair.Label,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
                }
            }
        }

        void UpdateSidebarSummary()
        {
            if (libView == null) return;
            var ov = libView.ReadOverviewSummary();
            sidebarEquipment.Text = $"{ov.ModeProfile}\n{ov.EquipmentBatch}";
            if (ov.State == PurityState.Stale)
            {
                advMiniBadgeBorder.Background = new SolidColorBrush(Color.Parse("#FEF3C7"));
                advMiniBadgeText.Foreground = new SolidColorBrush(Color.Parse("#B45309"));
                advMiniBadgeText.Text = "待切";
                advMiniBadgeBorder.IsVisible = sidebarExpanded;
            }
            else if (ov.State == PurityState.Custom)
            {
                advMiniBadgeBorder.Background = new SolidColorBrush(Color.Parse("#FFEDD5"));
                advMiniBadgeText.Foreground = new SolidColorBrush(Color.Parse("#D97706"));
                advMiniBadgeText.Text = "定制";
                advMiniBadgeBorder.IsVisible = sidebarExpanded;
            }
            else
            {
                advMiniBadgeText.Text = "";
                advMiniBadgeBorder.IsVisible = false;
            }
        }
        if (libView != null)
        {
            libView.SelectionChanged += UpdateSidebarSummary;
            libView.PurityReportsChanged += _ => UpdateSidebarSummary();
            UpdateSidebarSummary();
        }

        runtime.PrimaryRunStateChanged += (caption, canStart, _) =>
        {
            var label = "▶ " + caption;
            sidebarRunBtn.Tag = label;
            sidebarRunBtn.Content = sidebarExpanded ? label : "▶";
            sidebarRunBtn.IsEnabled = canStart;
            if (canStart) { if (!sidebarRunBtn.Classes.Contains("Accent")) sidebarRunBtn.Classes.Add("Accent"); }
            else sidebarRunBtn.Classes.Remove("Accent");
        };

        void UpdateTopBarState()
        {
            if (showingGettingStarted)
            {
                selectorBar.IsVisible = false;
                if (!gettingStartedBtn.Classes.Contains("Accent"))
                    gettingStartedBtn.Classes.Add("Accent");
                gettingStartedBtn.FontWeight = FontWeight.SemiBold;
                return;
            }
            gettingStartedBtn.Classes.Remove("Accent");
            gettingStartedBtn.FontWeight = FontWeight.Normal;
            var sel = Navigation.SelectedItem;
            selectorBar.IsVisible = !ReferenceEquals(sel,overviewItem) && !ReferenceEquals(sel,reviewItem) && !ReferenceEquals(sel,libraryItem)
                && (parentLibraryItem == null || !ReferenceEquals(sel, parentLibraryItem));
        }

        void Select()
        {
            if (Navigation.SelectedItem is not SukiSideMenuItem selected) return;
            showingGettingStarted = false;
            if (ReferenceEquals(selected, overviewItem)) runtime.RefreshOverviewSettings();
            if (ReferenceEquals(selected,libraryItem) && skillLibrary==null)
            {
                skillLibrary=new SharedSkillLibraryView {Margin=new Thickness(16,12)};
                pageContents[libraryItem]=skillLibrary;
            }
            if (ReferenceEquals(selected, strategyItem)) selectStrategyTab(-1);
            content.Content = pageContents[selected];
            UpdateTopBarState();
            UpdateSidebarVisuals();
        }

        void OpenConnection()
        {
            if (!showConnectionBar)
            {
                MaaUmaSettingsNavigation.Open(this);
                return;
            }
            connectionExpander.IsExpanded = true;
            connectionCard.BringIntoView();
        }

        void OpenGettingStarted()
        {
            if (showingGettingStarted)
            {
                Select();
                return;
            }
            gettingStartedView ??= new MaaUmaPacerGettingStartedView(
                openOverview: () => { Navigation.SelectedItem = overviewItem; Select(); },
                openConfig: () => OpenConfig(ConfigPage.Deck),
                openStrategy: () => { Navigation.SelectedItem = strategyItem; selectStrategyTab(0); Select(); },
                openPlanning: () => MaaUmaSettingsNavigation.OpenParentWorkspace(this),
                openConnection: OpenConnection,
                openTour: () => this.GetVisualAncestors().OfType<MFAAvalonia.Views.Mobile.RootViewContent>()
                    .FirstOrDefault()?.TryStartTutorial(),
                openSkillSetup: () => {
                    OpenConfig(ConfigPage.Skills);
                    Dispatcher.UIThread.Post(() => {
                        var button = content.GetVisualDescendants().OfType<Button>()
                            .FirstOrDefault(b => b.Name == "ArcTerminalImportAndUse" && b.IsEffectivelyVisible);
                        button?.BringIntoView();
                    }, DispatcherPriority.Loaded);
                });
            showingGettingStarted = true;
            content.Content = gettingStartedView;
            UpdateTopBarState();
            UpdateSidebarVisuals();
        }

        sidebarRunBtn.Click += async (_, _) =>
        {
            if (!ReferenceEquals(Navigation.SelectedItem, overviewItem) || showingGettingStarted)
            {
                Navigation.SelectedItem = overviewItem;
                Select();
            }
            await runtime.TriggerSidebarPrimaryRunAsync();
        };
        gettingStartedBtn.Click += (_, _) => OpenGettingStarted();

        foreach (var (item, pair) in navButtons)
        {
            var captured = item;
            pair.Btn.Click += (_, _) =>
            {
                showingGettingStarted = false;
                Navigation.SelectedItem = captured;
                Select();
            };
        }

        runtime.OverviewSettingsRequested += () => { Navigation.SelectedItem = overviewItem; Select(); };
        runtime.GettingStartedRequested += OpenGettingStarted;
        runtime.ConnectionSettingsRequested += OpenConnection;
        void OpenConfig(ConfigPage section)
        {
            selectConfigTab((int)section);
            Navigation.SelectedItem=configItem;
            Select();
        }
        showLibrary=id=>{
            Navigation.SelectedItem=libraryItem;
            Select();
            if(!string.IsNullOrEmpty(id))skillLibrary?.SelectList(id);
        };
        // Navigate directly. Do not simulate clicks on launch, import, or save controls.
        ShowTourSection = section =>
        {
            if (Enum.TryParse<ConfigPage>(section, out var page)) { OpenConfig(page); return; }
            Navigation.SelectedItem = section switch
            {
                "Library" => libraryItem,
                "Review" => reviewItem,
                "Tools" => strategyItem,
                _ => overviewItem
            };
            Select();
        };
        runtime.WorkflowConfigurationRequested += () => OpenConfig(ConfigPage.Deck);
        runtime.ConfigStrategyRequested += () => OpenConfig(ConfigPage.Strategy);
        runtime.ConfigEventsRequested += () => OpenConfig(ConfigPage.Events);
        runtime.MidSkillSettingsRequested += () => OpenConfig(ConfigPage.Skills);
        runtime.RaceScheduleSettingsRequested += () => OpenConfig(ConfigPage.Races);
        runtime.CustomWeightsRequested += () => { Navigation.SelectedItem = strategyItem; selectStrategyTab(0); Select(); };
        if (libView != null)
            libView.CustomWeightsRequested += () => { Navigation.SelectedItem = strategyItem; selectStrategyTab(0); Select(); };

        // Slide-over purity breakdown drawer
        var purityDrawer = new PacerPurityDrawer();
        Grid.SetColumnSpan(purityDrawer, 2);
        purityDrawer.EditWeightsRequested += () => { Navigation.SelectedItem = strategyItem; selectStrategyTab(0); Select(); };
        purityDrawer.PurifyRequested += () => libView?.PurifyCurrentDraft(PurityLayer.All, recordUndo: true);
        if (libView != null)
            libView.PurityDrawerRequested += (sub, reps) => purityDrawer.Open(sub, reps);

        Navigation.PropertyChanged += (_, args) => { if (args.Property == SukiSideMenu.SelectedItemProperty) Select(); };
        Select();

        AttachWorkspace(workspace, connectionCard, selectorBar, purityDrawer, libView, runtime, showToast, ApplySidebarCollapsed);
    }
}
