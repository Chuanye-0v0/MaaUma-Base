using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Templates;
using Avalonia.Controls.Documents;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;

using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>Native local-material pane beside author websites. No web-to-native API bridge.</summary>
public sealed class UmaParentPlannerView : UserControl
{
    private static readonly (string Key,string Label,string Origin,string Url)[] Sites = [
        ("umadna","umDNA 主页","https://umadna.com","https://umadna.com/"),
        ("umadna","umDNA 技能页","https://umadna.com","https://umadna.com/skill_preview.html"),
        ("614","614 技能筛选","https://614tools.top","https://614tools.top/skillselect/")];
    internal sealed record WorkspaceSections(
        Control TeamView,
        Control MaterialFinderView,
        Control CompatibilityView,
        Control SkillReferenceView,
        Control AuthorToolsView,
        Func<Task> EnsureCatalogLoadedAsync,
        Func<Task> RefreshTeamAccountsAsync);

    private readonly WorkspaceSections sections;
    private readonly Action<string>? navigateSection;
    private Task? catalogLoad;
    private readonly Func<JObject,Task<JObject>> request;
    private readonly Func<string,Control>? fakeBrowserFactory;
    private readonly Func<Task<JArray>>? fakeReadTargets;
    private readonly Dictionary<string,Control> browsers = new(StringComparer.Ordinal);
    private readonly Dictionary<string,string> requestedUrls = new(StringComparer.Ordinal);
    private readonly Grid webStage = new();
    private readonly Grid webPane = new() { RowDefinitions=new("Auto,*"), RowSpacing=8, Margin=new Thickness(0,8,0,0) };
    private readonly Grid localPane = new() { RowDefinitions=new("Auto,*"), RowSpacing=8, Margin=new Thickness(0,8,0,0) };
    private const string TargetColumns = "*,68,68,28";
    private readonly TabControl plannerTabs = new() { Name="ParentPlannerSections",SelectedIndex=0,
        HorizontalContentAlignment=HorizontalAlignment.Stretch,VerticalContentAlignment=VerticalAlignment.Stretch,
        ItemsPanel=new FuncTemplate<Panel?>(()=>new WrapPanel()) };
    private readonly TextBlock webStatus = Label("尚未打开网站",12);
    private readonly TextBlock status = Label("读取本地目标目录…",12);
    private readonly TextBox input = new() { Name="ParentPlannerInput",Watermark="技能或因子名，可用逗号分隔" };
    private readonly ListBox suggestions = new() { Name="ParentPlannerSuggestions",MaxHeight=150,IsVisible=false };
    private readonly StackPanel selectedList = new() { Name="ParentPlannerTargets",Spacing=4 };
    private readonly List<JObject> targets = new();
    private readonly List<JObject> webSelections = new();
    private JObject[] catalog = [];
    private readonly ComboBox scope = new() { Name="ParentPlannerScope",ItemsSource=new[]{"本体＋两亲代","仅本体"},SelectedIndex=0,Width=150 };
    private readonly Button evaluate = new() { Name="ParentPlannerEvaluate", Content="🔍 查找本地匹配素材", HorizontalAlignment=HorizontalAlignment.Stretch, HorizontalContentAlignment=HorizontalAlignment.Center };
    private readonly Button readTargets = new() { Name="ParentPlannerReadWebTargets",Content="读取网页目标",IsEnabled=false };
    private readonly Button openExternal = new() { Content="作者原站 ↗", IsEnabled=false };
    private readonly StackPanel results = new() { Name="ParentPlannerResults",Spacing=8 };
    private string selectedSite="",selectedUrl="";
    private bool busy,loaded;

    public UmaParentPlannerView(Func<JObject,Task<JObject>> request,Func<string,Control>? browserFactory=null,Func<Task<JArray>>? readWebTargets=null)
        : this(request,browserFactory,readWebTargets,null,null) { }

    internal UmaParentPlannerView(Func<JObject,Task<JObject>> request,Action<string> navigateSection,Func<string,Control>? browserFactory=null,Func<Task<JArray>>? readWebTargets=null,Action<string,string>? openEmbeddedToolbox=null)
        : this(request,browserFactory,readWebTargets,navigateSection,openEmbeddedToolbox) { }

