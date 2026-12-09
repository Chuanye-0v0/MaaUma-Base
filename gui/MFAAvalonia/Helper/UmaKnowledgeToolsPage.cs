using System;
using System.Collections.Generic;
using System.IO;
using System.Text.Json;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Avalonia.Styling;
using Avalonia.Threading;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>Starts and verifies the loopback toolbox when its page is visited.</summary>
public sealed class UmaKnowledgeToolsPage : UserControl
{
    private readonly Func<UmaKnowledgeToolsLauncher> createLauncher;
    private readonly Func<Uri, Action<string>, Control> createBrowser;
    private readonly TextBlock status = new() { Name = "KnowledgeToolsStatus", TextWrapping = TextWrapping.Wrap };
    private readonly TextBox address = new() { Name = "KnowledgeToolsAddress", IsReadOnly = true,
        Watermark = "连接后显示本机地址", HorizontalAlignment = HorizontalAlignment.Stretch };
    private readonly Button retry = new() { Name = "KnowledgeToolsRetry", Content = "重试连接" };
    private readonly Button scanSupportBox = new() { Name = "KnowledgeToolsScanSupportBox", Content = "从模拟器扫卡库" };
    private readonly Button scanUmaBox = new() { Name = "KnowledgeToolsScanUmaBox", Content = "从模拟器扫马娘库" };
    private readonly Button open = new() { Name = "KnowledgeToolsOpenBrowser", Content = "用浏览器打开 ↗", IsEnabled = false };
    private readonly Button copy = new() { Name = "KnowledgeToolsCopyAddress", Content = "复制地址", IsEnabled = false };
    private readonly Button detailsToggle = new() { Name = "KnowledgeToolsDetailsToggle", Content = "连接详情" };
    private readonly ContentControl browserHost = new() { Name = "KnowledgeToolsEmbeddedBrowser",
        HorizontalContentAlignment = HorizontalAlignment.Stretch, VerticalContentAlignment = VerticalAlignment.Stretch };
    private readonly StackPanel standaloneTitle = new() { Spacing = 2, VerticalAlignment = VerticalAlignment.Center };
    private readonly WrapPanel pageTabs = new() { Orientation = Orientation.Horizontal, IsVisible = false,
        VerticalAlignment = VerticalAlignment.Center };
    private readonly TextBlock embeddedHint = PacerPolishTheme.TextBlock("", PacerPolishTheme.HintSize, PacerPolishTheme.Sub);
    private readonly Dictionary<string, Button> pageButtons = new();
    private readonly Border headerCard;
    private readonly Border connectionCard;
    private UmaKnowledgeToolsLauncher? launcher;
    private bool visited;
    private bool busy;
    private bool ready;
    private bool browserReady;
    private bool hasError;
    private bool detailsExpanded;
    private bool embeddedMode;
    private string activePage = "search";
    private string? activeContextId;
    private int connectionVersion;

    public UmaKnowledgeToolsPage() : this(() => new UmaKnowledgeToolsLauncher(), CreateBrowser) { }

