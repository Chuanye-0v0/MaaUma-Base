using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Diagnostics;
using System.Globalization;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Templates;
using Avalonia.Layout;
using Avalonia.Media;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;
using T = UmaCutPanel.PacerPolishTheme;

namespace UmaCutPanel;

internal sealed partial class ReviewExportView : UserControl
{
    private readonly IUmaPacerBridge bridge;
    private readonly bool continuationEnabled;
    private readonly Func<JObject>? decisionPreferences;
    private Func<JObject[]>? weightFiles;
    private readonly string packageRoot;
    private readonly Dictionary<string,UmaTraineeChoice> trainees;
    private readonly ListBox records = new() { Name="ReviewRuns", HorizontalAlignment=HorizontalAlignment.Stretch };
    private readonly ComboBox scope = new() { Name="ReviewScope", Width=119, ItemsSource=new[]{"最近10局","今天","全部记录"},SelectedIndex=0 };
    private readonly TextBox query = new() { Name="ReviewSearch", Watermark="搜索角色、剧本、日期或编号" };
    private readonly TextBlock count = T.TextBlock("",12,T.Sub);
    private readonly Button refresh = new() { Name="RefreshReviews",Content="刷新记录" };
    private readonly Button export = new() { Name="ExportReview",Content="导出选中局",IsEnabled=false };
    private readonly Button open = new() { Name="OpenReviewFolder",Content="打开导出目录",IsEnabled=false };
    private readonly Button compare = new() {Name="CompareReviewPreferences",Content="权重试算…",IsEnabled=false};
    private readonly Button assessment = new() { Name="OpenContinuationAssessment",Content="查看续养评估（预览）",IsEnabled=false };
    private readonly TextBlock status = T.TextBlock("",13,T.Sub);
    private readonly TextBox output = new() {Name="ReviewOutput",IsReadOnly=true,Watermark="导出文件位置",IsVisible=false};
    private readonly Grid workspace=new() {Name="ReviewWorkspace",ColumnDefinitions=new("300,*"),ColumnSpacing=14};
    private readonly ContentControl detail=new() {Name="ReviewDetail",HorizontalContentAlignment=HorizontalAlignment.Stretch,
        VerticalContentAlignment=VerticalAlignment.Stretch};
    private readonly Button back=new() {Name="ReviewBack",Content="‹ 所有记录",IsVisible=false};
    private readonly StackPanel tools=new() {Spacing=8};
    private ReviewRun[] allRecords=[];
    private CareerReviewData? current;
    private bool busy, filtering, narrow, showList, feedbackVisible, bridgeFailed;
    private int generation, page;
    private string? exported, assessmentPath;

    internal void BindWeightFiles(Func<JObject[]> read)
    {
        weightFiles=read;
        SetTools();
    }