    private UmaParentPlannerView(Func<JObject,Task<JObject>> request,Func<string,Control>? browserFactory,Func<Task<JArray>>? readWebTargets,Action<string>? navigateSection,Action<string,string>? openEmbeddedToolbox)
    {
        this.request=request;this.navigateSection=navigateSection;fakeBrowserFactory=browserFactory;fakeReadTargets=readWebTargets;
        PacerPolishTheme.Install(this);
        PacerPolishTheme.Bind(this,BackgroundProperty,PacerPolishTheme.Bg);
        PacerPolishTheme.Bind(this,TextElement.ForegroundProperty,PacerPolishTheme.Text);
        PacerPolishTheme.Primary(evaluate);PacerPolishTheme.Secondary(readTargets);
        var root=new Grid { RowDefinitions=new("Auto,*"),Margin=new Thickness(16),RowSpacing=12 };
        var heading=new StackPanel { Spacing=3 };heading.Children.Add(Label("种马规划",(int)PacerPolishTheme.TitleSize));
        heading.Children.Add(Label("从比赛需求组建团队，再为每名成员匹配种马；也可独立查询素材、相性与技能。",12));root.Children.Add(heading);
        BuildWebPane();
        BuildMaterialFinder();
        var teamView=new TeamPlanningView(request,openEmbeddedToolbox:openEmbeddedToolbox);
        var compatView=new UmaParentCompatibilityView(request,CurrentPlanningGoals,RestorePlanningGoals,openEmbeddedToolbox);
        var skillView=new UmaSkillReferenceView(request,AddMappedSkillTarget);
        sections=new WorkspaceSections(teamView,localPane,compatView,skillView,webPane,
            EnsureCatalogLoadedAsync,teamView.RefreshAccountsIfChangedAsync);
        if(navigateSection==null)
        {
            plannerTabs.ItemsSource=new[] {
                new TabItem {Header="比赛与团队",Content=teamView},
                new TabItem {Header="种马素材",Content=localPane},
                new TabItem {Header="配种与相性",Content=compatView},
                new TabItem {Header="技能查询",Content=skillView},
                new TabItem {Header="作者工具",Content=webPane} };
            plannerTabs.SelectionChanged+=(_,_)=>{if(plannerTabs.SelectedIndex==0)_=teamView.RefreshAccountsIfChangedAsync();};
            Grid.SetRow(plannerTabs,1);root.Children.Add(plannerTabs);Content=root;
        }
        input.TextChanged+=(_,_)=>UpdateSuggestions();input.KeyDown+=(_,e)=> { if(e.Key==Avalonia.Input.Key.Enter){e.Handled=true;ConfirmNames();} };
        evaluate.Click+=async(_,_)=>await Evaluate();Loaded+=async(_,_)=>await EnsureCatalogLoadedAsync();
    }
    internal WorkspaceSections GetWorkspaceSections()=>sections;

    private static TextBlock Heading(string text, int size)
    {
        var heading = Label(text, size);
        heading.FontWeight = FontWeight.SemiBold;
        return heading;
    }

