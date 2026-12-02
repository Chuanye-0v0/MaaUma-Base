using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Templates;
using Avalonia.Controls.Documents;
using Avalonia.Interactivity;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Media.Imaging;
using Avalonia.Platform.Storage;
using Avalonia.Threading;
using Avalonia.Styling;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>Shared local library page. The host supplies a data-only request function.</summary>
public sealed class UmaParentLibraryView : UserControl
{
    private sealed record CatalogChoice(string? Key,string Kind,string Name){public override string ToString()=>Name;}
    private readonly Func<JObject,Task<JObject>> request;
    private readonly bool explicitDeviceSelection;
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
    private int? revision;
    private bool scanAvailable,scanRunning,scanPolling;
    private string? scanId;

    public UmaParentLibraryView(Func<JObject,Task<JObject>> request,bool explicitDeviceSelection=false)
    {
        this.request=request;
        this.explicitDeviceSelection=explicitDeviceSelection;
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
    private static string DeviceLabel(JObject? value)=>value==null?"请选择本次扫描设备":
        Value(value,"name","本机模拟器")+" · "+Value(value,"endpoint","端口未配置")+((bool?)value["busy"]==true?"（任务运行中）":"");
    private void UpdateSelectedTarget()
    {
        var selected=devices.SelectedItem as JObject;
        selectedTarget.Text=selected==null?"请选择本次扫描设备；没有看到目标时点“刷新设备”。":"本次选择："+DeviceLabel(selected);
        targetPath.Text=selected==null?"尚未选择设备":"ADB："+Value(selected,"adb_path","未配置")+"\n来源："+Value(selected,"source","面板设备列表");
    }
    public async Task RefreshDevices(bool discover=false)
    {
        if(!explicitDeviceSelection||loadingDevices||scanRunning)return;
        var prior=Value(devices.SelectedItem as JObject,"id","");loadingDevices=true;Lock(busy);
        try{
            var response=await request(new JObject{["action"]="parent_library_devices",["refresh"]=discover});
            var choices=(response["devices"] as JArray??new()).OfType<JObject>().ToArray();
            devices.ItemsSource=choices;
            var selectedId=prior.Length>0?prior:Value(response,"selected_id","");
            devices.SelectedItem=choices.FirstOrDefault(x=>Value(x,"id","")==selectedId&&selectedId.Length>0);
            devicesLoaded=true;UpdateSelectedTarget();
            if(choices.Length==0)selectedTarget.Text="未找到已配置的模拟器，请先配置设备或点“刷新设备”。";
        }catch(InvalidOperationException error){selectedTarget.Text=error.Message;}
        catch(Exception){selectedTarget.Text="设备列表暂未读取成功，请刷新设备后再试。";}
        finally{loadingDevices=false;Lock(busy);}
    }
    private static Border Card(Control content)=>PacerPolishTheme.Card(content,12);
    private static string Kind(string? kind)=>kind switch{"blue"=>"蓝因子","red"=>"红因子","white"=>"白因子","green"=>"绿因子",_=>"类型待校对"};
    private static string Stars(JToken? value)=>value?.Type==JTokenType.Integer&&value.Value<int>() is >=1 and <=3?new string('★',value.Value<int>()):"星级未识别";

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

    private static string ShortFactorName(string key) => key[(key.IndexOf(':') + 1)..] switch
    {
        "speed" => "速度", "stamina" => "耐力", "power" => "力量", "guts" => "毅力",
        "wisdom" or "intelligence" => "智力", "turf" => "草地", "dirt" => "泥地",
        "short" or "sprint" => "短距离", "mile" => "英里", "middle" or "medium" => "中距离",
        "long" => "长距离", "nige" => "领跑", "senko" or "senkou" => "跟前",
        "sashi" => "居中", "oikomi" => "后追", var other => other
    };

    private IEnumerable<(string Kind, string Name, int Stars)> MiniFactors(JObject? scope)
    {
        if (scope?["known_stars"] is not JObject stars) yield break;
        foreach (var property in stars.Properties())
        {
            if (property.Value.Type != JTokenType.Integer || (int)property.Value <= 0) continue;
            var key = property.Name;
            var sep = key.IndexOf(':');
            if (sep <= 0) continue;
            var kind = key[..sep];
            if (kind is not ("blue" or "red")) continue;
            var name = Value(catalogByKey[key].FirstOrDefault(), "name", ShortFactorName(key));
            yield return (kind, name, (int)property.Value);
        }
    }

    private Control EntryRow(JObject? row)
    {
        var item = new StackPanel { Margin = new Thickness(4, 5), Spacing = 2 };
        var assessment = row?["assessment"] as JObject;
        var summary = assessment?["summary"] as JObject;
        var pedigree = summary?["pedigree"] as JObject;
        var kinds = pedigree?["complete_kinds"] as JArray;
        var complete = kinds != null && new[] { "blue", "red", "green", "white" }.All(k => kinds.Values<string>().Contains(k))
            && pedigree?["missing"] is not JArray { Count: > 0 };

        var top = new DockPanel();
        var flags = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 4, Margin = new Thickness(4, 0, 0, 0) };
        var dot = new Border { Width = 8, Height = 8, CornerRadius = new CornerRadius(4), VerticalAlignment = VerticalAlignment.Center };
        PacerPolishTheme.Bind(dot, Border.BackgroundProperty, complete ? PacerPolishTheme.Ok : PacerPolishTheme.Warn);
        ToolTip.SetTip(dot, complete ? "因子已读全" : "待校对或未读全");
        flags.Children.Add(dot);
        if (selectedFactors.Count > 0 && Value(assessment, "status", "") == "known_satisfied")
            flags.Children.Add(Badge(SingleLine("✓ 命中", 11, PacerPolishTheme.Ok), PacerPolishTheme.OkSoft, new Thickness(5, 1)));
        DockPanel.SetDock(flags, Dock.Right);
        top.Children.Add(flags);
        var title = SingleLine(EntryTitle(row), 14);
        title.FontWeight = FontWeight.SemiBold;
        var nickname = Value(row, "nickname", "");
        if (!string.IsNullOrWhiteSpace(nickname))
        {
            var alias = new Run("  " + nickname) { FontSize = 11.5, FontWeight = FontWeight.Normal };
            PacerPolishTheme.Bind(alias, TextElement.ForegroundProperty, PacerPolishTheme.Sub);
            title.Inlines!.Add(alias);
        }
        top.Children.Add(title);
        item.Children.Add(top);

        var self = summary?["self"] as JObject;
        var pedigreeBlue = MiniFactors(pedigree).Where(x => x.Kind == "blue").ToArray();
        var pedigreeRed = MiniFactors(pedigree).Where(x => x.Kind == "red").ToArray();
        var selfFactors = pedigreeBlue.Length == 0 || pedigreeRed.Length == 0 ? MiniFactors(self).ToArray() : [];
        var blues = pedigreeBlue.Length > 0 ? pedigreeBlue : selfFactors.Where(x => x.Kind == "blue").ToArray();
        var reds = pedigreeRed.Length > 0 ? pedigreeRed : selfFactors.Where(x => x.Kind == "red").ToArray();
        var pills = new WrapPanel();
        foreach (var kind in new[] { "blue", "red" })
        {
            var blue = kind == "blue";
            var source = blue ? blues : reds;
            foreach (var factor in source.OrderByDescending(x => x.Stars)
                         .ThenBy(x => x.Name, StringComparer.Ordinal).Take(blue ? 3 : 2))
            {
                var label = SingleLine($"{factor.Name} {factor.Stars}★", 11, blue ? PacerPolishTheme.Accent : PacerPolishTheme.Bad);
                var pill = Badge(label, blue ? PacerPolishTheme.AccentSoft : PacerPolishTheme.BadSoft, new Thickness(6, 1), 5);
                pill.Margin = new Thickness(0, 2, 4, 0);
                pills.Children.Add(pill);
            }
        }
        var hasAnyKnown = new[] { pedigree?["known_stars"], pedigree?["known_raw_stars"], self?["known_stars"], self?["known_raw_stars"] }
            .Any(obj => obj is JObject { Count: > 0 });
        var emptyHint = complete ? "无蓝 / 红因子" : hasAnyKnown ? "已有其他因子，点右侧查看" : "待读取详细因子";
        item.Children.Add(pills.Children.Count > 0 ? pills : SingleLine(emptyHint, 11, PacerPolishTheme.Sub));
        return item;
    }
    private void Lock(bool value)
    {
        busy=value;refresh.IsEnabled=entries.IsEnabled=!value;
        import.IsEnabled=!value&&revision.HasValue&&!scanRunning;
        export.IsEnabled=planner.IsEnabled=!value&&revision.HasValue;
        details.IsEnabled=!value&&!scanRunning;
        scanStart.IsEnabled=!value&&!scanPolling&&!loadingDevices&&scanAvailable&&!scanRunning&&(!explicitDeviceSelection||devices.SelectedItem is JObject);scanLimit.IsEnabled=!value&&!scanRunning;
        devices.IsEnabled=refreshDevices.IsEnabled=!value&&!loadingDevices&&!scanRunning;
        factorSearch.IsEnabled=factorMode.IsEnabled=factorChips.IsEnabled=factorSuggestions.IsEnabled=!value;
        scanStop.IsEnabled=!value&&!scanPolling&&scanRunning&&!string.IsNullOrEmpty(scanId);scanRefresh.IsEnabled=!value&&!scanPolling;
    }
    private void ClearDetails(){details.Children.Clear();foreach(var image in portraitBitmaps)image.Dispose();portraitBitmaps.Clear();}
    private void ShowEmpty(){ClearDetails();details.Children.Add(Card(Text("选择一匹成品查看本体与两名亲代的因子。未读到的信息会保留为未知，不会算作没有。")));}
    private async Task EnsureFactorCatalog()
    {
        if(factorCatalogLoaded)return;
        try{
            var response=await request(new JObject{["action"]="parent_library_catalog"});
            factorCatalog=(response["factors"] as JArray??new()).OfType<JObject>().Where(x=>x["factor_key"]?.Type==JTokenType.String).ToArray();
            catalogByKey = factorCatalog.ToLookup(x => Value(x, "factor_key", ""), StringComparer.Ordinal);
            scenarioNames.Clear();foreach(var name in (response["scenario_names"] as JArray??new()).Values<string>())if(name!=null)scenarioNames.Add(name);
            factorCatalogLoaded=true;UpdateFactorSuggestions();
        }catch{factorHint.Text="因子目录暂未读取，可先用关键词查询；不会猜配目录项。";}
    }
    private JObject FilterRequest(string action)=>new(){["action"]=action,["scope"]="pedigree",
        ["match_mode"]=factorMode.SelectedIndex==1?"any":"all",
        ["requirements"]=new JArray(selectedFactors.Select(x=>x["factor_key"]?.Type==JTokenType.String?
            new JObject{["factor_key"]=x["factor_key"],["min_stars"]=1}:new JObject{["raw_name"]=x["raw_name"],["min_stars"]=1}))};
    private void SetFactorText(string text){editingFactorText=true;factorSearch.Text=text;editingFactorText=false;UpdateFactorSuggestions();}
    private void UpdateFactorSuggestions()
    {
        var tokens=ParentLibraryUiLogic.Tokens(factorSearch.Text);
        factorHint.IsVisible = !string.IsNullOrWhiteSpace(factorSearch.Text) || selectedFactors.Count > 0;
        factorSuggestions.SelectedItem=null;
        var rawScenarios=scenarioNames.Concat(observedRawNames).Distinct(StringComparer.Ordinal).Where(name=>!factorCatalog.Any(x=>Value(x,"name","")==name))
            .Select(name=>new JObject{["raw_name"]=name,["name"]=name,["kind"]="white",["category"]=scenarioNames.Contains(name)?"scenario":"white",["is_raw"]=true});
        var choices=tokens.Length==0?new List<JObject>():ParentLibraryUiLogic.Suggest(factorCatalog.Concat(rawScenarios),tokens[0]).ToList();
        if(tokens.Length>0&&!choices.Any(x=>(bool?)x["is_raw"]==true&&Value(x,"raw_name","")==tokens[0]))
            choices.Add(new JObject{["raw_name"]=tokens[0],["name"]=tokens[0],["is_raw"]=true});
        factorSuggestions.ItemsSource=choices;factorSuggestions.IsVisible=choices.Count>0;
        factorHint.Text=tokens.Length==0?(selectedFactors.Count==0?"输入部分或近似名称，从候选中选成词条；逗号可分隔多个因子。":"按"+(factorMode.SelectedIndex==1?"任意":"全部")+"词条筛选。"):
            "待确认："+tokens[0]+(tokens.Length>1?$" · 后面还有 {tokens.Length-1} 项":"")+"；选目录候选，或明确按原文匹配。";
    }
    private void AddFactorChip(JObject row)
    {
        var key=Value(row,"factor_key","");var raw=Value(row,"raw_name","").Trim();
        if(key.Length==0&&raw.Length==0)return;
        if(selectedFactors.Any(x=>key.Length>0?Value(x,"factor_key","")==key:Value(x,"factor_key","").Length==0&&Value(x,"raw_name","")==raw))return;
        selectedFactors.Add((JObject)row.DeepClone());RenderFactorChips();
    }
    private void RenderFactorChips()
    {
        factorChips.IsVisible = selectedFactors.Count > 0;
        factorChips.Children.Clear();
        foreach(var row in selectedFactors.ToArray()){
            var chip=new Button{Content=(Value(row,"factor_key","").Length==0?"原文 · ":"")+Value(row,"name","因子")+"  ×",Margin=new Thickness(0,0,6,3),Padding=new Thickness(9,4)};
            PacerPolishTheme.Secondary(chip);chip.FontSize=13;chip.Padding=new Thickness(9,4);ToolTip.SetTip(chip,"移除此因子条件");chip.Click+=async(_,_)=>{selectedFactors.Remove(row);RenderFactorChips();UpdateFactorSuggestions();await Refresh();};factorChips.Children.Add(chip);
        }
    }
    public async Task ApplyFilters()
    {
        if(busy)return;await EnsureFactorCatalog();
        var pending=new List<string>();
        foreach(var token in ParentLibraryUiLogic.Tokens(factorSearch.Text)){
            var match=ParentLibraryUiLogic.Exact(factorCatalog,token);
            if(match==null)pending.Add(token);else AddFactorChip(match);
        }
        SetFactorText(string.Join("，",pending));
        if(pending.Count>0){status.Text="还有因子名称需要从目录候选确认，尚未应用这些词条。";return;}
        await Refresh();
    }
    private void ShowScan(JObject response)
    {
        var raw=response["scan_status"];
        scanPill.IsVisible = raw?.Type is JTokenType.Object or JTokenType.String;
        if(raw is JObject job){
            var wasRunning=scanRunning;
            scanAvailable=(bool?)job["available"]==true;scanRunning=(bool?)job["running"]==true;
            scanId=Value(job,"scan_id","");
            var endpoint=Value(job,"endpoint","");
            actualTarget.IsVisible=endpoint.Length>0;
            actualTarget.Text=(scanRunning?"本次扫描实际目标：":"最近扫描目标：")+endpoint;
            var progress = job["scanned"]?.Type == JTokenType.Integer
                ? $" · {job["scanned"]}" + (job["total"]?.Type == JTokenType.Integer ? $" / {job["total"]}" : "") + " 匹" : "";
            var state = Value(job, "state", "");
            scan.Text = scanRunning ? "扫描中" + progress : state switch
            {
                "idle" => "待扫描", "stopped" => "已停止" + progress, "error" => "扫描中断" + progress,
                "completed" => "扫描结束" + progress, _ => Value(job, "message", "扫描状态待确认")
            };
            scanMessage.Text = Value(job, "message", "扫描状态待确认") + ((bool?)job["complete"] == true ? " · 已完成当前库" : "");
            if (scanRunning && !wasRunning) scannerPanel.IsExpanded = true;
            Lock(busy);return;
        }
        scanAvailable=scanRunning=false;scanId=null;
        actualTarget.IsVisible=false;
        scan.Text = (string?)raw switch
        {
            "awaiting_calibration" => "扫描待校准", "ready" => "扫描已就绪",
            "scanning" => "正在采集", _ => "扫描状态待确认"
        };
        scanMessage.Text = scan.Text;
        Lock(busy);
    }

