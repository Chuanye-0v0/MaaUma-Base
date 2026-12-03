using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Avalonia.Styling;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>Free node canvas over the shared typed graph compiler.</summary>
public sealed partial class UmaWeightGraphEditor : Border
{
    private readonly GraphSurface surface;
    private readonly StackPanel properties = new() { Spacing = 10 };
    private readonly ComboBox outputs = new() { Name = "WeightGraphOutputPort", HorizontalAlignment = HorizontalAlignment.Stretch };
    private readonly ComboBox inputs = new() { Name = "WeightGraphInputPort", HorizontalAlignment = HorizontalAlignment.Stretch };
    private readonly CheckBox enabled = new() { Name = "WeightGraphEnabled", Content = "启用节点方案" };
    private readonly TextBlock status = Note("拖动节点标题移动；从输出端口拖到输入端口，或依次点击两个端口连线。");
    private readonly TextBlock zoom = Note("100%");
    private readonly ComboBox viewMode = Choice("WeightGraphViewMode", new[] { "当前安排", "全部画布" }, 0);
    private readonly CheckBox expandedGroups = new() { Name = "WeightGraphExpandGroups", Content = "展开分项积木", IsChecked = false };
    private readonly ComboBox referencePhase = Choice("WeightGraphReferencePhase", new[] { "初级年前期", "初级年后期", "初级年未分月份", "经典年国内", "经典年远征", "首次凯旋门后", "高级年国内", "高级年远征", "通用阶段" }, 8);
    private readonly ComboBox yearPicker = new() {Name="WeightGraphSectionYear",MinWidth=140,Height=34,MinHeight=0,FontSize=14};
    private readonly ComboBox stagePicker = new() {Name="WeightGraphSectionStage",MinWidth=240,MaxWidth=390,Height=34,MinHeight=0,FontSize=14};
    private readonly ComboBox arrangementPicker = new() {Name="WeightGraphSectionArrangement",MinWidth=240,MaxWidth=390,Height=34,MinHeight=0,FontSize=14};
    private readonly TextBlock sectionSummary = Note("");
    private bool navigating;
    private string? sectionStage,sectionRule;
    private int activeViewMode,activeReferencePhase=8;
    private bool activeExpandedGroups;
    private string[]? pendingFrame;
    private bool framing;
    private RowDefinition? canvasRow;
    private Grid? workArea;
    private record NavigationChoice(string Id,string Label) { public override string ToString()=>Label; }
    private static readonly string[] PhaseKeys = { "junior_early", "junior_late", "junior_unspecified", "classic_domestic", "classic_expedition", "after_first_arc", "senior_domestic", "senior_expedition", "baseline" };
    private string? groupOwner;
    private string? scopeRoot;
    private JObject graph = UmaWeightGraphModel.Empty();
    private JObject? schema;
    private Action<JObject>? readProperties;
    private string? editingNode;
    private bool draftDirty;
    private bool loading;
    private (string Node, string Port)[] outputChoices = Array.Empty<(string, string)>();
    private (string Node, string Port)[] inputChoices = Array.Empty<(string, string)>();
    public event Action? Changed;
    public event Action? DraftChanged;
    public event Action? ScorePreviewRequested;
    public GraphSurface Canvas => surface;