    internal UmaKnowledgeToolsPage(Func<UmaKnowledgeToolsLauncher> createLauncher,
        Func<Uri, Action<string>, Control> createBrowser)
    {
        this.createLauncher = createLauncher;
        this.createBrowser = createBrowser;
        Name = "UmaKnowledgeToolsPage";
        PacerPolishTheme.Install(this);
        PacerPolishTheme.Bind(this, BackgroundProperty, PacerPolishTheme.Bg);
        var title = PacerPolishTheme.TextBlock("资料工具箱", 21);
        title.FontWeight = FontWeight.SemiBold;
        standaloneTitle.Children.Add(title);
        standaloneTitle.Children.Add(PacerPolishTheme.TextBlock("技能、支援卡与本地规划资料。", 13, PacerPolishTheme.Sub));
        embeddedHint.IsVisible = false;
        embeddedHint.Name = "KnowledgeToolsEmbeddedHint";
        embeddedHint.TextWrapping = TextWrapping.NoWrap;
        embeddedHint.TextTrimming = TextTrimming.CharacterEllipsis;
        embeddedHint.VerticalAlignment = VerticalAlignment.Center;
        Styles.Add(new Style(x => x.OfType<Button>().Class("toolbox-pill"))
        {
            Setters =
            {
                new Setter(Button.ForegroundProperty, new DynamicResourceExtension(PacerPolishTheme.Text))
            }
        });
        Styles.Add(new Style(x => x.OfType<Button>().Class("toolbox-pill").Not(s => s.Class("active"))
            .Not(s => s.Class(":pointerover")).Not(s => s.Class(":focus")))
        {
            Setters =
            {
                new Setter(Button.BackgroundProperty, new DynamicResourceExtension(PacerPolishTheme.Panel2)),
                new Setter(Button.BorderBrushProperty, new DynamicResourceExtension(PacerPolishTheme.Line))
            }
        });
        Styles.Add(new Style(x => x.OfType<Button>().Class("toolbox-pill").Class("active"))
        {
            Setters =
            {
                new Setter(Button.BackgroundProperty, new DynamicResourceExtension(PacerPolishTheme.AccentSoft)),
                new Setter(Button.BorderBrushProperty, new DynamicResourceExtension(PacerPolishTheme.Accent)),
                new Setter(Button.ForegroundProperty, new DynamicResourceExtension(PacerPolishTheme.Accent)),
                new Setter(Button.FontWeightProperty, FontWeight.SemiBold)
            }
        });
        foreach (var (page, label) in new[] { ("box", "我的支援卡库"), ("umas", "我的马娘库"), ("search", "资料查询"),
                     ("sp", "SP 与配卡"), ("simulation", "赛道与技能收益") })
        {
            var button = new Button { Content = label, FontSize = 13, Padding = new Thickness(12, 5),
                MinHeight = 32, CornerRadius = new CornerRadius(16), BorderThickness = new Thickness(1),
                Margin = new Thickness(0, 2, 6, 2), VerticalContentAlignment = VerticalAlignment.Center };
            button.Classes.Add("toolbox-pill");
            button.Click += (_, _) => SelectToolboxPage(page);
            pageButtons.Add(page, button);
            pageTabs.Children.Add(button);
        }
        UpdatePageTabs();

        var topActions = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 6,
            VerticalAlignment = VerticalAlignment.Center };
        foreach (var button in new[] { open, detailsToggle })
        {
            PacerPolishTheme.Secondary(button);
            button.FontSize = 13;
            topActions.Children.Add(button);
        }
        PacerPolishTheme.Primary(scanSupportBox);
        scanSupportBox.FontSize = 13;
        PacerPolishTheme.Primary(scanUmaBox);
        scanUmaBox.FontSize = 13;
        topActions.Children.Insert(0, scanUmaBox);
        topActions.Children.Insert(0, scanSupportBox);
        var topBar = new Grid { ColumnDefinitions = new("*,Auto"), ColumnSpacing = 8,
            Children = { standaloneTitle, pageTabs, embeddedHint, topActions } };
        Grid.SetColumn(topActions, 1);
        headerCard = PacerPolishTheme.Card(topBar, 8);
        var header = new StackPanel { Spacing = 6, Margin = new Thickness(12, 8, 12, 0), Children = { headerCard } };

