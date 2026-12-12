using System;
using System.Linq;
using System.Collections.Generic;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Templates;
using Avalonia.Interactivity;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Media.Imaging;
using Avalonia.Threading;
using Avalonia.Styling;
using Newtonsoft.Json.Linq;

using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>Shared local library page. The host supplies a data-only request function.</summary>
public sealed partial class UmaParentLibraryView : UserControl
{
    private sealed record CatalogChoice(string? Key,string Kind,string Name){public override string ToString()=>Name;}
    private readonly Func<JObject,Task<JObject>> request;
    private readonly bool explicitDeviceSelection;
    private readonly Action<int,string,string>? assignParent;
    private readonly ComboBox devices=new(){Name="ParentLibraryDevices",HorizontalAlignment=HorizontalAlignment.Stretch};
    private readonly Button refreshDevices=new(){Name="ParentLibraryRefreshDevices",Content="刷新设备"};
    private readonly TextBlock selectedTarget=Text("请选择本次扫描设备",13);
    private readonly TextBlock actualTarget=Text("",13);
    private readonly TextBlock targetPath=Text("尚未选择设备",12);
    private bool devicesLoaded,loadingDevices;
    private readonly TextBox search=new(){Name="ParentLibrarySearch",Watermark="搜马娘名、衣装或备注..."};
    private readonly TextBox factorSearch=new(){Name="ParentLibraryFactorSearch",Watermark="加因子筛选：如 速度、英里、弯道（输入可选候选）"};
    private readonly ComboBox factorMode=new(){Name="ParentLibraryFactorMode",ItemsSource=new[]{"全部满足","任意满足"},SelectedIndex=0,Width=104};
    private readonly WrapPanel factorChips=new(){Name="ParentLibraryFactorChips",IsVisible=false,Orientation=Orientation.Horizontal};
    private readonly ListBox factorSuggestions=new(){Name="ParentLibraryFactorSuggestions",MaxHeight=125,IsVisible=false};
    private readonly TextBlock factorHint=Text("可先输入名称，再从目录候选选择；不把相似名称自动当作命中。",12);
    private readonly List<JObject> selectedFactors=new();
    private JObject[] factorCatalog=[];
    private ILookup<string, JObject> catalogByKey = Array.Empty<JObject>().ToLookup(x => "");
    private readonly HashSet<string> scenarioNames=new(StringComparer.Ordinal);
    private readonly HashSet<string> observedRawNames=new(StringComparer.Ordinal);
    private bool factorCatalogLoaded,editingFactorText;
    private readonly List<Bitmap> portraitBitmaps=new();
    private readonly Button refresh=new(){Name="ParentLibraryRefresh",Content="筛选"};
    private readonly Button import=new(){Name="ParentLibraryImport",Content="导入"};
    private readonly Button export=new(){Name="ParentLibraryExport",Content="导出"};
    private readonly Button planner=new(){Name="ParentLibraryPlanner",Content="规划快照"};
    private readonly Button scanPill = new() { HorizontalAlignment = HorizontalAlignment.Left, IsVisible = false };
    private readonly Button scanToggle = new() { Name = "ParentLibraryScanToggle", Content = "扫描种马库 ▾" };
    private readonly Expander scannerPanel = new()
    {
        Name = "ParentLibraryScanExpander", Header = "扫描设置", IsVisible = false,
        HorizontalAlignment = HorizontalAlignment.Stretch, HorizontalContentAlignment = HorizontalAlignment.Stretch
    };
    private readonly TextBlock scanMessage = Text("", 12);
    private readonly Button scanStart=new(){Name="ParentLibraryScanStart",Content="扫描种马库",IsEnabled=false};
    private readonly Button scanStop=new(){Name="ParentLibraryScanStop",Content="停止扫描并保存",IsEnabled=false};
    private readonly Button scanRefresh=new(){Name="ParentLibraryScanRefresh",Content="刷新进度"};
    private readonly TextBox scanLimit=new(){Name="ParentLibraryScanLimit",Watermark="留空扫描全库",Width=150};
    private readonly DispatcherTimer scanTimer=new(){Interval=TimeSpan.FromSeconds(1)};
    private readonly ListBox entries=new(){Name="ParentLibraryEntries",MinHeight=130};
    private readonly StackPanel details=new(){Name="ParentLibraryDetails",Spacing=9};
    private readonly TextBlock status = SingleLine("读取本地种马库…", 12, PacerPolishTheme.Sub);
    private readonly TextBlock scan = SingleLine("扫描状态待确认", 12, PacerPolishTheme.Sub);
    private readonly TextBlock count = SingleLine("读取中", 12, PacerPolishTheme.Accent);
    private readonly Grid toolbar = new() { ColumnDefinitions = new("*,Auto"), ColumnSpacing = 8 };
    private readonly WrapPanel actions = new() { HorizontalAlignment = HorizontalAlignment.Right };
    private readonly Grid filterRow = new() { ColumnDefinitions = new("*,1.2*,Auto,Auto"), ColumnSpacing = 8 };
    private readonly Grid columns = new() { ColumnDefinitions = new("300,*"), ColumnSpacing = 12 };
    private readonly ScrollViewer detailScroll;
    private JObject? selected;
    private bool busy,selecting;
    private int selectionGeneration;
    private int accountGeneration;
    private string? libraryAccountId;
    private int? revision;
    private bool scanAvailable,scanRunning,scanPolling;
    private string? scanId;