    public UmaWeightGraphEditor()
    {
        Name = "UmaWeightGraphEditor"; MinHeight = 680;
        PacerPolishTheme.Install(this);
        PacerPolishTheme.Bind(this, BackgroundProperty, PacerPolishTheme.Bg);
        PacerPolishTheme.Bind(this, BorderBrushProperty, PacerPolishTheme.Line);
        BorderThickness = new Thickness(1); CornerRadius = new CornerRadius(12);
        // Scope the form palette to the host, including properties rebuilt on selection.
        foreach (var style in new[] { new Style(x => x.OfType<ComboBox>()), new Style(x => x.OfType<TextBox>()), new Style(x => x.OfType<NumericUpDown>()) })
        {
            style.Setters.Add(new Setter(TemplatedControl.ForegroundProperty, new DynamicResourceExtension(PacerPolishTheme.Text)));
            Styles.Add(style);
        }
        foreach (var style in new[] {
            new Style(x => x.OfType<ComboBox>().Not(s => s.Class(":focus")).Not(s => s.Class(":focus-within")).Not(s => s.Class(":pointerover"))),
            new Style(x => x.OfType<TextBox>().Not(s => s.Class(":focus")).Not(s => s.Class(":focus-within")).Not(s => s.Class(":pointerover"))),
            new Style(x => x.OfType<NumericUpDown>().Not(s => s.Class(":focus")).Not(s => s.Class(":focus-within")).Not(s => s.Class(":pointerover"))) })
        {
            style.Setters.Add(new Setter(TemplatedControl.BackgroundProperty, new DynamicResourceExtension(PacerPolishTheme.Panel2)));
            style.Setters.Add(new Setter(TemplatedControl.BorderBrushProperty, new DynamicResourceExtension(PacerPolishTheme.Line)));
            Styles.Add(style);
        }
        Styles.Add(new Style(x => x.OfType<CheckBox>()) { Setters = { new Setter(TemplatedControl.ForegroundProperty, new DynamicResourceExtension(PacerPolishTheme.Text)) } });
        surface = new GraphSurface(() => graph) { Name = "WeightGraphSurface", MinHeight = 480, Focusable = true, ReferencePhase="baseline" };
        surface.SizeChanged+=(_,_)=>{if(pendingFrame!=null&&surface.Bounds.Width>=10&&surface.Bounds.Height>=10)FrameNow(pendingFrame);};
        var body = new Grid { RowDefinitions = new("Auto,Auto,480,Auto"), RowSpacing = 1 };canvasRow=body.RowDefinitions[2];
        var toolbar = new WrapPanel { Margin = new Thickness(12, 10), Orientation = Orientation.Horizontal };
        var title = PacerPolishTheme.TextBlock("节点权重画布", PacerPolishTheme.SectionSize);
        title.FontWeight = FontWeight.SemiBold; title.Margin = new Thickness(0, 0, 18, 0); toolbar.Children.Add(title);
        enabled.Margin = new Thickness(0, 0, 16, 0); toolbar.Children.Add(enabled);
        toolbar.Children.Add(Button("WeightGraphExample", "载入三年六组模板", LoadExample));
        toolbar.Children.Add(Button("WeightGraphBaseWeights", "查看共用基础", FocusBaseWeights));
        toolbar.Children.Add(Button("WeightGraphShowScores", "示例得分对比", () => ScorePreviewRequested?.Invoke()));
        toolbar.Children.Add(Button("WeightGraphFit", "适应当前视图", FrameCurrentView));
        toolbar.Children.Add(Button("WeightGraphActualSize", "100% 看选中", () => surface.FocusActualSize()));
        toolbar.Children.Add(viewMode); expandedGroups.Margin = new Thickness(4, 0, 12, 0); expandedGroups.MinWidth = 140; toolbar.Children.Add(expandedGroups);
        var referenceLabel = Note("系数参考（手动选择）："); referenceLabel.Margin = new Thickness(6, 8, 4, 0); toolbar.Children.Add(referenceLabel); referencePhase.Width = 170; toolbar.Children.Add(referencePhase);
        toolbar.Children.Add(Button("WeightGraphZoomOut", "−", () => surface.ZoomAt(.85, new Point(surface.Bounds.Width / 2, surface.Bounds.Height / 2))));
        toolbar.Children.Add(Button("WeightGraphZoomIn", "＋", () => surface.ZoomAt(1.15, new Point(surface.Bounds.Width / 2, surface.Bounds.Height / 2))));
        zoom.Margin = new Thickness(8, 6); toolbar.Children.Add(zoom); body.Children.Add(toolbar);
        var calendar = BuildCalendarGuide(); Grid.SetRow(calendar, 1); body.Children.Add(calendar);
        var work = new Grid { Name="WeightGraphWorkArea",ColumnDefinitions = new("166,*,354"), Height = 480,MaxHeight=480,ClipToBounds=true };workArea=work;
        Grid.SetRow(work, 2); body.Children.Add(work);
        work.Children.Add(BuildPalette());
        surface.BeforeMutation = Prepare;
        surface.SelectionRequested = Select;
        surface.ConnectionRequested = Connect;
        surface.GraphChanged += () => { RefreshPorts(); Changed?.Invoke(); ShowWarnings(); };
        surface.ViewChanged += () => {zoom.Text = $"{surface.Zoom * 100:0}%";if(!framing)pendingFrame=null;};
        surface.Error += text => status.Text = text;
        surface.GroupRequested = (owner, key) => { if (!Prepare()) return; Select(owner, null); OpenWeightGroup(UmaWeightGraphModel.WeightGroups.First(g => g.Key == key)); };
        Grid.SetColumn(surface, 1); work.Children.Add(surface);
        var side = new StackPanel { Margin = new Thickness(12), Spacing = 12 };
        side.Children.Add(Heading("选中节点 / 连线"));
        side.Children.Add(Note("修改属性后点“应用节点属性”；保存也会检查当前编辑。"));
        side.Children.Add(properties);
        side.Children.Add(new Separator());
        side.Children.Add(Heading("用按钮连接端口"));
        side.Children.Add(Note("输出 → 输入；端口颜色代表数据类型。"));
        side.Children.Add(outputs); side.Children.Add(inputs);
        side.Children.Add(Button("WeightGraphConnectPorts", "创建连线", ConnectChoices, primary: true));
        side.Children.Add(Button("WeightGraphDisconnect", "断开选中连线", DeleteSelection));
        side.Children.Add(Button("WeightGraphDeleteNode", "删除选中节点", DeleteSelection));
        var inspector = new ScrollViewer { Content = side, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled, HorizontalContentAlignment = HorizontalAlignment.Stretch };
        PacerPolishTheme.Bind(inspector, ScrollViewer.BackgroundProperty, PacerPolishTheme.Panel);
        Grid.SetColumn(inspector, 2); work.Children.Add(inspector);
        var footer = new Border { Padding = new Thickness(12, 9), Child = status };
        PacerPolishTheme.Bind(footer, BackgroundProperty, PacerPolishTheme.Panel);
        Grid.SetRow(footer, 3); body.Children.Add(footer);
        Child = body;
        outputs.SelectionChanged += (_, _) => RefreshInputPorts();
        enabled.IsCheckedChanged += (_, _) =>
        {
            if (loading) return;
            if (!Prepare()) { SetEnabled(); return; }
            var candidate = (JObject)graph.DeepClone(); candidate["enabled"] = enabled.IsChecked == true;
            ApplyGraph(candidate, "节点方案启用状态已修改。");
        };
        surface.KeyDown += (_, e) => { if (e.Key is Key.Delete or Key.Back) { DeleteSelection(); e.Handled = true; } };
        viewMode.SelectionChanged += (_, _) => { if(navigating||loading)return;if(!Prepare()){SetNavigation(()=>viewMode.SelectedIndex=activeViewMode);return;}activeViewMode=viewMode.SelectedIndex;RefreshPresentation();FrameCurrentView(); };
        expandedGroups.IsCheckedChanged += (_, _) => { if(navigating||loading)return;if(!Prepare()){SetNavigation(()=>expandedGroups.IsChecked=activeExpandedGroups);return;}activeExpandedGroups=expandedGroups.IsChecked==true;RefreshPresentation();FrameCurrentView(); };
        referencePhase.SelectionChanged += (_, _) => { if(navigating||loading)return;if(!Prepare()){SetNavigation(()=>referencePhase.SelectedIndex=activeReferencePhase);return;}activeReferencePhase=referencePhase.SelectedIndex;surface.ReferencePhase=PhaseKeys[Math.Clamp(activeReferencePhase,0,PhaseKeys.Length-1)];BuildProperties();surface.InvalidateVisual(); };
        yearPicker.SelectionChanged+=(_,_)=> {
            if(navigating||yearPicker.SelectedItem is not NavigationChoice picked)return;
            if(!Prepare()){SyncSectionPickers();return;}
            var year=picked.Id=="other"?(int?)null:int.Parse(picked.Id,CultureInfo.InvariantCulture);
            var stage=UmaWeightCanvasSections.Stages(graph).FirstOrDefault(s=>s.Year==year);
            if(stage!=null)FocusStage(stage.Id);
        };
        stagePicker.SelectionChanged+=(_,_)=> {if(navigating||stagePicker.SelectedItem is not NavigationChoice picked)return;if(!Prepare()){SyncSectionPickers();return;}FocusStage(picked.Id);};
        arrangementPicker.SelectionChanged+=(_,_)=> {if(navigating||arrangementPicker.SelectedItem is not NavigationChoice picked||sectionStage==null)return;if(!Prepare()){SyncSectionPickers();return;}FocusArrangement(sectionStage,picked.Id);};
        Load(null);
    }

