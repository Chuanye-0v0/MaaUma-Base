using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Threading;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

// Run one career on the selected local controller. Never dispatch a UAF document
// through the L'Arc execution graph.
public sealed partial class UmaPacerView
{
    private bool uafOpen;
    // The D1 child owns the actual operation. Show only receipts belonging
    // to the current run, and distinguish pending checkboxes from purchases.
    private static string SkillProgress(string career)
    {
        var root=Path.GetFullPath(Path.Combine(career,"learn"))+Path.DirectorySeparatorChar;
        var session=Path.Combine(root,"session","terminal_skills.json");
        if(!File.Exists(session))return "正在核对马娘和剩余技能点";
        var marker=JObject.Parse(File.ReadAllText(session));
        var path=(string?)marker["worker_report_path"];
        if(string.IsNullOrWhiteSpace(path) || !Path.IsPathFullyQualified(path) ||
            !Path.GetFullPath(path).StartsWith(root,StringComparison.OrdinalIgnoreCase) ||
            Path.GetFileName(path)!="worker_report.json" || !File.Exists(path))return "正在准备学技";
        var worker=JObject.Parse(File.ReadAllText(path));
        var tx=Path.Combine(Path.GetDirectoryName(path)!,"transaction");
        var balance=(int?)worker.SelectToken("before.current_skill_points");
        var left=(int?)worker.SelectToken("after.current_skill_points");
        if(worker.Value<bool>("ok") && left!=null)return $"已核对购买结果，剩余 {left} Pt";
        if(worker.Value<bool?>("returned_after_unconfirmed_selection")==true)
            return "本批未确认购买，已返回核对剩余 Pt";
        if(File.Exists(Path.Combine(tx,"confirmation","final_confirmation_report.json")))
            return "正在核对购买回执和剩余 Pt";
        string phase=balance==null?"核对马娘和余额":$"本批开始时 {balance} Pt";
        var planFile=Path.Combine(tx,"race_preference","skill_batch.plan.json");
        if(!File.Exists(planFile)){
            var dir=Path.Combine(tx,"prepare","capture");
            var pages=Directory.Exists(dir)?Directory.EnumerateFiles(dir,"page_*.png").Count():0;
            return pages>0?$"{phase}    已扫描 {pages} 页，正在核对清单":phase;
        }
        var plan=JObject.Parse(File.ReadAllText(planFile));
        var count=(plan["selected_action_ids"] as JArray)?.Count??0;
        if(count==0)return $"{phase}    暂无可购买项，正在返回";
        var check=Path.Combine(tx,"selection","selection_checkpoint.json");
        if(!File.Exists(check))return $"{phase}    计划购买 {count} 项，正在定位技能";
        var receipt=JObject.Parse(File.ReadAllText(check));
        var checkedCount=(receipt["selected_action_ids"] as JArray)?.Count??0;
        return $"{phase}    已勾选 {checkedCount}/{count} 项，待确认";
    }