    public UmaParentLibraryView(Func<JObject,Task<JObject>> request,bool explicitDeviceSelection=false,Action<int,string,string>? assignParent=null)
    {
        this.request=request;
        this.explicitDeviceSelection=explicitDeviceSelection;
        this.assignParent=assignParent;
        PacerPolishTheme.Install(this);
        PacerPolishTheme.Bind(this,BackgroundProperty,PacerPolishTheme.Bg);
        PacerPolishTheme.Bind(this,Avalonia.Controls.Documents.TextElement.ForegroundProperty,PacerPolishTheme.Text);
        status.Name = "ParentLibraryStatus";
        scan.Name = "ParentLibraryScanStatus";
        count.Name = "ParentLibraryCount";
        selectedTarget.Name = "ParentLibraryTargetSummary";
        actualTarget.Name = "ParentLibraryActualTarget";
        targetPath.Name = "ParentLibraryTargetPath";

        var root = new Grid { RowDefinitions = new("Auto,Auto,Auto,*,Auto"), Margin = new Thickness(12) };
        root.Children.Add(BuildToolbar());
        var filterCard = BuildFilters();
        Grid.SetRow(filterCard, 1);
        root.Children.Add(filterCard);
        BuildScanner();
        Grid.SetRow(scannerPanel, 2);
        root.Children.Add(scannerPanel);

        entries.ItemTemplate = new FuncDataTemplate<JObject>((row, _) => EntryRow(row));
        entries.Styles.Add(new Style(x => x.OfType<ListBoxItem>())
        {
            Setters =
            {
                new Setter(ListBoxItem.PaddingProperty, new Thickness(6, 4)),
                new Setter(ListBoxItem.MarginProperty, new Thickness(0, 1)),
                new Setter(ListBoxItem.CornerRadiusProperty, new CornerRadius(8)),
                new Setter(ListBoxItem.HorizontalContentAlignmentProperty, HorizontalAlignment.Stretch)
            }
        });
        // Suki's Fluent list uses a selection rail and leaves the title line free for factor status.
        entries.Classes.Add("Fluent");
        entries.Styles.Add(new Style(x => x.OfType<ListBoxItem>().Template().OfType<Border>().Name("BorderBasicStyle"))
        {
            Setters = { new Setter(Border.PaddingProperty, new Thickness(0)) }
        });
        entries.ContainerPrepared += (_, args) =>
            ToolTip.SetTip(args.Container, "成品编号：" + Value(entries.Items[args.Index] as JObject, "entry_id", "未记录"));
        var listCard = Card(entries);
        listCard.Padding = new Thickness(4);
        columns.Children.Add(listCard);
        detailScroll = new ScrollViewer
        {
            Name = "ParentLibraryDetailScroll", Content = details,
            HorizontalScrollBarVisibility = Avalonia.Controls.Primitives.ScrollBarVisibility.Disabled
        };
        Grid.SetColumn(detailScroll, 1);
        columns.Children.Add(detailScroll);
        columns.Margin = new Thickness(0, 8, 0, 4);
        Grid.SetRow(columns, 3);
        root.Children.Add(columns);
        status.Bind(ToolTip.TipProperty, status.GetObservable(TextBlock.TextProperty));
        status.Margin = new Thickness(2, 0, 2, 0);
        Grid.SetRow(status, 4);
        root.Children.Add(status);
        Content = root;
        ShowEmpty();
        refresh.Click+=async(_,_)=>await ApplyFilters();
        search.KeyDown+=async(_,args)=>{if(args.Key==Avalonia.Input.Key.Enter){args.Handled=true;await ApplyFilters();}};
        factorSearch.TextChanged+=(_,_)=>{if(!editingFactorText)UpdateFactorSuggestions();};
        factorSearch.KeyDown+=async(_,args)=>{if(args.Key==Avalonia.Input.Key.Enter){args.Handled=true;await ApplyFilters();}};
        factorSuggestions.SelectionChanged+=async(_,_)=>{
            if(factorSuggestions.SelectedItem is not JObject row)return;
            AddFactorChip(row);var tokens=ParentLibraryUiLogic.Tokens(factorSearch.Text);SetFactorText(string.Join("，",tokens.Skip(1)));
            if(ParentLibraryUiLogic.Tokens(factorSearch.Text).Length==0)await Refresh();
        };
        factorMode.SelectionChanged+=async(_,_)=>{if(revision.HasValue&&!busy)await Refresh();};
        entries.SelectionChanged+=async(_,_)=>{if(!selecting)await LoadSelection();};
        import.Click+=async(_,_)=>await ImportFile();export.Click+=async(_,_)=>await ExportFile(false);planner.Click+=async(_,_)=>await ExportFile(true);
        scanStart.Click+=async(_,_)=>await ConfirmScan();scanStop.Click+=async(_,_)=>await StopScan();scanRefresh.Click+=async(_,_)=>await RefreshScan();
        refreshDevices.Click+=async(_,_)=>await RefreshDevices(true);
        devices.SelectionChanged+=(_,_)=>{UpdateSelectedTarget();Lock(busy);};
        scanTimer.Tick+=async(_,_)=>{if(scanRunning)await RefreshScan();};
        Loaded+=async(_,_)=>{scanTimer.Start();await Refresh();};Unloaded+=(_,_)=>scanTimer.Stop();SizeChanged+=(_,_)=>Reflow();
    }