    private Control BuildPalette()
    {
        var palette = new StackPanel { Margin = new Thickness(12), Spacing = 10 };
        palette.Children.Add(Heading("节点库"));
        palette.Children.Add(Note("点击添加到画布\n拖动标题自由排版"));
        foreach (var type in new[] { "stage", "condition", "priority", "weights" }.Concat(UmaWeightGraphModel.WeightGroups.Select(g => g.Key)).Concat(new[] { "attributes", "adaptation", "rule" }))
        {
            var captured = type;
            var button = Button("WeightGraphAdd_" + type, TypeLabel(type), () => AddNode(captured));
            button.HorizontalAlignment = HorizontalAlignment.Stretch; button.BorderBrush = UmaWeightTheme.Category(button, type); button.Padding = new Thickness(9, 8); palette.Children.Add(button);
        }
        palette.Children.Add(new Separator());
        palette.Children.Add(Note("实线：阶段 / 安排顺序\n彩线：条件 / 行动 / 倍率\n\n滚轮缩放\n中键或右键拖动画布\n空白处左键也可平移\n\n位置不改变执行次序。\n每回合按连线重新检查，只采用首条成立的安排。"));
        var scroll = new ScrollViewer { Content = palette, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled };
        PacerPolishTheme.Bind(scroll, ScrollViewer.BackgroundProperty, PacerPolishTheme.Panel);
        return scroll;
    }