    public ReviewExportView(IUmaPacerBridge bridge,IReadOnlyList<UmaTraineeChoice>? choices=null,
        ICutServiceClient? service=null,string? packageRoot=null,bool continuationEnabled=true,Func<JObject>? decisionPreferences=null)
    {
        this.bridge=bridge;
        if(service!=null && !StrategyPackCatalog.IsSessionLaunch)
            sendReview=request=>service.Feedback(request);
        this.packageRoot=Path.GetFullPath(packageRoot??Path.Combine(AppContext.BaseDirectory,"pacer"));
        this.continuationEnabled=continuationEnabled;
        this.decisionPreferences=decisionPreferences;
        trainees=(choices??[]).GroupBy(c=>c.CardId).ToDictionary(g=>g.Key,g=>g.First());
        T.Install(this);
        T.Bind(this,BackgroundProperty,T.Bg);
        count.Name="ReviewCount";
        status.Name="ReviewStatus";
        T.Primary(export);
        foreach(var button in new[]{refresh,open,assessment,compare,back})T.Secondary(button);
        var body=new Grid {RowDefinitions=new("Auto,*"),RowSpacing=14,Margin=new Thickness(18,14)};
        var heading=new DockPanel {LastChildFill=true};
        var actions=new StackPanel{Spacing=8,Orientation=Orientation.Horizontal};
        DockPanel.SetDock(actions,Dock.Right);
        actions.Children.Add(refresh);
        heading.Children.Add(actions);
        back.Margin=new Thickness(0,0,12,0);
        DockPanel.SetDock(back,Dock.Left);heading.Children.Add(back);
        heading.Children.Add(Heading("复盘与反馈",24));
        body.Children.Add(heading);
        var recordsTitle=new DockPanel{LastChildFill=true};
        DockPanel.SetDock(scope,Dock.Right);
        recordsTitle.Children.Add(scope);
        recordsTitle.Children.Add(Heading("育成记录",17));
        var browser=new Grid{RowDefinitions=new("Auto,Auto,*,Auto"),RowSpacing=10};
        browser.Children.Add(recordsTitle);
        Grid.SetRow(query,1);browser.Children.Add(query);
        records.ItemTemplate=new FuncDataTemplate<ReviewRun>((run,_)=>RecordRow(run));
        records.Background=Brushes.Transparent;
        records.BorderThickness=new Thickness(0);
        records.Padding=new Thickness(0);
        ScrollViewer.SetHorizontalScrollBarVisibility(records,Avalonia.Controls.Primitives.ScrollBarVisibility.Disabled);
        Grid.SetRow(records,2);browser.Children.Add(records);
        Grid.SetRow(count,3);browser.Children.Add(count);
        var listCard=T.Card(browser,12);
        listCard.Name="ReviewBrowser";
        workspace.Children.Add(listCard);
        Grid.SetColumn(detail,1);
        workspace.Children.Add(detail);
        Grid.SetRow(workspace,1);
        body.Children.Add(workspace);

        var buttons=new WrapPanel();
        foreach(var b in new[]{export,open,assessment,compare}){
            b.Margin=new Thickness(0,0,8,6);
            buttons.Children.Add(b);
        }
        tools.Children.Add(buttons);
        tools.Children.Add(status);
        tools.Children.Add(output);
        if(service!=null && !StrategyPackCatalog.IsSessionLaunch){
            var feedback=new Button{Name="ReviewFeedback",Content="问题反馈"};
            T.Secondary(feedback);
            actions.Children.Add(feedback);
            var panel=new StackPanel{Spacing=14};
            panel.Children.Add(Heading("问题反馈",19));
            panel.Children.Add(new CutFeedbackView());
            var scroller=Scroll("ReviewFeedbackScroll",T.Card(panel));
            Grid.SetRow(scroller,1);
            scroller.IsVisible=false;
            body.Children.Add(scroller);
            feedback.Click+=(_,_)=>{
                feedbackVisible=!feedbackVisible;
                scroller.IsVisible=feedbackVisible;
                workspace.IsVisible=!feedbackVisible;
                feedback.Content=feedbackVisible?"返回复盘":"问题反馈";
                refresh.IsVisible=!feedbackVisible;
                Resize();
            };
        }
        Content=body;
        void Resize(){
            narrow=workspace.Bounds.Width<770;
            var list=narrow && (showList||records.SelectedItem==null);
            listCard.IsVisible=!narrow||list;
            detail.IsVisible=!list;
            back.IsVisible=narrow&&!list&&!feedbackVisible;
            workspace.ColumnSpacing=narrow?0:14;
            workspace.ColumnDefinitions[0].Width=narrow?(list?GridLength.Star:new GridLength(0)):new GridLength(300);
            workspace.ColumnDefinitions[1].Width=list?new GridLength(0):GridLength.Star;
        }
        workspace.SizeChanged+=(_,_)=>Resize();
        back.Click+=(_,_)=>{showList=true;Resize();};
        records.Tapped+=(_,_)=>{if(narrow&&records.SelectedItem!=null){showList=false;Resize();}};
        records.SelectionChanged+=(_,_)=>{
            if(filtering){Resize();return;}
            showList=false;
            Resize();
            _=SelectRecordAsync();
        };
        query.TextChanged+=(_,_)=>ApplyFilters();
        scope.SelectionChanged+=(_,_)=>ApplyFilters();
        refresh.Click+=async(_,_)=>await Refresh();
        Loaded+=async(_,_)=>await Refresh();
        export.Click+=async(_,_)=>await Export();
        compare.Click+=async(_,_)=>await Compare();
        open.Click+=(_,_)=>{
            var folder=exported is null?null:Path.GetDirectoryName(exported);
            if(folder!=null && Directory.Exists(folder))Process.Start(new ProcessStartInfo(folder) {UseShellExecute=true});
        };
        assessment.Click+=(_,_)=>{
            if(assessmentPath is not null && File.Exists(assessmentPath))
                Process.Start(new ProcessStartInfo(assessmentPath){UseShellExecute=true});
        };
    }

