using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Threading;
using System.Threading.Tasks;
using System.Text;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Data;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Controls.Templates;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Platform.Storage;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using MFAAvalonia.Helper;

namespace UmaCutPanel;

internal sealed class ScoringExchangeView:UserControl
{
    private sealed class Row(JObject data):INotifyPropertyChanged
    {
        public JObject Data {get;}=data;
        private bool inUse;
        public bool InUse
        {
            get=>inUse;
            set {if(inUse==value)return;inUse=value;PropertyChanged?.Invoke(this,new PropertyChangedEventArgs(nameof(InUse)));}
        }
        public event PropertyChangedEventHandler? PropertyChanged;
    }
    private enum Filter { All, Imported, Mine }
    private readonly Func<JObject> currentProfile;
    private readonly Func<JObject,string,Task<bool>> use;
    private readonly Func<bool> canUse;
    private readonly Func<string> presetLabel;
    private readonly IUmaPacerBridge? reviewBridge;
    private readonly TextBox query=new() {Name="ExchangeQuery",Watermark="搜索方案名称",MinWidth=0};
    private readonly Button filterAll=new() {Name="ExchangeFilterAll",Content="全部"};
    private readonly Button filterImported=new() {Name="ExchangeFilterImported",Content="已读取"};
    private readonly Button filterMine=new() {Name="ExchangeFilterMine",Content="我的"};
    private readonly Dictionary<Button,IDisposable[]> filterBindings=new();
    private Filter filter=Filter.All;
    private Row[] visibleRows=Array.Empty<Row>();
    private readonly Button refresh=new() {Name="ExchangeRefresh",Content="刷新"};
    private readonly Button addFiles=new() {Name="ExchangeAddFiles",Content="读取本地权重 JSON…"};
    private readonly Button download=new() {Name="ExchangeDownload",Content="另存 JSON…",IsEnabled=false};
    private readonly Button apply=new() {Name="ExchangeUse",Content="预览并填入配置",IsEnabled=false};
    private readonly Button compare=new() {Name="ExchangeCompare",Content="用我的复盘试算",IsEnabled=false};
    private readonly ListBox list=new() {Name="ExchangeList",MinHeight=80,BorderThickness=new Thickness(0),Background=Brushes.Transparent};
    private readonly TextBlock title=Text("选择一份方案查看详情",PacerPolishTheme.TitleSize);
    private readonly TextBlock details=Text("",13);
    private readonly TextBlock description=Text("",14);
    private readonly TextBlock summary=Text("",13);
    private readonly TextBlock semantics=Text("",13);
    private readonly WrapPanel metrics=new() {Name="ExchangeMetrics",Orientation=Orientation.Horizontal,IsVisible=false};
    private readonly StackPanel multiplierRows=new() {Name="ExchangeMultiplierRows",Spacing=6};
    private readonly StackPanel multipliers=new() {Name="ExchangeMultipliers",Spacing=8,IsVisible=false};
    private readonly Expander developerDetails=new() {Name="ExchangeDeveloperDetails",Header="开发者详情",IsExpanded=false,IsVisible=false,HorizontalAlignment=HorizontalAlignment.Stretch};
    private readonly TextBlock message=Text("可从本机读取评分方案，预览后再决定是否填入。",13);
    private readonly Border exchangeSourceBar;
    private readonly TextBlock exchangeSourceText;
    private readonly Button exchangeRestoreOfficial;
    private Func<(ProvenanceEntry? Entry, string? CurrentRevision)>? readSourceInfo;
    private Func<string?>? getCurrentRevision;
    private Action<JObject>? schemeAppliedCallback;
    private Action? restoreOfficialCallback;
    private JObject? selected;
    private readonly Dictionary<string, JObject> imports = new();
    private bool busy;