    public async Task Refresh()
    {
        if(busy)return;if(explicitDeviceSelection&&!devicesLoaded)await RefreshDevices();Lock(true);var prior=Value(selected,"entry_id","");
        try {
            await EnsureFactorCatalog();var command=FilterRequest("parent_library_list");command["query"]=search.Text??"";
            var result=await request(command);
            ShowScan(result);revision=(int?)result["library"]?["revision"];
            var loadedRows=(result["entries"] as JArray??new()).OfType<JObject>().ToArray();
            foreach(var item in loadedRows)foreach(var rawName in (item["assessment"]?["summary"]?["pedigree"]?["known_raw_stars"] as JObject??new()).Properties())observedRawNames.Add(rawName.Name);
            UpdateFactorSuggestions();
            var rows=loadedRows.Where(x=>selectedFactors.Count==0||(string?)x["assessment"]?["status"]=="known_satisfied").ToArray();
            selecting=true;entries.ItemsSource=rows;entries.SelectedItem=rows.FirstOrDefault(r=>Value(r,"entry_id","")==prior)??rows.FirstOrDefault();selecting=false;
            count.Text=selectedFactors.Count==0?$"共 {rows.Length} 匹":$"{(factorMode.SelectedIndex==1?"任意":"全部")}匹配：{rows.Length} 匹";status.Text="已读取本地种马库。";
        }catch(Exception){status.Text="本地种马库未读成功，请重试。";}
        finally{selecting=false;Lock(false);}
        await LoadSelection();
    }
    private async Task LoadSelection()
    {
        var generation=++selectionGeneration;
        if(entries.SelectedItem is not JObject row){selected=null;ShowEmpty();return;}
        var id=Value(row,"entry_id","");if(id.Length==0){ShowEmpty();return;}
        try {
            var command=FilterRequest("parent_library_get");command["entry_id"]=id;var result=await request(command);
            if(generation!=selectionGeneration)return;
            selected=result["entry"] as JObject??throw new InvalidOperationException();RenderEntry(result);
        }catch(Exception){if(generation==selectionGeneration){selected=null;details.Children.Clear();details.Children.Add(Card(Text("这匹成品的详情暂未读取成功。")));}}
    }
    private void RenderEntry(JObject result)
    {
        ClearDetails();if(selected==null){ShowEmpty();return;}
        var header = new StackPanel { Spacing = 8 };
        var headline = new WrapPanel();
        var title = Text(EntryTitle(selected), 20);
        title.FontWeight = FontWeight.SemiBold;
        title.Margin = new Thickness(0, 0, 10, 0);
        headline.Children.Add(title);
        header.Children.Add(headline);
        var parents=selected["parents"] as JArray;
        var nodes=new JObject?[]{selected["self"] as JObject,parents?.ElementAtOrDefault(0) as JObject,parents?.ElementAtOrDefault(1) as JObject};
        var states=nodes.Select(ParentLibraryUiLogic.NodeState).ToArray();
        var state=states.Contains("unread")?"unread":states.Contains("review")?"review":"complete";
        var complete = state == "complete";
        var readState = SingleLine(complete ? "✓ 因子已读全" : state == "review" ? "⚠ 因子待校对" : "⚠ 因子未读全",
            12, complete ? PacerPolishTheme.Ok : PacerPolishTheme.Warn);
        readState.Name = "ParentLibraryCompleteness";
        readState.FontWeight = FontWeight.SemiBold;
        var readBadge = Badge(readState, complete ? PacerPolishTheme.OkSoft : PacerPolishTheme.WarnSoft, new Thickness(10, 3));
        var readExplanation = complete ? "已读取本体与两亲代的完整范围。" : "合计只含已确认星数，未知项以问号显示。";
        ToolTip.SetTip(readBadge, readExplanation);
        headline.Children.Add(readBadge);
        var portraitRow=new Grid{ColumnDefinitions=new("*,*,*"),ColumnSpacing=8};
        var portraits=result["portraits"] as JObject;
        var titles=new[]{"本体","亲代 1","亲代 2"};var portraitKeys=new[]{"self","parent_1","parent_2"};
        for(var i=0;i<3;i++){
            var visual=PortraitCard(titles[i],i==0?selected:nodes[i],portraits?[portraitKeys[i]] as JObject,i==0);
            Grid.SetColumn(visual,i);portraitRow.Children.Add(visual);
        }
        header.Children.Add(portraitRow);
        var information=new StackPanel{Spacing=4};information.Children.Add(Text(readExplanation,12));
        information.Children.Add(Text("成品编号："+Value(selected,"entry_id","未记录"),12));
        information.Children.Add(Text(Value(selected,"nickname","")+"  "+Value(selected,"trained_on","育成时间未记录"),13));
        var assessment=result["assessment"] as JObject;
        if(assessment!=null){
            information.Children.Add(Text(Value(assessment,"label","可用程度以已读取的因子为准；未知项不作满足。"),13));
            if(assessment["self"] is JObject self)information.Children.Add(Text("仅看本体："+Value(self,"label","信息不足"),13));
            if(assessment["pedigree"] is JObject pedigree)information.Children.Add(Text("连同亲代："+Value(pedigree,"label","信息不足"),13));
        }
        var duplicates=result["duplicate_candidates"] as JArray;
        if(duplicates?.Count>0){
            header.Children.Add(Text($"有 {duplicates.Count} 条相似记录待核对，未自动合并。",12));
            information.Children.Add(Text("相似记录编号："+string.Join("、",duplicates.Select(x=>x is JObject o?Value(o,"entry_id","未记录"):x.ToString())),12));
        }
        var recordInformation=new Expander{Header="记录信息与评估",Content=information};
        details.Children.Add(Card(header));
        var summary = assessment?["summary"] as JObject;
        var overviewRows = ParentLibraryUiLogic.Overview(selected, summary, factorCatalog, scenarioNames);
        details.Children.Add(FactorOverview(overviewRows, summary));
        for (var i = 0; i < nodes.Length; i++)
            details.Children.Add(NodeCard(i == 0 ? "本体因子" : titles[i] + " 因子", i == 0 ? "self" : "parent" + i, nodes[i]));
        details.Children.Add(recordInformation);
    }

