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
    private enum Filter { All, Official, Mine }
    private readonly ICutServiceClient client;
    private readonly Func<JObject> currentProfile;
    private readonly Func<JObject,string,Task<bool>> use;
    private readonly Func<bool> canUse;
    private readonly Func<string> presetLabel;
    private readonly IUmaPacerBridge? reviewBridge;
    private readonly TextBox query=new() {Name="ExchangeQuery",Watermark="搜索方案名称、作者或说明",MinWidth=0};
    private readonly Button filterAll=new() {Name="ExchangeFilterAll",Content="全部"};
    private readonly Button filterOfficial=new() {Name="ExchangeFilterOfficial",Content="官方"};
    private readonly Button filterMine=new() {Name="ExchangeFilterMine",Content="我的"};
    private readonly Dictionary<Button,IDisposable[]> filterBindings=new();
    private Filter filter=Filter.All;
    private Row[] visibleRows=Array.Empty<Row>();
    private readonly Button refresh=new() {Name="ExchangeRefresh",Content="刷新"};
    private readonly Button previous=new() {Name="ExchangePrevious",Content="上一页",IsEnabled=false};
    private readonly Button next=new() {Name="ExchangeNext",Content="下一页",IsEnabled=false};
    private readonly Button publish=new() {Name="ExchangePublish",Content="＋ 发布我当前的权重"};
    private readonly Button edit=new() {Name="ExchangeEdit",Content="编辑我的方案",IsEnabled=false};
    private readonly Button withdraw=new() {Name="ExchangeWithdraw",Content="下架我的方案",IsEnabled=false};
    private readonly Button download=new() {Name="ExchangeDownload",Content="下载 JSON",IsEnabled=false};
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
    private readonly StackPanel pages=new() {Name="ExchangePagination",Orientation=Orientation.Horizontal,HorizontalAlignment=HorizontalAlignment.Center,Spacing=6,IsVisible=false};
    private readonly TextBlock message=Text("进入后读取群友方案；发布前可以查看将要分享的内容。",13);
    private readonly TextBlock pageLabel=Text("第1页",12);
    private readonly Border exchangeSourceBar;
    private readonly TextBlock exchangeSourceText;
    private readonly Button exchangeRestoreOfficial;
    private Func<(ProvenanceEntry? Entry, string? CurrentRevision)>? readSourceInfo;
    private Func<string?>? getCurrentRevision;
    private Action<JObject>? schemeAppliedCallback;
    private Action? restoreOfficialCallback;
    private JObject? selected,publishDraft;
    private string? draftId,pendingBody,pendingRequest;
    private bool busy,loaded;
    private int offset;
    private int? nextOffset;

    internal ScoringExchangeView(ICutServiceClient client,Func<JObject> currentProfile,
        Func<JObject,string,Task<bool>> use,Func<bool> canUse,Func<string> presetLabel,IUmaPacerBridge? reviewBridge=null)
    {
        this.client=client;this.currentProfile=currentProfile;this.use=use;this.canUse=canUse;this.presetLabel=presetLabel;
        this.reviewBridge=reviewBridge;compare.IsVisible=reviewBridge!=null;
        PacerPolishTheme.Install(this);
        PacerPolishTheme.StyleContentExpander(developerDetails, "开发者详情");
        var root=new Grid {Name="ExchangeRoot",RowDefinitions=new("Auto,*,Auto"),Margin=new Thickness(18,12,18,12),RowSpacing=10};
        var header=new StackPanel {Spacing=6};
        var heading=PacerPolishTheme.TextBlock("权重交换站",PacerPolishTheme.TitleSize);heading.FontWeight=FontWeight.SemiBold;
        var headerLine=new WrapPanel {Orientation=Orientation.Horizontal};heading.Margin=new Thickness(0,0,12,0);headerLine.Children.Add(heading);
        headerLine.Children.Add(PacerPolishTheme.TextBlock("已激活群友可分享评分方案",13,PacerPolishTheme.Sub));header.Children.Add(headerLine);
        ToolTip.SetTip(headerLine,"复盘仍然只有维护者可见。下载不会更改当前配置；填入方案后须使用保存条，新一轮生效。");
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
        foreach(var tab in new[]{filterAll,filterOfficial,filterMine}){tab.BorderThickness=new Thickness(1);tab.MinHeight=34;tab.Padding=new Thickness(10,4);tab.FontSize=13;tab.VerticalContentAlignment=VerticalAlignment.Center;PacerPolishTheme.Bind(tab,Button.ForegroundProperty,PacerPolishTheme.Text);filters.Children.Add(tab);}
        ToolTip.SetTip(filterOfficial,"仅显示服务明确标记的官方方案；作者昵称和方案名称不能用于身份认定。");
        Grid.SetRow(filters,1);left.Children.Add(filters);RefreshFilterStyles();
        filterAll.Click+=async(_,_)=>await ChangeFilter(Filter.All);filterOfficial.Click+=async(_,_)=>await ChangeFilter(Filter.Official);filterMine.Click+=async(_,_)=>await ChangeFilter(Filter.Mine);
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
            if(IsOfficial(row?.Data))first.Children.Add(Badge("官方",PacerPolishTheme.Sub,PacerPolishTheme.Panel2));
            item.Children.Add(first);
            item.Children.Add(PacerPolishTheme.TextBlock($"{row?.Data["author_name"]} · 第{row?.Data["revision"]}版 · {Status((string?)row?.Data["status"])}",12,PacerPolishTheme.Sub));
            var baselineBadge=PacerPolishTheme.TextBlock(badgeText,12,PacerPolishTheme.Sub);baselineBadge.Name="ExchangeBaselineLabel";item.Children.Add(baselineBadge);
            return item;
        });
        Grid.SetRow(list,2);left.Children.Add(list);
        pages.Children.Add(previous);pages.Children.Add(pageLabel);pages.Children.Add(next);Grid.SetRow(pages,3);left.Children.Add(pages);
        publish.HorizontalAlignment=HorizontalAlignment.Stretch;publish.HorizontalContentAlignment=HorizontalAlignment.Center;Grid.SetRow(publish,4);left.Children.Add(publish);
        var leftCard=PacerPolishTheme.Card(left,12);leftCard.Name="ExchangeListCard";body.Children.Add(leftCard);

        var right=new StackPanel {Spacing=10};
        title.FontWeight=FontWeight.SemiBold;right.Children.Add(details);right.Children.Add(title);right.Children.Add(description);
        right.Children.Add(metrics);
        var multiplierHeading=PacerPolishTheme.TextBlock("主要倍率",PacerPolishTheme.SectionSize);multiplierHeading.FontWeight=FontWeight.SemiBold;
        multipliers.Children.Add(multiplierHeading);multipliers.Children.Add(multiplierRows);right.Children.Add(multipliers);
        var buttons=new WrapPanel {Name="ExchangeActions",Orientation=Orientation.Horizontal};
        foreach(var button in new[]{apply,compare,download,edit,withdraw}){button.Margin=new Thickness(0,0,6,6);buttons.Children.Add(button);}
        var note=PacerPolishTheme.TextBlock("只包含评分取舍，不会带入他人的账号、连接、卡组或消耗额度。",12,PacerPolishTheme.Sub);right.Children.Add(note);
        ToolTip.SetTip(note,"运行中可以浏览和下载，结束本轮后再填入配置；保存后新一轮生效。");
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
        foreach(var button in new[]{refresh,previous,next,publish,edit,withdraw,download,compare})PacerPolishTheme.Secondary(button);
        PacerPolishTheme.Primary(apply);
        // The original owner check remains the source of truth; hide its two actions until an owned scheme is actually selected.
        edit.IsVisible=withdraw.IsVisible=false;
        PacerPolishTheme.Bind(title,TextBlock.ForegroundProperty,PacerPolishTheme.Text);
        foreach(var text in new[]{details,description,summary,semantics,message,pageLabel})PacerPolishTheme.Bind(text,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
        message.Name="ExchangeMessage";Grid.SetRow(message,2);root.Children.Add(message);Content=root;
        Loaded+=async(_,_)=>{if(!loaded){loaded=true;await Reload(0);}};
        refresh.Click+=async(_,_)=>await Reload(0);
        query.KeyDown+=async(_,e)=>{if(e.Key==Key.Enter){e.Handled=true;await Reload(0);}};
        previous.Click+=async(_,_)=>await Reload(Math.Max(0,offset-40));
        next.Click+=async(_,_)=>{if(nextOffset is int value)await Reload(value);};
        list.SelectionChanged+=async(_,_)=>{if(!busy)await Work(LoadSelected);};
        publish.Click+=async(_,_)=>await Publish(false);
        edit.Click+=async(_,_)=>await Publish(true);
        withdraw.Click+=async(_,_)=>await Withdraw();
        download.Click+=async(_,_)=>await Download();
        apply.Click+=async(_,_)=>await Use();
        compare.Click+=async(_,_)=>{
            if(busy||reviewBridge==null||selected?["profile"] is not JObject profile||TopLevel.GetTopLevel(this) is not Window owner)return;
            var dialog=new ScoringComparisonWindow(reviewBridge,(JObject)profile.DeepClone(),(string?)selected["title"]??"群友方案");
            await dialog.ShowDialog(owner);
        };
    }
    private static TextBlock Text(string text,double size)=>new(){Text=text,FontSize=size,TextWrapping=TextWrapping.Wrap};
    private static bool IsOfficial(JObject? row)
        =>row?["is_official"]?.Type==JTokenType.Boolean&&(bool?)row["is_official"]==true;
    private static Border Badge(string text,string foreground,string background)
    {
        var badge=new Border {CornerRadius=new CornerRadius(10),Padding=new Thickness(6,2),Margin=new Thickness(0,0,4,2),VerticalAlignment=VerticalAlignment.Center,Child=PacerPolishTheme.TextBlock(text,12,foreground)};
        PacerPolishTheme.Bind(badge,Border.BackgroundProperty,background);return badge;
    }
    private void RefreshFilterStyles()
    {
        foreach(var (button,kind) in new[]{(filterAll,Filter.All),(filterOfficial,Filter.Official),(filterMine,Filter.Mine)})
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
        filter=value;RefreshFilterStyles();return Reload(0);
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
    private static string Status(string? value)=>value switch {"published"=>"已发布","withdrawn"=>"已下架","blocked"=>"维护者已下架",_=>"状态待确认"};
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
        query.IsEnabled=refresh.IsEnabled=filterAll.IsEnabled=filterOfficial.IsEnabled=filterMine.IsEnabled=publish.IsEnabled=list.IsEnabled=!busy;
        previous.IsEnabled=!busy&&offset>0;next.IsEnabled=!busy&&nextOffset!=null;
        var own=(bool?)selected?["mine"]==true&& (string?)selected?["status"]!="blocked";
        edit.IsVisible=withdraw.IsVisible=own;edit.IsEnabled=withdraw.IsEnabled=!busy&&own;
        download.IsEnabled=apply.IsEnabled=!busy&&selected?["profile"] is JObject;
        compare.IsEnabled=!busy&&reviewBridge!=null&&selected?["profile"] is JObject;
    }
    private async Task<JObject> Request(JObject request)
    {
        var result=await client.Request(request);
        if((bool?)result["ok"]!=true)throw new InvalidOperationException((string?)result["message"]??"交换站操作未完成。");
        return result;
    }
    private async Task Work(Func<Task> work)
    {
        if(busy)return;busy=true;Buttons();
        try{await work();}catch(Exception error){message.Text=error.Message;}
        finally{busy=false;Buttons();}
    }
    private Task Reload(int page)=>Work(async()=>{
        message.Text="正在读取群友方案……";
        // Old rows belong to the previous filter/page until the service replies.
        selected=null;visibleRows=Array.Empty<Row>();list.ItemsSource=visibleRows;list.SelectedIndex=-1;
        title.Text="正在读取方案";details.Text=description.Text="";ShowProfile(null);Buttons();
        var result=await Request(new JObject {["action"]="scoring_list",["query"]=query.Text??"",["mine"]=filter==Filter.Mine,["offset"]=page});
        var serverRows=(result["profiles"] as JArray??new()).OfType<JObject>();
        // Keep the service's visibility/pagination contract; the official tab can
        // only filter records that explicitly identify themselves as official.
        visibleRows=serverRows.Where(item=>filter!=Filter.Official||IsOfficial(item)).Select(item=>new Row(item)).ToArray();
        offset=page;nextOffset=(int?)result["next_offset"];pageLabel.Text=$"第{offset/40+1}页";
        pages.IsVisible=offset>0||nextOffset!=null;
        var entry=readSourceInfo!=null?readSourceInfo().Entry:null;RefreshInUse(entry);
        list.ItemsSource=visibleRows;list.SelectedIndex=visibleRows.Length>0?0:-1;selected=null;
        if(visibleRows.Length>0){await LoadSelected();message.Text=$"本页 {visibleRows.Length} 份方案，选择后可预览和下载。";}
        else{
            title.Text=filter==Filter.Official?"本页暂无明确标记的官方方案":"暂无匹配方案";details.Text=description.Text="";ShowProfile(null);
            message.Text=filter==Filter.Official?"仅显示明确标记的官方方案；当前服务未标记的记录不会被当作官方。":"可以发布第一份方案，或换个关键词查找。";
        }
    });
    private async Task LoadSelected()
    {
        selected=null;details.Text=description.Text="";ShowProfile(null);
        if(list.SelectedItem is not Row row){title.Text="选择一份方案查看详情";return;}
        title.Text=(string?)row.Data["title"];
        var result=await Request(new JObject {["action"]="scoring_get",["id"]=row.Data["id"]});
        selected=result.RequireObj("scheme");
        title.Text=(string?)selected["title"];
        details.Text=$"作者：{selected["author_name"]} · 第{selected["revision"]}版 · {Status((string?)selected["status"])} · 作者使用 {selected["app_version"]}";
        var (baseLabel,baseFamily,_)=PacerUiProvenanceStore.InferBaseline(selected);
        details.Text+=$"\n策略基线：{baseLabel}";
        var curRev=getCurrentRevision?.Invoke();
        if(!string.IsNullOrWhiteSpace(curRev)&&baseFamily!=null&&baseFamily!=PacerPurity.FamilyOf(curRev))
            details.Text+=$"\n⚠ 跨代提示：此方案基于 {baseLabel}，而当前配置采用 {curRev} 策略（不同族调参体系，直接覆盖可能导致平衡异常）。";
        description.Text=(string?)selected["description"];ShowProfile(selected);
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
    private async Task Publish(bool updating)
    {
        if(busy||TopLevel.GetTopLevel(this) is not Window owner)return;
        if(updating&&(bool?)selected?["mine"]!=true){message.Text="请选择自己发布的方案。";return;}
        var existing=updating?(JObject)selected!.DeepClone():null;
        var id=(string?)existing?["id"];
        var draft=draftId==id?publishDraft:null;
        var dialog=new ScoringPublishWindow(currentProfile(),existing,draft,presetLabel());
        var body=await dialog.ShowDialog<JObject?>(owner);if(body==null)return;
        publishDraft=(JObject)body.DeepClone();draftId=id;
        body["action"]="scoring_publish";
        if(getCurrentRevision?.Invoke() is {Length:>0} curRev)body["baseline_revision"]=curRev;
        if(existing!=null){body["id"]=existing["id"];body["expected_revision"]=existing["revision"];}
        Identify(body);
        var succeeded=false;
        await Work(async()=>{
            message.Text="正在发布方案……";var result=await Request(body);succeeded=true;
            pendingBody=pendingRequest=null;publishDraft=null;draftId=null;
            message.Text=(string?)result["message"]??"方案已发布。";
        });
        if(succeeded){query.Text="";filter=Filter.Mine;RefreshFilterStyles();await Reload(0);}
    }
    private void Identify(JObject body)
    {
        var identity=body.ToString(Formatting.None);
        if(pendingBody!=identity){pendingBody=identity;pendingRequest=Guid.NewGuid().ToString("N");}
        body["request_id"]=pendingRequest;
    }
    private async Task Withdraw()
    {
        if(busy||selected==null||(bool?)selected["mine"]!=true||TopLevel.GetTopLevel(this) is not Window owner)return;
        var row=(JObject)selected.DeepClone();
        var confirm=new Window {Title="下架我的方案",Width=460,SizeToContent=SizeToContent.Height,CanResize=false,WindowStartupLocation=WindowStartupLocation.CenterOwner};
        var body=new StackPanel {Margin=new Thickness(22),Spacing=14};
        body.Children.Add(Text($"下架“{row["title"]}”后，群友列表将不再显示。已经下载的文件仍在对方本机保留。",14));
        var buttons=new StackPanel {Orientation=Orientation.Horizontal,Spacing=10};
        var cancel=new Button {Name="ExchangeWithdrawCancel",Content="取消"};var yes=new Button {Name="ExchangeWithdrawConfirm",Content="确认下架"};
        cancel.Click+=(_,_)=>confirm.Close(false);yes.Click+=(_,_)=>confirm.Close(true);buttons.Children.Add(cancel);buttons.Children.Add(yes);body.Children.Add(buttons);confirm.Content=body;
        if(!await confirm.ShowDialog<bool>(owner))return;
        var succeeded=false;
        var request=new JObject {["action"]="scoring_withdraw",["id"]=row["id"],["expected_revision"]=row["revision"]};Identify(request);
        await Work(async()=>{await Request(request);succeeded=true;pendingBody=pendingRequest=null;});
        if(succeeded)await Reload(0);
    }
    private async Task Use()
    {
        if(busy||selected?["profile"] is not JObject profile)return;
        if(!canUse()){message.Text="请先结束本轮，再把方案填入配置；运行中仍可浏览和下载。";return;}
        var copy=(JObject)profile.DeepClone();var label=(string?)selected["title"]??"群友方案";
        var (baseLabel,baseFamily,_)=PacerUiProvenanceStore.InferBaseline(selected);
        var curRev=getCurrentRevision?.Invoke();
        if(!string.IsNullOrWhiteSpace(curRev)&&baseFamily!=null&&baseFamily!=PacerPurity.FamilyOf(curRev))
            label+=$" [⚠ 跨代基线：{baseLabel} vs 当前 {curRev}]";
        var appliedScheme=(JObject)selected.DeepClone();
        await Work(async()=>{if(await use(copy,label)){schemeAppliedCallback?.Invoke(appliedScheme);RefreshSourceBar();message.Text=$"已填入{presetLabel()}，请在底部保存条提交，下一轮开局生效。";}});
    }
    private async Task Download()
    {
        if(busy||selected?["profile"] is not JObject profile||TopLevel.GetTopLevel(this) is not Window owner)return;
        var value=(JObject)profile.DeepClone();var label=(string?)selected["title"]??"群友方案";
        var safe=new string(label.Select(c=>Path.GetInvalidFileNameChars().Contains(c)?'_':c).ToArray());
        await Work(async()=>{
            var file=await owner.StorageProvider.SaveFilePickerAsync(new FilePickerSaveOptions {Title="下载权重方案",SuggestedFileName="MaaUma-权重-"+safe+".json",DefaultExtension="json",FileTypeChoices=new[]{new FilePickerFileType("JSON评分配置"){Patterns=new[]{"*.json"}}}});
            if(file==null)return;
            await using var stream=await file.OpenWriteAsync();stream.SetLength(0);
            await using var writer=new StreamWriter(stream,new UTF8Encoding(false));await writer.WriteAsync(value.ToString(Formatting.Indented));
            message.Text="已下载纯评分配置，可在“自写公式／导入配置”中使用。";
        });
    }
}

