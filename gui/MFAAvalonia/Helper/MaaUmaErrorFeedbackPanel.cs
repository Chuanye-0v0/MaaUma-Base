using Avalonia.Controls;
using UmaCutPanel;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;

namespace MFAAvalonia.Helper;

/// <summary>User-initiated report for the current exception only; no startup/network hook.</summary>
public sealed class MaaUmaErrorFeedbackPanel : StackPanel
{
    private readonly Func<JObject, Task<JObject>> request;
    private readonly string root;
    private readonly Button submit = new() { Name="MaaUmaSubmitPrivateError", Content="查看脱敏报告" };
    private readonly TextBlock status = new() { Name="MaaUmaPrivateErrorStatus", TextWrapping=Avalonia.Media.TextWrapping.Wrap,
        Text="本机查看脱敏异常，不含配置或截图。" };
    private JObject? current;
    private string? reportId, previewText;
    private bool busy;
    private bool taskFailure;
    private string? prepareCode;

    public MaaUmaErrorFeedbackPanel() : this(AppContext.BaseDirectory) { }
    public MaaUmaErrorFeedbackPanel(string packageRoot, Func<JObject, Task<JObject>>? service=null)
    {
        root=Path.GetFullPath(packageRoot);
        request=service ?? new ReportClient(root).Request;
        PacerPolishTheme.Install(this);
        status.FontSize=PacerPolishTheme.HintSize;
        PacerPolishTheme.Bind(status,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
        PacerPolishTheme.Primary(submit);
        Spacing=8;
        Children.Add(PacerPolishTheme.Card(new StackPanel {Spacing=8,Children={status,submit}},12));
        submit.Click+=async (_,_)=>await PreviewCurrentAsync();
        Buttons();
    }

    private void Buttons()=>submit.IsEnabled=current!=null && !busy;
    private static string Limited(string? text,int count)=>text==null ? "" : text.Length<=count ? text : text[..count];

    public void SetReport(string? message,string? details,string? exceptionType=null,string? reportContext=null)
    {
        if(busy)return;
        taskFailure=false;
        current=new JObject { ["action"]="prepare", ["app_version"]=AppVersion(),
            ["exception_type"]=Limited(exceptionType,256), ["message"]=Limited(message,8000),
            ["stack_trace"]=Limited(details,24000), ["recent_actions"]=new JArray() };
        if(reportContext=="training")current["report_context"]="training";
        reportId=previewText=null;
        submit.IsVisible=true;
        submit.Content="查看脱敏报告";
        status.Text="本机查看脱敏异常，不含配置或截图。";
        Buttons();
    }

    public void SetLatestTaskFailure()
    {
        if(busy)return;
        taskFailure=true;
        current=new JObject { ["action"]="prepare_task_failure", ["app_version"]=AppVersion() };
        reportId=previewText=prepareCode=null;
        submit.IsVisible=true;
        submit.Content="查看脱敏报告";
        status.Text="本机查看最近失败任务的脱敏摘要，不含配置或截图。";
        Buttons();
    }

    private string AppVersion()
    {
        try {
            var path=Path.Combine(root,"interface.json");
            var value=(string?)JObject.Parse(File.ReadAllText(path,Encoding.UTF8))["version"];
            return value!=null && Regex.IsMatch(value,@"\A[0-9A-Za-z.+_-]{1,64}\z") ? value : "unknown";
        }catch{return "unknown";}
    }

    private async Task<bool> PrepareCurrentAsync()
    {
        if(reportId!=null && previewText!=null)return true;
        if(current==null)return false;
        var value=await request((JObject)current.DeepClone());
        prepareCode=(string?)value["code"];
        if((bool?)value["ok"]!=true || !Guid.TryParseExact((string?)value["report_id"],"D",out var id)
            || value["preview_text"]?.Type!=JTokenType.String)return false;
        var preview=(string?)value["preview_text"];
        if(string.IsNullOrWhiteSpace(preview) || preview.Length>65536)return false;
        reportId=id.ToString("D");previewText=preview;
        return true;
    }

    public async Task PreviewCurrentAsync()
    {
        if (busy || current == null) return;
        busy=true;Buttons();
        try
        {
            if (!await PrepareCurrentAsync()) throw new IOException();
            status.Text=previewText;
            submit.IsVisible=false;
        }
        catch
        {
            status.Text = taskFailure && prepareCode=="error_feedback_no_task_failure"
                ? "尚无可查看的失败记录。" : "未能读取脱敏报告，请稍后重试。";
        }
        finally { busy=false;Buttons(); }
    }

    public async Task CopyCurrentAsync(Func<string,Task> copy)
    {
        if(StrategyPackCatalog.IsSessionLaunch||busy || current==null)return;
        busy=true;Buttons();
        try {
            if(!await PrepareCurrentAsync())throw new IOException();
            await copy(previewText!);
            status.Text="已复制脱敏错误报告。";
        }catch{status.Text="脱敏报告暂未准备好，可稍后重试复制。";}
        finally{busy=false;Buttons();}
    }

    private sealed class ReportClient(string root)
    {
        public async Task<JObject> Request(JObject input)
        {
            var python=Path.Combine(root,"runtime","python.exe");
            var script=Path.Combine(root,"backend","scripts","maauma_error_feedback.py");
            var info=new ProcessStartInfo(python) { WorkingDirectory=root, UseShellExecute=false, CreateNoWindow=true,
                RedirectStandardInput=true, RedirectStandardOutput=true, RedirectStandardError=true,
                StandardInputEncoding=new UTF8Encoding(false), StandardOutputEncoding=Encoding.UTF8,
                StandardErrorEncoding=Encoding.UTF8 };
            foreach(var arg in new[]{"-B","-X","utf8",script,"--root",root})info.ArgumentList.Add(arg);
            info.Environment["DOTNET_ROOT"]=Path.Combine(root,"dotnet");
            using var process=Process.Start(info) ?? throw new IOException();
            var output=process.StandardOutput.ReadToEndAsync();
            var error=process.StandardError.ReadToEndAsync();
            await process.StandardInput.WriteAsync(input.ToString(Formatting.None));
            process.StandardInput.Close();
            using var timeout=new CancellationTokenSource(TimeSpan.FromSeconds(60));
            try { await process.WaitForExitAsync(timeout.Token); }
            catch (OperationCanceledException)
            {
                try
                {
                    process.Kill(true);
                }
                catch (Exception failure)
                {
                    LoggerHelper.Warning($"Could not terminate the timed-out feedback service: {failure.Message}");
                }

                throw new IOException();
            }
            var text=await output;_=await error;
            if(text.Length>131072)throw new IOException();
            return JObject.Parse(text);
        }
    }
}