    private static Border FactorOverview(JObject[] rows, JObject? summary)
    {
        var cardBody = new StackPanel { Spacing = 8 };
        var heading = new DockPanel();
        var categories = new[] { ("blue", "蓝"), ("red", "红"), ("green", "绿"), ("scenario", "剧本"), ("white", "白") };
        var counts = string.Join(" · ", categories.Select(c => c.Item2 + " " + rows.Count(r => Value(r, "category", "") == c.Item1)));
        var factorCounts = SingleLine(counts, 12, PacerPolishTheme.Sub);
        factorCounts.Name = "ParentLibraryFactorCounts";
        factorCounts.Margin = new Thickness(8, 0, 0, 0);
        DockPanel.SetDock(factorCounts, Dock.Right);
        heading.Children.Add(factorCounts);
        var title = Text("因子合计（本体 + 两亲代）", 16);
        title.FontWeight = FontWeight.SemiBold;
        heading.Children.Add(title);
        cardBody.Children.Add(heading);

        var groups = new StackPanel { Name = "ParentLibraryFactorOverview", Spacing = 5 };
        cardBody.Children.Add(groups);
        var core = new WrapPanel();
        var white = new WrapPanel();
        foreach (var row in rows)
        {
            var group = Value(row, "category", "") == "white" ? white : core;
            group.Children.Add(OverviewPill(row));
        }
        groups.Children.Add(Text("核心因子（蓝 · 红 · 绿 · 剧本）", 12));
        if (core.Children.Count > 0) groups.Children.Add(core);
        else groups.Children.Add(Text("暂无核心因子记录", 12));
        if (white.Children.Count > 0)
        {
            var line = new Border { Height = 1, Margin = new Thickness(0, 1) };
            PacerPolishTheme.Bind(line, Border.BackgroundProperty, PacerPolishTheme.Line);
            groups.Children.Add(line);
            groups.Children.Add(Text($"白因子（技能 · 比赛，共 {white.Children.Count} 项）", 12));
            groups.Children.Add(white);
        }
        if ((summary?["pedigree"]?["duplicate_nodes"] as JArray)?.Count > 0)
            cardBody.Children.Add(Text("重复亲代引用只计一次星数。", 12));
        return Card(cardBody);
    }