    public void Configure(JObject? value) { schema = value; surface.ReferenceSchema = value; surface.ComponentNames = value?["components"]?.OfType<JObject>().Where(c => c["key"] != null).ToDictionary(c => (string)c["key"]!, c => (string?)c["label"] ?? (string)c["key"]!) ?? new Dictionary<string, string>(); BuildProperties(); }
    public JObject Read() => UmaWeightGraphModel.Compile(ReadGraph());
    public JObject ReadGraph() { CommitProperties(); return (JObject)graph.DeepClone(); }
    public void FocusNode(string id)
    {
        if(!Prepare() || Node(id) == null)return;
        scopeRoot = null;SetNavigation(()=>viewMode.SelectedIndex=1);activeViewMode=1;RefreshPresentation(); Select(id, null); surface.FocusActualSize();
    }
    /// <summary>Enter from the simple editor without expanding all three years.</summary>
    public void FocusTimelineNode(string? stageId, string? nodeId)
    {
        if(!Prepare())return;
        if(stageId != null && Node(stageId) is JObject stage && (string?)stage["type"] == "stage") {
            var rule=nodeId==null?null:UmaWeightCanvasSections.FindArrangement(graph,stageId,nodeId);
            if(!FocusArrangement(stageId,rule??UmaWeightCanvasSections.Arrangements(graph,stageId).FirstOrDefault()?.Id))return;
            if(nodeId != null && Node(nodeId) != null) {
                if(nodeId==stageId){FocusNode(nodeId);return;}
                if(!UmaWeightCanvasSections.Dependencies(graph,sectionRule??stageId,false).Contains(nodeId)) {FocusWeights(nodeId);return;}
                surface.PinNode(nodeId); Select(nodeId,null);RequestFrame(UmaWeightCanvasSections.Dependencies(graph,sectionRule??stageId,false));
            }
            return;
        }
        if(nodeId != null)FocusNode(nodeId);
    }
    public void Load(JObject? workflow)
    {
        surface.CancelInteraction();
        readProperties = null; draftDirty = false; graph = UmaWeightGraphModel.FromWorkflow(workflow);
        sectionStage=sectionRule=scopeRoot=null;SetNavigation(()=>{viewMode.SelectedIndex=0;expandedGroups.IsChecked=false;});activeViewMode=0;activeExpandedGroups=false;
        SetEnabled(); surface.SelectedNode = (string?)graph["entry"]; surface.SelectedEdge = null;
        surface.SetScope(Nodes().Select(n => (string)n["id"]!));
        BuildProperties(); RefreshPresentation(); surface.InvalidateVisual(); ShowWarnings();
        if (StagesInOrder().FirstOrDefault() is JObject firstStage) FocusStage((string)firstStage["id"]!);else SyncSectionPickers();
    }
    public void LoadExample()
    {
        surface.CancelInteraction();
        graph = UmaWeightGraphModel.GroupedCalendar(); graph["enabled"] = false; readProperties = null; draftDirty = false;
        sectionStage=sectionRule=scopeRoot=null;SetNavigation(()=>{viewMode.SelectedIndex=0;expandedGroups.IsChecked=false;});activeViewMode=0;activeExpandedGroups=false;
        SetEnabled(); surface.SelectedNode = (string?)graph["nodes"]?.OfType<JObject>().FirstOrDefault(n => (string?)n["type"] == "rule")?["id"]; surface.SelectedEdge = null;
        BuildProperties(); RefreshPorts(); FocusYear(1); status.Text = "三年六组模板已载入，默认关闭。全年基础共享，本段可单独覆盖；启用后旧高级权重暂存。"; Changed?.Invoke();
    }
    private Control BuildCalendarGuide()
    {
        var guide=new StackPanel{Spacing=6};
        guide.Children.Add(Note("先选实际时间段，再选一条安排。六组评分默认收起；切换只改变视图，不重排节点。"));
        var picks=new WrapPanel();
        foreach(var pair in new[]{("育成年份",yearPicker),("实际时间段",stagePicker),("具体安排",arrangementPicker)}) {
            var field=new StackPanel{Spacing=3,Margin=new Thickness(0,0,10,5)};field.Children.Add(Note(pair.Item1));field.Children.Add(pair.Item2);picks.Children.Add(field);
        }
        picks.Children.Add(Button("WeightGraphReturnArrangement","回到当前安排",()=>{if(sectionStage!=null)FocusArrangement(sectionStage,sectionRule);}));
        guide.Children.Add(picks);guide.Children.Add(sectionSummary);
        var card=PacerPolishTheme.Card(guide,10);card.Margin=new Thickness(12,0,12,10);return card;
    }
    private void SetNavigation(Action update) {var previous=navigating;navigating=true;try{update();}finally{navigating=previous;}}
    private void SyncSectionPickers()
    {
        var stages=UmaWeightCanvasSections.Stages(graph);var current=stages.FirstOrDefault(s=>s.Id==sectionStage)??stages.FirstOrDefault();
        if(current!=null)sectionStage=current.Id;
        if(sectionStage!=null&&!UmaWeightCanvasSections.Arrangements(graph,sectionStage).Any(r=>r.Id==sectionRule))sectionRule=UmaWeightCanvasSections.Arrangements(graph,sectionStage).FirstOrDefault()?.Id;
        SetNavigation(()=> {
            var years=stages.Select(s=>s.Year).Distinct().OrderBy(y=>y??4).Select(y=>new NavigationChoice(y?.ToString(CultureInfo.InvariantCulture)??"other",y.HasValue?$"第{y}年":"跨年 / 未限定")).ToArray();
            yearPicker.ItemsSource=years;yearPicker.SelectedItem=years.FirstOrDefault(y=>y.Id==(current?.Year?.ToString(CultureInfo.InvariantCulture)??"other"));yearPicker.IsEnabled=years.Length>0;
            var choices=stages.Where(s=>current==null||s.Year==current.Year).Select(s=>new NavigationChoice(s.Id,s.Label+" · "+s.Window)).ToArray();
            stagePicker.ItemsSource=choices;stagePicker.SelectedItem=choices.FirstOrDefault(s=>s.Id==sectionStage);stagePicker.IsEnabled=choices.Length>0;
            var rules=sectionStage==null?Array.Empty<UmaWeightCanvasSections.Arrangement>():UmaWeightCanvasSections.Arrangements(graph,sectionStage);
            var arrangements=rules.Select(r=>new NavigationChoice(r.Id,$"{r.Priority} · {r.Label}")).ToArray();
            arrangementPicker.ItemsSource=arrangements;arrangementPicker.SelectedItem=arrangements.FirstOrDefault(r=>r.Id==sectionRule);arrangementPicker.IsEnabled=arrangements.Length>0;
            var rule=rules.FirstOrDefault(r=>r.Id==sectionRule);
            var shared=rule!=null&&UmaWeightCanvasSections.Dependencies(graph,rule.Id).Any(id=>Edges().Any(e=>(string?)e["from"]==id&&(string?)e["input"]=="base"));
            sectionSummary.Text=current==null?"当前没有实际时间段；现有图保留，可通过全部画布查看。":current.Window+(rule==null?" · 本段尚无安排":" · "+rule.Condition+" · 同阶段采用首条匹配安排")+(shared?" · 共用基础可单独查看":"");
        });
    }
    private void FocusYear(int year)
    {
        if (!Prepare()) return;
        var stages = StagesInOrder().Where(n => StageYear(n) == year).ToArray();
        if (stages.Length == 0) { status.Text = "当前图没有这一年的时间段；可载入三年模板或添加阶段。"; return; }
        FocusStage((string)stages[0]["id"]!); status.Text = $"正在编辑第{year}年；可从实际时间段选择器切换。";
    }
    private static int? StageYear(JObject stage)
    {
        var window = stage.Obj("data").Obj("window");
        if ((string?)window?["phase"] == "pre_debut") return 1;
        return (int?)window?["year"] ?? (int?)(window?["from"] as JObject)?["year"] ?? (int?)(window?["to"] as JObject)?["year"];
    }
    private IEnumerable<JObject> StagesInOrder()
    {
        var seen = new HashSet<string>(); var current = (string?)graph["entry"];
        while (current != null)
        {
            var next = Edges().FirstOrDefault(e => (string?)e["from"] == current && (string?)e["port"] == "next"); var id = (string?)next?["to"];
            if (id == null || !seen.Add(id) || Node(id) is not JObject stage || (string?)stage["type"] != "stage") break;
            yield return stage; current = id;
        }
        foreach (var stage in Nodes().Where(n => (string?)n["type"] == "stage" && !seen.Contains((string)n["id"]!))) yield return stage;
    }
    private void FocusStage(string id)
    {
        FocusArrangement(id,UmaWeightCanvasSections.Arrangements(graph,id).FirstOrDefault()?.Id);
    }
    private bool FocusArrangement(string stageId,string? ruleId)
    {
        if(!Prepare()||!UmaWeightCanvasSections.Stages(graph).Any(s=>s.Id==stageId))return false;
        var rules=UmaWeightCanvasSections.Arrangements(graph,stageId);if(ruleId!=null&&!rules.Any(r=>r.Id==ruleId))return false;
        scopeRoot=sectionStage=stageId;sectionRule=ruleId;
        SetNavigation(()=>viewMode.SelectedIndex=0);activeViewMode=0;
        surface.SetScope(UmaWeightCanvasSections.VisibleNodes(graph,stageId,ruleId));SyncSectionPickers();RefreshPresentation();
        Select(ruleId??stageId,null);
        var framed=ruleId==null?new HashSet<string>{stageId}:UmaWeightCanvasSections.Dependencies(graph,ruleId,false);
        RequestFrame(framed);return true;
    }
    private void RequestFrame(IEnumerable<string> ids)
    {
        pendingFrame=ids.ToArray();if(surface.Bounds.Width<10||surface.Bounds.Height<10)return;
        FrameNow(pendingFrame);
    }
    private void FrameNow(IEnumerable<string> ids)
    {
        framing=true;try{surface.FrameNodes(ids);}finally{framing=false;}
    }
    private void FrameCurrentView()
    {
        var ids=viewMode.SelectedIndex==1?Nodes().Where(n=>surface.IsNodeVisible((string)n["id"]!)).Select(n=>(string)n["id"]!)
            :scopeRoot!=null&&(string?)Node(scopeRoot)?["type"]=="stage"&&sectionRule!=null?UmaWeightCanvasSections.Dependencies(graph,sectionRule,false)
            :scopeRoot!=null?UmaWeightCanvasSections.Dependencies(graph,scopeRoot,false)
            :Nodes().Where(n=>surface.IsNodeVisible((string)n["id"]!)).Select(n=>(string)n["id"]!);
        RequestFrame(ids);
    }
    private void SetEnabled() { loading = true; enabled.IsChecked = (bool?)graph["enabled"] == true; loading = false; }
    private void FocusBaseWeights()
    {
        if (!Prepare()) return;
        var dependencies=sectionRule==null?new HashSet<string>():UmaWeightCanvasSections.Dependencies(graph,sectionRule);
        var currentBase=Edges().FirstOrDefault(e=>(string?)e["input"]=="base"&&dependencies.Contains((string)e["to"]!));
        var node = Node((string?)currentBase?["from"])??Node("base_weights");
        if (node == null) { status.Text = "当前方案尚未设置全年共用基础。可从权重节点的“基础配置”端口连接另一份权重；原方案保持不变。"; return; }
        scopeRoot = (string)node["id"]!;SetNavigation(()=>viewMode.SelectedIndex=0);activeViewMode=0;
        var ids = UmaWeightCanvasSections.Dependencies(graph,scopeRoot);
        surface.SetScope(ids); RefreshPresentation(); Select(scopeRoot, null);RequestFrame(UmaWeightCanvasSections.Dependencies(graph,scopeRoot,false));
    }
    private void RefreshPresentation()
    {
        var workHeight=viewMode.SelectedIndex==1?650:480;
        if(canvasRow!=null)canvasRow.Height=new GridLength(workHeight);
        if(workArea!=null){workArea.Height=workHeight;workArea.MaxHeight=workHeight;}
        surface.MinHeight=workHeight;MinHeight=viewMode.SelectedIndex==1?840:680;
        if (scopeRoot != null && Node(scopeRoot) != null)
        {
            var visible=(string?)Node(scopeRoot)?["type"]=="stage"
                ?UmaWeightCanvasSections.VisibleNodes(graph,scopeRoot,sectionRule)
                :UmaWeightCanvasSections.Dependencies(graph,scopeRoot,false);
            surface.SetScope(visible, true);
        }
        surface.ConfigureView(viewMode.SelectedIndex == 1, expandedGroups.IsChecked == true);
        var reset = false;
        if (surface.SelectedNode != null && !surface.IsNodeVisible(surface.SelectedNode)) { surface.SelectedNode = null; reset = true; }
        if (surface.SelectedEdge != null && !surface.IsEdgeVisible(surface.SelectedEdge)) { surface.SelectedEdge = null; reset = true; }
        if (reset) BuildProperties();
        RefreshPorts(); surface.InvalidateVisual();
    }
    private void FocusWeights(string id)
    {
        if (!Prepare()) return;
        scopeRoot = id;SetNavigation(()=>viewMode.SelectedIndex=0);activeViewMode=0;
        var ids = UmaWeightCanvasSections.Dependencies(graph,id);
        surface.SetScope(ids); RefreshPresentation(); Select(id, null);RequestFrame(UmaWeightCanvasSections.Dependencies(graph,id,false));
    }
    private IEnumerable<JObject> Nodes() => graph["nodes"]?.OfType<JObject>() ?? Enumerable.Empty<JObject>();
    private IEnumerable<JObject> Edges() => graph["edges"]?.OfType<JObject>() ?? Enumerable.Empty<JObject>();
    private JObject? Node(string? id) => Nodes().FirstOrDefault(n => (string?)n["id"] == id);
    private bool Prepare()
    {
        try { CommitProperties(); return true; } catch (Exception error) { status.Text = error.Message; return false; }
    }
    private void CommitProperties()
    {
        if (!draftDirty || readProperties == null || editingNode == null) return;
        var candidate = (JObject)graph.DeepClone(); var node = candidate["nodes"]!.OfType<JObject>().First(n => (string?)n["id"] == editingNode);
        readProperties(node); UmaWeightGraphModel.Compile(candidate); graph = candidate; draftDirty = false; SyncSectionPickers(); surface.InvalidateVisual(); DraftChanged?.Invoke();
    }
    private bool ApplyGraph(JObject candidate, string message)
    {
        try
        {
            UmaWeightGraphModel.Compile(candidate); graph = candidate; draftDirty = false; status.Text = message;
            SetEnabled();SyncSectionPickers(); RefreshPresentation(); surface.InvalidateVisual(); Changed?.Invoke(); return true;
        }
        catch (Exception error) { status.Text = error.Message; return false; }
    }
    private bool Select(string? node, string? edge)
    {
        if (!Prepare()) return false;
        surface.SelectedNode = node; surface.SelectedEdge = edge; BuildProperties(); surface.InvalidateVisual(); return true;
    }
    private void AddNode(string type)
    {
        if (!Prepare()) return;
        if (type == "start") { Select((string?)graph["entry"], null); status.Text = "入口节点已存在，从它的“下一阶段”端口接入阶段。"; return; }
        var point = surface.WorldAt(new Point(surface.Bounds.Width / 2, surface.Bounds.Height / 2));
        var candidate = (JObject)graph.DeepClone(); var node = UmaWeightGraphModel.NewNode(type, Math.Max(0, point.X - 110), Math.Max(0, point.Y - 60));
        if (type == "weights") node["data"] = new JObject { ["training_multipliers"] = new JObject(), ["component_factors"] = new JObject() };
        ((JArray)candidate["nodes"]!).Add(node);
        if (ApplyGraph(candidate, "已添加节点；未连接的节点作为草稿保留。")) { surface.PinNode((string)node["id"]!); RefreshPorts(); Select((string?)node["id"], null); }
    }
    private bool Connect(string from, string port, string to, string input)
    {
        if (!Prepare()) return false;
        var candidate = (JObject)graph.DeepClone(); ((JArray)candidate["edges"]!).Add(UmaWeightGraphModel.NewEdge(from, port, to, input));
        if (!ApplyGraph(candidate, "连线已创建；执行顺序与设置由端口连接决定。")) return false;
        BuildProperties(); return true;
    }
    private void DeleteSelection()
    {
        if (!Prepare()) return;
        surface.CancelInteraction();
        var candidate = (JObject)graph.DeepClone(); var nodes = (JArray)candidate["nodes"]!; var edges = (JArray)candidate["edges"]!;
        if (surface.SelectedEdge != null) edges.OfType<JObject>().FirstOrDefault(e => (string?)e["id"] == surface.SelectedEdge)?.Remove();
        else if (surface.SelectedNode != null)
        {
            if (surface.SelectedNode == (string?)graph["entry"]) { status.Text = "每回合开始是入口，请保留此节点。"; return; }
            foreach (var edge in edges.OfType<JObject>().Where(e => (string?)e["from"] == surface.SelectedNode || (string?)e["to"] == surface.SelectedNode).ToArray()) edge.Remove();
            nodes.OfType<JObject>().FirstOrDefault(n => (string?)n["id"] == surface.SelectedNode)?.Remove();
        }
        else { status.Text = "先选中节点或连线。"; return; }
        if (ApplyGraph(candidate, "已删除选中项，其他节点与连线保留。")) Select(null, null);
    }
    private void RefreshPorts()
    {
        outputChoices = Nodes().Where(n => surface.IsNodeVisible((string)n["id"]!)).SelectMany(n => UmaWeightGraphModel.OutputPorts((string)n["type"]!).Select(p => ((string)n["id"]!, p.Key))).ToArray();
        outputs.ItemsSource = outputChoices.Select(p => $"{(string?)Node(p.Node)?["label"]} · {PortLabel(p.Node, p.Port, true)}").ToArray(); outputs.SelectedIndex = outputChoices.Length > 0 ? 0 : -1;
        RefreshInputPorts();
    }
    private void RefreshInputPorts()
    {
        var selected = outputs.SelectedIndex >= 0 && outputs.SelectedIndex < outputChoices.Length ? outputChoices[outputs.SelectedIndex] : default;
        var source = Node(selected.Node); var type = source == null ? null : UmaWeightGraphModel.OutputPorts((string)source["type"]!).FirstOrDefault(p => p.Key == selected.Port)?.Type;
        inputChoices = Nodes().Where(n => surface.IsNodeVisible((string)n["id"]!)).SelectMany(n => UmaWeightGraphModel.InputPorts((string)n["type"]!).Where(p => p.Type == type && surface.IsInputVisible((string)n["id"]!, p.Key)).Select(p => ((string)n["id"]!, p.Key))).ToArray();
        inputs.ItemsSource = inputChoices.Select(p => $"{(string?)Node(p.Node)?["label"]} · {PortLabel(p.Node, p.Port, false)}").ToArray(); inputs.SelectedIndex = inputChoices.Length > 0 ? 0 : -1;
    }
    private void ConnectChoices()
    {
        if (outputs.SelectedIndex < 0 || inputs.SelectedIndex < 0) { status.Text = "请选择输出端口和相同类型的输入端口。"; return; }
        var source = outputChoices[outputs.SelectedIndex]; var target = inputChoices[inputs.SelectedIndex]; Connect(source.Node, source.Port, target.Node, target.Port);
    }
    private string PortLabel(string nodeId, string key, bool output)
    {
        var node = Node(nodeId); if (node == null) return "端口";
        var ports = output ? UmaWeightGraphModel.OutputPorts((string)node["type"]!) : UmaWeightGraphModel.InputPorts((string)node["type"]!);
        return ports.FirstOrDefault(port => port.Key == key)?.Label ?? "端口";
    }
    private void ShowWarnings()
    {
        try { var warnings = UmaWeightGraphModel.Warnings(graph); status.Text = warnings.Length == 0 ? "端口拖动或点击均可连线；点击连线后可断开。节点位置只影响排版。" : string.Join("；", warnings.Take(2)); }
        catch (Exception error) { status.Text = error.Message; }
    }
}