    internal ScoringExchangeView(Func<JObject> currentProfile,
        Func<JObject,string,Task<bool>> use,Func<bool> canUse,Func<string> presetLabel,IUmaPacerBridge? reviewBridge=null)
    {
        this.currentProfile=currentProfile;this.use=use;this.canUse=canUse;this.presetLabel=presetLabel;
        this.reviewBridge=reviewBridge;compare.IsVisible=reviewBridge!=null;
        PacerPolishTheme.Install(this);
        PacerPolishTheme.StyleContentExpander(developerDetails, "开发者详情");
        var root=new Grid {Name="ExchangeRoot",RowDefinitions=new("Auto,*,Auto"),Margin=new Thickness(18,12,18,12),RowSpacing=10};
        var header=new StackPanel {Spacing=6};
        var heading=PacerPolishTheme.TextBlock("权重交换站",PacerPolishTheme.TitleSize);heading.FontWeight=FontWeight.SemiBold;
        var headerLine=new WrapPanel {Orientation=Orientation.Horizontal};heading.Margin=new Thickness(0,0,12,0);headerLine.Children.Add(heading);
        headerLine.Children.Add(PacerPolishTheme.TextBlock("在线分享暂未开放，可用本地 JSON 文件交换权重。",13,PacerPolishTheme.Sub));header.Children.Add(headerLine);
        ToolTip.SetTip(headerLine,"读取文件不会更改当前配置。填入方案后请用保存条提交。");
        exchangeSourceText=PacerPolishTheme.TextBlock("",13);exchangeSourceText.VerticalAlignment=VerticalAlignment.Center;
        exchangeRestoreOfficial=new Button {Name="ExchangeRestoreOfficial",Content="停用外部方案并恢复官方默认",Margin=new Thickness(8,0,0,0)};
        PacerPolishTheme.Secondary(exchangeRestoreOfficial);
        var sourceRow=new DockPanel();
        DockPanel.SetDock(exchangeRestoreOfficial,Dock.Right);
        sourceRow.Children.Add(exchangeRestoreOfficial);
        sourceRow.Children.Add(exchangeSourceText);
        exchangeSourceBar=new Border {Name="ExchangeSourceBar",IsVisible=false,BorderThickness=new Thickness(1),CornerRadius=new CornerRadius(8),Padding=new Thickness(10,8),Child=sourceRow};
        exchangeRestoreOfficial.Click+=(_,_)=>{
            restoreOfficialCallback?.Invoke();
            RefreshSourceBar();
            message.Text="已停用外部方案并恢复官方纯净默认值；请在底部保存条提交。";
        };
        header.Children.Add(exchangeSourceBar);root.Children.Add(header);

        var body=new Grid {ColumnDefinitions=new("300,*"),ColumnSpacing=12,RowSpacing=10};
        var left=new Grid {RowDefinitions=new("Auto,Auto,*,Auto,Auto"),RowSpacing=8};
        var searchRow=new Grid {ColumnDefinitions=new("*,Auto"),ColumnSpacing=6};searchRow.Children.Add(query);Grid.SetColumn(refresh,1);searchRow.Children.Add(refresh);left.Children.Add(searchRow);
        var filters=new StackPanel {Orientation=Orientation.Horizontal,Spacing=6};
        foreach(var tab in new[]{filterAll,filterImported,filterMine}){tab.BorderThickness=new Thickness(1);tab.MinHeight=34;tab.Padding=new Thickness(10,4);tab.FontSize=13;tab.VerticalContentAlignment=VerticalAlignment.Center;PacerPolishTheme.Bind(tab,Button.ForegroundProperty,PacerPolishTheme.Text);filters.Children.Add(tab);}
        ToolTip.SetTip(filterImported,"显示本次打开的本地权重文件。");
        Grid.SetRow(filters,1);left.Children.Add(filters);RefreshFilterStyles();
        filterAll.Click+=async(_,_)=>await ChangeFilter(Filter.All);filterImported.Click+=async(_,_)=>await ChangeFilter(Filter.Imported);filterMine.Click+=async(_,_)=>await ChangeFilter(Filter.Mine);
        ScrollViewer.SetHorizontalScrollBarVisibility(list,ScrollBarVisibility.Disabled);
        list.ItemTemplate=new FuncDataTemplate<Row>((row,_)=>{
            var item=new StackPanel {Spacing=4,Margin=new Thickness(4,6)};
            var (_,baseFamily,_)=PacerUiProvenanceStore.InferBaseline(row?.Data);
            var curRev=getCurrentRevision?.Invoke();
            var curFamily=!string.IsNullOrWhiteSpace(curRev)?PacerPurity.FamilyOf(curRev):null;
            var badgeText=string.IsNullOrWhiteSpace(baseFamily)?"基线未知":curFamily!=null&&baseFamily==curFamily
                ?(baseFamily.StartsWith("<=",StringComparison.Ordinal)?$"适配 ≤ {baseFamily[2..].Trim()}":$"{baseFamily}适配")
                :$"{baseFamily}基线";
            var first=new WrapPanel {Orientation=Orientation.Horizontal};
            var name=PacerPolishTheme.TextBlock((string?)row?.Data["title"]??"未命名方案",15);name.FontWeight=FontWeight.SemiBold;name.Margin=new Thickness(0,0,6,2);first.Children.Add(name);
            var activeBadge=Badge("使用中",PacerPolishTheme.Ok,PacerPolishTheme.OkSoft);
            activeBadge.Name="ExchangeInUseBadge";
            if(row!=null)activeBadge.Bind(IsVisibleProperty,new Binding(nameof(Row.InUse)){Source=row});else activeBadge.IsVisible=false;
            first.Children.Add(activeBadge);
            item.Children.Add(first);
            item.Children.Add(PacerPolishTheme.TextBlock(row?.Data["origin"]?.ToString() ?? "",12,PacerPolishTheme.Sub));
            var baselineBadge=PacerPolishTheme.TextBlock(badgeText,12,PacerPolishTheme.Sub);baselineBadge.Name="ExchangeBaselineLabel";item.Children.Add(baselineBadge);
            return item;
        });
        Grid.SetRow(list,2);left.Children.Add(list);
        addFiles.HorizontalAlignment=HorizontalAlignment.Stretch;addFiles.HorizontalContentAlignment=HorizontalAlignment.Center;Grid.SetRow(addFiles,4);left.Children.Add(addFiles);
        var leftCard=PacerPolishTheme.Card(left,12);leftCard.Name="ExchangeListCard";body.Children.Add(leftCard);

        var right=new StackPanel {Spacing=10};
        title.FontWeight=FontWeight.SemiBold;right.Children.Add(details);right.Children.Add(title);right.Children.Add(description);
        right.Children.Add(metrics);
        var multiplierHeading=PacerPolishTheme.TextBlock("主要倍率",PacerPolishTheme.SectionSize);multiplierHeading.FontWeight=FontWeight.SemiBold;
        multipliers.Children.Add(multiplierHeading);multipliers.Children.Add(multiplierRows);right.Children.Add(multipliers);
        var buttons=new WrapPanel {Name="ExchangeActions",Orientation=Orientation.Horizontal};
        foreach(var button in new[]{apply,compare,download}){button.Margin=new Thickness(0,0,6,6);buttons.Children.Add(button);}
        var note=PacerPolishTheme.TextBlock("只包含评分取舍，不会带入他人的账号、连接、卡组或消耗额度。",12,PacerPolishTheme.Sub);right.Children.Add(note);
        ToolTip.SetTip(note,"运行中可以浏览和另存，结束本轮后再填入配置；保存后新一轮生效。");
        developerDetails.Content=new StackPanel {Spacing=6,Children={semantics,summary}};right.Children.Add(developerDetails);
        var scroll=new ScrollViewer {Content=right,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,HorizontalContentAlignment=HorizontalAlignment.Stretch};
        var rightLayout=new Grid {RowDefinitions=new("*,Auto"),RowSpacing=8};
        rightLayout.Children.Add(scroll);Grid.SetRow(buttons,1);rightLayout.Children.Add(buttons);
        // Keep the actual actions outside the scrolling details so short windows
        // never clip the primary preview/apply control.
        var rightCard=PacerPolishTheme.Card(rightLayout,16);rightCard.Name="ExchangeDetailCard";Grid.SetColumn(rightCard,1);body.Children.Add(rightCard);
        Grid.SetRow(body,1);root.Children.Add(body);
        bool? lastNarrow=null;body.SizeChanged+=(_,args)=>{
            if(args.NewSize.Width<=0)return;var narrow=PacerLayoutGuard.NextNarrow(args.NewSize.Width,720,lastNarrow,20);
            if(narrow==lastNarrow)return;lastNarrow=narrow;
            body.ColumnDefinitions=new(narrow?"*":"300,*");body.RowDefinitions=new(narrow?"230,*":"*");
            Grid.SetColumn(rightCard,narrow?0:1);Grid.SetRow(rightCard,narrow?1:0);
        };
        foreach(var button in new[]{refresh,addFiles,download,compare})PacerPolishTheme.Secondary(button);
        PacerPolishTheme.Primary(apply);
        PacerPolishTheme.Bind(title,TextBlock.ForegroundProperty,PacerPolishTheme.Text);
        foreach(var text in new[]{details,description,summary,semantics,message})PacerPolishTheme.Bind(text,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
        message.Name="ExchangeMessage";Grid.SetRow(message,2);root.Children.Add(message);Content=root;
        Loaded+=(_,_)=>Reload();
        refresh.Click+=(_,_)=>Reload();
        query.TextChanged+=(_,_)=>Reload();
        list.SelectionChanged+=(_,_)=>{if(!busy)LoadSelected();};
        addFiles.Click+=async(_,_)=>await ReadFiles();
        download.Click+=async(_,_)=>await Download();
        apply.Click+=async(_,_)=>await Use();
        compare.Click+=async(_,_)=>{
            if(busy||reviewBridge==null||selected?["profile"] is not JObject profile||TopLevel.GetTopLevel(this) is not Window owner)return;
            var dialog=new ScoringComparisonWindow(reviewBridge,(JObject)profile.DeepClone(),(string?)selected["title"]??"本地方案");
            await dialog.ShowDialog(owner);
        };
    }
    private static TextBlock Text(string text,double size)=>new(){Text=text,FontSize=size,TextWrapping=TextWrapping.Wrap};
    private static Border Badge(string text,string foreground,string background)
    {
        var badge=new Border {CornerRadius=new CornerRadius(10),Padding=new Thickness(6,2),Margin=new Thickness(0,0,4,2),VerticalAlignment=VerticalAlignment.Center,Child=PacerPolishTheme.TextBlock(text,12,foreground)};
        PacerPolishTheme.Bind(badge,Border.BackgroundProperty,background);return badge;
    }
    private void RefreshFilterStyles()
    {
        foreach(var (button,kind) in new[]{(filterAll,Filter.All),(filterImported,Filter.Imported),(filterMine,Filter.Mine)})
        {
            if(filterBindings.TryGetValue(button,out var bindings))foreach(var binding in bindings)binding.Dispose();
            button.ClearValue(Button.BackgroundProperty);button.ClearValue(Button.BorderBrushProperty);
            var active=filter==kind;button.FontWeight=active?FontWeight.SemiBold:FontWeight.Normal;
            filterBindings[button]=new[]{button.Bind(Button.BackgroundProperty,new DynamicResourceExtension(active?PacerPolishTheme.AccentSoft:PacerPolishTheme.Panel2)),
                button.Bind(Button.BorderBrushProperty,new DynamicResourceExtension(active?PacerPolishTheme.Accent:PacerPolishTheme.Line))};
        }
    }
    private Task ChangeFilter(Filter value)
    {
        if(busy||filter==value)return Task.CompletedTask;
        filter=value;RefreshFilterStyles();Reload();return Task.CompletedTask;
    }
    private void RefreshInUse(ProvenanceEntry? entry)
    {
        foreach(var row in visibleRows)row.InUse=entry?.Source=="exchange_scheme"&&entry.SchemeId!=null&&string.Equals(entry.SchemeId,(string?)row.Data["id"],StringComparison.Ordinal);
    }
    private static double? Number(JToken? token)
    {
        if(token==null||(token.Type!=JTokenType.Integer&&token.Type!=JTokenType.Float))return null;
        return double.TryParse(token.ToString(Formatting.None),System.Globalization.NumberStyles.Float,System.Globalization.CultureInfo.InvariantCulture,out var value)&&double.IsFinite(value)?value:null;
    }
    private void AddMetric(string label,string value,bool positive=false)
    {
        var figure=PacerPolishTheme.TextBlock(value,21,positive?PacerPolishTheme.Ok:PacerPolishTheme.Text);figure.FontWeight=FontWeight.SemiBold;
        var card=new Border {CornerRadius=new CornerRadius(8),Width=142,Padding=new Thickness(10,8),Margin=new Thickness(0,0,6,6),Child=new StackPanel {Spacing=3,Children={PacerPolishTheme.TextBlock(label,12,PacerPolishTheme.Sub),figure}}};
        PacerPolishTheme.Bind(card,Border.BackgroundProperty,PacerPolishTheme.Panel2);metrics.Children.Add(card);
    }
    private void AddMultiplier(string label,double value,double maximum,string formatted)
    {
        var ratio=Math.Clamp(value/maximum,0,1);
        var fill=new Border{Height=6,CornerRadius=new CornerRadius(3),IsVisible=ratio>0};PacerPolishTheme.Bind(fill,Border.BackgroundProperty,PacerPolishTheme.Accent);
        var lengths=new ColumnDefinitions {new ColumnDefinition(new GridLength(ratio,GridUnitType.Star)),new ColumnDefinition(new GridLength(1-ratio,GridUnitType.Star))};
        var trackContent=new Grid {ColumnDefinitions=lengths};trackContent.Children.Add(fill);
        var track=new Border{Height=6,CornerRadius=new CornerRadius(3),VerticalAlignment=VerticalAlignment.Center,ClipToBounds=true,Child=trackContent};PacerPolishTheme.Bind(track,Border.BackgroundProperty,PacerPolishTheme.Panel2);
        ToolTip.SetTip(track,maximum==2?"基准倍率为 100%，色条量程 0–200%。":"额外评分为加法，色条量程 0–20 分。");
        var row=new Grid{ColumnDefinitions=new("110,*,84"),ColumnSpacing=10};row.Children.Add(PacerPolishTheme.TextBlock(label,13));Grid.SetColumn(track,1);row.Children.Add(track);
        var amount=PacerPolishTheme.TextBlock(formatted,13,PacerPolishTheme.Sub);amount.HorizontalAlignment=HorizontalAlignment.Right;Grid.SetColumn(amount,2);row.Children.Add(amount);multiplierRows.Children.Add(row);
    }
    private void ShowProfile(JObject? scheme)
    {
        metrics.Children.Clear();multiplierRows.Children.Clear();metrics.IsVisible=multipliers.IsVisible=developerDetails.IsVisible=false;developerDetails.IsExpanded=false;semantics.Text=summary.Text="";
        if(scheme?["profile"] is not JObject profile)return;
        // The 0.6.30 service does not currently expose structured benchmark or official metadata.
        // Render only explicit numerical metrics with known units if they are present; never parse free text.
        if(scheme["metrics"] is JObject reported)
        {
            if(Number(reported["mean_improvement"]) is double gain)AddMetric("均分提升",gain.ToString("+0.##;-0.##;0"),gain>0);
            if(Number(reported["win_rate_percent"]) is double wins&&wins>=0&&wins<=100)AddMetric("胜率",$"{wins:0.##}%");
            if(Number(reported["failure_rate_limit_percent"]) is double limit&&limit>=0&&limit<=100)AddMetric("失败率上限",$"{limit:0.##}%");
        }
        if(profile["preferences"] is JObject preferences)
        {
            if(preferences.Obj("tuning").Str("mode")=="detailed"&&preferences.Obj("tuning").Obj("factors") is JObject factors)
                AddMetric("调整项",factors.Properties().Count(p=>Number(p.Value) is double value&&value!=1).ToString());
            foreach(var (key,label) in new[]{("numeric","数值收益"),("bond","羁绊"),("charge","充电")})
                if(Number(preferences[key]) is double value)AddMultiplier(label,value,2,value.ToString("P0"));
            // The two head-bonus fields are additive scores, not multipliers of game stats.
            foreach(var (key,label) in new[]{("gold_ship_bonus","黄金船额外分"),("mei_bonus","黄帽额外分")})
                if(Number(preferences[key]) is double value)AddMultiplier(label,value,20,$"+{value:0.##} 分");
        }
        if(metrics.Children.Count==0)
        {
            var empty=PacerPolishTheme.TextBlock("暂无回测数据",13,PacerPolishTheme.Mute);empty.Name="ExchangeNoMetrics";
            metrics.Children.Add(empty);
        }
        metrics.IsVisible=true;
        multipliers.IsVisible=multiplierRows.Children.Count>0;
        semantics.Text=$"评分语义：{profile.Obj("scoring_semantics").Val("model")} / {profile.Obj("scoring_semantics").Val("version")}";
        summary.Text=Summary(profile);developerDetails.IsVisible=true;
    }
    internal static string Summary(JObject profile)
    {
        var p=profile["preferences"] as JObject??new();
        var text=$"数值收益 {(double?)p["numeric"]??1:P0} · 羁绊 {(double?)p["bond"]??1:P0} · 充电 {(double?)p["charge"]??1:P0}\n黄金船额外分 {p["gold_ship_bonus"]??0} · 黄帽额外分 {p["mei_bonus"]??0}";
        var tuning=p["tuning"] as JObject;var mode=(string?)tuning?["mode"];
        if(mode=="formula")text+="\n评分公式：\n"+(string?)tuning?["formula"];
        else if(mode=="detailed")text+=$"\n详细倍率：已调整 {(tuning?["factors"] as JObject)?.Count??0} 项；可在预览中逐项查看。";
        else text+="\n高级评分：保持原策略。";
        return text;
    }
    private void Buttons()
    {
        query.IsEnabled=refresh.IsEnabled=filterAll.IsEnabled=filterImported.IsEnabled=filterMine.IsEnabled=addFiles.IsEnabled=list.IsEnabled=!busy;
        download.IsEnabled=!StrategyPackCatalog.IsSessionLaunch&&!busy&&selected?["profile"] is JObject;
        apply.IsEnabled=!busy&&selected?["profile"] is JObject&&(bool?)selected["current"]!=true;
        compare.IsEnabled=!busy&&reviewBridge!=null&&selected?["profile"] is JObject;
    }
    private async Task Work(Func<Task> work)
    {
        if(busy)return;busy=true;Buttons();
        try{await work();}catch(Exception error){message.Text=error.Message;}
        finally{busy=false;Buttons();}
    }
    private async Task ReadFiles()
    {
        if (busy || TopLevel.GetTopLevel(this) is not Window owner) return;
        await Work(async () =>
        {
            var files = await owner.StorageProvider.OpenFilePickerAsync(new FilePickerOpenOptions {
                Title="读取本地权重方案", AllowMultiple=true,
                FileTypeFilter=new[]{new FilePickerFileType("JSON 评分方案"){Patterns=new[]{"*.json"}}}
            });
            if (files.Count == 0) return;
            var added = 0;
            foreach (var file in files)
            {
                await using var input = await file.OpenReadAsync();
                if (input.Length > 10 * 1024 * 1024) continue;
                using var reader = new StreamReader(input, Encoding.UTF8);
                var data = await reader.ReadToEndAsync();
                JObject profile;
                try { profile = JObject.Parse(data); }
                catch (JsonException) { continue; }
                if (profile["preferences"] is not JObject || profile["schema_version"]?.Type != JTokenType.String) continue;
                var key = "file-" + Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(Encoding.UTF8.GetBytes(data)))[..16];
                imports[key] = new JObject {
                    ["id"]=key, ["title"]=Path.GetFileNameWithoutExtension(file.Name),
                    ["origin"]="本地文件", ["profile"]=profile
                };
                added++;
            }
            query.Text="";
            filter=Filter.Imported;
            RefreshFilterStyles();
            Reload();
            message.Text = $"已读取 {added} 份评分文件，跳过 {files.Count-added} 份。填入前会检查兼容性。";
        });
    }