    private ReviewRun Choice(JObject row)
    {
        var id=(string)row["id"]!;
        var characterId=(string?)row["character_id"]??"";
        trainees.TryGetValue(characterId,out var trainee);
        var name=trainee?.Label??(string?)row["character_name"]??(characterId.Length>0?"角色 "+characterId:"未知角色");
        DateTime? started=DateTime.TryParse((string?)row["started_at"],CultureInfo.InvariantCulture,
            DateTimeStyles.None,out var date)?date:null;
        var folder=CareerReviewData.Subfolder(packageRoot,"backend/runs/"+id)
            ??CareerReviewData.Subfolder(packageRoot,"runs/"+id);
        var scenario=(string?)row["mode"]=="cut"?"历史归档":"凯旋门";
        return new(id,name,(string?)row["status_label"]??"待查看",
            $"{scenario} {name} {id} {characterId} {trainee?.Aliases} {started:yyyy-MM-dd HH:mm}",
            started,folder,scenario,(int?)row["attempt_index"]);
    }

    private void ApplyFilters(string? preferredId=null)
    {
        var selected=preferredId??(records.SelectedItem as ReviewRun)?.Id;
        var terms=(query.Text??"").Split(' ',StringSplitOptions.RemoveEmptyEntries|StringSplitOptions.TrimEntries);
        IEnumerable<ReviewRun> filtered=allRecords;
        if(scope.SelectedIndex==1)filtered=filtered.Where(item=>item.Started?.Date==DateTime.Today);
        if(terms.Length>0)filtered=filtered.Where(item=>terms.All(term=>item.Search.Contains(term,StringComparison.OrdinalIgnoreCase)));
        var items=(scope.SelectedIndex==0 && terms.Length==0?filtered.Take(10):filtered).ToArray();
        var chosen=items.FirstOrDefault(item=>item.Id==selected)??items.FirstOrDefault();
        filtering=true;
        try {
            records.ItemsSource=items;
            records.SelectedItem=chosen;
            if(chosen!=null)records.ScrollIntoView(chosen);
        }finally{filtering=false;}
        count.Text=$"显示 {items.Length} / {allRecords.Length} 局"+(bridgeFailed?"  ·  凯旋门记录暂不可用":"");
        if(items.Length==0)count.Text=allRecords.Length==0?"还没有育成记录。":"没有匹配的记录，试试其他关键词。";
        if(!busy)_=SelectRecordAsync();
    }

    private void SetTools()
    {
        var selected=records.SelectedItem as ReviewRun;
        bool arc=selected is { Uaf:false };
        export.IsEnabled=!busy && selected!=null && current!=null;
        export.Content=arc?"导出复盘包":"导出文字复盘";
        compare.IsVisible=arc && (decisionPreferences!=null||weightFiles!=null);
        compare.IsEnabled=!busy && arc;
        assessment.IsVisible=arc && continuationEnabled;
        assessment.IsEnabled=!busy && assessmentPath!=null;
        open.IsEnabled=!busy && exported!=null;
    }

    private void Busy(bool value)
    {
        busy=value;
        refresh.IsEnabled=scope.IsEnabled=query.IsEnabled=records.IsEnabled=!value;
        SetTools();
    }