    private async Task ShowUafRun(JObject doc)
    {
        if(uafOpen||workflowLibrary is not {IsUaf:true,LibraryReady:true})return;
        var lib=workflowLibrary;
        var owner=(TopLevel.GetTopLevel(lib.SelectorBar) as Window)??(TopLevel.GetTopLevel(this) as Window);
        if(owner==null){hint.Text="找不到运行窗口的上级页面";return;}
        uafOpen=true;
        try
        {
            var root=Path.Combine(AppContext.BaseDirectory,"pacer");
            var script=Path.Combine(root,"backend","scripts","career_session.py");
            var home=Path.Combine(root,"runs","uaf-cn");
            var python=Path.Combine(root,"runtime","python.exe");
            MaaUmaSharedConnection? selected=null;
            try{selected=MaaUmaSharedConnection.ReadActive();}catch(InvalidOperationException){}
            var device=selected?.Endpoint??"未选择模拟器";
            var adb=selected?.AdbPath??"";
            Directory.CreateDirectory(home);
            var parent=lib.SelectedModeId=="parent_career";
            var config=doc.SelectToken("policies.default.career_options") as JObject??new();
            var options=new UafRunOptions(config,parent,lib.SelectedConfigurationLabel,AppContext.BaseDirectory);
            options.BindBatch(doc);
            var count=(int?)doc.SelectToken("career_batch.max_careers")??1;
            var button=new Button{Content=count>1?$"开始 {count} 局":"开始一局",MinWidth=132,HorizontalContentAlignment=HorizontalAlignment.Center};
            var previous=new Button{Content="继续本轮",IsVisible=false};
            var stopAfter=new Button{Name="CareerStopAfter",Content="本局后停止",IsVisible=false};
            var pauseRun=new Button{Content="暂停并保留",IsEnabled=false};
            var folder=new Button{Content="查看记录"};
            var second=new Button{Content="关闭"};
            var title=new TextBlock{Text="UAF  /  本轮育成",FontSize=23,FontWeight=FontWeight.SemiBold};
            var hintLine=new TextBlock{TextWrapping=TextWrapping.Wrap,FontSize=14};
            var stageLine=new TextBlock{Text="尚未开始 · 共 78 回合",FontWeight=FontWeight.SemiBold};
            var statsLine=new TextBlock{Text="开始后显示体力、五维和技能点",Opacity=.82,TextWrapping=TextWrapping.Wrap};
            var progress=new ProgressBar{Minimum=0,Maximum=78,Height=6,Value=0};
            var liveStatus=new TextBlock{FontWeight=FontWeight.SemiBold,Text="等待启动",FontSize=16};
            var output=new TextBox{Watermark="运行后在这里显示识别、决策与结算进度",IsReadOnly=true,AcceptsReturn=true,TextWrapping=TextWrapping.Wrap,Height=142,FontSize=13};
            var window=new Window{Icon=QibaoPortraits.WindowIcon,Title="MaaUma · UAF 育成",Width=756,Height=778,MinWidth=580,MinHeight=610,
                WindowStartupLocation=WindowStartupLocation.CenterOwner};
            PacerPolishTheme.Install(window);
            PacerPolishTheme.Primary(button);
            foreach(var bt in new[]{stopAfter,pauseRun,folder,second,previous})PacerPolishTheme.Secondary(bt);
            var body=new StackPanel{Margin=new Thickness(24,21),Spacing=11};
            body.Children.Add(title);
            var deviceLine=new TextBlock{TextWrapping=TextWrapping.Wrap,Text=$"当前控制器  {device}     /     {lib.SelectedConfigurationLabel}"};
            body.Children.Add(deviceLine);
            var frozen=new TextBlock{IsVisible=false,TextWrapping=TextWrapping.Wrap,FontWeight=FontWeight.SemiBold};
            body.Children.Add(frozen);
            body.Children.Add(options.Panel);
            body.Children.Add(hintLine);
            var panel=new StackPanel{Spacing=7,Children={stageLine,progress,statsLine}};
            body.Children.Add(new Border{Child=panel,BorderThickness=new Thickness(1),CornerRadius=new CornerRadius(9),
                Padding=new Thickness(12),BorderBrush=new SolidColorBrush(Color.Parse("#554769BD"))});
            body.Children.Add(liveStatus);
            body.Children.Add(output);
            var controls=new WrapPanel{HorizontalAlignment=HorizontalAlignment.Right};
            foreach(var bt in new[]{folder,previous,stopAfter,pauseRun,button,second}){
                bt.Margin=new Thickness(4,6,0,0);controls.Children.Add(bt);
            }
            var dock=new DockPanel();
            DockPanel.SetDock(controls,Dock.Bottom);
            controls.Margin=new Thickness(12,0,20,10);
            dock.Children.Add(controls);
            dock.Children.Add(new ScrollViewer{Content=body});
            window.Content=dock;
            var endpointKey=selected?.Endpoint.Split(':').Last()??"";
            string? last=null;
            if(int.TryParse(endpointKey,out int port) && port is >0 and <=65535)
            {
                last=Directory.EnumerateDirectories(home,endpointKey+"-*").OrderByDescending(x=>x)
                    .Where(x=>System.Text.RegularExpressions.Regex.IsMatch(Path.GetFileName(x),@"^[0-9]+-[0-9]{8}-[0-9]{6}-[0-9]{3}$"))
                    .FirstOrDefault(CareerRunProgress.Pending);
            }
            bool unfinished()=>last!=null&&CareerRunProgress.Pending(last);
            bool working=false;
            void RenderProgress(){
                if(last==null||!Directory.Exists(last))return;
                try {
                    var (dir,index,maximum)=CareerRunProgress.Location(last);
                    stopAfter.IsVisible=working && index<maximum;
                    stopAfter.IsEnabled=!File.Exists(Path.Combine(last,"stop-after.flag"));
                    stopAfter.Content=stopAfter.IsEnabled?"本局后停止":"本局后将停止";
                    string path=Path.Combine(dir,"state.json");
                    stageLine.Text=$"第 {index}/{maximum} 局 · 等待开局";
                    if(!File.Exists(path))return;
                    var current=JObject.Parse(File.ReadAllText(path));
                    var turn=(int?)current["turn"]??0;
                    progress.Value=Math.Min(78,turn);
                    var wins=current["wins"]?.Values<int>().ToArray()??[];
                    var steps=(int?)current["outings"]??0;
                    var heading=current.Value<bool>("done")?"本局已完成":current.Value<bool>("finishing")?"收尾中":$"第 {Math.Min(78,turn+1)} / 78 回合";
                    var board=Directory.EnumerateFiles(dir,"board-*.json").OrderByDescending(v=>v).FirstOrDefault();
                    stageLine.Text=$"第 {index}/{maximum} 局 · "+heading+$"    ·    凉花外出 {steps}/5    ·    大赛获胜 "+(wins.Length==0?"待开赛":string.Join(" / ",wins));
                    if(current["mid_pending"] is JObject stage){
                        statsLine.Text=stage.Str("phase") switch{
                            "worker"=>"中途学技 · 正在核对清单、折扣与本次预算",
                            "return" or "back"=>"中途学技 · 正在核对返回日期",
                            _=>"中途学技 · 正在确认技能页"
                        };
                        return;
                    }
                    if(current.Value<bool>("factor_worker")){
                        statsLine.Text="因子重抽 · 正在核对来源、剩余次数和本局评分";
                        return;
                    }
                    if(current.Value<bool>("skills_started")&&!current.Value<bool>("skills_done")){
                        statsLine.Text=SkillProgress(dir);
                        return;
                    }
                    if(current.Value<bool>("skills_done") && current.Value<int?>("remaining_pt") is int balance){
                        statsLine.Text=$"学技已核对    剩余 {balance} Pt";
                        return;
                    }
                    if(board==null)return;
                    var record=JObject.Parse(File.ReadAllText(board));
                    var stats=record.SelectToken("board.stats")?.Values<int>().ToArray()??[];
                    if(stats.Length!=5)return;
                    var n=(int?)record.SelectToken("board.turn")??turn;
                    var pt=(int?)record.SelectToken("board.skill_pt");
                    var hp=(int?)record.SelectToken("board.vital");
                    statsLine.Text=$"第 {n+1} 回合预览   体力 {hp}    速 {stats[0]}    耐 {stats[1]}    力 {stats[2]}    毅 {stats[3]}    智 {stats[4]}    {pt} Pt";
                } catch(IOException){} catch(Newtonsoft.Json.JsonException){}
            }
            var timer=new DispatcherTimer{Interval=TimeSpan.FromSeconds(2)};
            timer.Tick+=(_,_)=>RenderProgress();
            string? Guard(){
                if(selected==null)return "可先检查方案，启动前请到日活页选择本机模拟器，再打开本窗口。";
                try{
                    if(!selected.SameTarget(MaaUmaSharedConnection.ReadActive()) ||
                        !MaaUmaSharedConnection.SameSerial(device,context().Endpoint))
                        return "控制器已改变，请重新打开运行窗口。";
                }catch(InvalidOperationException){return "请先在日活页选择本机模拟器。";}
                if(!unfinished()){
                    if(lib.HasPolishUnsavedChanges)return "方案有未保存的修改，请先保存后再打开。";
                        if(lib.SelectedModeId is not ("direct_career" or "parent_career"))return "请选择常规育成或历战种马方案。";
                }
                if(context().DailyRunning||Active.Contains(snapshot.Obj("control").Str("state")??"idle") ||
                    snapshot.Obj("control").Str("state")=="paused"||snapshot?["daily_pending"]?.Value<bool>()==true||
                    snapshot?["device_owner"] is JObject)
                    return "当前有其他任务占用设备，请先完成或停止该任务。";
                if(!File.Exists(adb)||!File.Exists(python)||!File.Exists(script))return "未找到 ADB 或 UAF 运行文件，请检查安装。";
                return null;
            }
            void mark(bool active)
            {
                working=active;
                bool resume=unfinished();
                var problem=Guard();
                button.IsEnabled=!active&&!resume&&problem==null;
                previous.IsEnabled=!active&&resume&&problem==null;
                previous.IsVisible=resume&&!active;
                button.IsVisible=!resume&&!active;
                if(!active)stopAfter.IsVisible=false;
                pauseRun.IsVisible=active;
                pauseRun.IsEnabled=active;
                options.Panel.IsEnabled=!active&&!resume;
                options.Panel.IsVisible=!resume;
                frozen.IsVisible=resume;
                if(resume&&File.Exists(Path.Combine(last!,"plan.json"))){
                    var original=JObject.Parse(File.ReadAllText(Path.Combine(last!,"plan.json")));
                    var (_,index,maximum)=CareerRunProgress.Location(last!);
                    frozen.Text=$"第 {index}/{maximum} 局  ·  {original["name"]} {original["outfit"]}    /    {original["strategy"]}（{original["strategy_id"]}）    /    失败率上限 {original["max_risk"]}%    /    {original["label"]}";
                    deviceLine.Text=$"当前控制器  {device}    /    续跑只使用原局设置";
                }
                else deviceLine.Text=$"当前控制器  {device}    /    {lib.SelectedConfigurationLabel}";
                second.IsEnabled=!active;
                if(active)timer.Start();else timer.Stop();
                RenderProgress();
                hintLine.Text=active?"暂停会保留本局。正在学技时先等当前批次完成。":problem??(
                    resume?"检测到未完成的育成。继续时使用原轮次的方案、清单与每局预算。":"开始后本轮配置固定。不会启动其他账号或切换设备。");
            }
            void logLine(string s)
            {
                if(string.IsNullOrWhiteSpace(s))return;
                output.Text=string.Join("\n",((output.Text??"")+"\n"+s).Split('\n').TakeLast(80));
                output.CaretIndex=output.Text.Length;
                liveStatus.Text=s.Length>66?s[..65]+"…":s;
                if(s.Contains("检查点通知",StringComparison.Ordinal)){
                    window.Activate();
                    window.Title="MaaUma · 育成检查点等待确认";
                }
            }
            async Task launch(bool resume){
                if(working)return;
                if(Guard() is string block){hintLine.Text=block;return;}
                if(resume!=unfinished())return;
                try{
                    mark(true);
                    output.Text=string.Empty;
                    liveStatus.Text="正在核对本局";
                    var args=new ProcessStartInfo(python){WorkingDirectory=Path.GetDirectoryName(script)!,UseShellExecute=false,
                        RedirectStandardOutput=true,RedirectStandardError=true,CreateNoWindow=true,
                        StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8};
                    foreach(var arg in new[]{"-B","-u","-X","utf8",script,"--scenario","uaf","--adb",adb,"--serial",device})
                        args.ArgumentList.Add(arg);
                    if(!resume){
                        var request=options.Request(device);
                        last=Path.Combine(home,endpointKey+"-"+DateTime.Now.ToString("yyyyMMdd-HHmmss-fff"));
                        Directory.CreateDirectory(last);
                        await using var launchFile=new FileStream(Path.Combine(last,"request.json"),FileMode.CreateNew,FileAccess.Write,FileShare.None);
                        await launchFile.WriteAsync(Encoding.UTF8.GetBytes(request.ToString()));
                    }
                    var flag=Path.Combine(last!,"pause.flag");
                    if(File.Exists(flag))File.Delete(flag);
                    args.ArgumentList.Add("--run");args.ArgumentList.Add(Path.GetFileName(last!)!);
                    args.ArgumentList.Add(resume?"--resume":"--start");
                    logLine(resume?"正在读取上一局进度":"正在核对模拟器和育成方案");
                    using var proc=new Process{StartInfo=args};
                    proc.OutputDataReceived+=(_,e)=>{if(e.Data is string line)Dispatcher.UIThread.Post(()=>logLine(line));};
                    proc.Start();proc.BeginOutputReadLine();
                    var errors=proc.StandardError.ReadToEndAsync();
                    await proc.WaitForExitAsync();
                    var detail=await errors;
                    if(!string.IsNullOrWhiteSpace(detail))File.WriteAllText(Path.Combine(last!,"diagnostics.txt"),detail);
                    if(proc.ExitCode!=0&&!string.IsNullOrWhiteSpace(detail))logLine("本局已暂停，错误信息保留在记录目录。");
                    else if(proc.ExitCode==0)logLine("本轮已完成，可在记录目录查看各局详情。");
                }catch(Exception ex){logLine("暂未启动 · "+ex.Message);}
                finally{mark(false);}
            }
            button.Click+=async(_,_)=>await launch(false);
            previous.Click+=async(_,_)=>await launch(true);
            stopAfter.Click+=(_,_)=>{
                if(working&&last!=null){
                    File.WriteAllText(Path.Combine(last,"stop-after.flag"),"user");
                    stopAfter.IsEnabled=false;
                    logLine("完成当前局后停止，不再开下一局。");
                }
            };
            pauseRun.Click+=(_,_)=>{
                if(working&&last!=null){File.WriteAllText(Path.Combine(last,"pause.flag"),"user");logLine("正在暂停，保留当前育成");}
            };
            folder.Click+=(_,_)=>Process.Start(new ProcessStartInfo{FileName=last??home,UseShellExecute=true});
            second.Click+=(_,_)=>window.Close();
            window.Closing+=(_,e)=>{if(working){e.Cancel=true;hintLine.Text="请先暂停本局，再关闭窗口。";}};
            mark(false);
            await window.ShowDialog(owner);
        }
        catch(Exception ex){hint.Text="无法打开 UAF 育成 · "+ex.Message;}
        finally{uafOpen=false;}
    }

    internal static List<string> ReadNames(JObject? list)
    {
        var tiers=(list?["tiers"] as JArray)?.OfType<JObject>().ToArray()??[];
        int cutoff=(int?)list?["through"]??0;
        if(cutoff<1||cutoff>tiers.Length)return [];
        var avoid=(list?["avoid"] as JArray)?.Values<string>().Where(x=>x!=null).ToHashSet()??[];
        return tiers.Take(cutoff).SelectMany(t=>(t["skills"] as JArray??new JArray()).Values<string>())
            .Where(s=>!string.IsNullOrWhiteSpace(s)&&!avoid.Contains(s)).Select(s=>s!).Distinct().ToList();
    }
}
