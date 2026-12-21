using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Threading;
using System.Threading.Tasks;
using System.Diagnostics;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Templates;
using Avalonia.Layout;
using Avalonia.Media;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

namespace UmaCutPanel;

/// <summary>Read-only local re-scoring; never applies the received preferences.</summary>
internal sealed class ScoringComparisonWindow:Window
{
    private readonly IUmaPacerBridge bridge;
    private readonly string runId;
    private readonly ComboBox schemes=new() {Name="ReviewTrialSchemes",HorizontalAlignment=HorizontalAlignment.Stretch};
    private readonly Button calculate=new() {Name="ExchangeCompareRun",Content="开始试算",IsEnabled=false};
    private readonly Button open=new() {Name="ExchangeCompareOpen",Content="打开详细对比",IsVisible=false};
    private readonly TextBlock status=Text("选择权重方案后，使用已保存的完整回合快照试算。");
    private readonly StackPanel results=new() {Name="ExchangeCompareResults",Spacing=12};
    private string? path;
    private bool busy;

    internal ScoringComparisonWindow(IUmaPacerBridge bridge,string runId,string title,IReadOnlyList<JObject> options)
    {
        this.bridge=bridge;this.runId=runId;
        Title="权重试算 · "+title;Width=870;Height=670;MinWidth=540;MinHeight=410;
        WindowStartupLocation=WindowStartupLocation.CenterOwner;
        var body=new Grid {Margin=new Thickness(22),RowDefinitions=new("Auto,Auto,Auto,*"),RowSpacing=12};
        body.Children.Add(Text("用「"+title+"」的已保存回合对比权重。仅在本机试算，不改配置或游戏。需要其他方案时，可在高级工具的评分权重页读取本地 JSON。"));
        schemes.ItemTemplate=new FuncDataTemplate<JObject>((row,_)=>Text((string?)row?["title"]??"本地方案"));
        var filters=new Grid {ColumnDefinitions=new("*,Auto"),ColumnSpacing=8};filters.Children.Add(schemes);
        Grid.SetColumn(calculate,1);filters.Children.Add(calculate);Grid.SetRow(filters,1);body.Children.Add(filters);
        var notes=new StackPanel {Spacing=8};status.Name="ExchangeCompareStatus";notes.Children.Add(status);notes.Children.Add(open);Grid.SetRow(notes,2);body.Children.Add(notes);
        var scroll=new ScrollViewer {Content=results,HorizontalScrollBarVisibility=Avalonia.Controls.Primitives.ScrollBarVisibility.Disabled};Grid.SetRow(scroll,3);body.Children.Add(scroll);Content=body;
        schemes.SelectionChanged+=(_,_)=>{
            calculate.IsEnabled=!busy&&schemes.SelectedItem is JObject;
            results.Children.Clear();open.IsVisible=false;path=null;
            status.Text="点击「开始试算」比较所选权重和本局原决策。";
        };
        schemes.ItemsSource=options;
        schemes.SelectedIndex=options.Count>0?0:-1;
        calculate.Click+=async(_,_)=>await Compare();
        open.Click+=(_,_)=>{if(path!=null&&File.Exists(path))Process.Start(new ProcessStartInfo(path){UseShellExecute=true});};
    }
    private static TextBlock Text(string text)=>new(){Text=text,TextWrapping=TextWrapping.Wrap,FontSize=14};
    private void Busy(bool value){busy=value;schemes.IsEnabled=!value;calculate.IsEnabled=!value&&schemes.SelectedItem is JObject;}
    private async Task Compare()
    {
        if(busy||schemes.SelectedItem is not JObject choice)return;
        Busy(true);open.IsVisible=false;path=null;results.Children.Clear();status.Text="正在用同一份已保存现场试算……";
        try {
            var request=new JObject { ["action"]="compare_review_preferences",["run_id"]=runId };
            var key=choice["profile"] is JObject ? "profile":"preferences";
            request[key]=choice[key]!.DeepClone();
            var value=await bridge.Request(request);
            path=(string?)value["path"];open.IsVisible=path!=null&&File.Exists(path);
            status.Text=$"已比较 {value["compared"]} 份快照，{value["changed"]} 份会改选，跳过 {value["skipped"]} 份。分差仅代表评分接近程度，不代表训练成功率或最终成品强度。";
            if(value["comparison"] is not JObject comparison){results.Children.Add(Text("当前后台未返回摘要，可打开详细对比；不会因此修改配置。"));return;}
            var observations=(comparison["observations"] as JArray??new()).OfType<JObject>().ToArray();
            if(observations.Length==0)results.Children.Add(Text("没有可重算的完整快照。导出的文字摘要不能替代原始五页决策输入。"));
            foreach(var row in observations.OrderByDescending(r=>(bool?)r["changed"]==true)) {
                var panel=new StackPanel {Spacing=6};
                panel.Children.Add(Text($"第 {row["turn"]} 回合 · {((bool?)row["changed"]==true?"会改选":"选择不变")} · {row["observation"]}"));
                panel.Children.Add(Text(Choice("本局原参数",row["before"] as JObject)));
                panel.Children.Add(Text(Choice("选中方案",row["after"] as JObject)));
                results.Children.Add(new Border {Padding=new Thickness(12),BorderThickness=new Thickness(1),BorderBrush=Brushes.LightGray,Child=panel});
            }
            foreach(var skip in (comparison["skipped"] as JArray??new()).OfType<JObject>())results.Children.Add(Text($"未参与：{skip["observation"]} · {skip["reason"]}"));
        }catch(Exception e){status.Text="无法试算："+e.Message;}finally{Busy(false);}
    }
    private static string Label(string? value)=>value switch {
        "train"=>"训练","train:speed" or "speed"=>"速度训练","train:stamina" or "stamina"=>"耐力训练", "train:power" or "power"=>"力量训练",
        "train:guts" or "guts"=>"毅力训练","train:wisdom" or "wisdom"=>"智力训练","rest" or "rest.normal"=>"休息","outing" or "outing.normal"=>"外出","ss"=>"SS","stop"=>"停止",_=>value??"未知"};
    private static string Choice(string caption,JObject? value)
    {
        if(value==null)return caption+"：缺少结果";
        var text=caption+"："+Label((string?)value["action"])+((string?)value["target"] is string target?" · "+Label(target):"");
        text+=value["score_gap"]?.Type is JTokenType.Integer or JTokenType.Float?$"\n可选评分前两名分差：{value["score_gap"]}":"\n不足两个可选评分，无法计算分差。";
        foreach(var candidate in (value["top_candidates"] as JArray??new()).OfType<JObject>()) {
            text+=$"\n{Label((string?)candidate["action_id"])} {candidate["score"]} 分：";
            text+=string.Join("；",(candidate["components"] as JArray??new()).OfType<JObject>().Select(p=>$"{p["label"]} {(double?)p["value"]:+0.####;-0.####;0}"));
        }
        var unknown=(value["unknown_fields"] as JArray??new()).Values<string>().ToArray();
        if(unknown.Length>0)text+="\n未读清（保留未知，不补数值）："+string.Join("；",unknown);
        return text;
    }
}
