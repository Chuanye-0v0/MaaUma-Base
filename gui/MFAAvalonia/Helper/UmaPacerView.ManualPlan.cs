using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using Avalonia.Controls;
using Avalonia.Layout;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public sealed partial class UmaPacerView
{
    private readonly UmaCareerPauseDates presetDates=new();
    private readonly UmaCareerPauseDates planDates=new(){Name="PacerCurrentPauseDates"};
    private readonly CheckBox planFirstArc=new(){Name="PacerPlanFirstArc",IsVisible=false};
    private readonly CheckBox planFinalArc=new(){Name="PacerPlanFinalArc",IsVisible=false};
    private readonly Button applyPlan=new(){Name="PacerApplyCurrentPausePlan",Content="应用到本局"};
    private readonly Button reloadPlan=new(){Name="PacerReloadCurrentPausePlan",Content="重新读取"};
    private readonly TextBlock planStatus=new(){Name="PacerCurrentPausePlanStatus",TextWrapping=Avalonia.Media.TextWrapping.Wrap};
    private readonly TextBlock planRules=new(){TextWrapping=Avalonia.Media.TextWrapping.Wrap};
    private readonly Expander currentPlan=new(){Name="PacerCurrentPausePlan",Header="本局交接日期",HorizontalAlignment=HorizontalAlignment.Stretch,IsVisible=false};
    private string? planRun,planEndpoint;
    private long? planRevision;
    private bool planDirty,planBusy,loadingPlan,planStale;

    private Control BuildCurrentPausePlan()
    {
        UmaCutPanel.PacerPolishTheme.Primary(applyPlan);
        UmaCutPanel.PacerPolishTheme.Secondary(reloadPlan);
        applyPlan.Margin=new Avalonia.Thickness(0,0,8,0);
        var actions=new WrapPanel {Children={applyPlan,reloadPlan}};
        currentPlan.Content=new StackPanel {Spacing=6,Children={
            planRules,planFirstArc,planFinalArc,planDates,actions,planStatus}};
        void Dirty(){if(!loadingPlan){planDirty=true;planStatus.Text="本局计划有未应用修改。";if(snapshot!=null)RenderManualPlan(context());}}
        planFirstArc.IsCheckedChanged+=(_,_)=>Dirty();planFinalArc.IsCheckedChanged+=(_,_)=>Dirty();planDates.Changed+=Dirty;
        presetDates.Changed+=()=>{if(!applying)savePreset.Content="保存配置";};
        applyPlan.Click+=async(_,_)=>await ApplyCurrentPausePlan();
        reloadPlan.Click+=async(_,_)=>{if(planBusy)return;await Refresh();if(snapshot!=null)LoadCurrentPausePlan(true);};
        return currentPlan;
    }
    private static string DisplayDate(JToken? date)=>UmaCareerPauseDates.Describe(date);
    private void LoadCurrentPausePlan(bool force=false)
    {
        var manual=snapshot?["manual_handoff"] as JObject;var plan=manual?["plan"] as JObject;
        if(plan==null)return;
        var run=(string?)snapshot?["run_root"];var endpoint=(string?)snapshot?["endpoint"];
        var changed=run!=planRun||endpoint!=planEndpoint;
        if(!force&&!changed&&planDirty)return;
        var config=plan["config"] as JObject??manual?["config"] as JObject??new JObject();
        loadingPlan=true;
        try {
            UmaCareerPauseDates.LoadLegacy(planFirstArc,(bool?)config["first_arc"]==true,false);
            UmaCareerPauseDates.LoadLegacy(planFinalArc,(bool?)config["final_arc"]==true,true);
            planDates.Load(config["dates"] as JArray);planRun=run;planEndpoint=endpoint;planRevision=(long?)plan["revision"];
            planDirty=false;planStale=false;}
        finally {loadingPlan=false;}
        RenderManualPlan(context());
    }
    private void RenderManualPlan(UmaPacerContext current)
    {
        var plan=(snapshot?["manual_handoff"] as JObject)?["plan"] as JObject;
        currentPlan.IsVisible=pacerCenter&&!IsCut&&plan!=null&&!string.IsNullOrWhiteSpace((string?)snapshot?["run_root"]);
        if(!currentPlan.IsVisible)return;
        if(planRun!=(string?)snapshot?["run_root"]||planEndpoint!=(string?)snapshot?["endpoint"]||!planDirty&&(long?)plan?["revision"]!=planRevision) {
            LoadCurrentPausePlan();return;
        }
        planStale=planDirty&&(long?)plan?["revision"]!=planRevision;
        applyPlan.IsEnabled=planDirty&&!planBusy&&!planStale&&planRevision!=null&&planEndpoint==current.Endpoint;
        reloadPlan.IsEnabled=!planBusy;
        planDates.IsEnabled=planFirstArc.IsEnabled=planFinalArc.IsEnabled=!planBusy;
        if(planStale)planStatus.Text="后台计划已更新；当前修改尚未应用，请重新读取后编辑。";
        else if(!planDirty&&!planBusy)planStatus.Text="仅本局生效。到指定日期暂停，修改日期不会自动恢复已暂停的育成。";
        var date=DisplayDate(plan?["observed_date"]);
        var dateText=(string?)plan?["date_status"]=="verified"?"当前日期 · "+date:
            date=="未核验"?"当前日期尚未确认":"当前日期尚未确认，上次为 "+date;
        var states=new Dictionary<string,string>{{"waiting","等待人工继续"},{"acknowledged","已确认"},{"missed","已错过，不补停"}};
        var rules=(plan?["rules"] as JArray??new()).OfType<JObject>()
            .Where(rule=>states.ContainsKey((string?)rule["status"]??""))
            .Select(rule=>DisplayDate(rule)+" "+states[(string)rule["status"]!]);
        planRules.Text=string.Join("   ·   ",new[]{dateText}.Concat(rules));
    }
    private async Task ApplyCurrentPausePlan()
    {
        if(planBusy||planStale||IsCut||planRevision==null||snapshot==null||planRun!=(string?)snapshot["run_root"]
            ||planEndpoint!=(string?)snapshot["endpoint"]||planEndpoint!=context().Endpoint)return;
        var run=planRun;var endpoint=planEndpoint;var revision=planRevision;var id=Guid.NewGuid().ToString("N");
        JObject value;
        try {value=new JObject {["first_arc"]=planFirstArc.IsChecked==true,["final_arc"]=planFinalArc.IsChecked==true,["dates"]=planDates.Read()};}
        catch(Exception error){planStatus.Text=error.Message;return;}
        planBusy=true;RenderManualPlan(context());
        try {
            var result=await bridge.Request(new JObject {["action"]="update_manual_handoff_plan",["request_id"]=id,
                ["mode"]="career",["endpoint"]=endpoint,["run_root"]=run,["expected_revision"]=revision,["plan"]=value});
            if(planRun!=run||planEndpoint!=endpoint||(string?)snapshot?["run_root"]!=run)return;
            var receipt=result["plan_receipt"] as JObject;
            if((bool?)receipt?["accepted"]!=true||(string?)receipt?["request_id"]!=id||(bool?)receipt?["pause_unchanged"]!=true)
                throw new IOException("本局计划保存尚未确认；不会自动重试，当前暂停状态未由界面更改。");
            snapshot=result;planDirty=false;LoadCurrentPausePlan(true);
            planStatus.Text="已更新本局交接日期。当前暂停状态不变。";
            hint.Text=planStatus.Text;
        }catch(Exception error){planStatus.Text="计划未应用："+error.Message;}
        finally {planBusy=false;RenderManualPlan(context());}
    }
}