        status.Text = "正在等待打开工具箱页面。";
        status.FontSize = 13;
        PacerPolishTheme.Bind(status, TextBlock.ForegroundProperty, PacerPolishTheme.Sub);
        PacerPolishTheme.Bind(address, TextBox.BackgroundProperty, PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(address, TextBox.BorderBrushProperty, PacerPolishTheme.Line);
        PacerPolishTheme.Bind(address, TextBox.ForegroundProperty, PacerPolishTheme.Text);
        var actions = new WrapPanel { Orientation = Orientation.Horizontal };
        foreach (var button in new[] { copy, retry })
        {
            PacerPolishTheme.Secondary(button);
            button.FontSize = 13;
            button.Margin = new Thickness(0, 0, 6, 0);
            actions.Children.Add(button);
        }
        var body = new StackPanel { Spacing = 6, Children = { status, address, actions } };
        connectionCard = PacerPolishTheme.Card(body, 10);
        connectionCard.Name = "KnowledgeToolsConnectionCard";
        header.Children.Add(connectionCard);
        browserHost.Margin = new Thickness(12, 0, 12, 12);
        var root = new Grid { RowDefinitions = new("Auto,*"), RowSpacing = 6, Children = { header, browserHost } };
        Grid.SetRow(browserHost, 1);
        Content = root;

        Loaded += async (_, _) =>
        {
            if (!visited)
            {
                visited = true;
                await ConnectAsync();
            }
        };
        retry.Click += async (_, _) => await ConnectAsync();
        scanSupportBox.Click += async (_, _) => await OpenSupportBoxScanDialogAsync();
        scanUmaBox.Click += async (_, _) => await OpenUmaBoxScanDialogAsync();
        open.Click += async (_, _) => await OpenBrowserAsync();
        copy.Click += async (_, _) => await CopyAddressAsync();
        detailsToggle.Click += (_, _) =>
        {
            detailsExpanded = !detailsExpanded;
            UpdateConnectionCard();
        };
        ActualThemeVariantChanged += (_, _) => ApplyBrowserUi();
        UpdateConnectionCard();
    }

    private static bool IsToolboxPage(string? page) =>
        page is "box" or "umas" or "search" or "parents" or "sp" or "simulation" or "inventory";

    public void SetEmbeddedMode(bool embedded, string? initialPage = null, bool hidePageTabs = false)
    {
        var modeChanged = embeddedMode != embedded;
        embeddedMode = embedded;
        standaloneTitle.IsVisible = !embedded;
        pageTabs.IsVisible = embedded && !hidePageTabs;
        embeddedHint.IsVisible = embedded && hidePageTabs;
        headerCard.Padding = embeddedHint.IsVisible ? new Thickness(8, 6) : new Thickness(8);
        foreach (var button in new[] { scanSupportBox, scanUmaBox, open, detailsToggle })
        {
            button.MinHeight = embeddedHint.IsVisible ? 26 : 34;
            button.Padding = embeddedHint.IsVisible ? new Thickness(8, 2) : new Thickness(12, 6);
        }
        if (IsToolboxPage(initialPage)) activePage = initialPage!;
        UpdatePageTabs();
        if (modeChanged && ready && launcher != null && browserHost.Content is UmaParentPlannerBrowser browser)
        {
            browserReady = false;
            hasError = false;
            status.Text = "正在加载内嵌页面…";
            UpdateConnectionCard();
            try { browser.Navigate(BuildEmbeddedUrl(launcher.BrowserUrl).AbsoluteUri); }
            catch
            {
                ReportBrowserStatus("暂时无法显示内嵌工具箱。可以重试连接，或用系统浏览器打开。");
                ReportBrowserReadyState(UmaParentPlannerBrowser.BrowserReadyState.Error);
            }
        }
        else if (IsToolboxPage(initialPage))
            SelectToolboxPage(activePage);
    }

    public void SelectToolboxPage(string page)
    {
        if (!IsToolboxPage(page)) return;
        activePage = page;
        UpdatePageTabs();
        if (browserHost.Content is UmaParentPlannerBrowser browser)
            _ = browser.TryApplyToolboxUiAsync(page: page);
    }

    public void OpenContext(string page, string contextId)
    {
        if (!string.IsNullOrWhiteSpace(contextId))
            activeContextId = contextId.Trim();
        if (IsToolboxPage(page))
            activePage = page;
        UpdatePageTabs();
        if (browserHost.Content is UmaParentPlannerBrowser browser)
            _ = browser.TryApplyToolboxUiAsync(page: activePage, contextId: activeContextId);
    }

