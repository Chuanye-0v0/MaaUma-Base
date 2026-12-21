using System;
using System.Collections.Generic;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Media;
using UmaCutPanel;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWorkflowLibraryView
{
    private readonly ComboBox scenarios = new() { Name="WorkflowScenario", Width=110, Height=32, MinHeight=0 };
    private readonly Button advancedFlowButton;
    private readonly Control legacyModeField;
    private const string Regular="direct_career", ParentPlan="parent_career";
    private const string CustomPrefix="custom/";
    internal static string PurposeOf(JObject? b) => (string?)b?["purpose_id"]??Regular;
    internal static string TypeLabel(string? id) => id switch {
        Regular=>"常规",ParentPlan=>"种马","cut_preserve"=>"刷切保留","cut_then_career"=>"刷切续养",
        "ss_sieve_cycle"=>"SS 筛局","ace_career_cycle"=>"筛选后养",_=>"自定义"
    };
    private static string TaggedName(JObject b) => $"〔{TypeLabel(PurposeOf(b))}〕{b["name"]}";
    private bool IsVisiblePlan(JObject b)=>UmaWorkflowLibraryModel.IsPublicPurpose(PurposeOf(b))
        || (advancedAvailable && ScenarioOf(b)=="larc" && UmaWorkflowLibraryModel.IsBuiltinMode(PurposeOf(b)));
    private bool ConfirmPlanIsVisible(string id)=>id.StartsWith(CustomPrefix,StringComparison.Ordinal)
        ?ShowAdvanced && Modes.Any(m=>m.Str("id")==id[CustomPrefix.Length..])
        :ScenarioBuilds.Any(b=>b.Str("id")==id);

    private void ChoosePlan(string id)
    {
        if(!ConfirmPlanIsVisible(id))return;
        needsPurpose=false;
        if(id.StartsWith(CustomPrefix,StringComparison.Ordinal)){
            modeId=id[CustomPrefix.Length..];
            profileId=Mode().Str("selected_profile_id")??Mode().Arr("profiles")?.First?.Value<string>("id");
        }else{
            profileId=buildId=id;
            modeId=PurposeOf(ActiveBuild());
            library["selected_build_id"]=id;
        }
        library["selected_mode_id"]=modeId;
        LoadSelection();
    }

    private JObject BlankScenario(string id)
    {
        var stem=id=="uaf"?"UAF · 默认方案":"凯旋门 · 默认方案";
        var name=stem;
        for(int i=2;BuildNameExists(library,name,scenario:id,purpose:Regular);i++)name=stem+" "+i;
        var blank=UmaWorkflowLibraryModel.CreateBlankBuild(name,id=="larc"?newPolicyDefaultsByMode:null);
        UmaWorkflowLibraryModel.SetPlanType(blank,id,Regular);
        library.RequireArr("builds").Add(blank);
        return blank;
    }
    private void InitTypedSelection()
    {
        lastScenarioBuild.Clear();
        buildId=library.Str("selected_build_id");
        var selected=library.Str("selected_mode_id");
        var original=Build();
        // Production V2 replies are migrated in the store. Retain untyped local fixtures.
        if(original!=null&&original["purpose_id"]==null && UmaWorkflowLibraryModel.IsBuiltinMode(selected))
            original["purpose_id"]=selected;
        if(ShowAdvanced && selected!=null && Modes.Any(m=>m.Str("id")==selected)){
            modeId=selected;
            profileId=Mode().Str("selected_profile_id")??Mode().Arr("profiles")?.First?.Value<string>("id");
            return;
        }
        needsPurpose=(original!=null&&!IsVisiblePlan(original)) || (selected!=null&&!CanPickPurpose(selected));
        var plan=original!=null&&IsVisiblePlan(original)?original:
            Builds.FirstOrDefault(b=>IsVisiblePlan(b)&&ScenarioOf(b)==ScenarioOf(original))
            ??Builds.FirstOrDefault(IsVisiblePlan)??BlankScenario("larc");
        profileId=buildId=plan.Str("id");
        modeId=PurposeOf(plan);
    }
    private void RefreshPlanPicker()
    {
        var rows=new List<object>();
        LibraryChoice? active=null;
        void Group(string label) => rows.Add(new ComboBoxItem {Content=label,IsEnabled=false,MinHeight=24,
            Padding=new Thickness(8,2),FontWeight=FontWeight.SemiBold,FontSize=12});
        foreach(var (id,name) in UmaWorkflowLibraryModel.VisibleModes(ShowAdvanced))
        {
            var plans=ScenarioBuilds.Where(b=>PurposeOf(ActiveBuild(b.Str("id")))==id).ToArray();
            if(plans.Length==0)continue;
            Group(name);
            foreach(var plan in plans){
                var item=new LibraryChoice((string)plan["id"]!,TaggedName(ActiveBuild(plan.Str("id"))??plan));
                rows.Add(item);
                if(item.Id==buildId&&v2BuiltinMode)active=item;
            }
        }
        if(ShowAdvanced && Modes.Any()){
            Group("自定义流程");
            foreach(var m in Modes){
                var item=new LibraryChoice(CustomPrefix+(string)m["id"]!,"〔流程〕"+m.Str("name"));
                rows.Add(item);
                if(m.Str("id")==modeId)active=item;
            }
        }
        profiles.ItemsSource=rows;
        profiles.PlaceholderText="请选择可用方案";
        profiles.SelectedItem=needsPurpose?null:active;
        if(v2BuiltinMode){
            profileName.Text=buildId!=null&&buildNames.TryGetValue(buildId,out var n)?n:ActiveBuild().Str("name");
            modeName.Text=UmaWorkflowLibraryModel.BuiltinModeName(modeId);
        }else{
            profileName.Text=profileNames.TryGetValue(Key,out var n)?n:Profile().Str("name");
            modeName.Text=Mode().Str("name");
        }
        ToolTip.SetTip(profiles,needsPurpose?StartBlockReason:active?.Label);
    }
    private ComboBox TypePicker(string name)
    {
        var list=UmaWorkflowLibraryModel.VisibleModes(ShowAdvanced)
            .Select(m=>new LibraryChoice(m.Id,m.Name)).ToArray();
        return new ComboBox {Name=name,ItemsSource=list,IsVisible=v2BuiltinMode,
            HorizontalAlignment=Avalonia.Layout.HorizontalAlignment.Stretch,
            SelectedItem=list.FirstOrDefault(i=>i.Id==modeId)??list[0]};
    }
    private static string PickedType(ComboBox picker)=>(picker.SelectedItem as LibraryChoice)?.Id??Regular;
    private readonly Dictionary<string,string> lastScenarioBuild = new();
    internal bool PersonalPanel { get; } = MaaUmaWindowTitle.IsPersonalPanel;
    private bool advancedAvailable, needsPurpose;
    private const string UnavailablePlan = "原方案已保留，当前不可用。请选择其他方案或在「管理方案」中新建。";
    private static string ScenarioOf(JObject? b) => (string?)b?["scenario_id"] ?? "larc";
    internal string ScenarioId => isV2 ? ScenarioOf(ActiveBuild()) : "larc";
    internal bool IsUaf => ScenarioId=="uaf";
    internal bool ShowAdvanced => advancedAvailable && ScenarioId=="larc";
    internal Control AdvancedFlowVisibility => advancedFlowButton;
    private string ScenarioName => IsUaf ? "UAF" : "凯旋门";
    private IEnumerable<JObject> ScenarioBuilds => Builds.Where(b=>IsVisiblePlan(b)&&ScenarioOf(b)==ScenarioId);
    private bool CanPickPurpose(string? id) => UmaWorkflowLibraryModel.IsPublicPurpose(id) || ShowAdvanced;
    public string? StartBlockReason =>
        needsPurpose ? UnavailablePlan :
        IsUaf ? "UAF 可预设马娘、卡组、目标赛道和学技。国服执行器尚未接入。" :
        ScenarioId!="larc" ? "当前剧本尚不支持启动。" :
        initialized && !CanPickPurpose(modeId) ? UnavailablePlan : null;

    private void RefreshScenarios()
    {
        legacyModeField.IsVisible=!isV2;
        scenarios.IsEnabled=isV2&&!busy;
        scenarios.ItemsSource=new[] { new LibraryChoice("larc","凯旋门"),new LibraryChoice("uaf","UAF") };
        scenarios.SelectedIndex=ScenarioId switch {"larc"=>0,"uaf"=>1,_=>-1};
        advancedFlowButton.IsVisible=ShowAdvanced;
        modes.Width=modes.MinWidth=ShowAdvanced?198:119;
        modes.PlaceholderText="选择用途";
        if(buildId!=null)lastScenarioBuild[ScenarioId]=buildId;
        if(!ShowAdvanced && selectedPage=="advanced") selectedPage="plan";
    }

    private void SwitchScenario(string id)
    {
        if(id is not ("larc" or "uaf"))return;
        lastScenarioBuild.TryGetValue(id,out var previous);
        var all=Builds.Where(b=>ScenarioOf(b)==id&&IsVisiblePlan(b)).ToList();
        var chosen=all.FirstOrDefault(b=>(string?)b["id"]==previous)??all.FirstOrDefault();
        chosen??=BlankScenario(id);
        profileId=buildId=chosen.Str("id");
        modeId=PurposeOf(chosen);
        needsPurpose=false;
        LoadSelection();
    }

    private string ParentPlanSummary(JObject? settings,JObject doc)
    {
        var opts=PrimaryOptions(doc);
        var schedule=IsUaf?UmaCustomRaceCalendarEditor.UafProjection(settings.Str("character_id")):UmaCustomRaceCalendarEditor.LarcProjection(opts);
        var races=schedule==null?"个人目标待确认":$"预计重赏 {schedule.Races.Length} 场"+
            (IsUaf?"":$"（目标 {schedule.Target} 场 · 自选 {schedule.Custom} 场）");
        var plan=opts["factor_plan"] as JObject;
        var factors=plan?["factor_profile"] is JObject profile?$"{profile["name"]} · {RerollSummary(opts)}":RerollSummary(opts);
        return $"{ScenarioName} · 历战种马 · {EquipmentText(settings)} · {races} · {factors}";
    }
}