    private static TextBlock Text(string text,int size=14)=>PacerPolishTheme.TextBlock(text,size,size<13?PacerPolishTheme.Sub:PacerPolishTheme.Text);

    internal void ReloadForActiveAccount()
    {
        if (!Dispatcher.UIThread.CheckAccess())
        {
            Dispatcher.UIThread.Post(ReloadForActiveAccount);
            return;
        }
        // Invalidate old callbacks before starting a new read, even during a
        // scan poll, a modal edit or a slow API response.
        accountGeneration++;
        selectionGeneration++;
        libraryAccountId = null;
        selected = null;
        revision = null;
        scanId = null;
        scanAvailable = scanRunning = scanPolling = false;
        loadingDevices = devicesLoaded = false;
        scanPill.IsVisible = actualTarget.IsVisible = false;
        scanMessage.Text = "";
        observedRawNames.Clear();
        entries.ItemsSource = null;
        ShowEmpty();
        count.Text = "读取中";
        status.Text = "正在读取当前账号的种马库…";
        Lock(false);
        _ = Refresh();
    }

    private async Task<JObject> RequestBound(JObject command, int generation)
    {
        var account = libraryAccountId;
        if (generation != accountGeneration || string.IsNullOrEmpty(account))
            throw new InvalidOperationException("种马库账号已变化，请刷新后重试。");
        // This is a precondition on the active account, not a redirect to a
        // different account if a switch happened while the request was queued.
        command["expected_account_id"] = account;
        var result = await request(command);
        if (generation != accountGeneration || libraryAccountId != account || (string?)result["account_id"] != account)
            throw new InvalidOperationException("种马库账号已变化，请刷新后重试。");
        return result;
    }

    private static TextBlock SingleLine(string text, double size, string color = PacerPolishTheme.Text)
    {
        var label = PacerPolishTheme.TextBlock(text, size, color);
        label.TextWrapping = TextWrapping.NoWrap;
        label.TextTrimming = TextTrimming.CharacterEllipsis;
        return label;
    }

    private static Border Badge(Control label, string background, Thickness padding, double radius = 999)
    {
        var border = new Border
        {
            Child = label, Padding = padding, CornerRadius = new CornerRadius(radius),
            HorizontalAlignment = HorizontalAlignment.Left, VerticalAlignment = VerticalAlignment.Center
        };
        PacerPolishTheme.Bind(border, Border.BackgroundProperty, background);
        return border;
    }