    private void BuildMaterialFinder()
    {
        PacerPolishTheme.Install(localPane);
        localPane.Children.Add(Card(new StackPanel { Spacing=3, Children={
            Heading("按目标因子找素材",18),
            Label("输入你想继承的技能或红/白因子并设最低星数与优先级，从本地种马库挑出最匹配的成品，顺便给出缺失技能补种来源。",12)
        }}));

        var add = new Button { Name="ParentPlannerConfirm", Content="加入目标" };
        PacerPolishTheme.Secondary(add);
        add.Click += (_,_) => ConfirmNames();
        var search = new Grid { ColumnDefinitions=new("*,Auto"), ColumnSpacing=6, Children={input,add} };
        Grid.SetColumn(add,1);
        suggestions.ItemTemplate=new FuncDataTemplate<JObject>((row,_)=>Label((bool?)row?["raw"]==true?(Text(row,"web_id").Length>0?"未映射网页ID "+Text(row,"web_id")+" · ":"")+"按原文匹配："+Text(row,"name"):Display(row)+" · "+(Text(row,"kind")=="skill"?"技能":"因子"),13));
        suggestions.SelectionChanged+=(_,_)=> { if(suggestions.SelectedItem is not JObject row)return;AddTarget(row);var pending=Tokens(input.Text);input.Text=string.Join("，",pending.Skip(1));UpdateSuggestions(); };

        var scopeRow = new StackPanel { Orientation=Orientation.Horizontal, Spacing=8, Children={Label("查找范围",12),scope} };
        var columns = new Grid { ColumnDefinitions=new(TargetColumns), ColumnSpacing=4 };
        foreach (var caption in new[] { "目标技能 / 因子","最低星","优先级" })
        {
            var label = PacerPolishTheme.TextBlock(caption,12,PacerPolishTheme.Mute);
            Grid.SetColumn(label,columns.Children.Count);
            columns.Children.Add(label);
        }
        var targetTable = new StackPanel { Spacing=4, Children={columns,selectedList} };
        var editor = new StackPanel { Spacing=8, Children={
            Heading("目标清单",16), search, suggestions, scopeRow,
            new ScrollViewer { Content=targetTable, MaxHeight=220, HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled },
            evaluate, status
        }};
        status.MaxLines=1;
        status.TextTrimming=TextTrimming.CharacterEllipsis;
        status.Bind(ToolTip.TipProperty,status.GetObservable(TextBlock.TextProperty));
        var master = Card(new ScrollViewer { Content=editor, HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled });
        master.VerticalAlignment=VerticalAlignment.Top;

        var resultScroll = new ScrollViewer { Name="ParentPlannerResultScroll", Content=results, HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled };
        var resultPanel = new Grid { RowDefinitions=new("Auto,*"), RowSpacing=8, Children={Heading("匹配结果",16),resultScroll} };
        Grid.SetRow(resultScroll,1);
        results.Children.Add(Label("加入目标并查找后，这里显示匹配的成品与补种来源。",12));
        var detail = Card(resultPanel);
        var body = new Grid { ColumnDefinitions=new("390,*"), ColumnSpacing=10, Children={master,detail} };
        Grid.SetColumn(detail,1);
        var viewport = new ScrollViewer { Content=body, HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,
            VerticalScrollBarVisibility=ScrollBarVisibility.Disabled, VerticalContentAlignment=VerticalAlignment.Stretch };
        Grid.SetRow(viewport,1);
        localPane.Children.Add(viewport);
        localPane.SizeChanged += (_,e) =>
        {
            bool stacked = e.NewSize.Width < 840;
            if (stacked == (body.ColumnDefinitions.Count == 1)) return;
            body.ColumnDefinitions = new(stacked ? "*" : "390,*");
            body.RowDefinitions = new(stacked ? "Auto,Auto" : "*");
            body.RowSpacing = stacked ? 8 : 0;
            Grid.SetColumn(detail,stacked ? 0 : 1);
            Grid.SetRow(detail,stacked ? 1 : 0);
            viewport.VerticalScrollBarVisibility = stacked ? ScrollBarVisibility.Auto : ScrollBarVisibility.Disabled;
        };
    }