    private void UpdatePageTabs()
    {
        embeddedHint.Text = activePage switch
        {
            "box" => "我的支援卡库 · 多账号持有卡盒、突破等级、面板筛选与导入导出",
            "umas" => "我的马娘库 · 多账号持有马娘、星数、觉醒与导入导出",
            "sp" => "SP 与配卡 · 技能升级费用、切者折扣与六卡启发来源",
            "simulation" => "赛道与技能收益 · 指定面板与机制模型对比马身收益",
            "parents" => "种马资料",
            "inventory" => "库存资料",
            _ => "资料查询 · 技能条件、角色名称与支援卡查询"
        };
        scanSupportBox.IsVisible = activePage is "box" or "sp";
        scanUmaBox.IsVisible = activePage == "umas";
        foreach (var (page, button) in pageButtons)
            button.Classes.Set("active", page == activePage);
    }

    private string CurrentTheme => ActualThemeVariant == ThemeVariant.Light ? "light" : "dark";

    private Uri BuildEmbeddedUrl(Uri origin) => new UriBuilder(origin)
    {
        Query = $"theme={CurrentTheme}&embed={(embeddedMode ? 1 : 0)}&page={activePage}",
        Fragment = string.IsNullOrWhiteSpace(activeContextId) ? "" : $"context={Uri.EscapeDataString(activeContextId)}"
    }.Uri;

    private void ApplyBrowserUi(string? page = null, string? contextId = null)
    {
        if (browserHost.Content is not UmaParentPlannerBrowser browser) return;
        var theme = CurrentTheme;
        browser.SetToolboxBackground(theme == "light" ? System.Drawing.Color.FromArgb(243, 244, 247)
            : System.Drawing.Color.FromArgb(35, 36, 39));
        _ = browser.TryApplyToolboxUiAsync(theme: theme, page: page, contextId: contextId ?? activeContextId);
    }

    private void UpdateConnectionCard()
    {
        connectionCard.IsVisible = !ready || !browserReady || hasError || detailsExpanded;
        detailsToggle.Content = detailsExpanded ? "收起详情" : "连接详情";
    }

    private void ReportBrowserStatus(string text)
    {
        status.Text = text;
        if (browserHost.Content is not UmaParentPlannerBrowser)
        {
            ReportBrowserReadyState(text is "资料工具箱已在面板内打开。" or "网页已重新加载，请检查未保存的输入。"
                ? UmaParentPlannerBrowser.BrowserReadyState.Ready : UmaParentPlannerBrowser.BrowserReadyState.Error);
        }
    }

    internal void ReportBrowserReadyState(UmaParentPlannerBrowser.BrowserReadyState state)
    {
        switch (state)
        {
            case UmaParentPlannerBrowser.BrowserReadyState.Loading:
                browserReady = false;
                hasError = false;
                break;
            case UmaParentPlannerBrowser.BrowserReadyState.Ready:
                browserReady = true;
                hasError = false;
                ApplyBrowserUi(activePage);
                break;
            case UmaParentPlannerBrowser.BrowserReadyState.Error:
                hasError = true;
                break;
        }
        UpdateConnectionCard();
    }

    private void UpdateButtons()
    {
        retry.IsEnabled = !busy;
        open.IsEnabled = copy.IsEnabled = ready && !busy;
        UpdateConnectionCard();
    }

    private async Task ConnectAsync()
    {
        if (busy) return;
        busy = true;
        ready = false;
        browserReady = false;
        hasError = false;
        var version = ++connectionVersion;
        UpdateButtons();
        status.Text = "正在连接本机资料工具箱…";
        try
        {
            var prior = browserHost.Content;
            browserHost.Content = null;
            if (prior is IDisposable disposable) disposable.Dispose();
            launcher ??= createLauncher();
            address.Text = launcher.BrowserUrl.AbsoluteUri;
            await launcher.EnsureReadyAsync();
            ready = true;
            ShowEmbedded(launcher.BrowserUrl, version);
        }
        catch (InvalidOperationException error)
        {
            status.Text = error.Message;
            hasError = true;
        }
        catch (JsonException)
        {
            status.Text = "资料工具箱启动配置无法读取。请核对工具箱文件后重试连接。";
            hasError = true;
        }
        catch
        {
            status.Text = "暂时无法连接资料工具箱。请重试连接。";
            hasError = true;
        }
        finally
        {
            busy = false;
            UpdateButtons();
        }
    }