    private static Border OverviewPill(JObject row)
    {
        var total = (int?)row["known_total_stars"];
        var own = (int?)row["self_stars"];
        var category = Value(row, "category", "white");
        var (fill, stroke) = category switch
        {
            "blue" => (PacerPolishTheme.AccentSoft, PacerPolishTheme.Accent),
            "red" => (PacerPolishTheme.BadSoft, PacerPolishTheme.Bad),
            "green" => (PacerPolishTheme.OkSoft, PacerPolishTheme.Ok),
            "scenario" => (PacerPolishTheme.WarnSoft, PacerPolishTheme.Warn),
            _ => (PacerPolishTheme.Panel2, PacerPolishTheme.Line)
        };
        var label = Text(Value(row, "name", "未识别因子") + " ", category == "white" ? 12 : 13);
        PacerPolishTheme.Bind(label, TextBlock.ForegroundProperty, PacerPolishTheme.Text);
        label.Inlines!.Add(new Run((total?.ToString() ?? "?") + "★") { FontWeight = FontWeight.Bold });
        if (own != 0)
        {
            var self = new Run("（本体" + (own.HasValue ? own + "★" : "?") + "）") { FontSize = 11 };
            PacerPolishTheme.Bind(self, TextElement.ForegroundProperty, PacerPolishTheme.Sub);
            label.Inlines.Add(self);
        }
        var chip = Badge(label, fill, category == "white" ? new Thickness(7, 2) : new Thickness(9, 3), 6);
        chip.MaxWidth = 300;
        chip.Margin = new Thickness(0, 0, 5, 4);
        chip.BorderThickness = new Thickness(1);
        PacerPolishTheme.Bind(chip, Border.BorderBrushProperty, stroke);
        ToolTip.SetTip(chip, ((bool?)row["contains_unmatched_raw"] == true ? "含待匹配原文：仅按同色同名合计，未改写原记录。\n"
            : (bool?)row["unmatched"] == true ? "未匹配目录，保留原文。\n" : "") +
            (!total.HasValue ? "合计星数待确认。" : (bool?)row["complete"] == true ? "已知范围内的合计星数。" : "仅含已确认的星数，尚有信息待核对。") +
            (!own.HasValue ? "\n本体星数未知，未按0计算。" : ""));
        return chip;
    }