    private static void CompactSecondary(Button button)
    {
        PacerPolishTheme.Secondary(button);
        button.FontSize = 13;
        button.MinHeight = 32;
        button.Padding = new Thickness(10, 4);
    }

    private Border BuildToolbar()
    {
        var heading = new DockPanel { VerticalAlignment = VerticalAlignment.Center };
        var title = SingleLine("我的种马库", 20);
        title.FontWeight = FontWeight.SemiBold;
        heading.Children.Add(title);
        var total = Badge(count, PacerPolishTheme.AccentSoft, new Thickness(10, 3));
        total.Margin = new Thickness(10, 0);
        heading.Children.Add(total);

        scanPill.Content = scan;
        CompactSecondary(scanPill);
        scanPill.CornerRadius = new CornerRadius(999);
        scanPill.MinHeight = 24;
        scanPill.Padding = new Thickness(10, 2);
        scanPill.Click += (_, _) => scannerPanel.IsExpanded = true;
        ToolTip.SetTip(scanPill, "查看扫描详情");
        heading.Children.Add(scanPill);
        toolbar.Children.Add(heading);

        foreach (var button in new[] { scanToggle, import, export, planner })
        {
            CompactSecondary(button);
            button.Margin = new Thickness(4, 0, 0, 0);
            actions.Children.Add(button);
        }
        ToolTip.SetTip(import, "导入 JSON 并替换共享库（建议先导出备份）");
        ToolTip.SetTip(planner, "导出当前筛选条件的规划快照");
        scanToggle.Click += (_, _) => scannerPanel.IsExpanded = !scannerPanel.IsExpanded;
        Grid.SetColumn(actions, 1);
        toolbar.Children.Add(actions);
        var card = Card(toolbar);
        card.Padding = new Thickness(10, 6);
        return card;
    }

    private void BuildScanner()
    {
        var body = new StackPanel { Spacing = 6 };
        var deviceRow = new Grid { ColumnDefinitions = new("Auto,*,Auto"), ColumnSpacing = 8 };
        deviceRow.Children.Add(Text("扫描设备", 12));
        devices.ItemTemplate = new FuncDataTemplate<JObject>((item, _) => Text(DeviceLabel(item), 13));
        Grid.SetColumn(devices, 1);
        deviceRow.Children.Add(devices);
        CompactSecondary(refreshDevices);
        Grid.SetColumn(refreshDevices, 2);
        deviceRow.Children.Add(refreshDevices);
        body.Children.Add(deviceRow);
        body.Children.Add(selectedTarget);
        deviceRow.IsVisible = selectedTarget.IsVisible = targetPath.IsVisible = explicitDeviceSelection;
        body.Children.Add(actualTarget);
        actualTarget.IsVisible = false;

        PacerPolishTheme.Primary(scanStart);
        CompactSecondary(scanStop);
        CompactSecondary(scanRefresh);
        var controls = new WrapPanel();
        foreach (var control in new Control[] { scanStart, scanStop, scanRefresh, scanLimit })
        {
            control.Margin = new Thickness(0, 0, 8, 2);
            controls.Children.Add(control);
        }
        ToolTip.SetTip(scanLimit, "本次最多扫描多少匹（1～2000）；留空按全库扫描。");
        body.Children.Add(controls);
        body.Children.Add(Text("开始前停在名人堂列表，关闭筛选并回到顶部。", 12));
        body.Children.Add(scanMessage);
        body.Children.Add(targetPath);
        scannerPanel.Content = body;
        scannerPanel.Margin = new Thickness(0, 6, 0, 0);
        scannerPanel.PropertyChanged += (_, args) =>
        {
            if (args.Property != Expander.IsExpandedProperty) return;
            scannerPanel.IsVisible = scannerPanel.IsExpanded;
            scanToggle.Content = scannerPanel.IsExpanded ? "扫描种马库 ▴" : "扫描种马库 ▾";
        };
    }