    private async Task Refresh()
    {
        if(busy)return;
        var selected=(records.SelectedItem as ReviewRun)?.Id;
        Busy(true);
        bridgeFailed=false;
        try {
            var local=Task.Run(()=>CareerReviewData.UafRecords(packageRoot));
            ReviewRun[] linked=[];
            try {
                var result=await bridge.Request(new JObject {["action"]="list_reviews"});
                bridgeFailed=result["ok"]?.Type==JTokenType.Boolean && (bool?)result["ok"]==false;
                var rows=(result.Arr("records")??new()).OfType<JObject>()
                    .Where(row=>!string.IsNullOrWhiteSpace((string?)row["id"])).ToArray();
                linked=await Task.Run(()=>rows.Select(Choice).ToArray());
            }catch(Exception){bridgeFailed=true;}
            allRecords=(await local).Concat(linked).OrderByDescending(item=>item.Started)
                .ThenByDescending(item=>item.Id,StringComparer.Ordinal).ToArray();
            ApplyFilters(selected);
        }catch(Exception){
            count.Text="无法读取本地育成记录，请刷新重试。";
        }finally{Busy(false);}
        await SelectRecordAsync();
    }

    private async Task SelectRecordAsync()
    {
        var ticket=++generation;
        current=null;
        exported=assessmentPath=null;
        output.Text=null;output.IsVisible=false;
        status.Text="";
        SetTools();
        if(records.SelectedItem is not ReviewRun run){
            detail.Content=Empty("还没有匹配的育成记录","试试切换时间范围或清空搜索。");
            return;
        }
        detail.Content=Empty("正在读取本局记录…",run.Title);
        try {
            var data=await Task.Run(()=>CareerReviewData.Load(run));
            if(ticket!=generation)return;
            current=data;
            status.Text=run.Uaf?"导出本局的回合、实际学技和因子明细。":"导出训练、事件和评分记录，或用其他权重试算。";
            SetTools();
            ShowRun(run,data);
        } catch(Exception) {
            if(ticket==generation)detail.Content=Empty("这局的记录未能读取","请选择其他记录或刷新重试。");
        }
    }

    private async Task Compare()
    {
        if(busy||records.SelectedItem is not ReviewRun run||run.Uaf||TopLevel.GetTopLevel(this) is not Window owner)return;
        try {
            var options=new List<JObject>();
            if(decisionPreferences!=null)
                options.Add(new JObject { ["title"]="当前配置的权重",["preferences"]=decisionPreferences().DeepClone() });
            if(weightFiles!=null)options.AddRange(weightFiles());
            if(options.Count==0){status.Text="请先在高级工具的评分权重页读取本地权重文件。";return;}
            var window=new ScoringComparisonWindow(bridge,run.Id,run.Title,options);
            await window.ShowDialog(owner);
        } catch(Exception error){status.Text="无法打开权重试算。"+error.Message;}
    }

    private async Task Export()
    {
        if(StrategyPackCatalog.IsSessionLaunch)return;
        if(busy || records.SelectedItem is not ReviewRun run)return;
        Busy(true);open.IsEnabled=false;assessment.IsEnabled=false;assessmentPath=null;
        status.Text=continuationEnabled ? "正在整理本局文字记录与续养评估……" : "正在整理本局文字记录……";
        try {
            if(run.Uaf && current is { } snapshot){
                exported=await Task.Run(()=>WriteTextReview(run,snapshot));
                output.Text=exported;output.IsVisible=true;
                status.Text="已导出本局文字复盘。";
                return;
            }
            var result=await bridge.Request(new JObject {["action"]="export_review",["run_id"]=run.Id});
            exported=(string?)result["path"] ?? throw new InvalidOperationException("没有返回复盘包位置。");
            output.Text=exported;output.IsVisible=true;
            var coverage=result.Obj("coverage");
            status.Text=$"已导出：{run.Title} · 约 {Math.Ceiling(((double?)result["size_bytes"] ?? 0)/1024):0} KB。\n"+
                $"训练记录 {coverage?["training_observations"] ?? 0} 条，事件选项 {coverage?["event_choices"] ?? 0} 条。"+
                ((bool?)result["partial_snapshot"]==true ? " 这局尚未结束，导出的是目前已有记录。" : "");
            open.IsEnabled=Directory.Exists(Path.GetDirectoryName(exported));
            assessmentPath=(string?)result["assessment_path"];
            assessment.IsEnabled=continuationEnabled && assessmentPath is not null && File.Exists(assessmentPath);
            if(assessment.IsEnabled)status.Text+="\n已附续养评估预览，仅供参考，不会改变当前运行。";
        } catch(Exception error){status.Text="导出失败："+error.Message;}
        finally {Busy(false);}
    }
}