    private void ShowEmbedded(Uri origin, int version)
    {
        status.Text = "本机资料工具箱已连接，正在加载内嵌页面…";
        try
        {
            var control = createBrowser(BuildEmbeddedUrl(origin), text =>
            {
                if (version == connectionVersion) ReportBrowserStatus(text);
            });
            if (control is UmaParentPlannerBrowser browser)
            {
                browser.ReadyStateChanged += state =>
                {
                    if (version == connectionVersion) ReportBrowserReadyState(state);
                };
                browser.SetToolboxBackground(CurrentTheme == "light" ? System.Drawing.Color.FromArgb(243, 244, 247)
                    : System.Drawing.Color.FromArgb(35, 36, 39));
            }
            browserHost.Content = control;
            if (browserReady) ApplyBrowserUi(activePage);
        }
        catch
        {
            ReportBrowserStatus("暂时无法显示内嵌工具箱。可以重试连接，或用系统浏览器打开。");
            ReportBrowserReadyState(UmaParentPlannerBrowser.BrowserReadyState.Error);
        }
    }

    private static Control CreateBrowser(Uri url, Action<string> reportStatus)
    {
        var origin = new Uri(url.GetLeftPart(UriPartial.Authority) + "/");
        var appData = Environment.GetEnvironmentVariable("LOCALAPPDATA");
        if (string.IsNullOrWhiteSpace(appData))
            appData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        var browser = UmaParentPlannerBrowser.ForLocalToolbox(origin, Path.Combine(appData, "MaaUma", "kt-web"));
        browser.StatusChanged += reportStatus;
        browser.Navigate(url.AbsoluteUri);
        return browser;
    }

    private async Task OpenBrowserAsync()
    {
        if (busy || !ready || launcher is null) return;
        busy = true;
        UpdateButtons();
        status.Text = "正在用系统浏览器打开工具箱…";
        try
        {
            status.Text = await launcher.OpenAsync(activeContextId);
        }
        catch (InvalidOperationException error)
        {
            status.Text = error.Message;
            hasError = true;
        }
        catch
        {
            status.Text = "系统浏览器未能打开。可以复制地址，或重试连接后再打开。";
            hasError = true;
        }
        finally
        {
            busy = false;
            UpdateButtons();
        }
    }

    private async Task CopyAddressAsync()
    {
        if (!ready || launcher is null) return;
        try
        {
            if (TopLevel.GetTopLevel(this)?.Clipboard is not { } clipboard)
                throw new InvalidOperationException();
            await clipboard.SetTextAsync(launcher.BrowserUrl.AbsoluteUri);
            status.Text = "本机地址已复制。";
        }
        catch
        {
            status.Text = "暂时无法写入剪贴板，可选中上方地址手动复制。";
            hasError = true;
            UpdateConnectionCard();
        }
    }

    public Task ReloadAccountAssetsAsync() =>
        browserReady
            ? UmaParentPlannerBrowser.TryReloadAccountAssetsAsync(browserHost.Content as Control)
            : Task.CompletedTask;

    internal void NotifySupportBoxSynced()
    {
        Avalonia.Threading.Dispatcher.UIThread.Post(() =>
        {
            if (browserReady)
                _ = UmaParentPlannerBrowser.TryReloadSupportBoxAsync(browserHost.Content as Control);
        });
    }

    private void NotifyUmaBoxSynced()
    {
        Avalonia.Threading.Dispatcher.UIThread.Post(() => _ = ReloadAccountAssetsAsync());
    }

    private async Task OpenSupportBoxScanDialogAsync()
    {
        if (TopLevel.GetTopLevel(this) is not Window owner) return;
        var dialog = new UmaSupportBoxScanDialog(NotifySupportBoxSynced);
        await dialog.ShowDialog(owner);
    }

    private async Task OpenUmaBoxScanDialogAsync()
    {
        if (TopLevel.GetTopLevel(this) is not Window owner) return;
        var dialog = new UmaUmaBoxScanDialog(NotifyUmaBoxSynced);
        await dialog.ShowDialog(owner);
    }
}