    private Border BuildFilters()
    {
        PacerPolishTheme.Primary(refresh);
        refresh.FontSize = 13;
        refresh.MinHeight = 34;
        refresh.Padding = new Thickness(14, 4);
        search.FontSize = factorSearch.FontSize = factorMode.FontSize = 13;
        search.MinHeight = factorSearch.MinHeight = factorMode.MinHeight = 32;
        search.Padding = factorSearch.Padding = new Thickness(8, 3);
        filterRow.Children.Add(search);
        Grid.SetColumn(factorSearch, 1);
        filterRow.Children.Add(factorSearch);
        Grid.SetColumn(factorMode, 2);
        filterRow.Children.Add(factorMode);
        Grid.SetColumn(refresh, 3);
        filterRow.Children.Add(refresh);
        factorHint.IsVisible = false;
        factorSuggestions.ItemTemplate = new FuncDataTemplate<JObject>((item, _) => Text((bool?)item?["is_raw"] == true ?
            "按原文匹配：" + Value(item, "raw_name", "") : Value(item, "name", "未知因子") + " · " + Kind((string?)item?["kind"]), 13));
        var filters = new StackPanel { Spacing = 4 };
        filters.Children.Add(filterRow);
        filters.Children.Add(factorChips);
        filters.Children.Add(factorHint);
        filters.Children.Add(factorSuggestions);
        var card = Card(filters);
        card.Padding = new Thickness(10, 8);
        card.Margin = new Thickness(0, 6, 0, 0);
        return card;
    }

    private static string Value(JObject? obj,string key,string fallback)=>obj?[key]?.Type==JTokenType.String?(string?)obj[key]??fallback:fallback;
    private static string EntryTitle(JObject? row)=>string.Join(" · ",new[]{Value(row,"character_name","未识别角色"),Value(row,"variant_name","")}.Where(x=>x.Length>0));

    private static Border Card(Control content)=>PacerPolishTheme.Card(content,12);

    private void Reflow()
    {
        var narrow = Bounds.Width < 650;
        toolbar.ColumnDefinitions = new(narrow ? "*" : "*,Auto");
        toolbar.RowDefinitions = new(narrow ? "Auto,Auto" : "Auto");
        toolbar.RowSpacing = narrow ? 4 : 0;
        Grid.SetColumn(actions, narrow ? 0 : 1);
        Grid.SetRow(actions, narrow ? 1 : 0);
        actions.HorizontalAlignment = narrow ? HorizontalAlignment.Left : HorizontalAlignment.Right;

        filterRow.ColumnDefinitions = new(narrow ? "*,Auto,Auto" : "*,1.2*,Auto,Auto");
        filterRow.RowDefinitions = new(narrow ? "Auto,Auto" : "Auto");
        filterRow.RowSpacing = narrow ? 4 : 0;
        Grid.SetColumnSpan(search, narrow ? 3 : 1);
        Grid.SetRow(factorSearch, narrow ? 1 : 0);
        Grid.SetRow(factorMode, narrow ? 1 : 0);
        Grid.SetRow(refresh, narrow ? 1 : 0);
        Grid.SetColumn(factorSearch, narrow ? 0 : 1);
        Grid.SetColumn(factorMode, narrow ? 1 : 2);
        Grid.SetColumn(refresh, narrow ? 2 : 3);

        columns.ColumnDefinitions = new(narrow ? "*" : Bounds.Width < 950 ? "235,*" : "300,*");
        columns.RowDefinitions = new(narrow ? "Auto,*" : "*");
        columns.RowSpacing = narrow ? 8 : 0;
        Grid.SetColumn(detailScroll, narrow ? 0 : 1);
        Grid.SetRow(detailScroll, narrow ? 1 : 0);
        entries.MinHeight = narrow ? 80 : 130;
        entries.MaxHeight = narrow ? 120 : double.PositiveInfinity;
    }

    private void Lock(bool value)
    {
        busy=value;refresh.IsEnabled=entries.IsEnabled=!value;
        import.IsEnabled=!value&&revision.HasValue&&!scanRunning;
        export.IsEnabled=planner.IsEnabled=!value&&revision.HasValue;
        details.IsEnabled=!value&&!scanRunning;
        scanStart.IsEnabled=revision.HasValue&&!value&&!scanPolling&&!loadingDevices&&scanAvailable&&!scanRunning&&(!explicitDeviceSelection||devices.SelectedItem is JObject);scanLimit.IsEnabled=!value&&!scanRunning;
        devices.IsEnabled=refreshDevices.IsEnabled=!value&&!loadingDevices&&!scanRunning;
        factorSearch.IsEnabled=factorMode.IsEnabled=factorChips.IsEnabled=factorSuggestions.IsEnabled=!value;
        scanStop.IsEnabled=!value&&!scanPolling&&scanRunning&&!string.IsNullOrEmpty(scanId);scanRefresh.IsEnabled=revision.HasValue&&!value&&!scanPolling;
    }
}