    private void BuildWebPane()
    {
        PacerPolishTheme.Install(webPane);
        var sites = new WrapPanel();
        Button ActionButton(string caption, Action action)
        {
            var button = new Button { Content=caption, Margin=new Thickness(0,0,6,2) };
            PacerPolishTheme.Secondary(button);
            button.Click += (_,_) => action();
            return button;
        }
        foreach (var site in Sites)
            sites.Children.Add(ActionButton(site.Label,() => OpenSite(site.Key,site.Url)));
        PacerPolishTheme.Secondary(openExternal);
        openExternal.Click += (_,_) => Process.Start(new ProcessStartInfo(selectedUrl){UseShellExecute=true});
        openExternal.Margin=new Thickness(0,0,6,0);
        var openMali = ActionButton("吗哩吗哩种马库（登录/一键入池）",() =>
            MaliSeedSearchBridge.OpenOrActivate(TopLevel.GetTopLevel(webPane) as Window,request,CurrentPlanningGoals,null));
        openMali.Name="ParentPlannerOpenMaliTool";
        sites.Children.Add(openMali);
        ToolTip.SetTip(readTargets,"读取 umDNA 主页已选技能，回到目标清单确认。其他页面可复制名称添加。");
        readTargets.Click+=async(_,_)=>await ReadWebTargets();
        webStatus.Margin=new Thickness(10,0,0,0);
        var actions = new WrapPanel { Children={openExternal,readTargets,webStatus} };
        var toolbar = new StackPanel { Spacing=5, Children={
            Heading("外部辅助网站（仅点击时联网）",18),
            Label("本地种马库与个人配置不会自动传给任何外部网站；在下方打开站点后，可复制技能名回「按因子找素材」使用。",12),
            sites, actions
        }};
        webPane.Children.Add(Card(toolbar));
        var prompt = Label("选择 umDNA 或 614 站点，在此浏览。",14);
        prompt.HorizontalAlignment=HorizontalAlignment.Center;
        prompt.VerticalAlignment=VerticalAlignment.Center;
        webStage.Children.Add(prompt);
        var frame = PacerPolishTheme.Card(webStage,4);
        Grid.SetRow(frame,1);
        webPane.Children.Add(frame);
    }

    private async Task EnsureCatalogLoadedAsync()
    {
        if(loaded)return;
        await (catalogLoad??=LoadCatalog());
        if(!loaded)catalogLoad=null;
    }

    private void NavigateMaterials()
    {
        if(navigateSection!=null)navigateSection("materials");
        else plannerTabs.SelectedIndex=1;
    }

