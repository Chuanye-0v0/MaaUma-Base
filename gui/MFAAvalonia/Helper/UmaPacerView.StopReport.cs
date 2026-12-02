using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaPacerView
{
    private static string StopReportScalar(JToken? token,int limit=160)
    {
        if(token is not JValue value || value.Type is JTokenType.Null or JTokenType.Undefined)return "";
        var text=value.ToString();return text.Length<=limit ? text : text[..limit];
    }
    private static string StopReportField(JObject? value,string name,int limit=160)=>StopReportScalar(value?[name],limit);
    private static bool StopReportFlag(JObject? value,string name)=>value?[name] is JValue {Type:JTokenType.Boolean} flag && flag.Value<bool>();
    private static string StopReportArray(JToken? value,int count=8,int limit=80)=>value is JArray rows
        ? string.Join(", ",rows.Take(count).Select(row=>StopReportScalar(row,limit))) : "";
    private static string StopReportLevels(JToken? value)=>value is JArray rows
        ? string.Join(", ",rows.Take(20).Select(row=>row.Type is JTokenType.Integer or JTokenType.Float
            ? StopReportScalar(row,12) : "null")) : "";

    public string BuildStopReportDetails()
    {
        var control=snapshot?["control"] as JObject;
        var record=snapshot?["record"] as JObject;
        var stopContext=snapshot?["current_stop_context"] as JObject;
        var segment=snapshot?["last_segment_result"] as JObject;
        var stopPresentation=MaaUmaPacerStopReason.Resolve(snapshot?["cut"] as JObject,record,control,
            IsCut,Active.Contains(StopReportField(control,"state",80)),stopContext,segment);
        var entry=stopPresentation.CurrentFlow&&!stopPresentation.CurrentSegmentDiagnostics?null:record?["entry_diagnostics"] as JObject;
        var diagnostic=stopPresentation.CurrentFlow&&!stopPresentation.CurrentSegmentDiagnostics?null:record?["stop_diagnostics"] as JObject;
        var adaptation=diagnostic?["larc_adaptation"] as JObject;
        var notRecorded=StopReportFlag(diagnostic,"not_recorded");
        var priorTurn=StopReportFlag(diagnostic,"source_is_prior_turn");
        var details=new List<string> {
            "模式："+CurrentMode,
            "控制状态："+StopReportField(control,"state",80),
            "控制步骤："+StopReportField(control,"step",120),
            "停止原因："+stopPresentation.Reason,
            "异常类型："+stopPresentation.ErrorType,
            "异常信息："+stopPresentation.Error
        };
        details.Add("停止原因来源："+stopPresentation.Source);
        details.Add("当前异常归类："+(stopPresentation.ReportableFailure?"异常":"非异常 / 正常检查点或控制状态"));
        if(stopPresentation.Message.Length>0)details.Add("当前运行说明："+stopPresentation.Message);
        foreach(var name in new[]{"state","source","reason","message","step","pause_source","batch_id","attempt_id","batch_status","restart_pending","reportable_failure"}) {
            var value=StopReportField(stopContext,name,240);if(value.Length>0)details.Add("外层 "+name+"："+value);
        }
        var runtime=control?["runtime"] as JObject;
        foreach(var name in new[]{"step","note"}) { var value=StopReportField(runtime,name,240);if(value.Length>0)details.Add("外层运行 "+name+"："+value); }
        foreach(var section in new[]{"batch_stop","pending_action"})if(stopContext?[section] is JObject nested)
            foreach(var name in new[]{"state","reason","message","normal_stop"}) {var value=StopReportField(nested,name,240);if(value.Length>0)details.Add("外层 "+section+" "+name+"："+value);}
        if(segment!=null)foreach(var name in new[]{"run_id","segment_id","status","reason","message","is_current_attempt","is_normal_checkpoint"}) {
            var value=StopReportField(segment,name,240);if(value.Length>0)details.Add("最近育成段 "+name+"："+value);
        }
        if(stopPresentation.CurrentSegmentDiagnostics)details.Add("以下入口 / 停止诊断来自当前育成段，不覆盖外层暂停、资源或待恢复状态。");
        var resourceStatus=(stopContext?["batch_stop"] as JObject)?["resource_status"];
        if(resourceStatus is JObject resource)foreach(var name in new[]{"status","reason","message"}) {
            var value=StopReportField(resource,name,240);if(value.Length>0)details.Add("批次资源 "+name+"："+value);
        }
        else if(StopReportScalar(resourceStatus,240) is {Length:>0} resourceText)details.Add("批次资源："+resourceText);
        if(segment==null||StopReportFlag(segment,"is_current_attempt")) {
            if(record?["failure_source"] is JObject failure)foreach(var name in new[]{"type","code","reason","field","stage"}) {
                var value=StopReportField(failure,name,240);if(value.Length>0)details.Add("当前子局 failure_source "+name+"："+value);
            }
            else if(StopReportField(record,"failure_source",240) is {Length:>0} failureText)details.Add("当前子局 failure_source："+failureText);
        }
        if(stopPresentation.PreviousReason.Length>0)details.Add(MaaUmaPacerStopReason.PreviousText(stopPresentation)+"（原始："+stopPresentation.PreviousReason+"）");
        foreach(var name in new[]{"owner","state","entered","safe_reason","race_reason","cut_debut_race","ordinary_clock_retry"}) {
            var value=StopReportField(entry,name,100);
            if(value.Length>0)details.Add("入口识别 "+name+"："+value);
        }
        foreach(var name in new[]{"stage","reason","diagnostic_only","not_recorded","source_is_prior_turn","source_turn_index","stop_turn_index"}) {
            var value=StopReportField(diagnostic,name,80);
            if(value.Length>0)details.Add("停止诊断 "+name+"："+value);
        }
        if(notRecorded)details.Add("停止诊断：该次停止未保存完整读数。");
        if(priorTurn)details.Add("适应性读数来自此前回合，不代表该次停止时的状态。");
        var prefix=notRecorded || priorTurn ? "最近保存适应性（未确认等同停机现场） " : "本次适应性 ";
        foreach(var name in new[]{"points","pending_cost","selected_slot"}) {
            var value=StopReportField(adaptation,name,80);
            if(value.Length>0)details.Add(prefix+name+"："+value);
        }
        var errors=StopReportArray(adaptation?["errors"],6,80);
        var levels=StopReportLevels(adaptation?["levels"]);
        if(errors.Length>0)details.Add(prefix+"errors："+errors);
        if(levels.Length>0)details.Add(prefix+"levels："+levels);
        var providerError=StopReportField(diagnostic,"provider_error",240);
        if(providerError.Length>0)details.Add("底层 state_context_provider.error："+providerError);
        var observation=diagnostic?["training_page_observation"] as JObject;
        var observationErrors=StopReportArray(observation?["errors"],8,240);
        if(observationErrors.Length>0)details.Add("底层 training_page_observation.errors："+observationErrors);
        if(StopReportFlag(diagnostic,"pipeline_source_is_prior_turn"))details.Add("上述流水线诊断来自此前回合，不代表当前任务仍有同一故障。");
        var summary=log.Text??"";
        details.Add("已有运行摘要：\n"+(summary.Length<=1200?summary:summary[..1200]));
        return string.Join("\n",details);
    }

    public Window CreateStopReportWindow(MaaUmaRuntimeStopReportPanel? feedbackPanel=null)
    {
        var panel=feedbackPanel??new MaaUmaRuntimeStopReportPanel(AppContext.BaseDirectory,
            request=>bridge.Request(request));
        var target=MaaUmaNativeStopDiagnosticsButton.Target(snapshot,currentRecord,Mode,string.Empty);
        panel.SetReport(Mode,(string?)target["run_id"],"育成中心停止",BuildStopReportDetails());
        var window=new Window {Title="育成中心停止报告",Width=800,Height=780,MinWidth=560,MinHeight=460,
            WindowStartupLocation=WindowStartupLocation.CenterOwner};
        window.Bind(TemplatedControl.BackgroundProperty,new DynamicResourceExtension("SukiStrongBackground"));
        window.Bind(TemplatedControl.ForegroundProperty,new DynamicResourceExtension("SukiText"));
        var close=new Button {Content="关闭",Name="PacerCloseStopReport",HorizontalAlignment=HorizontalAlignment.Right};
        close.Click+=(_,_)=>window.Close();
        window.Closed+=(_,_)=>panel.Dispose();
        var body=new DockPanel {Margin=new Thickness(20)};
        DockPanel.SetDock(close,Dock.Bottom);body.Children.Add(close);
        body.Children.Add(new ScrollViewer {Content=new StackPanel {Spacing=14,Children={
            new TextBlock {Text="预览本次停止时已留档的游戏图；可取消附图后只提交脱敏文字。仅维护者可见，不含配置或凭据。",
                TextWrapping=TextWrapping.Wrap},panel}}});
        window.Content=body;
        return window;
    }

    public async Task<Window?> SubmitStopReportAsync(MaaUmaRuntimeStopReportPanel? feedbackPanel=null)
    {
        if(stopReportBusy || !stopReportAvailable || snapshot==null)return null;
        stopReportBusy=true;submitStopReport.IsEnabled=false;
        try {
            var panel=feedbackPanel??new MaaUmaRuntimeStopReportPanel(AppContext.BaseDirectory,
                request=>bridge.Request(request));
            var window=CreateStopReportWindow(panel);
            if(TopLevel.GetTopLevel(this) is Window owner && owner.IsVisible)window.Show(owner);
            else window.Show();
            // Local evidence/draft only. The window's explicit Submit button is the network action.
            await panel.LoadEvidenceAsync();
            return window;
        }
        catch {
            ToolTip.SetTip(submitStopReport,"报告窗口暂未准备好，可稍后重试。当前运行状态未改变。");
            return null;
        }
        finally {stopReportBusy=false;submitStopReport.IsEnabled=stopReportAvailable;}
    }
}