    private void Reload()
    {
        var rows = new List<JObject>();
        if (filter != Filter.Imported)
        {
            try
            {
                rows.Add(new JObject {
                    ["current"]=true, ["title"]=presetLabel(), ["origin"]="当前配置",
                    ["profile"]=currentProfile().DeepClone()
                });
            }
            catch (InvalidOperationException failure)
            {
                message.Text=failure.Message;
            }
        }
        if (filter != Filter.Mine) rows.AddRange(imports.Values);
        var keyword = query.Text?.Trim() ?? "";
        visibleRows=rows.Where(o => ((string?)o["title"] ?? "").Contains(keyword, StringComparison.OrdinalIgnoreCase))
            .Select(o => new Row(o)).ToArray();
        RefreshInUse(readSourceInfo?.Invoke().Entry);
        list.ItemsSource=visibleRows;
        list.SelectedIndex=visibleRows.Length>0 ? 0 : -1;
        LoadSelected();
    }

    private void LoadSelected()
    {
        selected=(list.SelectedItem as Row)?.Data;
        title.Text=(string?)selected?["title"] ?? "暂无方案，请读取本地权重文件。";
        details.Text=(string?)selected?["origin"] ?? "";
        description.Text="";
        try { ShowProfile(selected); }
        catch (Exception failure) when (failure is InvalidCastException or FormatException or OverflowException or ArgumentException)
        {
            selected=null;
            ShowProfile(null);
            message.Text="无法解析该文件的评分格式，请选择兼容的 JSON 方案。";
        }
        Buttons();
    }
    internal void BindWorkflowProvenance(
        Func<(ProvenanceEntry? Entry, string? CurrentRevision)> readSource,
        Func<string?> currentRevision,
        Action<JObject> onSchemeApplied,
        Action onRestoreOfficial)
    {
        readSourceInfo=readSource;
        getCurrentRevision=currentRevision;
        schemeAppliedCallback=onSchemeApplied;
        restoreOfficialCallback=onRestoreOfficial;
        RefreshSourceBar();
    }
    internal void RefreshSourceBar()
    {
        if(readSourceInfo==null){exchangeSourceBar.IsVisible=false;RefreshInUse(null);return;}
        var (entry,curRev)=readSourceInfo();RefreshInUse(entry);
        if(entry==null||entry.Source!="exchange_scheme"){exchangeSourceBar.IsVisible=false;return;}
        var schemeBase=entry.BaselineRevision??"未知";
        var mismatch=!string.IsNullOrWhiteSpace(curRev)
            &&!string.IsNullOrWhiteSpace(entry.BaselineRevision)
            &&!PacerPurity.SameFamily(curRev,entry.BaselineRevision);
        exchangeSourceText.Text=mismatch
            ?$"🔴 当前配置正应用外部方案「{entry.Title??entry.SchemeId}」（原基线 {schemeBase} ≠ 当前策略 {curRev}，已跨代叠加）"
            :$"🟠 当前配置正应用外部方案「{entry.Title??entry.SchemeId}」（基线：{schemeBase} · 导入于 {entry.AppliedAt}）";
        exchangeSourceBar.BorderBrush=new SolidColorBrush(mismatch?Color.FromRgb(220,38,38):Color.FromRgb(217,119,6));
        exchangeSourceBar.Background=new SolidColorBrush(mismatch?Color.FromArgb(24,239,68,68):Color.FromArgb(20,245,158,11));
        exchangeSourceBar.IsVisible=true;
    }
    private async Task Use()
    {
        if(busy||selected?["profile"] is not JObject profile)return;
        if(!canUse()){message.Text="请先结束本轮，再把方案填入配置；运行中仍可浏览和另存。";return;}
        var copy=(JObject)profile.DeepClone();var label=(string?)selected["title"]??"本地方案";
        var (baseLabel,baseFamily,_)=PacerUiProvenanceStore.InferBaseline(selected);
        var curRev=getCurrentRevision?.Invoke();
        if(!string.IsNullOrWhiteSpace(curRev)&&baseFamily!=null&&baseFamily!=PacerPurity.FamilyOf(curRev))
            label+=$" [⚠ 跨代基线：{baseLabel} vs 当前 {curRev}]";
        var appliedScheme=(JObject)selected.DeepClone();
        await Work(async()=>{if(await use(copy,label)){schemeAppliedCallback?.Invoke(appliedScheme);RefreshSourceBar();message.Text=$"已填入{presetLabel()}，请在底部保存条提交，下一轮开局生效。";}});
    }
    private async Task Download()
    {
        if(StrategyPackCatalog.IsSessionLaunch||busy||selected?["profile"] is not JObject profile||TopLevel.GetTopLevel(this) is not Window owner)return;
        var value=(JObject)profile.DeepClone();var label=(string?)selected["title"]??"本地方案";
        var safe=new string(label.Select(c=>Path.GetInvalidFileNameChars().Contains(c)?'_':c).ToArray());
        await Work(async()=>{
            var file=await owner.StorageProvider.SaveFilePickerAsync(new FilePickerSaveOptions {Title="另存权重方案",SuggestedFileName="MaaUma-权重-"+safe+".json",DefaultExtension="json",FileTypeChoices=new[]{new FilePickerFileType("JSON评分配置"){Patterns=new[]{"*.json"}}}});
            if(file==null)return;
            await using var stream=await file.OpenWriteAsync();stream.SetLength(0);
            await using var writer=new StreamWriter(stream,new UTF8Encoding(false));await writer.WriteAsync(value.ToString(Formatting.Indented));
            message.Text="已保存评分配置，可在“自写公式／导入配置”中使用。";
        });
    }
}