    private JObject CurrentPlanningGoals()=>new() {
        ["targets"]=new JArray(targets.Where(t=>Text(t,"target_id").Length>0).Select(t=>new JObject {
            ["target_id"]=t["target_id"]?.DeepClone(),["min_stars"]=t["min_stars"]?.DeepClone(),["priority"]=t["priority"]?.DeepClone()})),
        ["raw_targets"]=new JArray(targets.Where(t=>Text(t,"target_id").Length==0).Select(t=>new JObject {
            ["name"]=t["name"]?.DeepClone(),["min_stars"]=t["min_stars"]?.DeepClone(),["priority"]=t["priority"]?.DeepClone()})) };
    private void RestorePlanningGoals(JObject saved)
    {
        targets.Clear();input.Text="";results.Children.Clear();
        foreach(var row in (saved["targets"] as JArray??new()).OfType<JObject>()) {
            var id=Text(row,"target_id");if(id.Length==0)continue;
            var source=catalog.FirstOrDefault(item=>Text(item,"target_id")==id);
            var restored=source==null?new JObject{["target_id"]=id,["name"]="未收录目标 · "+id}:(JObject)source.DeepClone();
            restored["min_stars"]=row["min_stars"]?.DeepClone()??1;restored["priority"]=row["priority"]?.DeepClone()??3;targets.Add(restored);
        }
        foreach(var row in (saved["raw_targets"] as JArray??new()).OfType<JObject>()) {
            var restored=(JObject)row.DeepClone();restored["raw"]=true;restored["min_stars"]??=1;restored["priority"]??=3;targets.Add(restored);
        }
        RenderTargets();UpdateSuggestions();status.Text=$"已恢复方案的 {targets.Count} 个目标；素材结果需要重新计算。";
    }
    private bool AddMappedSkillTarget(string targetId)
    {
        var match=catalog.SingleOrDefault(row=>Text(row,"target_id")==targetId);
        NavigateMaterials();
        if(match==null){status.Text="该技能暂未对应本地规划目录，请先核对目录或手动选择目标。";return false;}
        AddTarget(match);status.Text="已加入目标清单；可继续设置最低星数和优先级。";return true;
    }
    private static string Text(JObject? row,string key)=>row?[key]?.Type==JTokenType.String?(string?)row[key]??"":"";
    private static string Display(JObject? row)=>Text(row,"display_name").Length>0?Text(row,"display_name"):Text(row,"name");
    private static TextBlock Label(string text,int size=13)=>PacerPolishTheme.TextBlock(text,size,size<13?PacerPolishTheme.Sub:PacerPolishTheme.Text);
    private static string[] Tokens(string? text)=>(text??"").Split([',','，','\n','\r'],StringSplitOptions.RemoveEmptyEntries).Select(s=>s.Trim()).Where(s=>s.Length>0).ToArray();
    private static string Normal(string text)=>new(text.Normalize(NormalizationForm.FormKC).Where(c=>!char.IsWhiteSpace(c)&&!char.IsPunctuation(c)).Select(char.ToLowerInvariant).ToArray());
    private static IEnumerable<string> Names(JObject row)=>new[]{Text(row,"name")}.Concat((row["aliases"] as JArray??new()).Values<string>().OfType<string>());
    private void Lock(bool value){busy=value;input.IsEnabled=scope.IsEnabled=evaluate.IsEnabled=selectedList.IsEnabled=suggestions.IsEnabled=!value;}
    public async Task LoadCatalog()
    {
        Lock(true);try { var response=await request(new JObject { ["action"]="parent_planner_catalog" });catalog=(response["targets"] as JArray??new()).OfType<JObject>().Where(x=>Text(x,"target_id").Length>0).ToArray();loaded=true;status.Text="填写目标后确认候选，再查找素材。";UpdateSuggestions(); }
        catch(InvalidOperationException e){status.Text=e.Message;}catch{status.Text="目标目录暂未读取成功，请稍后重试。";}finally{Lock(false);}
    }
    private void UpdateSuggestions()
    {
        suggestions.SelectedItem=null;var token=Tokens(input.Text).FirstOrDefault();
        if(token==null){suggestions.ItemsSource=Array.Empty<JObject>();suggestions.IsVisible=false;return;}
        var imported=webSelections.Where(x=>Text(x,"name")==token).ToArray();
        var ids=imported.Select(x=>"skill:"+Text(x,"id")).ToHashSet(StringComparer.Ordinal);
        var normal=Normal(token);var choices=catalog.Where(x=>ids.Contains(Text(x,"target_id"))).Concat(catalog.Where(x=>Names(x).Any(name=>Normal(name).Contains(normal,StringComparison.Ordinal))))
            .GroupBy(x=>Text(x,"target_id")).Select(x=>x.First()).Take(15).ToList();
        var unrecognized=imported.FirstOrDefault(x=>!catalog.Any(c=>Text(c,"target_id")=="skill:"+Text(x,"id")));
        choices.Add(new JObject { ["name"]=token,["raw"]=true,["web_id"]=unrecognized?["id"] });suggestions.ItemsSource=choices;suggestions.IsVisible=true;
    }
    public void ConfirmNames()
    {
        var pending=new List<string>();foreach(var token in Tokens(input.Text)) {
            var imported=webSelections.Where(x=>Text(x,"name")==token).ToArray();
            var matches=imported.Length>0?catalog.Where(x=>imported.Any(w=>Text(x,"target_id")=="skill:"+Text(w,"id"))).ToArray():catalog.Where(x=>Names(x).Any(name=>Normal(name)==Normal(token))).ToArray();
            if(matches.Length==1)AddTarget(matches[0]);else pending.Add(token);
        }
        input.Text=string.Join("，",pending);UpdateSuggestions();if(pending.Count>0)status.Text="还有名称需要选择目录候选，或明确按原文匹配。";
    }
    private void AddTarget(JObject value)
    {
        var id=Text(value,"target_id");var name=Text(value,"name");if(targets.Any(x=>id.Length>0?Text(x,"target_id")==id:Text(x,"target_id").Length==0&&Text(x,"name")==name))return;
        var target=(JObject)value.DeepClone();target["min_stars"]=1;target["priority"]=3;targets.Add(target);RenderTargets();
    }
    private void RenderTargets()
    {
        selectedList.Children.Clear();foreach(var target in targets.ToArray()) {
            var row=new Grid { ColumnDefinitions=new(TargetColumns),ColumnSpacing=4 };
            var name=Label((bool?)target["raw"]==true?"原文 · "+Text(target,"name"):Display(target),12);name.VerticalAlignment=VerticalAlignment.Center;row.Children.Add(name);
            var stars=new NumericUpDown { Value=(int)target["min_stars"]!,Minimum=1,Maximum=9,Increment=1,FormatString="0",Name="ParentPlannerStars" };ToolTip.SetTip(stars,"目标最低星数");stars.ValueChanged+=(_,_)=>target["min_stars"]=(int)(stars.Value??1);Grid.SetColumn(stars,1);row.Children.Add(stars);
            var priority=new NumericUpDown { Value=(int)target["priority"]!,Minimum=1,Maximum=5,Increment=1,FormatString="0",Name="ParentPlannerPriority" };ToolTip.SetTip(priority,"目标优先级：1低，5高");priority.ValueChanged+=(_,_)=>target["priority"]=(int)(priority.Value??3);Grid.SetColumn(priority,2);row.Children.Add(priority);
            var remove=new Button { Content="×" };PacerPolishTheme.Secondary(remove);remove.MinWidth=0;remove.Padding=new Thickness(3,2);ToolTip.SetTip(remove,"移除此目标");remove.Click+=(_,_)=>{targets.Remove(target);RenderTargets();};Grid.SetColumn(remove,3);row.Children.Add(remove);selectedList.Children.Add(row);
        }
    }
    public async Task Evaluate()
    {
        if(busy)return;if(targets.Count==0){status.Text="请先确认至少一个目标。";return;}if(Tokens(input.Text).Length>0){status.Text="还有名称未确认，请选择候选或清空输入。";return;}
        var command=new JObject { ["action"]="parent_planner_evaluate",["scope"]=scope.SelectedIndex==1?"self":"pedigree",
            ["targets"]=new JArray(targets.Where(t=>Text(t,"target_id").Length>0).Select(t=>new JObject { ["target_id"]=t["target_id"],["min_stars"]=t["min_stars"],["priority"]=t["priority"] })),
            ["raw_targets"]=new JArray(targets.Where(t=>Text(t,"target_id").Length==0).Select(t=>new JObject { ["name"]=t["name"],["min_stars"]=t["min_stars"],["priority"]=t["priority"] })) };
        Lock(true);try { RenderResults(await request(command));status.Text="已按当前目标读取本地素材。"; }
        catch(InvalidOperationException e){status.Text=e.Message;}catch{status.Text="本地素材暂未读取成功，请重试。";}finally{Lock(false);}
    }
    private static Border Pill(string caption, string background, string foreground)
    {
        var pill = new Border { CornerRadius=new CornerRadius(12), Padding=new Thickness(8,2),
            VerticalAlignment=VerticalAlignment.Center, Child=PacerPolishTheme.TextBlock(caption,12,foreground) };
        PacerPolishTheme.Bind(pill,Border.BackgroundProperty,background);
        return pill;
    }