internal sealed class ScoringPublishWindow:Window
{
    internal ScoringPublishWindow(JObject current,JObject? existing,JObject? draft,string preset)
    {
        Title=existing==null?"发布当前权重":"编辑我的方案";Width=650;Height=650;MinWidth=500;MinHeight=480;WindowStartupLocation=WindowStartupLocation.CenterOwner;
        var title=new TextBox {Name="ExchangeFormTitle",Text=(string?)(draft?["title"]??existing?["title"]),MaxLength=60,Watermark="例如：黄金船与黄帽开局取舍"};
        var author=new TextBox {Name="ExchangeFormAuthor",Text=(string?)(draft?["author_name"]??existing?["author_name"]),MaxLength=40,Watermark="群友能看到的昵称"};
        var description=new TextBox {Name="ExchangeFormDescription",Text=(string?)(draft?["description"]??existing?["description"]),MaxLength=2000,AcceptsReturn=true,MinHeight=95,TextWrapping=TextWrapping.Wrap,Watermark="建议说明适用角色、卡组、阶段和调整思路"};
        current=(JObject)current.DeepClone();
        var saved=draft.Obj("profile")??existing.Obj("profile");
        var initial=(JObject)(saved??current).DeepClone();
        var replace=new CheckBox {Name="ExchangeFormUseCurrent",Content=$"改用面板当前{preset}的权重",IsVisible=saved!=null,IsChecked=false};
        var summary=new SelectableTextBlock {Name="ExchangeFormSummary",Text=ScoringExchangeView.Summary(initial),TextWrapping=TextWrapping.Wrap};
        var message=new TextBlock {Name="ExchangeFormMessage",TextWrapping=TextWrapping.Wrap};
        JObject Selected()=>replace.IsChecked==true?current:initial;
        replace.IsCheckedChanged+=(_,_)=>summary.Text=ScoringExchangeView.Summary(Selected());
        var content=new StackPanel {Margin=new Thickness(24),Spacing=10};
        content.Children.Add(new TextBlock {Text="发布后，已激活群友能看到名称、昵称、说明及评分配置。请检查下方内容，再确认分享。",TextWrapping=TextWrapping.Wrap});
        foreach(var (caption,control) in new (string,Control)[]{("方案名称",title),("公开昵称",author),("适用范围与说明",description)}){content.Children.Add(new TextBlock {Text=caption});content.Children.Add(control);}
        content.Children.Add(replace);content.Children.Add(summary);content.Children.Add(message);
        var buttons=new StackPanel {Orientation=Orientation.Horizontal,Spacing=10};
        var cancel=new Button {Content="取消",Name="ExchangeFormCancel"};var submit=new Button {Content=existing==null?"确认发布":"保存并发布修改",Name="ExchangeFormSubmit"};
        cancel.Click+=(_,_)=>Close(null);
        submit.Click+=(_,_)=>{
            if(string.IsNullOrWhiteSpace(title.Text)||string.IsNullOrWhiteSpace(author.Text)){message.Text="请填写方案名称和公开昵称。";return;}
            Close(new JObject {["title"]=title.Text.Trim(),["author_name"]=author.Text.Trim(),["description"]=description.Text??"",["profile"]=Selected().DeepClone()});
        };
        buttons.Children.Add(cancel);buttons.Children.Add(submit);content.Children.Add(buttons);
        Content=new ScrollViewer {Content=content,HorizontalScrollBarVisibility=Avalonia.Controls.Primitives.ScrollBarVisibility.Disabled};
    }
}
