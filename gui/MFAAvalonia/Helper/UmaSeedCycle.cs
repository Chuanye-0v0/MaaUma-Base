using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Templates;
using Avalonia.Layout;
using Avalonia.Media;
using MFAAvalonia.Extensions.MaaFW;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public static class UmaSeedCycle
{
    private static readonly ConcurrentDictionary<string,bool> RequestedModes = new(StringComparer.Ordinal);
    public static bool IsResumeRequested(string instanceId) =>
        !string.IsNullOrWhiteSpace(instanceId) && RequestedModes.TryGetValue(instanceId,out var requested) && requested;
    public static void SetRequestedMode(string instanceId,bool resumeCycle) {
        if(string.IsNullOrWhiteSpace(instanceId)) {
            if(resumeCycle)throw new InvalidOperationException("连续育成实例未确定，未启动。");
            return;
        }
        if(resumeCycle)RequestedModes[instanceId]=true;
        else RequestedModes.TryRemove(instanceId,out _);
    }
    public static void Inject(MaaProcessor.NodeAndParam node,string entry,JObject options) {
        var value=JToken.Parse(node.Param ?? "[]");
        IEnumerable<JToken> entries=value is JArray array ? array.Children() : new[]{value};
        JObject? target=null;
        foreach(var part in entries)if(part.Obj(entry) is JObject row) {
            target=row;
            if(row["custom_action_param"] is JObject old)
                foreach(var key in options.Properties().Select(p=>p.Name).ToArray())old.Remove(key);
        }
        if(target==null) {
            target=new JObject();var extra=new JObject { [entry]=target };
            if(value is JArray rows)rows.Add(extra);else value=new JArray(value,extra);
        }
        if(target["custom_action_param"] is not JObject)target["custom_action_param"]=new JObject();
        foreach(var field in options.Properties())target["custom_action_param"]![field.Name]=field.Value.DeepClone();
        node.Param=value.ToString(Formatting.None);
    }
    // Old public .3 saved a second, standalone seed task. Keep the user's
    // ordinary Plant options when both were checked; never start two owners.
    public static void NormalizeLegacySelection(List<MaaProcessor.NodeAndParam> nodes) {
        var legacy=nodes.Where(n=>n.Entry=="UmaSeedCycle").ToArray();
        if(legacy.Length==0)return;
        if(nodes.Any(n=>n.Entry=="UmaPlant")) {
            foreach(var node in legacy)nodes.Remove(node);
            return;
        }
        if(legacy.Length!=1)
            throw new InvalidOperationException("旧连续育成重复了，请只保留一个开种任务；未执行游戏动作。");
        var selected=legacy[0];
        var value=JToken.Parse(selected.Param ?? "[]");var rows=value is JArray array ? array : new JArray(value);
        foreach(var part in rows.OfType<JObject>())if(part["UmaSeedCycle"] is JObject old) {
            part.Remove("UmaSeedCycle");
            if(old["custom_action"] is JValue action)old["custom_action"]=((string)action!).Replace("UmaSeedCycle","UmaPlant");
            if(old["custom_action_param"] is JObject parameters && parameters["plant"] is JObject plant) {
                var restored=(JObject)plant.DeepClone();
                if(parameters["_execute"]!=null)restored["_execute"]=parameters["_execute"]!.DeepClone();
                old["custom_action_param"]=restored;
            }
            part["UmaPlant"]=old;
        }
        selected.Entry="UmaPlant";selected.Param=rows.ToString(Formatting.None);
    }
    public static void OrderIntegratedSelection(List<MaaProcessor.NodeAndParam> nodes,int count) {
        if(count<1 || count>100)throw new InvalidOperationException("育成次数须为1到100次；未执行游戏动作。");
        var plants=nodes.Where(n=>n.Entry=="UmaPlant").ToArray();
        if(plants.Length>1)throw new InvalidOperationException("请只保留一个开种任务，在开种设置中保存育成次数；未执行游戏动作。");
        if(count>1 && plants.Length==1) {
            // Existing harvest/daily tasks run once before the finite loop.
            // Its goal-stop cannot cut off later daily tasks or double-harvest.
            nodes.Remove(plants[0]);nodes.Add(plants[0]);
        }
    }
    public static void Apply(List<MaaProcessor.NodeAndParam> nodes) => Apply(nodes,"");
    public static void Apply(List<MaaProcessor.NodeAndParam> nodes,string instanceId) {
        var resumeCycle=!string.IsNullOrWhiteSpace(instanceId) && RequestedModes.TryRemove(instanceId,out var requested) && requested;
        var plants=nodes.Where(n=>n.Entry=="UmaPlant").ToArray();
        if(plants.Length==0) {
            if(resumeCycle)throw new InvalidOperationException("请选择开种以继续上次连续育成；未启动。");
            return;
        }
        if(plants.Length!=1)throw new InvalidOperationException("请只保留一个开种任务；未启动。");
        if(resumeCycle) {
            var snapshot=ReadResumeSnapshot();
            ConvertPlantNode(plants[0]);
            Inject(plants[0],"UmaSeedCycle",snapshot);
            nodes.Clear();nodes.Add(plants[0]);
            return;
        }
        var path=Path.Combine(UmaPublicRuntime.BackendRoot,"runs","seed-cycle-settings.json");
        var cycle=File.Exists(path) ? JObject.Parse(File.ReadAllText(path)) : new JObject { ["max_cycles"]=1,["targets"]=new JArray() };
        var count=ConfigureIntegratedCycle(cycle);
        OrderIntegratedSelection(nodes,count);
        var harvest=HarvestSettings(nodes);
        if (harvest["preset"] == null) {
            var storePath=Path.Combine(UmaPublicRuntime.BackendRoot,"runs","harvest-presets.json");
            var preset=SharedSkillUse.HarvestSnapshot(File.Exists(storePath)?JObject.Parse(File.ReadAllText(storePath)):null);
            if(preset!=null)harvest["preset"]=preset;
        }
        harvest["update_team"]=false;
        harvest["return_home"]=false;
        foreach(var node in plants) {
            ConvertPlantNode(node);
            Inject(node,"UmaSeedCycle",new JObject { ["cycle"]=cycle,["harvest"]=harvest });
        }
    }
    // Selected tasks already contain the exact frozen list, purchase mode and
    // threshold. A plant-only queue reads its own instance's unchecked Harvest.
    internal static JObject HarvestSettings(IEnumerable<MaaProcessor.NodeAndParam> nodes) {
        var selected = nodes.LastOrDefault(n => n.Entry == "UmaHarvest");
        if (selected == null) {
            var owner = nodes.FirstOrDefault(n => n.Entry == "UmaPlant")?.SourceItem?.OwnerViewModel;
            var task = owner?.TaskItemViewModels.FirstOrDefault(t => t.InterfaceItem?.Entry == "UmaHarvest");
            if (task?.InterfaceItem?.Option is { } options &&
                HarvestLearning.From(MaaProcessor.Interface, options) is { } settings)
                return settings.Snapshot();
            return new JObject { ["learn_skills"] = true };
        }
        var value = JToken.Parse(selected.Param ?? "[]");
        IEnumerable<JToken> entries = value is JArray array ? array.Children() : new[]{value};
        var result = new JObject { ["learn_skills"] = true };
        foreach (var entry in entries) {
            if (entry.Obj("UmaHarvest").Obj("custom_action_param") is not JObject options) continue;
            foreach (var field in new[] { "learn_skills", "refine_skills", "skill_recheck_min_pt", "skill_evolution", "preset" })
                if (options[field] is {} token) result[field] = token.DeepClone();
        }
        return result;
    }
    // Only the user's saved opt-in can adopt an existing autonomous career.
    // Continue uses its original snapshot instead of this fresh-start path.
    private static int ConfigureIntegratedCycle(JObject cycle) {
        cycle["integrated"]=true;
        cycle["adopt_existing"]=cycle["adopt_existing"]?.Type==JTokenType.Boolean && (bool?)cycle["adopt_existing"]==true;
        cycle["resume"]=false;
        return (int?)cycle["max_cycles"] ?? 1;
    }
    private static JObject ReadResumeSnapshot() {
        var connection=JObject.Parse(File.ReadAllText(Path.Combine(AppContext.BaseDirectory,"config","public-connection.json")));
        var endpoint=UmaPublicRuntime.NormalizeAddress((string?)connection["endpoint"]);
        var (state,batchId)=ReadCurrentBatch(endpoint);
        if(state["config"] is not JObject config || config["cycle"] is not JObject
            || config["plant"] is not JObject || config["harvest"] is not JObject)
            throw new InvalidOperationException("旧连续育成设置不完整，未启动。");
        return BuildResumeOptions(config,endpoint,batchId);
    }
    private static (JObject State,string BatchId) ReadCurrentBatch(string endpoint) {
        var port=endpoint.Split(':').Last();
        var scope=Path.GetFullPath(Path.Combine(UmaPublicRuntime.BackendRoot,"runs","seed-cycles",port));
        var latest=Path.Combine(scope,"latest.json");
        if(!File.Exists(latest))throw new InvalidOperationException("当前设备没有可继续的连续育成，请使用开始。");
        var pointer=JObject.Parse(File.ReadAllText(latest));
        var directory=Path.GetFullPath((string?)pointer["directory"] ?? throw new InvalidOperationException("旧任务记录目录缺失，未启动。"));
        if(!string.Equals(Path.GetDirectoryName(directory),scope,StringComparison.OrdinalIgnoreCase)
            || !System.Text.RegularExpressions.Regex.IsMatch(Path.GetFileName(directory),@"^[0-9]+$"))
            throw new InvalidOperationException("旧任务记录目录无效，未启动。");
        var state=JObject.Parse(File.ReadAllText(Path.Combine(directory,"state.json")));
        if((string?)state["endpoint"]!=endpoint)throw new InvalidOperationException("旧连续育成不属于当前设备，未启动。");
        if((string?)state["status"] is "completed" or "ended")
            throw new InvalidOperationException("上次连续育成已结束；请使用开始，按本次设置重新检查当前界面。");
        return (state,Path.GetFileName(directory));
    }
    private static JObject BuildResumeOptions(JObject config,string endpoint,string batchId) {
        // Bind the request to the exact endpoint and numeric directory read above.
        // Keep the ID as text; nanosecond directory names exceed JS integer precision.
        var snapshot=(JObject)config.DeepClone();
        snapshot["cycle"]!["resume"]=true;
        snapshot["resume_target"]=new JObject { ["endpoint"]=endpoint, ["batch_id"]=batchId };
        return snapshot;
    }
    private static void ConvertPlantNode(MaaProcessor.NodeAndParam node) {
        var value=JToken.Parse(node.Param ?? "[]");var rows=value is JArray array ? array : new JArray(value);
        // MaaFramework replaces custom_action_param as a whole. Consolidate
        // the ordered GUI fragments before wrapping them inside plant.
        var plantParts=rows.OfType<JObject>().Select(part=>part["UmaPlant"])
            .OfType<JObject>().ToArray();
        var merged=new JObject();
        JObject? lastParameters=null;
        foreach(var part in plantParts)if(part["custom_action_param"] is JObject parameters) {
            merged.Merge(parameters,new JsonMergeSettings {
                MergeArrayHandling=MergeArrayHandling.Replace,
                MergeNullValueHandling=MergeNullValueHandling.Merge });
            lastParameters=part;
        }
        if(lastParameters!=null) {
            foreach(var part in plantParts)part.Remove("custom_action_param");
            lastParameters["custom_action_param"]=merged;
        }
        foreach(var part in rows.OfType<JObject>())if(part["UmaPlant"] is JObject old) {
            part.Remove("UmaPlant");
            if(old["custom_action"] is JValue action)old["custom_action"]=((string)action!).Replace("UmaPlant","UmaSeedCycle");
            if(old["custom_action_param"] is JObject parameters) {
                var execute=parameters["_execute"]?.DeepClone();parameters.Remove("_execute");
                old["custom_action_param"]=new JObject { ["plant"]=parameters };
                if(execute!=null)old["custom_action_param"]!["_execute"]=execute;
            }
            part["UmaSeedCycle"]=old;
        }
        node.Param=rows.ToString(Formatting.None);node.Entry="UmaSeedCycle";node.Count=1;
    }
    private static void InjectPlantSupport(MaaProcessor.NodeAndParam node,JObject support) {
        var value=JToken.Parse(node.Param ?? "[]");var parts=value is JArray a ? a : new JArray(value);
        JObject? target=null;
        foreach(var part in parts)if(part.Obj("UmaSeedCycle").Obj("custom_action_param") is JObject options) {
            target=options;
            if(options["plant"] is JObject plant)foreach(var field in support.Properties())plant.Remove(field.Name);
        }
        if(target==null)throw new InvalidOperationException("连续任务参数未生成。");
        if(target["plant"] is not JObject)target["plant"]=new JObject();
        foreach(var field in support.Properties())target["plant"]![field.Name]=field.Value.DeepClone();
        node.Param=parts.ToString(Formatting.None);
    }
    internal static JObject BuildAbandonConnection(string? adbPath,string? address) {
        if(string.IsNullOrWhiteSpace(adbPath) || !File.Exists(adbPath))
            throw new InvalidOperationException("请先在设备连接设置中选择当前实际使用的本机模拟器。");
        return new JObject { ["endpoint"]=UmaPublicRuntime.NormalizeAddress(address),["adb_path"]=adbPath };
    }
    private static JObject BuildAbandonRequest(JObject connection) => new() {
        ["action"]="abandon_setup",["connection"]=connection.DeepClone()
    };
    internal static string AbandonResultMessage(JToken? result) {
        var code=result.Str("reason_code");
        if(result.Bool("abandoned")==true && code=="seed_previous_setup_abandoned")
            return "已归档旧开种准备；没有执行游戏动作，也没有启动新任务。确认游戏状态后请另点开始。";
        return code switch {
            "seed_abandon_previous_not_preparation"=>"没有可放弃的未提交开种准备。如需恢复，请继续上次连续育成。",
            "seed_abandon_previous_unverified"=>"旧记录仍存在未核实操作、资源或账号风险，未归档。请继续原批或先核实游戏现场。",
            "seed_abandon_observation_unverified"=>"当前画面无法确认，未放弃。请先在游戏中确认育成状态并回到主页；已有育成请继续原任务或收菜。",
            "seed_abandon_owner_changed"=>"旧任务记录已变化，未放弃；请重新核对后再操作。",
            "device_busy"=>"当前设备正在运行任务，请先停止并等待停止完成。",
            "seed_abandon_read_failed"=>"旧任务记录读取失败，未改原记录；请核对连接和现场，或继续上次连续育成。",
            _=>"未放弃旧准备。请核对当前设备和游戏状态，或继续上次连续育成。"
        };
    }
    private static JObject BuildConflictReview(JObject selected,JObject state,string batchId) {
        var current=state["current"];
        var output=(string?)current?["attempt"]?["output"];
        if((string?)state["status"]!="paused" || (string?)current?["phase"]!="harvest"
            || string.IsNullOrWhiteSpace(output) || Path.GetFileName(output)!="harvest")
            throw new InvalidOperationException("当前设备没有暂停在收菜阶段的任务。");
        return new JObject {
            ["action"]="review_harvest_conflict",["connection"]=selected.DeepClone(),
            ["resume_target"]=new JObject { ["endpoint"]=(string?)selected["endpoint"],["batch_id"]=batchId },
            ["attempt_id"]=Path.GetFileName(Path.GetDirectoryName(output))
        };
    }
    private static async Task<bool> ConfirmReview(Window owner,JObject selected,bool conflict) {
        var dialog=new Window { Title=conflict?"核实收菜账号冲突":"放弃未消耗的开种准备",Width=510,SizeToContent=SizeToContent.Height,
            CanResize=false,WindowStartupLocation=WindowStartupLocation.CenterOwner };
        var layout=new StackPanel { Spacing=14,Margin=new Thickness(20) };
        layout.Children.Add(new TextBlock { Text="当前设备："+(string?)selected["endpoint"],TextWrapping=TextWrapping.Wrap });
        var message=conflict
            ? "请确认已手动登录回原账号、没有手动收菜或更换育成，并已回到游戏主页。程序不会自动核对账号身份。\n只在收菜尚未操作时归档本次中断，保留原批次、进度和消耗。核实不会启动任务或点击游戏。"
            : "仅放弃尚未提交、未消耗资源的旧开种准备。\n请先在游戏中确认当前账号没有需要接管的育成，并手动回到主页。程序只读核实原记录和当前页面，不会代替你点击游戏、退还资源或新开一局；旧回执和进度仍保留。\n如果已有育成或操作未核实，请取消并继续原任务。";
        layout.Children.Add(new TextBlock { Text=message,TextWrapping=TextWrapping.Wrap });
        var actions=new StackPanel { Orientation=Orientation.Horizontal,HorizontalAlignment=HorizontalAlignment.Right,Spacing=10 };
        var cancel=new Button { Content="取消" };var confirm=new Button { Content=conflict?"我已恢复原账号，核实中断":"核实并放弃旧准备" };
        cancel.Click+=(_,_)=>dialog.Close(false);confirm.Click+=(_,_)=>dialog.Close(true);
        actions.Children.Add(cancel);actions.Children.Add(confirm);layout.Children.Add(actions);dialog.Content=layout;
        return await dialog.ShowDialog<bool>(owner);
    }
    public static Control CreateControls(Func<bool> running,Action? resumeCycle=null,Func<JObject>? abandonConnection=null) {
        var root=new StackPanel { Spacing=8,Margin=new Thickness(0,8,0,16) };
        var title=new TextBlock { Text="育成次数",FontSize=15 };
        var count=new NumericUpDown { Minimum=1,Maximum=100,Value=1,FormatString="0",Width=120 };
        var adopt=new CheckBox { Content="等待已有自主育成完成后收菜并继续",IsChecked=false };
        ToolTip.SetTip(adopt,"仅首次发现已有自主育成时等待，不接管普通育成，不重复开种。已有育成收菜后计为第一轮。");
        var save=new Button { Content="保存育成次数及等待设置" };
        var hint=new TextBlock { Text="开始按本次设置重新检查当前界面；只有继续按钮才恢复旧连续进度。未勾等待时1次只开种；勾选等待后，若首次发现已有自主育成，则等待、收菜并计为第一轮（1次也可）；没有已有育成时，1次仍只开种。2次及以上按收菜设置循环种收、达标提前停止，循环本身含收菜，无需另外勾选收菜；另勾选的日活（含单独收菜）仍先执行一次，已单独收取的育成不计入循环。缺TP先用药，确认无药才用萝卜，不买药。",TextWrapping=TextWrapping.Wrap };
        JObject? data=null;
        bool reviewPending=false;
        root.Children.Add(title);root.Children.Add(count);root.Children.Add(adopt);root.Children.Add(save);root.Children.Add(hint);
        if(resumeCycle!=null) {
            var resume=new Button { Content="继续上次连续育成（仅此项 / 原设置）",HorizontalAlignment=HorizontalAlignment.Stretch };
            resume.Click+=(_,_)=> {
                if(running() || reviewPending){hint.Text="当前任务或核实尚未结束，等待结束后才能继续。";return;}
                try{resumeCycle();}catch(Exception error){hint.Text="继续未启动："+error.Message;}
            };
            root.Children.Add(resume);
        }
        if(abandonConnection!=null) {
            var abandon=new Button { Content="放弃未消耗的开种准备…",Margin=new Thickness(0,0,8,6) };
            var account=new Button { Content="核实收菜账号冲突…" };
            ToolTip.SetTip(account,"手动恢复原账号并回主页后，核实尚未执行操作的收菜中断。");
            ToolTip.SetTip(abandon,"仅归档已核实无消耗的开种准备，不会自动放弃已有育成或未知消费。先回到游戏主页。") ;
            async Task Review(bool conflict) {
                if(running() || reviewPending){hint.Text="请等当前任务完全停止后再核实。";return;}
                if(TopLevel.GetTopLevel(root) is not Window owner)return;
                reviewPending=true;account.IsEnabled=abandon.IsEnabled=false;
                try {
                    var selected=abandonConnection();
                    JObject request;
                    if(conflict) {
                        var (state,batchId)=ReadCurrentBatch((string)selected["endpoint"]!);
                        request=BuildConflictReview(selected,state,batchId);
                    } else request=BuildAbandonRequest(selected);
                    if(!await ConfirmReview(owner,selected,conflict))return;
                    if(running() || !JToken.DeepEquals(selected,abandonConnection())) {
                        hint.Text="任务或所选设备已变化，未处理旧记录。";return;
                    }
                    if(conflict)request["confirmed"]=true;
                    var rows=await UmaPublicRuntime.Request(request,"desktop.umaa_seed_cycle");
                    hint.Text=conflict ? (string?)rows.FirstOrDefault()?["message"] ?? "未确认核实结果。" : AbandonResultMessage(rows.FirstOrDefault());
                }catch(InvalidOperationException error){hint.Text=error.Message;}
                catch(Exception){hint.Text="核实未完成，请先核对当前设备和原任务记录。";}
                finally{reviewPending=false;account.IsEnabled=abandon.IsEnabled=true;}
            }
            abandon.Click+=async(_,_)=>await Review(false);
            account.Click+=async(_,_)=>await Review(true);
            var reviews=new WrapPanel();
            reviews.Children.Add(abandon);reviews.Children.Add(account);root.Children.Add(reviews);
        }
        save.Click+=async(_,_)=> {
            if(running()){hint.Text="请停止任务后修改次数；运行中的任务设置保持不变。";return;}
            if(data==null)return;
            var draft=(JObject)data.DeepClone();draft["max_cycles"]=(int)(count.Value ?? 1);draft["integrated"]=true;draft["adopt_existing"]=adopt.IsChecked==true;
            save.IsEnabled=false;
            try {await UmaPublicRuntime.Request(new JObject { ["action"]="save",["settings"]=draft },"desktop.umaa_seed_cycle");data=draft;hint.Text="已保存；直接勾选开种，再点右上角开始。技能和因子沿用收菜设置。"+(adopt.IsChecked==true ? " 已允许等待首次已有自主育成；无需另勾收菜。" : " 不主动接管已有自主育成。") ;}
            catch(Exception error){hint.Text="未保存："+error.Message;}
            finally{save.IsEnabled=true;}
        };
        root.AttachedToVisualTree+=async(_,_)=> {
            try {data=(await UmaPublicRuntime.Request(new JObject { ["action"]="load" },"desktop.umaa_seed_cycle")).FirstOrDefault().RequireObj("settings");count.Value=(decimal)data["max_cycles"]!;adopt.IsChecked=data["adopt_existing"]?.Type==JTokenType.Boolean && (bool?)data["adopt_existing"]==true;}
            catch(Exception error){hint.Text="次数及等待设置读取失败："+error.Message;save.IsEnabled=false;adopt.IsEnabled=false;}
        };
        return root;
    }
    public static Control CreateGoalControls(Func<bool> running) {
        var root=new StackPanel { Spacing=6 };
        var button=new Button { Content="连续育成总目标（可选）…",HorizontalAlignment=HorizontalAlignment.Stretch };
        var status=new TextBlock { TextWrapping=TextWrapping.Wrap };
        root.Children.Add(button);root.Children.Add(status);
        button.Click+=async(_,_)=> {
            if(running()){status.Text="请停止任务后修改目标；运行中的任务设置保持不变。";return;}
            if(TopLevel.GetTopLevel(button) is not Window owner)return;
            button.IsEnabled=false;status.Text="";
            try {
            var response=(await UmaPublicRuntime.Request(new JObject { ["action"]="load" },"desktop.umaa_seed_cycle")).FirstOrDefault();
            var settings=response.RequireObj("settings");var factors=response.RequireArr("factors");
            var draft=(JArray)settings.RequireArr("targets").DeepClone();
            var window=new Window { Title="连续育成总目标 · 全部满足后停止循环",Width=850,Height=680,WindowStartupLocation=WindowStartupLocation.CenterOwner };
            var layout=new DockPanel { Margin=new Thickness(18) };window.Content=layout;
            TextBlock Text(string value)=>new(){Text=value,TextWrapping=TextWrapping.Wrap};
            var footer=new StackPanel { Orientation=Orientation.Horizontal,Spacing=10 };
            var save=new Button { Content="保存目标" };var cancel=new Button { Content="取消" };var clear=new Button { Content="清除总目标，沿用因子方案" };
            footer.Children.Add(save);footer.Children.Add(clear);footer.Children.Add(cancel);DockPanel.SetDock(footer,Dock.Bottom);layout.Children.Add(footer);
            var saveStatus=Text("");DockPanel.SetDock(saveStatus,Dock.Bottom);layout.Children.Add(saveStatus);
            var grid=new Grid { ColumnDefinitions=new("*,*"),ColumnSpacing=16 };layout.Children.Add(grid);
            var left=new DockPanel();var search=new TextBox { Watermark="搜索目标因子" };DockPanel.SetDock(search,Dock.Top);left.Children.Add(search);
            var available=new ListBox { SelectionMode=SelectionMode.Multiple,ItemTemplate=new FuncDataTemplate<JObject>((row,_)=>Text((string?)row?["name"] ?? "")) };
            var add=new Button { Content="添加选中因子 →" };DockPanel.SetDock(add,Dock.Bottom);left.Children.Add(add);left.Children.Add(available);grid.Children.Add(left);
            var selected=new StackPanel { Spacing=8 };var scroll=new ScrollViewer { Content=selected };Grid.SetColumn(scroll,1);grid.Children.Add(scroll);
            void Render() {
                selected.Children.Clear();
                foreach(var target in draft.OfType<JObject>().ToArray()) {
                    var key=(string)target["key"]!;var row=new StackPanel { Orientation=Orientation.Horizontal,Spacing=8 };
                    var label=Text((string?)factors.OfType<JObject>().FirstOrDefault(f=>(string?)f["key"]==key)?["name"] ?? key);label.Width=170;
                    var stars=new NumericUpDown { Minimum=1,Maximum=3,Value=(decimal)target["min_stars"]!,FormatString="0",Width=70 };
                    var remove=new Button { Content="移除" };stars.ValueChanged+=(_,_)=>target["min_stars"]=(int)(stars.Value ?? 1);
                    remove.Click+=(_,_)=>{draft.Remove(target);Render();};
                    foreach(var control in new Control[]{label,Text("至少"),stars,Text("星"),remove})row.Children.Add(control);selected.Children.Add(row);
                }
            }
            void Filter()=>available.ItemsSource=factors.OfType<JObject>().Where(f=>((string?)f["name"] ?? "").Contains(search.Text ?? "",StringComparison.OrdinalIgnoreCase)).ToArray();
            search.TextChanged+=(_,_)=>Filter();add.Click+=(_,_)=>{foreach(var row in available.SelectedItems?.OfType<JObject>() ?? Array.Empty<JObject>())if(!draft.OfType<JObject>().Any(t=>(string?)t["key"]==(string?)row["key"]))draft.Add(new JObject { ["key"]=row["key"]!.DeepClone(),["min_stars"]=3 });Render();};
            async Task Save() {
                save.IsEnabled=false;clear.IsEnabled=false;
                try {
                settings["targets"]=draft.DeepClone();settings["integrated"]=true;
                await UmaPublicRuntime.Request(new JObject { ["action"]="save",["settings"]=settings },"desktop.umaa_seed_cycle");window.Close();
                } catch(Exception error){saveStatus.Text="未保存："+error.Message;}
                finally{save.IsEnabled=true;clear.IsEnabled=true;}
            }
            save.Click+=async(_,_)=>await Save();clear.Click+=async(_,_)=>{draft.Clear();await Save();};cancel.Click+=(_,_)=>window.Close();
            Render();Filter();await window.ShowDialog(owner);
            } catch(Exception error){status.Text="目标读取失败："+error.Message;}
            finally{button.IsEnabled=true;}
        };
        return root;
    }
    public static void SelfTest() {
        var connection=new JObject { ["endpoint"]="127.0.0.1:5555",["adb_path"]="test" };
        var abandonRequest=BuildAbandonRequest(connection);
        var review=BuildConflictReview(connection,new JObject {
            ["status"]="paused",["current"]=new JObject { ["phase"]="harvest",
                ["attempt"]=new JObject { ["output"]=Path.Combine("tasks","456","harvest") } }
        },"123");
        if(review["confirmed"]!=null || (string?)review["attempt_id"]!="456"
            || (string?)review["resume_target"]?["batch_id"]!="123"
            || (string?)review["resume_target"]?["endpoint"]!="127.0.0.1:5555")
            throw new Exception("核实中断必须绑定原设备、批次、收菜记录并等待用户确认。");
        if((string?)abandonRequest["action"]!="abandon_setup" || !JToken.DeepEquals(abandonRequest["connection"],connection))
            throw new Exception("放弃旧准备请求没有绑定已选设备。");
        connection["endpoint"]="127.0.0.1:5557";
        if((string?)abandonRequest["connection"]?["endpoint"]!="127.0.0.1:5555")
            throw new Exception("放弃旧准备请求的连接快照发生变化。");
        if(!AbandonResultMessage(new JObject{["abandoned"]=true,["reason_code"]="seed_previous_setup_abandoned"}).Contains("另点开始")
            || !AbandonResultMessage(new JObject{["abandoned"]=false,["reason_code"]="seed_abandon_observation_unverified"}).Contains("主页")
            || AbandonResultMessage(new JObject{["abandoned"]=false,["reason_code"]="unknown",["message"]="synthetic-private-path"}).Contains("synthetic-private-path"))
            throw new Exception("放弃旧准备结果提示错误。");
        var harvestOption=new MaaProcessor.NodeAndParam{Entry="UmaHarvest",Param="[{\"UmaHarvest\":{\"custom_action_param\":{\"learn_skills\":true}}},{\"UmaHarvest\":{\"custom_action_param\":{\"learn_skills\":false}}},{\"UmaHarvest\":{\"custom_action_param\":{\"update_team\":true}}}]"};
        if(HarvestSettings(new[]{harvestOption}).Bool("learn_skills") != false || HarvestSettings(Array.Empty<MaaProcessor.NodeAndParam>()).Bool("learn_skills") != true)
            throw new Exception("连续育成未保留收菜的技能学习选项。");
        harvestOption.Param="{\"UmaHarvest\":{\"custom_action_param\":{\"learn_skills\":true}}}";
        if(HarvestSettings(new[]{harvestOption}).Bool("learn_skills") != true)throw new Exception("连续育成默认学习选项失效。");
        foreach(var count in new[]{1,2}) {
            var old=new JObject { ["max_cycles"]=count };
            if(ConfigureIntegratedCycle(old)!=count || (bool?)old["adopt_existing"]!=false || (bool?)old["resume"]!=false)
                throw new Exception("旧开种默认不采用已有育成。");
            var opted=new JObject { ["max_cycles"]=count,["adopt_existing"]=true,["resume"]=true };
            if(ConfigureIntegratedCycle(opted)!=count || (bool?)opted["adopt_existing"]!=true || (bool?)opted["resume"]!=false)
                throw new Exception("等待首次自主育成选项未传入连续任务。");
        }
        var node=new MaaProcessor.NodeAndParam { Entry="UmaSeedCycle",Param="[{\"UmaSeedCycle\":{\"custom_action_param\":{\"plant\":{\"trainee\":\"vodka\"},\"cycle\":{\"targets\":[{\"key\":\"old\"}]}}}},{\"UmaSeedCycle\":{\"custom_action_param\":{\"plant\":{\"scenario\":\"arc\"},\"cycle\":{\"targets\":[{\"key\":\"old2\"}]}}}}]" };
        Inject(node,"UmaSeedCycle",new JObject { ["cycle"]=new JObject { ["targets"]=new JArray(new JObject { ["key"]="blue:耐力",["min_stars"]=3 }) } });
        InjectPlantSupport(node,new JObject { ["support_deck"]=3,["borrow_card_id"]=30028 });
        var merged=new JObject();foreach(var part in JArray.Parse(node.Param!))merged.Merge(part);
        var options=merged["UmaSeedCycle"]!["custom_action_param"]!;
        if((string?)options["plant"]?["trainee"]!="vodka" || (string?)options["plant"]?["scenario"]!="arc"
            || (int?)options["plant"]?["support_deck"]!=3 || (int?)options["plant"]?["borrow_card_id"]!=30028
            || ((JArray)options["cycle"]!["targets"]!).Count!=1)
            throw new Exception("连续任务的原开种设置／目标快照合并错误。");
        var saved=new JObject { ["cycle"]=new JObject(), ["plant"]=new JObject(), ["harvest"]=new JObject() };
        const string batchId="1797130298667780123";
        Inject(node,"UmaSeedCycle",BuildResumeOptions(saved,"127.0.0.1:5555",batchId));
        var bound=JArray.Parse(node.Param!).Last!["UmaSeedCycle"]!["custom_action_param"]!;
        if((bool?)bound["cycle"]?["resume"]!=true
            || (string?)bound["resume_target"]?["batch_id"]!=batchId
            || (string?)bound["resume_target"]?["endpoint"]!="127.0.0.1:5555"
            || saved["resume_target"]!=null || saved["cycle"]?["resume"]!=null)
            throw new Exception("连续育成恢复请求必须绑定原设备和原批次。");
    }
}