    private static string[] ResultNames(JObject material, string key) =>
        (material[key] as JArray ?? new()).Select(x => x is JObject item ? Text(item,"name") : x.ToString())
            .Where(name => name.Length > 0).ToArray();

    private static void AddResultLine(StackPanel panel, string caption, string background, string foreground, string[] names)
    {
        if (names.Length == 0) return;
        var values = Label(string.Join("、",names),13);
        Grid.SetColumn(values,1);
        panel.Children.Add(new Grid { ColumnDefinitions=new("Auto,*"), ColumnSpacing=8, Children={Pill(caption,background,foreground),values} });
    }

    private void RenderResults(JObject response)
    {
        results.Children.Clear();
        var message = Text(response,"message");
        if (message.Length > 0) results.Children.Add(Label(message,12));
        var missing = (response["missing_targets"] as JArray ?? new()).OfType<JObject>().ToArray();
        if (missing.Length > 0)
        {
            var lines = new StackPanel { Spacing=6, Children={Heading("待补目标",15)} };
            foreach (var row in missing)
            {
                lines.Children.Add(Label(string.Join(" · ",new[]{Text(row,"name"),Text(row,"message")}.Where(x=>x.Length>0)),13));
                if (row["sources"] is JObject sources) lines.Children.Add(SourceReferences(sources));
            }
            results.Children.Add(Card(lines));
        }

        var materials = (response["materials"] as JArray ?? new()).OfType<JObject>().ToArray();
        results.Children.Add(Heading($"本地素材 · {materials.Length} 匹",15));
        foreach (var row in materials)
        {
            var header = new Grid { ColumnDefinitions=new("*,Auto"), ColumnSpacing=6, Children={Heading(Text(row,"title"),15)} };
            var readiness = Text(row,"completeness") switch
            {
                "complete" => "已读全", "partial" => "因子未读全", "insufficient_data" => "资料不足", var other => other
            };
            if (readiness.Length > 0)
            {
                var badge = Pill(readiness,PacerPolishTheme.Panel2,PacerPolishTheme.Sub);
                Grid.SetColumn(badge,1);
                header.Children.Add(badge);
            }
            var lines = new StackPanel { Spacing=6, Children={header} };
            var unknown = ResultNames(row,"uncertain_targets");
            var missingNames = ResultNames(row,"missing_targets").Except(unknown,StringComparer.Ordinal).ToArray();
            AddResultLine(lines,"可用",PacerPolishTheme.OkSoft,PacerPolishTheme.Ok,ResultNames(row,"matched_targets"));
            AddResultLine(lines,"待补",PacerPolishTheme.WarnSoft,PacerPolishTheme.Warn,missingNames);
            AddResultLine(lines,"未确认",PacerPolishTheme.Panel2,PacerPolishTheme.Sub,unknown);
            var explanation = row["rank_explanation"];
            if (explanation != null)
                ToolTip.SetTip(lines,explanation.Type==JTokenType.Array ? string.Join("\n",explanation.Select(x=>x.ToString())) : explanation.ToString());
            results.Children.Add(Card(lines));
        }
        if (materials.Length == 0) results.Children.Add(Label("当前范围内没有素材，可在种马库核对成品记录。",12));
    }
    private static Control SourceReferences(JObject sources)
    {
        var cards=(sources["support_cards"] as JArray??new()).OfType<JObject>().ToArray();
        var trainees=(sources["trainees"] as JArray??new()).OfType<JObject>().ToArray();
        var expander=new Expander{Header=$"补种来源参考 · 马娘 {trainees.Length} / 支援卡 {cards.Length}",IsExpanded=false};
        expander.PropertyChanged+=(_,e)=>{
            if(e.Property!=Expander.IsExpandedProperty||!expander.IsExpanded||expander.Content!=null)return;
            var body=new StackPanel{Spacing=5};body.Children.Add(Label("静态来源，持卡与事件条件请核对。",12));
            var skills=(sources["skills"] as JArray??new()).OfType<JObject>().Select(x=>Text(x,"name")).Where(x=>x.Length>0).ToArray();
            if(skills.Length>0)body.Children.Add(Label("对应技能："+string.Join("、",skills),12));
            body.Children.Add(Label("补种马娘",14));
            if(trainees.Length==0)body.Children.Add(Label("暂未整理对应马娘来源。",12));
            foreach(var row in trainees){var rank=(int?)row["awakening_rank"];body.Children.Add(Label(Text(row,"name")+(Text(row,"outfit").Length>0?" · "+Text(row,"outfit"):"")+(rank>0?$" · 觉醒 {rank}":""),12));}
            body.Children.Add(Label("支援卡",14));
            if(cards.Length==0)body.Children.Add(Label("暂未整理对应支援卡来源。",12));
            foreach(var row in cards){var title=string.Join(" · ",new[]{Text(row,"rarity"),Text(row,"name"),Text(row,"type")}.Where(x=>x.Length>0));body.Children.Add(Label(title,12));
                foreach(var key in new[]{"methods","event_notes"}){var notes=(row[key] as JArray??new()).Select(x=>x.ToString()).Where(x=>x.Length>0).ToArray();if(notes.Length>0)body.Children.Add(Label(string.Join("；",notes),11));}}
            foreach(var note in (sources["source_notes"] as JArray??new()).Select(x=>x.ToString()))body.Children.Add(Label(note,11));
            expander.Content=new ScrollViewer{Content=body,MaxHeight=270,HorizontalScrollBarVisibility=Avalonia.Controls.Primitives.ScrollBarVisibility.Disabled};
        };
        return expander;
    }
    private static Border Card(Control content)=>PacerPolishTheme.Card(content,12);
    public void OpenSite(string key,string url)
    {
        var site=Sites.FirstOrDefault(x=>x.Key==key&&x.Url==url);if(site.Key==null)throw new InvalidOperationException("不支持这个规划器地址。");
        if(!browsers.TryGetValue(key,out var control)) { if(browsers.Count==0)webStage.Children.Clear();
            if(fakeBrowserFactory!=null)control=fakeBrowserFactory(key);else { var host=new UmaParentPlannerBrowser(site.Origin,Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"MaaUma","web-tools","parent-planner-"+key));host.StatusChanged+=text=>{if(selectedSite==key){webStatus.Text=text+(!CanReadTargets(host.CurrentUrl)?" · 可复制目标名称后手动添加":"");readTargets.IsEnabled=CanReadTargets(host.CurrentUrl);}};control=host; }
            browsers[key]=control;webStage.Children.Add(control);
        }
        foreach(var pair in browsers)pair.Value.IsVisible=pair.Key==key;selectedSite=key;selectedUrl=url;openExternal.IsEnabled=true;readTargets.IsEnabled=key=="umadna"&&CanReadTargets(url);
        webStatus.Text=key=="umadna"?"umDNA 作者原站 · umadna.com · 仅网页联网，不传本地库":"614 作者原站 · 614tools.top · 仅网页联网，不传本地库";
        if(!requestedUrls.TryGetValue(key,out var requested)||requested!=url){if(control is UmaParentPlannerBrowser browser)browser.Navigate(url);requestedUrls[key]=url;}if(navigateSection!=null)navigateSection("author_tools");else plannerTabs.SelectedIndex=4;
    }
    public async Task ReadWebTargets()
    {
        if(selectedSite!="umadna")return;
        try { JArray rows;if(fakeReadTargets!=null)rows=await fakeReadTargets();else if(browsers.TryGetValue("umadna",out var control)&&control is UmaParentPlannerBrowser browser){
                if(!CanReadTargets(browser.CurrentUrl))throw new InvalidOperationException("读取目标目前支持umDNA主页；攻略页和614可复制名称后手动添加。");
                rows=await browser.EvaluateReadOnlyTargetsAsync(UmadnaReadTargetsScript);
            }else return;
            webSelections.Clear();webSelections.AddRange(rows.OfType<JObject>().Where(x=>Text(x,"id").Length>0&&Text(x,"id").All(char.IsDigit)&&Text(x,"name").Length>0).Select(x=>(JObject)x.DeepClone()));
            var names=webSelections.Select(x=>Text(x,"name")).Distinct().ToArray();if(names.Length==0){status.Text="未读到可导入的目标。可以直接在本地规划搜索技能或因子，也可复制网页名称添加。";NavigateMaterials();return;}
            await EnsureCatalogLoadedAsync();
            input.Text=string.Join("，",names);UpdateSuggestions();var unmapped=webSelections.Count(x=>!catalog.Any(c=>Text(c,"target_id")=="skill:"+Text(x,"id")));status.Text=$"读取 {names.Length} 个网页目标"+(unmapped>0?$"，{unmapped} 个ID未映射":"")+"；请确认候选后查找本地素材。";NavigateMaterials();
        }catch(InvalidOperationException e){webStatus.Text=status.Text=e.Message;NavigateMaterials();}catch{webStatus.Text=status.Text="网页目标暂未读取成功，可手动复制名称到本地目标清单。";NavigateMaterials();}
    }
    internal static bool CanReadTargets(string? url)=>Uri.TryCreate(url,UriKind.Absolute,out var uri)
        &&UmaParentPlannerBrowser.IsAllowedUrl(new Uri("https://umadna.com/"),url)&&uri.AbsolutePath=="/";
    // Verified homepage selected-target container; read only, no storage/API or DOM writes.
    internal const string UmadnaReadTargetsScript="(() => { const root = document.querySelector('#ppTargets'); if (!root) return {unsupported: 'target_selector_missing'}; return Array.from(root.querySelectorAll(':scope > .pp-chip[data-t]')).map(el => ({id: el.getAttribute('data-t') || '', name: (el.querySelector('span')?.textContent || '').trim()})).filter(x => /^[0-9]+$/.test(x.id) && x.name.length > 0); })()";
}
