using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.ComponentModel;
using System.Security.Cryptography;
using System.Text;
using Avalonia.Threading;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Templates;
using Avalonia.Layout;
using Avalonia.Media;
using MFAAvalonia.Extensions.MaaFW;
using UmaCutPanel;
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
    public static void Apply(List<MaaProcessor.NodeAndParam> nodes,string instanceId) => Apply(nodes,instanceId,null);
    internal static void Apply(List<MaaProcessor.NodeAndParam> nodes,string instanceId,Action<string>? warn) {
        var resumeCycle=!string.IsNullOrWhiteSpace(instanceId) && RequestedModes.TryRemove(instanceId,out var requested) && requested;
        var plants=nodes.Where(n=>n.Entry=="UmaPlant").ToArray();
        if(plants.Length==0) {
            if(resumeCycle)throw new InvalidOperationException("请选择开种并点击「继续原任务」。");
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
        // First freeze explicitly selected harvest options. A separate harvest
        // after this cycle could only recheck the just-collected crop.
        if (cycle.Bool("harvest_after_single")==true && nodes.Any(n=>n.Entry=="UmaHarvest")) {
            if (cycle.Bool("adopt_existing")==true) {
                nodes.RemoveAll(n=>n.Entry=="UmaHarvest");
                warn?.Invoke("已合并「收菜」和「开种」。已有自主育成计入本次，收菜后不再开新局。");
            } else {
                foreach (var independent in nodes.SkipWhile(n=>n!=plants[0]).Where(n=>n.Entry=="UmaHarvest").ToArray()) {
                    nodes.Remove(independent);
                    nodes.Insert(nodes.IndexOf(plants[0]),independent);
                }
            }
        }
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
        var count=(int?)cycle["max_cycles"] ?? 1;
        cycle["integrated"]=true;
        cycle["adopt_existing"]=cycle["adopt_existing"]?.Type==JTokenType.Boolean && (bool?)cycle["adopt_existing"]==true;
        cycle["harvest_after_single"]=count==1 && cycle["harvest_after_single"]?.Type==JTokenType.Boolean && (bool?)cycle["harvest_after_single"]==true;
        cycle["resume"]=false;
        return count;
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
    private sealed record Batch(JObject State,string Id,string Digest)
    {
        public bool Pending => (string?)State["status"] is "running" or "paused";
        public string Phase => (string?)State.SelectToken("current.phase") ?? "";
        public string Stage => (string?)State["status"] switch
        {
            "completed" => "已完成",
            "ended" => "已结束",
            _ => Phase switch
            {
                "plant" => "开种准备",
                "wait" => "等待育成",
                "harvest" => "收菜与因子",
                _ => "待核对"
            }
        };
        public string Summary
        {
            get
            {
                string Number(string path) => State.SelectToken(path) is JValue { Type: JTokenType.Integer } v ? v.ToString() : "—";
                return $"已完成 {Number("completed_cycles")} / {Number("config.cycle.max_cycles")} 局  ·  " +
                       $"已记录 {Number("tp_spent")} TP、{Number("jewel_spent")} 萝卜";
            }
        }
        public string Hint => (string?)State["reason"] switch
        {
            "seed_already_collected" => "已确认空仓，未多计收菜次数。可以按本次设置开始。",
            "operator_abandon_preparation" => "已放弃未提交的准备，原记录已保留。",
            _ when !Pending => "按本次设置开始时会先检查游戏里是否已有育成。",
            "seed_account_requires_user" or "account_connection_conflict" when Phase=="plant" =>
                "账号连接中断。请先恢复原账号，核对游戏进度后再继续。",
            "seed_account_requires_user" or "account_connection_conflict" => "请先恢复原账号。收菜入口中断可核实账号冲突。",
            "seed_scenario_observation_unverified" =>
                "开种页面尚未切换到预期步骤。等画面稳定后点「继续原任务」，原进度已保留。",
            "seed_input_unconfirmed" =>
                "上次点击结果未确认，未重复点击。请核对游戏进度和消耗，已手动处理完才归档。",
            "seed_uncertain_input_or_account_pause" or "tp_refill_result_unverified" =>
                "有操作尚未核实。请检查实际消耗，已手动处理完才归档。",
            "seed_crop_missing_not_a_completed_cycle" => "未找到原育成。若已手动收完，请回主页后归档。",
            _ when Phase=="plant" => "继续会沿用原设置。未消耗的准备可回主页后放弃。",
            _ => "可接着上次进度收菜。若已手动处理完，请回游戏主页后归档。"
        };
    }

    private static Batch? ReadBatch(string endpoint) {
        var port=endpoint.Split(':').Last();
        var scope=Path.GetFullPath(Path.Combine(UmaPublicRuntime.BackendRoot,"runs","seed-cycles",port));
        var latest=Path.Combine(scope,"latest.json");
        if(!File.Exists(latest)) return null;
        var pointer=JObject.Parse(File.ReadAllText(latest));
        var directory=Path.GetFullPath((string?)pointer["directory"] ?? throw new InvalidOperationException("旧任务记录目录缺失，未启动。"));
        if(!string.Equals(Path.GetDirectoryName(directory),scope,StringComparison.OrdinalIgnoreCase)
            || !System.Text.RegularExpressions.Regex.IsMatch(Path.GetFileName(directory),@"^[0-9]+$"))
            throw new InvalidOperationException("旧任务记录目录无效，未启动。");
        var bytes=File.ReadAllBytes(Path.Combine(directory,"state.json"));
        var state=JObject.Parse(Encoding.UTF8.GetString(bytes).TrimStart('\uFEFF'));
        if((string?)state["endpoint"]!=endpoint)
            throw new InvalidOperationException("这条记录不属于当前设备，请重新选择模拟器。");
        if((string?)state["status"] is not ("completed" or "ended" or "running" or "paused"))
            throw new InvalidOperationException("上次育成记录的状态无法识别。");
        return new Batch(state, Path.GetFileName(directory), Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant());
    }

    private static (JObject State,string BatchId) ReadCurrentBatch(string endpoint) {
        var batch=ReadBatch(endpoint) ?? throw new InvalidOperationException("当前设备没有可继续的育成，请使用开始。");
        if(!batch.Pending)throw new InvalidOperationException("上次育成已结束，请使用开始。");
        return (batch.State,batch.Id);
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
            "seed_abandon_previous_not_preparation"=>"没有可放弃的未提交开种准备。如需恢复，请继续原任务。",
            "seed_abandon_previous_unverified"=>"旧记录仍存在未核实操作、资源或账号风险，未归档。请继续原任务，已手动处理的可回主页归档。",
            "seed_abandon_observation_unverified"=>"当前画面无法确认，未放弃。请先在游戏中确认育成状态并回到主页；已有育成请继续原任务或收菜。",
            "seed_abandon_owner_changed"=>"旧任务记录已变化，未放弃；请重新核对后再操作。",
            "device_busy"=>"当前设备正在运行任务，请先停止并等待停止完成。",
            "seed_abandon_read_failed"=>"旧任务记录读取失败，未改原记录；请核对连接和现场，或点「继续原任务」。",
            _=>"未放弃旧准备。请核对当前设备和游戏状态，或点「继续原任务」。"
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
    private enum Review { Inspect, Abandon, Conflict, Archive }

    private static async Task<bool> ConfirmReview(Window owner, JObject selected, Review action, Batch batch)
    {
        var (title, message, button) = action switch
        {
            Review.Archive => ("归档上次育成？",
                "仅在你已自行处理原育成并核对消耗后使用。归档会保留历史、已用资源和未确认的回执，之后不能再继续原批次。\n\n程序只检查游戏主页，不点击游戏。归档后请另点「开始任务」按新设置执行。",
                "我已处理完，确认归档"),
            Review.Conflict => ("核实收菜账号冲突",
                "请先恢复原账号并回到主页。仅适用于还没有手动收菜或更换育成的情况。核实后保留原批次和消耗，不会自动启动。","我已恢复原账号，核实中断"),
            _ => ("放弃未消耗的开种准备？",
                "只放弃未提交、未消耗资源的准备。请确认没有需要接管的育成并回到主页。已保存的配置和历史记录都会保留。","核实并放弃旧准备")
        };
        var dialog=new Window { Title=title,Width=504,SizeToContent=SizeToContent.Height,
            CanResize=false,WindowStartupLocation=WindowStartupLocation.CenterOwner };
        var layout=new StackPanel { Spacing=14,Margin=new Thickness(20) };
        PacerPolishTheme.Install(dialog);
        PacerPolishTheme.Bind(layout, Avalonia.Controls.Documents.TextElement.ForegroundProperty, PacerPolishTheme.Text);
        PacerPolishTheme.Bind(layout, Panel.BackgroundProperty, PacerPolishTheme.Panel);
        PacerPolishTheme.Bind(dialog, Window.BackgroundProperty, PacerPolishTheme.Panel);
        layout.Children.Add(new TextBlock { Text=$"设备 {(string?)selected["endpoint"]}   ·   {batch.Stage}", FontWeight=FontWeight.SemiBold });
        layout.Children.Add(new TextBlock { Text=batch.Summary, TextWrapping=TextWrapping.Wrap });
        layout.Children.Add(new TextBlock { Text=message,TextWrapping=TextWrapping.Wrap });
        var actions=new StackPanel { Orientation=Orientation.Horizontal,HorizontalAlignment=HorizontalAlignment.Right,Spacing=10 };
        var cancel=new Button { Content="取消",IsCancel=true };
        var confirm=new Button { Content=button };
        PacerPolishTheme.Secondary(cancel);
        PacerPolishTheme.Primary(confirm);
        cancel.Click+=(_,_)=>dialog.Close(false);confirm.Click+=(_,_)=>dialog.Close(true);
        actions.Children.Add(cancel);actions.Children.Add(confirm);layout.Children.Add(actions);dialog.Content=layout;
        return await dialog.ShowDialog<bool>(owner);
    }

    internal static Control RecoveryPanel(Func<bool> running, Action? resumeCycle, Func<JObject> connection,
                                          INotifyPropertyChanged? ownerState=null)
    {
        var panel=new StackPanel { Name="SeedRecoveryPanel", Spacing=9 };
        var title=new TextBlock { Name="SeedRecoveryTitle",Text="上次育成",FontSize=15,FontWeight=FontWeight.SemiBold };
        var summary=new TextBlock { Name="SeedRecoverySummary", TextWrapping=TextWrapping.Wrap, IsVisible=false };
        var guidance=new TextBlock { Name="SeedRecoveryHint", TextWrapping=TextWrapping.Wrap, Opacity=.9 };
        var outcome=new TextBlock { Name="SeedRecoveryResult",TextWrapping=TextWrapping.Wrap, IsVisible=false };
        var status=new TextBlock { Name="SeedRecoveryPhase", FontSize=12, FontWeight=FontWeight.SemiBold };
        var badge=new Border { Child=status,Padding=new Thickness(8,3),CornerRadius=new CornerRadius(9),
            VerticalAlignment=VerticalAlignment.Center, HorizontalAlignment=HorizontalAlignment.Right };
        var heading=new Grid { ColumnDefinitions = new ColumnDefinitions("*,Auto"), ColumnSpacing=6 };
        heading.Children.Add(title);
        Grid.SetColumn(badge,1);
        heading.Children.Add(badge);
        var card=new Border { BorderThickness=new Thickness(1),Name="SeedRecoveryCard",
            Padding=new Thickness(14,12,12,9),CornerRadius=new CornerRadius(10),Child=panel };
        PacerPolishTheme.Install(card);
        PacerPolishTheme.Bind(card,Border.BackgroundProperty,PacerPolishTheme.Panel);
        PacerPolishTheme.Bind(card,Border.BorderBrushProperty,PacerPolishTheme.Line);
        PacerPolishTheme.Bind(title,TextBlock.ForegroundProperty,PacerPolishTheme.Text);
        PacerPolishTheme.Bind(summary,TextBlock.ForegroundProperty,PacerPolishTheme.Text);
        PacerPolishTheme.Bind(guidance,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
        PacerPolishTheme.Bind(outcome,TextBlock.ForegroundProperty,PacerPolishTheme.Accent);
        var tools=new WrapPanel();
        Button Tool(string key,string text)
        {
            var button=new Button { Name="SeedRecovery"+key, Content=text,Margin=new Thickness(0,0,8,5),
                MinHeight=32, Padding=new Thickness(11,5),CornerRadius=new CornerRadius(6) };
            if(key=="Resume") PacerPolishTheme.Primary(button);
            else PacerPolishTheme.Secondary(button);
            button.Padding=new Thickness(10,5);
            button.MinHeight=32;
            button.FontSize=13;
            tools.Children.Add(button);
            return button;
        }
        var resume=Tool("Resume","继续原任务");
        var check=Tool("Inspect","重新检测游戏状态");
        var archive=Tool("Archive","归档并重新开始…");
        var abandon=Tool("Abandon","放弃未消耗的开种准备…");
        var account=Tool("Conflict","核实收菜账号冲突…");
        ToolTip.SetTip(check,"只识别当前画面，不点击、不切号、不修改进度。");
        ToolTip.SetTip(resume,"只按本批原设置继续，不会重跑其他日活。");
        ToolTip.SetTip(archive,"手动处理完后使用。保留历史和消耗，归档后另点开始。");
        panel.Children.Add(heading);panel.Children.Add(summary);panel.Children.Add(guidance);
        panel.Children.Add(tools);panel.Children.Add(outcome);
        bool reviewing=false;
        IDisposable? badgeTone=null, phaseTone=null;
        Batch? shown=null;
        string? shownEndpoint=null;
        void Result(string? text)
        {
            outcome.Text=text;
            outcome.IsVisible=!string.IsNullOrWhiteSpace(text);
        }
        void Refresh()
        {
            shown=null;shownEndpoint=null;
            badge.IsVisible=false;
            summary.IsVisible=false;
            try
            {
                shownEndpoint=connection().Value<string>("endpoint") ?? throw new InvalidOperationException("请选择模拟器。");
                shown=ReadBatch(shownEndpoint);
                if(shown==null)
                    guidance.Text="当前设备没有待处理记录。可以直接开始或检测游戏画面。";
                else
                {
                    badge.IsVisible=true;
                    status.Text=shown.Stage;
                    badgeTone?.Dispose(); phaseTone?.Dispose();
                    phaseTone=status.Bind(TextBlock.ForegroundProperty,new Avalonia.Markup.Xaml.MarkupExtensions.DynamicResourceExtension(
                        shown.Pending ? PacerPolishTheme.Warn : PacerPolishTheme.Ok));
                    badgeTone=badge.Bind(Border.BackgroundProperty,new Avalonia.Markup.Xaml.MarkupExtensions.DynamicResourceExtension(
                        shown.Pending ? PacerPolishTheme.WarnSoft : PacerPolishTheme.OkSoft));
                    summary.Text=shown.Summary;
                    summary.IsVisible=true;
                    guidance.Text=shown.Hint;
                }
            }
            catch(InvalidOperationException error) { guidance.Text=error.Message; }
            catch(Exception e) when(e is IOException or UnauthorizedAccessException or JsonException)
            { guidance.Text="暂时读不到上次开种记录，其他日活仍可单独执行。"; }
            var pending=shown?.Pending==true;
            resume.IsVisible=pending && resumeCycle!=null;
            archive.IsVisible=pending;
            abandon.IsVisible=pending && shown?.Phase=="plant" && shown.State.SelectToken("current.attempt") is JObject;
            account.IsVisible=pending && shown?.Phase=="harvest" &&
                (string?)shown.State["reason"] is "seed_account_requires_user" or "account_connection_conflict";
            tools.IsEnabled=!reviewing;
            if(running() && !reviewing)guidance.Text="当前任务正在运行，结束后可检测或处理上次育成。";
        }
        bool SameRecord(JObject selected,Batch? expected)
        {
            var endpoint=selected.Value<string>("endpoint");
            if(endpoint==null || endpoint!=shownEndpoint || !JToken.DeepEquals(selected,connection()))return false;
            var fresh=ReadBatch(endpoint);
            return expected!=null && fresh?.Id==expected.Id && fresh.Digest==expected.Digest && fresh.Pending;
        }
        const string changed="设备或进度已变化，请核对后再操作。";
        resume.Click+=(_,_)=>{
            try
            {
                if(running() || reviewing){Result("请先停止当前任务。");return;}
                if(!SameRecord(connection(),shown)){Refresh();Result(changed);return;}
                resumeCycle?.Invoke();
            }
            catch(InvalidOperationException error){Result(error.Message);}
            catch(Exception){Result("未能读取原任务，请核对当前设备和进度。");}
        };
        async Task InspectOrResolve(Review action)
        {
            if(reviewing || running()){Result("请等当前任务停止后再操作。");return;}
            var batch=shown;
            reviewing=true;
            tools.IsEnabled=false;
            Result(null);
            try
            {
                var selected=connection();
                JObject request;
                if(action==Review.Inspect)
                {
                    request=new JObject { ["action"]="inspect_current", ["connection"]=selected.DeepClone() };
                }
                else
                {
                    if(batch==null || !SameRecord(selected,batch)){Result(changed);return;}
                    if(TopLevel.GetTopLevel(panel) is not Window owner)return;
                    request=action switch
                    {
                        Review.Conflict => BuildConflictReview(selected,batch.State,batch.Id),
                        Review.Archive => new JObject { ["action"]="archive_handled",["connection"]=selected.DeepClone(),
                            ["batch_id"]=batch.Id,["state_sha256"]=batch.Digest },
                        _ => BuildAbandonRequest(selected)
                    };
                    if(action==Review.Abandon)request["batch_id"]=batch.Id;
                    if(!await ConfirmReview(owner,selected,action,batch))return;
                    if(running() || !SameRecord(selected,batch)){Result(changed);return;}
                    if(action!=Review.Abandon)request["confirmed"]=true;
                }
                Result(action==Review.Inspect ? "正在检测当前游戏画面…" : "正在核对旧记录和游戏主页…");
                var rows=await UmaPublicRuntime.Request(request,"desktop.umaa_seed_cycle");
                if(!JToken.DeepEquals(selected,connection())){Result("设备已切换，请重新检测当前设备。");return;}
                Result(action==Review.Abandon ? AbandonResultMessage(rows.FirstOrDefault()) :
                    (string?)rows.FirstOrDefault()?["message"] ?? "没有收到检测结果，请重新检测。");
            }
            catch(InvalidOperationException error){Result(error.Message);}
            catch(Exception){Result("操作未完成，请核对设备和进度后重试。");}
            finally{reviewing=false;Refresh();}
        }
        check.Click+=async(_,_)=>await InspectOrResolve(Review.Inspect);
        archive.Click+=async(_,_)=>await InspectOrResolve(Review.Archive);
        abandon.Click+=async(_,_)=>await InspectOrResolve(Review.Abandon);
        account.Click+=async(_,_)=>await InspectOrResolve(Review.Conflict);
        void SelectionChanged(object? sender, PropertyChangedEventArgs e)
        {
            if(e.PropertyName is "CurrentDevice" or "IsRunning")
                Dispatcher.UIThread.Post(()=>{ if(!reviewing){Result(null);Refresh();} });
        }
        panel.AttachedToVisualTree+=(_,_)=>{
            if(ownerState!=null) ownerState.PropertyChanged+=SelectionChanged;
            Refresh();
        };
        panel.DetachedFromVisualTree+=(_,_)=>{ if(ownerState!=null) ownerState.PropertyChanged-=SelectionChanged; };
        return card;
    }

    public static Control CreateControls(Func<bool> running,Action? resumeCycle=null,Func<JObject>? abandonConnection=null)
        => CreateControls(running,resumeCycle,abandonConnection,null);

    internal static Control CreateControls(Func<bool> running,Action? resumeCycle,Func<JObject>? abandonConnection,
                                           INotifyPropertyChanged? ownerState) {
        var root=new StackPanel { Spacing=8,Margin=new Thickness(0,8,0,16) };
        if(abandonConnection!=null)
            root.Children.Add(RecoveryPanel(running,resumeCycle,abandonConnection,ownerState));
        root.Children.Add(CycleSettings(running,req=>UmaPublicRuntime.Request(req,"desktop.umaa_seed_cycle")));
        return root;
    }
    internal static Control CycleSettings(Func<bool> running, Func<JObject,Task<JArray>> request) {
        var root=new StackPanel { Spacing=8 };
        var title=new TextBlock { Text="育成次数",FontSize=15,FontWeight=FontWeight.SemiBold };
        var count=new NumericUpDown { Name="SeedCycleCount",Minimum=1,Maximum=100,Value=1,FormatString="0",Width=120 };
        var single=new CheckBox { Name="SeedHarvestAfterSingle",Content="新开 1 局，完成后自动收菜",IsChecked=false };
        var adopt=new CheckBox { Name="SeedAdoptExisting",Content="等待已有自主育成，收菜后计为第 1 局",IsChecked=false };
        ToolTip.SetTip(adopt,"仅首次发现已有自主育成时等待，不重复开种。已有育成收菜后计为第一轮。");
        var save=new Button { Name="SeedCycleSave",Content="保存育成次数和收菜设置",IsEnabled=false };
        var hint=new TextBlock { Name="SeedCycleHint",TextWrapping=TextWrapping.Wrap };
        JObject? data=null;
        root.Children.Add(title);root.Children.Add(count);root.Children.Add(single);root.Children.Add(adopt);root.Children.Add(save);root.Children.Add(hint);
        void Explain(bool saved=false) {
            var one=(count.Value ?? 1)==1;
            single.IsVisible=one;
            var mode=!one ? "每局完成后自动收菜，达到总目标会提前停止。"
                : single.IsChecked==true ? "新开 1 局，自动收菜后停止。" : "新开 1 局后停止，不等待收菜。";
            var existing=adopt.IsChecked==true
                ? (one ? "若已有自主育成，只收已有这一局。" : "已有自主育成计入总次数。")
                : "不主动接管已有自主育成。";
            hint.Text=(saved?"已保存。":"")+mode+existing+
                (!one || single.IsChecked==true || adopt.IsChecked==true ? "沿用「收菜」设置，只需勾选「开种」。" : "");
        }
        count.ValueChanged+=(_,_)=>Explain();
        single.IsCheckedChanged+=(_,_)=>Explain();
        adopt.IsCheckedChanged+=(_,_)=>Explain();
        Explain();
        save.Click+=async(_,_)=> {
            if(running()){hint.Text="请停止任务后再修改开种设置。";return;}
            if(data==null)return;
            var draft=(JObject)data.DeepClone();
            draft["max_cycles"]=(int)(count.Value ?? 1);
            draft["adopt_existing"]=adopt.IsChecked==true;
            draft["harvest_after_single"]=single.IsChecked==true;
            ConfigureIntegratedCycle(draft);
            root.IsEnabled=false;
            try {
                await request(new JObject { ["action"]="save",["settings"]=draft });
                data=draft;
                single.IsChecked=(bool)draft["harvest_after_single"]!;
                Explain(true);
            }
            catch(Exception error){hint.Text="未保存："+error.Message;}
            finally{root.IsEnabled=true;}
        };
        root.AttachedToVisualTree+=async(_,_)=> {
            root.IsEnabled=false;
            try {
                data=(await request(new JObject { ["action"]="load" })).FirstOrDefault().RequireObj("settings");
                count.Value=ConfigureIntegratedCycle(data);
                adopt.IsChecked=(bool)data["adopt_existing"]!;
                single.IsChecked=(bool)data["harvest_after_single"]!;
                Explain();
                save.IsEnabled=root.IsEnabled=true;
            }
            catch(Exception error){hint.Text="开种设置读取失败："+error.Message;}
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
