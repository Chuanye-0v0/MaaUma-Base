using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaPacerView
{
    public async Task TriggerSidebarPrimaryRunAsync()
    {
        if (start.IsEnabled)
            await Submit("start");
    }
    private async Task ResumeSavedCareer()
    {
        if(!pacerCenter||IsCut||submitting||presetBusy||pushBusy||Active.Contains(snapshot.Obj("control").Str("state")??"idle")
            ||ManualHandoffWaiting||ManualHandoffTerminal
            ||(bool?)currentRecord?["can_resume"]!=true||(string?)currentRecord?["path"] is not string path)return;
        submitting=true;Render(context());
        try {
            snapshot=await bridge.Request(new JObject {["action"]="start",["mode"]="career",["endpoint"]=context().Endpoint,
                ["request_id"]=Guid.NewGuid().ToString("N"),["run_root"]=path});
            runRoot=(string?)snapshot["run_root"];commandError=null;hint.Text="已续跑原记录；本局沿用原设置，上方配置未覆盖当前局。";
        } catch(Exception error){commandError=error.Message;hint.Text=error.Message;}
        finally{submitting=false;await Refresh();}
    }
    // MaaUma optional handoff display v1
    private JObject? ManualHandoff => snapshot?["manual_handoff"] as JObject;
    private bool IsSieveRun => (string?)snapshot?["mode"]=="cut" && snapshot?["workflow"] is JObject workflow
        && (string?)(workflow["document"] as JObject)?["template_id"] is "ss_sieve_cycle" or "ace_career_cycle"
        && (string?)snapshot?["run_root"] is string batch && string.Equals(batch,(string?)workflow["root"],StringComparison.OrdinalIgnoreCase);
    private string? SieveHandoffRun => (string?)(snapshot?["cut"] as JObject)?["current_attempt_root"] is string attempt
        && string.Equals(Path.GetFileName(attempt),(string?)ManualHandoff?["run_session_id"],StringComparison.OrdinalIgnoreCase)
        && string.Equals((string?)snapshot?["endpoint"],(string?)ManualHandoff?["device"],StringComparison.OrdinalIgnoreCase) ? attempt : null;
    private bool ManualHandoffWaiting => pacerCenter&&(!IsCut||IsSieveRun)&&(string?)ManualHandoff?["status"]=="waiting";
    private bool ManualHandoffTerminal => pacerCenter&&(!IsCut||IsSieveRun)&&((bool?)ManualHandoff?["terminal"]==true
        ||(string?)ManualHandoff?["status"]=="handed_off");
    // A cut batch can advance to another attempt without changing its root.
    // Bind explicit consent to the actual career, not the outer workflow.
    private string? HandoffCareerRoot => IsSieveRun ? SieveHandoffRun : (string?)snapshot?["run_root"];
    private (string? Stage, string? PauseId) HandoffPoint => (ManualHandoff.Str("stage"), ManualHandoff.Str("pause_id"));
    private (string? Stage, string? PauseId) newCareerHandoffPoint;
    private bool HasHandoffChoice => (ManualHandoffWaiting || ManualHandoffTerminal)
        && (!IsSieveRun || SieveHandoffRun != null);
    private bool CanChooseNewCareer(UmaPacerContext current)
    {
        if(!HasHandoffChoice||submitting||presetBusy||pushBusy||current.DailyRunning
            ||(bool?)snapshot?["daily_pending"]==true||!endpointAllowed(current.Endpoint)
            ||string.IsNullOrWhiteSpace((string?)snapshot?["run_root"])
            ||!string.Equals((string?)snapshot?["endpoint"],current.Endpoint,StringComparison.OrdinalIgnoreCase))return false;
        var state=snapshot.Obj("control").Str("state");
        var occupant=snapshot?["device_owner"] as JObject;
        if(state=="paused")return snapshot.Obj("control").Bool("tap_in_flight")==false
            &&(occupant==null||(string?)occupant["owner"]=="pacer");
        return state is "idle" or "stopped" && snapshot.Obj("control").Bool("tap_in_flight")==false && occupant==null;
    }
    private bool NewCareerSelected(UmaPacerContext current) => newCareerAfterHandoff.IsChecked==true
        &&CanChooseNewCareer(current)
        &&newCareerHandoffPoint==HandoffPoint
        &&string.Equals(newCareerHandoffRun,HandoffCareerRoot,StringComparison.OrdinalIgnoreCase)
        &&string.Equals(newCareerHandoffEndpoint,current.Endpoint,StringComparison.OrdinalIgnoreCase);
    private bool CanResumeManualHandoff(UmaPacerContext current)
    {
        if(!ManualHandoffWaiting||ManualHandoffTerminal||NewCareerSelected(current)||submitting||presetBusy||pushBusy||current.DailyRunning
            ||(bool?)ManualHandoff?["can_resume"]!=true
            ||(string?)ManualHandoff?["stage"] is not ("first_arc" or "date")
            ||(string?)ManualHandoff?["stage"]=="date"&&string.IsNullOrWhiteSpace((string?)ManualHandoff?["pause_id"])
            ||(bool?)snapshot?["daily_pending"]==true||!endpointAllowed(current.Endpoint)
            ||!string.Equals((string?)snapshot?["endpoint"],current.Endpoint,StringComparison.OrdinalIgnoreCase)
            ||string.IsNullOrWhiteSpace((string?)snapshot?["run_root"]))return false;
        var state=snapshot.Obj("control").Str("state");
        if(state is not ("paused" or "idle" or "stopped"))return false;
        if(state=="paused" ? snapshot.Obj("control").Bool("tap_in_flight")!=false
                         : snapshot.Obj("control").Bool("tap_in_flight")==true)return false;
        var occupant=snapshot?["device_owner"] as JObject;
        if(occupant!=null&&(state!="paused"||(string?)occupant["owner"]!="pacer"))return false;
        if(IsSieveRun)return SieveHandoffRun!=null;
        if(currentRecord?["path"] is JValue path&&!string.Equals((string?)path,(string?)snapshot?["run_root"],StringComparison.OrdinalIgnoreCase))return false;
        return true;
    }
    private async Task EndPreviousHandoffTaskAsync()
    {
        var current=context();
        if(!NewCareerSelected(current))throw new InvalidOperationException("请先选择旧局已手动结束，并等待当前操作安全停下。");
        var previousRun=(string)snapshot!["run_root"]!;var previousEndpoint=current.Endpoint;
        var sieve=IsSieveRun;
        var previousMode=sieve?"cut":"career";
        var previousCareer=HandoffCareerRoot!;
        var previousPoint=HandoffPoint;
        // NewCareerSelected has already verified an idle device and no pending tap.
        if(snapshot.Obj("control").Str("state") is "idle" or "stopped")return;
        var watch=System.Diagnostics.Stopwatch.StartNew();var budget=TimeSpan.FromSeconds(10);
        async Task<JObject> BeforeDeadline(JObject request){
            var remaining=budget-watch.Elapsed;
            if(remaining<=TimeSpan.Zero)throw new TimeoutException("旧局脚本仍在结束中，配置已保留；请等待连接释放后再开始。");
            return await bridge.Request(request).WaitAsync(remaining);
        }
        submitting=true;Render(current);
        hint.Text="正在结束旧局脚本；连接释放后再按当前配置开始新一轮。";
        try {
            var endRequest=new JObject { ["action"]="end_manual_handoff_task",["mode"]=previousMode,
                ["endpoint"]=previousEndpoint,["run_root"]=previousCareer,["request_id"]=Guid.NewGuid().ToString("N") };
            if(previousPoint.PauseId!=null)endRequest["pause_id"]=previousPoint.PauseId;
            snapshot=await BeforeDeadline(endRequest);
            while(true) {
                var latest=context();var state=snapshot.Obj("control").Str("state");
                if(!string.Equals(latest.Endpoint,previousEndpoint,StringComparison.OrdinalIgnoreCase)
                    ||!string.Equals((string?)snapshot?["endpoint"],previousEndpoint,StringComparison.OrdinalIgnoreCase)
                    ||!string.Equals((string?)snapshot?["run_root"],previousRun,StringComparison.OrdinalIgnoreCase)
                    ||(ManualHandoff!=null && HandoffPoint!=previousPoint)
                    ||(sieve&&!string.Equals((string?)snapshot.Obj("cut")?["current_attempt_root"],previousCareer,StringComparison.OrdinalIgnoreCase)))
                    throw new InvalidOperationException("连接或当前局已变化，未启动新一轮；当前配置保留。");
                var occupant=snapshot?["device_owner"] as JObject;
                if(latest.DailyRunning||(bool?)snapshot?["daily_pending"]==true
                    ||occupant!=null&&(string?)occupant["owner"]!="pacer")
                    throw new InvalidOperationException("连接仍被其他任务使用，未启动新一轮；当前配置保留。");
                if(state is "idle" or "stopped" && snapshot.Obj("control").Bool("tap_in_flight")==false&&occupant==null)return;
                if(state is "starting" or "running" or "resume_requested")
                    throw new InvalidOperationException("旧局尚未确认停止，未启动新一轮；当前配置保留。");
                if(watch.Elapsed>=budget)throw new TimeoutException("旧局脚本仍在结束中，配置已保留；请等待连接释放后再开始。");
                await Task.Delay(TimeSpan.FromMilliseconds(Math.Max(0,Math.Min(250,(budget-watch.Elapsed).TotalMilliseconds))));
                snapshot=await BeforeDeadline(new JObject { ["action"]="snapshot",["mode"]=previousMode,["endpoint"]=previousEndpoint,["run_root"]=previousRun });
            }
        } finally {submitting=false;}
    }
    private async Task ResumeManualHandoff()
    {
        var current=context();
        if(!CanResumeManualHandoff(current))return;
        var originalRun=IsSieveRun?SieveHandoffRun:(string?)snapshot!["run_root"];
        submitting=true;Render(current);
        try {
            var request=new JObject { ["action"]="resume_manual_handoff",["mode"]="career",
                ["request_id"]=Guid.NewGuid().ToString("N"),["endpoint"]=current.Endpoint,["run_root"]=originalRun };
            if((string?)ManualHandoff?["pause_id"] is string pauseId)request["pause_id"]=pauseId;
            snapshot=await bridge.Request(request);
            runRoot=(string?)snapshot["run_root"];commandError=null;
            hint.Text="已确认继续原局；沿用本局原设置，重新读取当前页面。";
        }catch(Exception error){commandError=error.Message;hint.Text=error.Message;}
        finally{submitting=false;await Refresh();}
    }
    private async Task ContinueFoundCareer()
    {
        if(!pacerCenter||!IsCut||submitting||presetBusy||pushBusy||snapshot==null||
            Active.Contains(snapshot.Obj("control").Str("state")??"idle")||
            !((bool?)snapshot["can_continue_as_career"]??(bool?)currentRecord?["can_continue_as_career"]??false))return;
        submitting=true;Render(context());
        try {
            snapshot=await bridge.Request(new JObject {["action"]="continue_cut_as_career",["mode"]="cut",
                ["endpoint"]=context().Endpoint,["request_id"]=Guid.NewGuid().ToString("N")});
            runRoot=(string?)snapshot["run_root"];currentRecord=snapshot["current_record"] as JObject;
            commandError=null;ApplyReturnedMode(snapshot);Render(context());
            hint.Text="已转为自动育成，继续原局并沿用本局设置。";
        }catch(Exception error){commandError=error.Message;hint.Text=error.Message;}
        finally{submitting=false;await Refresh();}
    }
    public async Task Submit(string command)
    {
        if (IsUafScenario && command == "pause") { PauseUafFromOverview(); return; }
        if (IsUafScenario && command == "stop") { await StopUafFromOverviewAsync(); return; }
        if (submitting || presetBusy || pushBusy) return;
        var freshCareerSelected=NewCareerSelected(context());
        if(pacerCenter&&workflowLibrary is {LibraryReady:false}&&command=="start"&&(snapshot.Obj("control").Str("state")!="paused"||freshCareerSelected)) {
            hint.Text="模式和配置尚未读完整，请等待本地读取完成后开始；原局继续仍可使用原记录。";return;
        }
        if((command is "start" or "resume")&&(ManualHandoffWaiting||ManualHandoffTerminal)
            &&!(command=="start"&&freshCareerSelected)) {
            hint.Text=ManualHandoffWaiting
                ? (IsSieveRun?"请在运行总览确认本局人工交接后继续。":"请完成手动学技能后，点击“技能已学完，继续本局”。")
                : "本局已交还，不再恢复脚本。";
            return;
        }
        if(command=="start"&&freshCareerSelected) {
            try {await EndPreviousHandoffTaskAsync();}
            catch (Exception error)
            {
                newCareerAfterHandoff.IsChecked=false;
                commandError = error.Message;
                hint.Text = error.Message;
                try
                {
                    ToastHelper.Warn("育成启动失败", error.Message);
                }
                catch (Exception)
                {
                    // The start failure is already displayed in the command hint.
                }

                if (snapshot != null)
                    Render(context());
                return;
            }
        }
        if(pacerCenter&&workflowLibrary?.LibraryReady==true&&command=="start"&&
            (snapshot.Obj("control").Str("state")!="paused"||freshCareerSelected)) {
            try {await workflowLibrary.StartSelectedAsync();}
            catch (Exception error)
            {
                commandError = error.Message;
                hint.Text = error.Message;
                try
                {
                    ToastHelper.Warn("育成启动失败", error.Message);
                }
                catch (Exception)
                {
                    // The start failure is already displayed in the command hint.
                }
            }
            finally{if(!freshCareerSelected)await Refresh();else if(snapshot!=null)Render(context());}
            return;
        }
        submitting=true; start.IsEnabled=pause.IsEnabled=stop.IsEnabled=false;
        commandError=null;
        hint.Text=command=="start" ? "正在提交启动请求…" : "正在提交控制请求…";
        try
        {
            var current=context();
            var actualCommand=standaloneCutProfiles && command=="start" && !freshCareerSelected && snapshot.Obj("control").Str("state")=="paused" ? "resume" : command;
            var request=new JObject { ["action"]=actualCommand, ["request_id"]=Guid.NewGuid().ToString("N"), ["mode"]=Mode };
            if(actualCommand=="resume")request["endpoint"]=current.Endpoint;
            if (command=="start" && snapshot.Obj("control").Str("state") != "paused")
            {
                if(standaloneCutProfiles)LoadPresets(await PersistPreset(),false);
                request["endpoint"]=current.Endpoint; request["daily_running"]=current.DailyRunning;
                if(!standaloneCutProfiles)request["run_root"]=(records.SelectedItem as Choice)?.Path;
                request["options"]=SubmissionOptions();
                if(freshCareerSelected){request.Remove("run_root");request["new_career"]=true;}
                if(standaloneCutProfiles && IsCut) {
                    request["new_cycle"]=true;request["take_over_current"]=true;
                }
            }
            snapshot=await bridge.Request(request);
            runRoot=(string?)snapshot["run_root"];
            if (!standaloneCutProfiles && command=="start" && runRoot != null && (records.SelectedItem as Choice)?.Path != runRoot)
            {
                var choices=(records.ItemsSource as IEnumerable<Choice>)?.ToList() ?? new List<Choice>();
                var selected=choices.FirstOrDefault(choice=>choice.Path==runRoot);
                if (selected==null) { selected=new(runRoot,IsCut ? "当前刷切批次" : "当前育成记录",Options()); choices.Add(selected); }
                applying=true; records.ItemsSource=choices; records.SelectedItem=selected; applying=false;
            }
            Render(current); hint.Text="控制请求已发送；以上状态以后台实际响应为准。"+continuation.DraftNotice;
        }
        catch (Exception error)
        {
            commandError = error.Message;
            hint.Text = commandError;
            try
            {
                ToastHelper.Warn(command == "start" ? "育成启动失败" : "育成控制失败", commandError);
            }
            catch (Exception)
            {
                // The control failure is already displayed in the command hint.
            }
        }
        finally { submitting=false; await Refresh(); }
    }
}