    private Control PortraitCard(string title,JObject? identity,JObject? portrait,bool isSelf)
    {
        var body=new Grid{ColumnDefinitions=new("44,*"),ColumnSpacing=6};
        Control picture=new TextBlock{Text="无头像",FontSize=10,TextWrapping=TextWrapping.Wrap,HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center};
        var encoded=Value(portrait,"png_base64","");
        if(encoded.Length>0)try{
            using var stream=new MemoryStream(Convert.FromBase64String(encoded));var bitmap=new Bitmap(stream);portraitBitmaps.Add(bitmap);
            picture=new Image{Source=bitmap,Width=44,Height=44,Stretch=Stretch.Uniform};
        }catch{picture=Text("图未读",10);}
        var portraitBox=new Border{Width=44,Height=44,CornerRadius=new CornerRadius(6),Child=picture};
        PacerPolishTheme.Bind(portraitBox,Border.BackgroundProperty,PacerPolishTheme.Panel2);
        if(picture is TextBlock placeholder)
        {
            PacerPolishTheme.Bind(placeholder,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
            portraitBox.BorderThickness=new Thickness(1);
            PacerPolishTheme.Bind(portraitBox,Border.BorderBrushProperty,PacerPolishTheme.Mute);
        }
        ToolTip.SetTip(portraitBox,encoded.Length==0?"未提供头像；不会根据名字猜图。":title+" · 保存的来源截图");body.Children.Add(portraitBox);
        var names=new StackPanel{Spacing=2,VerticalAlignment=VerticalAlignment.Center};var role = SingleLine(title, 11, isSelf ? PacerPolishTheme.Accent : PacerPolishTheme.Sub);
        role.FontWeight = FontWeight.SemiBold;
        names.Children.Add(role);
        var identityText=Text(identity==null?"未读取":EntryTitle(identity),12);identityText.MaxLines=2;identityText.TextTrimming=TextTrimming.CharacterEllipsis;
        ToolTip.SetTip(identityText,identityText.Text);names.Children.Add(identityText);Grid.SetColumn(names,1);body.Children.Add(names);
        var card = new Border
        {
            Child = body, CornerRadius = new CornerRadius(8), BorderThickness = new Thickness(1), Padding = new Thickness(8, 6)
        };
        PacerPolishTheme.Bind(card, Border.BackgroundProperty, PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(card, Border.BorderBrushProperty, PacerPolishTheme.Line);
        return card;
    }

    private Control NodeCard(string title,string nodeKey,JObject? node)
    {
        var nodeState = ParentLibraryUiLogic.NodeState(node);
        var panel = new StackPanel { Spacing = 4 };
        var expander = new Expander
        {
            Header = title + "  ·  " + (nodeState == "complete" ? "已读全" : nodeState == "review" ? "待校对" : "未读全"),
            Content = panel, IsExpanded = nodeKey == "self" || nodeState != "complete",
            HorizontalAlignment = HorizontalAlignment.Stretch, HorizontalContentAlignment = HorizontalAlignment.Stretch
        };
        var card = Card(expander);
        card.Padding = new Thickness(4);
        if (node == null)
        {
            panel.Children.Add(Text("尚未读取这条因子记录。", 13));
            return card;
        }
        if (nodeKey != "self") panel.Children.Add(Text(EntryTitle(node), 13));
        if(node["scope"] is JArray scope)panel.Children.Add(Text("读取范围："+string.Join("、",scope.Values<string>().Select(Kind)),12));
        if(node["missing"] is JArray missing&&missing.Count>0)panel.Children.Add(Text("缺失信息："+string.Join("、",missing.Select(x=>x.ToString())),12));
        var factors=(node["factors"] as JArray??new()).OfType<JObject>().ToArray();
        if(factors.Length==0)panel.Children.Add(Text("暂无因子记录。",13));
        for(var index=0;index<factors.Length;index++){
            var factor=factors[index];var row=new Grid{ColumnDefinitions=new("*,Auto"),ColumnSpacing=8};var lines=new StackPanel{Spacing=3};
            lines.Children.Add(Text(Kind((string?)factor["kind"])+" · "+Value(factor,"raw_name","名称未识别")+"  "+Stars(factor["stars"]),14));
            var key=Value(factor,"factor_key","");
            if(key.Length==0)lines.Children.Add(Text("名称尚未匹配目录，待校对",12));
            if(factor["sources"] is JArray sources&&sources.Count>0)lines.Children.Add(Text("来源页："+string.Join("、",sources.OfType<JObject>().Select(x=>x["page"]?.ToString()??"未知")),11));
            var edit=new Button{Content="校对",Name=$"ParentFactorEdit_{nodeKey}_{index}"};
            CompactSecondary(edit);
            var captured=index;
            edit.Click+=async(_,_)=>await EditFactor(nodeKey,captured,(JObject)factor.DeepClone());
            row.Children.Add(lines);Grid.SetColumn(edit,1);row.Children.Add(edit);panel.Children.Add(row);
        }
        return card;
    }

    public async Task ImportDocument(JObject library)
    {
        if(busy||scanRunning||!revision.HasValue)return;Lock(true);
        try {var result=await request(new JObject{["action"]="parent_library_import",["library"]=library.DeepClone(),["expected_revision"]=revision});
            revision=(int?)result["library"]?["revision"]??revision;}
        catch(Exception error){status.Text=MutationFailure(error);return;}
        finally{Lock(false);}
        await Refresh();
        status.Text="共享库已替换为导入文件中的记录。";
    }
    public async Task<JObject> ExportDocument(bool planningSnapshot=false)
    {
        var response=await request(planningSnapshot?FilterRequest("parent_library_planner_snapshot"):new JObject{["action"]="parent_library_export"});
        return (JObject)(response[planningSnapshot?"snapshot":"library"] as JObject??throw new InvalidOperationException("导出内容未读完整")).DeepClone();
    }
    private async Task ImportFile()
    {
        if(busy||TopLevel.GetTopLevel(this) is not TopLevel owner)return;
        try {
            var files=await owner.StorageProvider.OpenFilePickerAsync(new FilePickerOpenOptions{Title="导入并替换共享种马库（建议先导出备份）",AllowMultiple=false,
                FileTypeFilter=new[]{new FilePickerFileType("种马库 JSON"){Patterns=new[]{"*.json"}}}});
            if(files.Count==0)return;
            await using var stream=await files[0].OpenReadAsync();
            if(stream.CanSeek&&stream.Length>16*1024*1024)throw new InvalidDataException();
            using var reader=new StreamReader(stream);await ImportDocument(JObject.Parse(await reader.ReadToEndAsync()));
        }catch(Exception){status.Text="文件未导入，请选择有效的种马库 JSON。";}
    }
    private async Task ExportFile(bool planningSnapshot)
    {
        if(busy||TopLevel.GetTopLevel(this) is not TopLevel owner)return;
        try {
            var file=await owner.StorageProvider.SaveFilePickerAsync(new FilePickerSaveOptions{Title=planningSnapshot?"导出规划快照":"导出本地种马库",
                SuggestedFileName=planningSnapshot?"MaaUma-种马规划快照.json":"MaaUma-种马库.json",DefaultExtension="json",
                FileTypeChoices=new[]{new FilePickerFileType("JSON"){Patterns=new[]{"*.json"}}}});
            if(file==null)return;Lock(true);var document=await ExportDocument(planningSnapshot);
            await using var stream=await file.OpenWriteAsync();stream.SetLength(0);await using var writer=new StreamWriter(stream);
            await writer.WriteAsync(document.ToString(Formatting.Indented));
            status.Text=planningSnapshot?"规划快照已导出。":"本地种马库已导出。";
        }catch(Exception){status.Text="导出未完成，请重试。";}finally{Lock(false);}
    }

    private static string MutationFailure(Exception error)=>error.Message.Contains("revision",StringComparison.OrdinalIgnoreCase)||error.Message.Contains("冲突")||error.Message.Contains("已更新")||error.Message.Contains("另一面板")||error.Message.Contains("正在保存")
        ?"另一面板已更新种马库，本次修改未覆盖。请刷新后重新校对或导入。":"保存未完成，请核对内容后重试；原记录未被替换。";

    public async Task<bool> CorrectFactor(string entryId,string node,int index,JObject changes,int expectedRevision,string note="")
    {
        if(busy||scanRunning)return false;Lock(true);
        try {
            var result=await request(new JObject{["action"]="parent_library_correct",["entry_id"]=entryId,["node"]=node,
                ["factor_index"]=index,["changes"]=changes.DeepClone(),["note"]=note,["expected_revision"]=expectedRevision});
            revision=(int?)result["library"]?["revision"]??revision;
            status.Text="校对已保存，原始来源保留；单项修正不会把未读完整的页面标成完整。";
            return true;
        }catch(Exception error){status.Text=MutationFailure(error);return false;}
        finally{Lock(false);}
    }

    private async Task EditFactor(string node,int index,JObject factor)
    {
        if(busy||scanRunning||selected==null||!revision.HasValue||TopLevel.GetTopLevel(this) is not Window owner)return;
        var entryId=Value(selected,"entry_id","");var expectedRevision=revision.Value;
        JObject[] catalog=[];
        try{var result=await request(new JObject{["action"]="parent_library_catalog"});catalog=(result["factors"] as JArray??new()).OfType<JObject>().ToArray();}catch{/* Manual raw-name/star corrections remain available. */}
        if(Value(selected,"entry_id","")!=entryId)return;
        var window=new Window{Title="校对因子 · "+EntryTitle(selected),Width=530,Height=650,MinWidth=400,MinHeight=450,WindowStartupLocation=WindowStartupLocation.CenterOwner};
        PacerPolishTheme.Install(window);PacerPolishTheme.Bind(window,Window.BackgroundProperty,PacerPolishTheme.Bg);
        var kind=new ComboBox{ItemsSource=new[]{"蓝因子","红因子","白因子","绿因子"},SelectedIndex=Array.IndexOf(new[]{"blue","red","white","green"},(string?)factor["kind"])};
        var name=new TextBox{Name="ParentFactorRawName",Text=Value(factor,"raw_name",""),Watermark="填写游戏中实际显示的名称"};
        var stars=new ComboBox{Name="ParentFactorStars",ItemsSource=new[]{"未识别","1 星","2 星","3 星"},SelectedIndex=(int?)factor["stars"]??0};
        var catalogSearch=new TextBox{Watermark="搜索目录中的因子名称"};
        var matched=new ComboBox{Name="ParentFactorCatalog",HorizontalAlignment=HorizontalAlignment.Stretch};
        var originalKey=Value(factor,"factor_key","");
        void FilterCatalog(string? keep=null){
            var selectedKey=keep??(matched.SelectedItem as CatalogChoice)?.Key;
            var selectedKind=kind.SelectedIndex is >=0 and <=3?new[]{"blue","red","white","green"}[kind.SelectedIndex]:"";
            var query=catalogSearch.Text??"";
            var choices=catalog.Where(x=>(string?)x["kind"]==selectedKind&&Value(x,"name","").Contains(query,StringComparison.OrdinalIgnoreCase))
                .Select(x=>new CatalogChoice((string?)x["factor_key"],selectedKind,Value(x,"name","未命名目录项"))).ToList();
            if(!string.IsNullOrEmpty(selectedKey)&&selectedKey.StartsWith(selectedKind+":",StringComparison.Ordinal)&&choices.All(x=>x.Key!=selectedKey))
                choices.Insert(0,new CatalogChoice(selectedKey,selectedKind,"保留当前匹配："+selectedKey));
            choices.Insert(0,new CatalogChoice(null,"","尚未匹配目录（保持未知）"));
            matched.ItemsSource=choices;matched.SelectedItem=choices.FirstOrDefault(x=>x.Key==selectedKey)??choices[0];
        }
        FilterCatalog(originalKey);catalogSearch.TextChanged+=(_,_)=>FilterCatalog();kind.SelectionChanged+=(_,_)=>FilterCatalog();
        var note=new TextBox{Watermark="校对说明（可选）"};
        var body=new StackPanel{Margin=new Thickness(22),Spacing=10};
        body.Children.Add(Text("只修正这匹成品的这一条因子，来源及原读数会保留。",13));
        foreach(var pair in new (string,Control)[]{("颜色",kind),("游戏中显示的名称",name),("星级",stars),("校对说明",note)}){
            body.Children.Add(Text(pair.Item1,12));body.Children.Add(pair.Item2);
        }
        body.Children.Add(Text("匹配因子目录（不确定时保持未知）",12));body.Children.Add(catalogSearch);body.Children.Add(matched);
        if(catalog.Length==0)body.Children.Add(Text("当前没有可用目录，仍可修正名称与星级；原有匹配保留，未知项不会自动猜测。",12));
        var message=Text("",12);body.Children.Add(message);
        var buttons=new StackPanel{Orientation=Orientation.Horizontal,Spacing=8};var save=new Button{Name="ParentFactorSave",Content="保存校对"};var cancel=new Button{Name="ParentFactorCancel",Content="取消"};PacerPolishTheme.Primary(save);PacerPolishTheme.Secondary(cancel);
        buttons.Children.Add(save);buttons.Children.Add(cancel);body.Children.Add(buttons);window.Content=new ScrollViewer{Content=body};
        cancel.Click+=(_,_)=>window.Close(false);
        save.Click+=async(_,_)=>{
            if(kind.SelectedIndex is <0 or >3||stars.SelectedIndex is <0 or >3||string.IsNullOrWhiteSpace(name.Text)){message.Text="请填写实际名称并选择颜色；星级不清楚可保持未识别。";return;}
            save.IsEnabled=false;
            var changes=new JObject{["kind"]=new[]{"blue","red","white","green"}[kind.SelectedIndex],["raw_name"]=name.Text!.Trim(),
                ["stars"]=stars.SelectedIndex==0?null:stars.SelectedIndex,["factor_key"]=(matched.SelectedItem as CatalogChoice)?.Key};
            if(await CorrectFactor(entryId,node,index,changes,expectedRevision,note.Text??""))window.Close(true);
            else{message.Text=status.Text;save.IsEnabled=true;}
        };
        if(await window.ShowDialog<bool>(owner))
        {
            var savedStatus = status.Text;
            await Refresh();
            if (status.Text == "已读取本地种马库。") status.Text = savedStatus;
        }
    }

    private async Task ConfirmScan()
    {
        if(!scanAvailable||scanRunning||busy||TopLevel.GetTopLevel(this) is not Window owner)return;
        var confirmed=devices.SelectedItem as JObject;
        if(explicitDeviceSelection&&confirmed==null){status.Text="请先选择本次扫描设备。";return;}
        var confirmedId=explicitDeviceSelection?Value(confirmed,"id",""):null;
        var dialog=new Window{Title="开始只读扫描",Width=510,SizeToContent=SizeToContent.Height,CanResize=false,WindowStartupLocation=WindowStartupLocation.CenterOwner};
        PacerPolishTheme.Install(dialog);PacerPolishTheme.Bind(dialog,Window.BackgroundProperty,PacerPolishTheme.Bg);
        var body=new StackPanel{Margin=new Thickness(22),Spacing=14};
        if(explicitDeviceSelection)body.Children.Add(Text("本次固定扫描："+DeviceLabel(confirmed)+"\nADB："+Value(confirmed,"adb_path","未配置"),14));
        body.Children.Add(Text(explicitDeviceSelection?"请先把以上设备停在名人堂列表，关闭筛选，并回到列表顶部。":"请先把当前选中的设备停在名人堂列表，关闭筛选，并回到列表顶部。",16));
        body.Children.Add(Text("本次只打开详情、翻页和返回读取因子；不会切换账号、消费资源或修改育成。停止时保留已经扫描的成品。",13));
        var buttons=new StackPanel{Orientation=Orientation.Horizontal,Spacing=8};var yes=new Button{Content="已准备好，开始扫描"};var cancel=new Button{Content="取消"};PacerPolishTheme.Primary(yes);PacerPolishTheme.Secondary(cancel);
        yes.Click+=(_,_)=>dialog.Close(true);cancel.Click+=(_,_)=>dialog.Close(false);buttons.Children.Add(yes);buttons.Children.Add(cancel);body.Children.Add(buttons);dialog.Content=body;
        if(await dialog.ShowDialog<bool>(owner))await BeginScan(confirmedId);
    }
    public async Task BeginScan(string? confirmedDeviceId=null)
    {
        if(busy||scanPolling||loadingDevices||scanRunning||!scanAvailable)return;
        var command=new JObject{["action"]="parent_library_scan_start"};
        if(explicitDeviceSelection){
            var id=confirmedDeviceId??Value(devices.SelectedItem as JObject,"id","");
            if(string.IsNullOrEmpty(id)){status.Text="请先选择本次扫描设备。";return;}
            command["device_id"]=id;
        }
        if(!string.IsNullOrWhiteSpace(scanLimit.Text)){
            if(!int.TryParse(scanLimit.Text,out var limit)||limit is <1 or >2000){status.Text="扫描上限请填写 1～2000，或留空扫描全库。";return;}
            command["limit"]=limit;
        }
        Lock(true);
        try{ShowScan(await request(command));status.Text="已请求只读扫描，进度以上方后台状态为准。";}
        catch(InvalidOperationException error){status.Text="扫描未开始："+error.Message;}
        catch(Exception){status.Text="扫描尚未开始，请核对选中的设备和名人堂列表后重试。";}
        finally{Lock(false);}
    }
    public async Task RefreshScan()
    {
        if(scanPolling||busy)return;scanPolling=true;Lock(busy);var wasRunning=scanRunning;
        try{ShowScan(await request(new JObject{["action"]="parent_library_scan_status",["scan_id"]=scanId}));}
        catch(Exception){scanPill.IsVisible=true;scan.Text="进度待读取";scanMessage.Text="扫描进度暂未读到，可点击刷新重试。";}
        finally{scanPolling=false;Lock(busy);}
        if(wasRunning&&!scanRunning)await Refresh();
    }
    public async Task StopScan()
    {
        if(busy||scanPolling||!scanRunning||string.IsNullOrEmpty(scanId))return;Lock(true);
        try{ShowScan(await request(new JObject{["action"]="parent_library_scan_stop",["scan_id"]=scanId}));status.Text="已请求停止扫描，已读取的记录会保留。";}
        catch(Exception){status.Text="停止请求未确认，请刷新进度核对；不会停止其他扫描。";}
        finally{Lock(false);}
        if(!scanRunning)await Refresh();
    }
}

// Presentation-only helpers. Canonical totals come from the backend summary,
// which already deduplicates scroll observations and repeated parent references.
internal static class ParentLibraryUiLogic
{
    internal static string[] Tokens(string? text)=>(text??"").Split(new[]{',','，','\n','\r'},StringSplitOptions.RemoveEmptyEntries).Select(x=>x.Trim()).Where(x=>x.Length>0).ToArray();
    private static string Normalize(string value)=>new(value.Normalize(NormalizationForm.FormKC).Where(c=>!char.IsWhiteSpace(c)&&!char.IsPunctuation(c)).Select(char.ToLowerInvariant).ToArray());
    private static IEnumerable<string> Names(JObject row)=>new[]{(string?)row["name"]??""}.Concat((row["aliases"] as JArray??new()).Values<string>().OfType<string>());
    internal static JObject? Exact(IEnumerable<JObject> catalog,string token)
    {
        var normalized=Normalize(token);var rows=catalog.Where(x=>Names(x).Any(n=>Normalize(n)==normalized)).GroupBy(x=>(string?)x["factor_key"]).Select(x=>x.First()).ToArray();
        return normalized.Length>0&&rows.Length==1?rows[0]:null;
    }
    internal static JObject[] Suggest(IEnumerable<JObject> catalog,string token)
    {
        var input=Normalize(token);if(input.Length==0)return Array.Empty<JObject>();
        int Score(string name){var value=Normalize(name);if(value==input)return 0;if(value.Contains(input)||input.Contains(value)&&value.Length>0)return 1;
            var distance=Distance(value,input);return distance<=(Math.Min(value.Length,input.Length)<=3?1:2)?10+distance:100;}
        return catalog.Select(x=>(row:x,score:Names(x).Min(Score))).Where(x=>x.score<100)
            .OrderBy(x=>x.score).ThenBy(x=>(string?)x.row["name"],StringComparer.Ordinal).Take(12).Select(x=>x.row).ToArray();
    }
    private static int Distance(string a,string b)
    {
        var prior=Enumerable.Range(0,b.Length+1).ToArray();
        for(var i=1;i<=a.Length;i++){var row=new int[b.Length+1];row[0]=i;for(var j=1;j<=b.Length;j++)row[j]=Math.Min(Math.Min(row[j-1]+1,prior[j]+1),prior[j-1]+(a[i-1]==b[j-1]?0:1));prior=row;}
        return prior[b.Length];
    }
    private static string Text(JObject? row,string key,string fallback="")=>row?[key]?.Type==JTokenType.String?(string?)row[key]??fallback:fallback;
    private static int? Number(JObject? map,string key)=>map?[key]?.Type==JTokenType.Integer?map[key]!.Value<int>():null;
    private static JObject[] Rows(JObject? node)=>(node?["factors"] as JArray??new()).OfType<JObject>().ToArray();
    private static bool Complete(JObject? summary,string kind)=>(summary?["complete_kinds"] as JArray??new()).Values<string>().Contains(kind);
    internal static string NodeState(JObject? node)
    {
        if(node==null)return "unread";
        var scope=(node["scope"] as JArray??new()).Values<string>().ToArray();
        if(!new[]{"blue","red","white","green"}.All(scope.Contains))return "unread";
        var missing=(node["missing"] as JArray??new()).Values<string>().Where(x=>!string.IsNullOrWhiteSpace(x)).ToArray();
        var readingIssues=new[]{"unresolved_factor_name","unknown_factor_stars","duplicate_factor_rows"};
        if(missing.Any(x=>!readingIssues.Any(prefix=>x!.StartsWith(prefix,StringComparison.Ordinal))))return "unread";
        if(missing.Length>0||Rows(node).Any(x=>x["factor_key"]?.Type!=JTokenType.String||x["stars"]?.Type!=JTokenType.Integer))return "review";
        return Text(node,"status")=="complete"?"complete":"unread";
    }
    internal static JObject[] Overview(JObject entry,JObject? summary,JObject[] catalog,ISet<string> scenarioNames)
    {
        var parents=entry["parents"] as JArray;
        var nodes=new Dictionary<string,JObject?>{["self"]=entry["self"] as JObject,["parent1"]=parents?.ElementAtOrDefault(0) as JObject,["parent2"]=parents?.ElementAtOrDefault(1) as JObject};
        var all=nodes.Values.SelectMany(Rows).ToArray();var own=Rows(nodes["self"]);
        var pedigree=summary?["pedigree"] as JObject;var self=summary?["self"] as JObject;
        var known=pedigree?["known_stars"] as JObject;var ownKnown=self?["known_stars"] as JObject;
        var rawKnown=pedigree?["known_raw_stars"] as JObject;var ownRawKnown=self?["known_raw_stars"] as JObject;
        var result=new List<JObject>();var mergedRaw=new HashSet<(string kind,string name)>();
        foreach(var key in all.Select(x=>Text(x,"factor_key")).Concat(known?.Properties().Select(x=>x.Name)??Enumerable.Empty<string>()).Where(x=>x.Length>0).Distinct()){
            var item=catalog.FirstOrDefault(x=>Text(x,"factor_key")==key);var observed=all.FirstOrDefault(x=>Text(x,"factor_key")==key);
            var kind=key.Split(':')[0];var name=Text(item,"name",Text(observed,"raw_name",key));
            var sameKey=all.Where(x=>Text(x,"factor_key")==key).ToArray();
            // A canonical name and an unkeyed observation may share one display chip
            // only under an exact same-colour/name proof. Stored keys stay untouched.
            var mergeRaw=item!=null&&Text(item,"kind")==kind&&sameKey.Length>0&&sameKey.All(x=>Text(x,"raw_name")==name)&&
                all.Any(x=>Text(x,"factor_key").Length==0&&Text(x,"kind")==kind&&Text(x,"raw_name")==name);
            var total=mergeRaw?Number(rawKnown,name):Number(known,key);var ownStars=mergeRaw?Number(ownRawKnown,name):Number(ownKnown,key);
            if(mergeRaw){
                mergedRaw.Add((kind,name));
                if(!ownStars.HasValue&&(bool?)self?["raw_names_complete"]==true&&!own.Any(x=>Text(x,"raw_name")==name))ownStars=0;
            }else if(!ownStars.HasValue&&Complete(self,kind)&&!own.Any(x=>Text(x,"factor_key")==key||Text(x,"factor_key").Length==0&&Text(x,"kind")==kind))ownStars=0;
            var category=(bool?)item?["is_scenario"]==true||Text(item,"category")=="scenario"?"scenario":kind;
            result.Add(new JObject{["factor_key"]=key,["name"]=name,["kind"]=kind,["category"]=category,["known_total_stars"]=total,
                ["self_stars"]=ownStars,["complete"]=total.HasValue&&(mergeRaw?(bool?)pedigree?["raw_names_complete"]==true:Complete(pedigree,kind)),
                ["unmatched"]=false,["contains_unmatched_raw"]=mergeRaw});
        }
        foreach(var group in all.Where(x=>Text(x,"factor_key").Length==0).GroupBy(x=>(kind:Text(x,"kind"),name:Text(x,"raw_name","名称未识别")))){
            if(mergedRaw.Contains(group.Key))continue;
            var total=Number(rawKnown,group.Key.name);var ownStars=Number(ownRawKnown,group.Key.name);
            var selfComplete=(bool?)self?["raw_names_complete"]==true;
            var allComplete=(bool?)pedigree?["raw_names_complete"]==true;
            if(!ownStars.HasValue&&selfComplete&&!own.Any(x=>Text(x,"raw_name")==group.Key.name))ownStars=0;
            result.Add(new JObject{["factor_key"]=null,["name"]=group.Key.name,["kind"]=group.Key.kind,
                ["category"]=scenarioNames.Contains(group.Key.name)?"scenario":group.Key.kind,
                ["known_total_stars"]=total,["self_stars"]=ownStars,["complete"]=allComplete&&total.HasValue,["unmatched"]=true});
        }
        int Order(JObject x)=>Text(x,"category") switch{"blue"=>0,"red"=>1,"green"=>2,"scenario"=>3,_=>4};
        return result.OrderBy(Order).ThenBy(x=>Text(x,"name"),StringComparer.Ordinal).ToArray();
    }
}
