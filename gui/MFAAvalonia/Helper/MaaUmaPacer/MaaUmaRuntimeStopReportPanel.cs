using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;
using Avalonia.Platform.Storage;
using UmaCutPanel;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Media.Imaging;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

/// <summary>Shared local preview and explicit opt-in submission for daily and Pacer stops.</summary>
public sealed class MaaUmaRuntimeStopReportPanel : StackPanel, IDisposable
{
    private readonly string packageRoot;
    private readonly Func<JObject, Task<JObject>> request;
    private readonly Func<JObject, Task<JObject>> upload;
    private readonly TextBlock status = Text("正在读取本次停止的记录…");
    private readonly TextBlock imageNotice = Text("只读取这次任务已保存的游戏画面。");
    private readonly Image image = new() { Name="PacerStopSavedImage", Height=285, MaxWidth=540,
        Stretch=Stretch.Uniform, HorizontalAlignment=HorizontalAlignment.Center, IsVisible=false };
    private readonly Button zoom = new() { Name="PacerStopEnlargeScreenshot", Content="放大截图" };
    private readonly Button save = new() { Name="StopSaveScreenshot", Content="保存截图" };
    private readonly TextBox preview = new() { Name="PacerStopReportPreviewText", IsReadOnly=true,
        AcceptsReturn=true, TextWrapping=TextWrapping.Wrap, VerticalContentAlignment=VerticalAlignment.Top,
        MinHeight=116, MaxHeight=210,
        Text="正在准备脱敏文字…" };
    private readonly Button copy = new() { Name="PacerCopyStopReport", Content="复制文字" };
    private readonly Button submit = new() { Name="StopReportSubmit", Content="一键提交报告" };
    private readonly CheckBox attach = new() { Name="StopIncludeScreenshot", Content="附带这张停机截图", IsChecked=false };
    private readonly Button copyId = new() { Name="StopCopyFeedbackId", Content="复制单号", IsVisible=false };
    private readonly TextBox receipt = new() { Name="StopFeedbackId", IsReadOnly=true, IsVisible=false };
    private readonly StackPanel picture = new() { Spacing=8 };
    private readonly Grid comparison = new() { RowSpacing=12, ColumnSpacing=12 };
    private readonly TextBlock privacy = Text("点击提交后，维护者可在奇宝子工单中查看报告。");
    private bool? sideBySide;
    private JObject? context, localRequest, unsavedLaunch;
    private string mode="career", runId="", message="", details="";
    private string? reportId, previewText, previewSha, imageSha, frozenImageReport;
    private byte[]? jpeg;
    private Bitmap? bitmap;
    private Window? zoomWindow;
    private bool busy, disposed, sent;

    public MaaUmaRuntimeStopReportPanel(string packageRoot, Func<JObject,Task<JObject>> request,
        Func<JObject,Task<JObject>>? upload=null)
    {
        this.packageRoot=Path.GetFullPath(packageRoot);
        this.request=request;
        this.upload=upload ?? request;
        Name="PacerRuntimeStopReportPanel";
        Spacing=12;
        PacerPolishTheme.Install(this);
        PacerPolishTheme.Bind(this,BackgroundProperty,PacerPolishTheme.Bg);
        status.Name="PacerStopReportStatus";
        imageNotice.Name="PacerStopScreenshotNotice";
        status.FontWeight=FontWeight.SemiBold;
        imageNotice.FontSize=PacerPolishTheme.HintSize;
        PacerPolishTheme.Bind(imageNotice,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
        PacerPolishTheme.Primary(submit);
        foreach(var b in new[]{copy,zoom,save,copyId})PacerPolishTheme.Secondary(b);
        preview.FontSize=PacerPolishTheme.BodySize;
        PacerPolishTheme.Bind(preview,TextBox.BackgroundProperty,PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(preview,TextBox.ForegroundProperty,PacerPolishTheme.Text);
        PacerPolishTheme.Bind(preview,TextBox.BorderBrushProperty,PacerPolishTheme.Line);
        var actions=new StackPanel {Spacing=9,Children={status}};
        if(!StrategyPackCatalog.IsSessionLaunch)
        {
            privacy.FontSize=PacerPolishTheme.HintSize;
            actions.Children.Add(privacy);
            actions.Children.Add(attach);
            actions.Children.Add(new WrapPanel {Children={submit,copy,copyId}});
            actions.Children.Add(receipt);
            foreach(var b in new[]{submit,copy,copyId})b.Margin=new Thickness(0,0,8,4);
        }
        Children.Add(PacerPolishTheme.Card(actions,12));
        comparison.Children.Add(PacerPolishTheme.Card(new StackPanel {Spacing=8,Children={
            PacerPolishTheme.TextBlock("脱敏文字预览",PacerPolishTheme.SectionSize),preview}},12));
        picture.Children.Add(imageNotice);
        picture.Children.Add(image);
        var imageTools=new StackPanel {Spacing=8,Orientation=Orientation.Horizontal,
            HorizontalAlignment=HorizontalAlignment.Center,Children={zoom}};
        if(!StrategyPackCatalog.IsSessionLaunch)imageTools.Children.Add(save);
        picture.Children.Add(imageTools);
        comparison.Children.Add(PacerPolishTheme.Card(picture,12));
        Children.Add(comparison);
        comparison.SizeChanged+=(_,_)=>ArrangePreview();
        ArrangePreview();
        attach.IsCheckedChanged+=(_,_)=>{
            if(!sent&&!busy&&jpeg!=null)
                status.Text=attach.IsChecked==true?"将提交脱敏文字和 1 张截图":"将只提交脱敏文字";
        };
        copy.Click+=async(_,_)=>{
            if(TopLevel.GetTopLevel(this)?.Clipboard is { } clipboard)await CopyCurrentAsync(clipboard.SetTextAsync);
        };
        submit.Click+=async(_,_)=>await SubmitCurrentAsync();
        copyId.Click+=async(_,_)=>{
            if(!sent || receipt.Text==null)return;
            try {
                var clipboard=TopLevel.GetTopLevel(this)?.Clipboard ?? throw new IOException();
                await clipboard.SetTextAsync(receipt.Text);
                status.Text="已复制反馈单号，可在群里发给奇宝子查询。";
            } catch {status.Text="复制失败，可直接选中下方单号复制。";}
        };
        save.Click+=async(_,_)=>await SaveImageAsync();
        zoom.Click+=(_,_)=>{
            if(bitmap==null)return;
            zoomWindow?.Close();
            zoomWindow=new Window {Title="本次停机截图",Width=500,Height=800,
                WindowStartupLocation=WindowStartupLocation.CenterOwner,
                Content=new Image {Source=bitmap,Stretch=Stretch.Uniform}};
            PacerPolishTheme.Install(zoomWindow);
            if(TopLevel.GetTopLevel(this) is Window owner&&owner.IsVisible)zoomWindow.Show(owner);else zoomWindow.Show();
        };
        Buttons();
    }

    public static MaaUmaRuntimeStopReportPanel Local(string root)
        =>new(root,new MaaUmaErrorFeedbackPanel.ReportClient(root).Request);

    public Window CreateWindow(string title)
    {
        var window=new Window {Title=title,Width=856,Height=696,MinWidth=480,MinHeight=420,
            WindowStartupLocation=WindowStartupLocation.CenterOwner};
        PacerPolishTheme.Install(window);
        PacerPolishTheme.Bind(window,TemplatedControl.BackgroundProperty,PacerPolishTheme.Bg);
        PacerPolishTheme.Bind(window,TemplatedControl.ForegroundProperty,PacerPolishTheme.Text);
        window.Content=new ScrollViewer {Content=this,Padding=new Thickness(16,16,24,16),
            HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled};
        window.Closed+=(_,_)=>Dispose();
        return window;
    }

    private static TextBlock Text(string value)=>PacerPolishTheme.TextBlock(value);
    private static string S(JToken? token,int limit=300)
    {
        if(token?.Type!=JTokenType.String)return "";
        var value=token.Value<string>()??"";return value.Length<=limit?value:value[..limit];
    }
    private static string Limited(string? value,int limit)=>value==null?"":value.Length<=limit?value:value[..limit];
    private static string MissingImage(JObject value)
    {
        var reason=S(value["image_unavailable_reason"],160);
        var explanation=reason switch {
            "empty_frame"=>"截图接口没有返回有效画面",
            "timeout"=>"截图等待超时",
            "decode_failed"=>"截图无法解码",
            "write_failed"=>"截图未能保存",
            "connection_failed" or "native_unavailable" or "command_failed"=>"截图连接未成功",
            "diagnostic_saved_frame_scope_mismatch" or "diagnostic_saved_segment_unavailable"=>"没有可确认属于本次育成段的留档图",
            "diagnostic_saved_frame_not_current"=>"已有留档图不属于本次育成段的时间范围",
            _=>"本次没有可用的已存游戏画面"
        };
        return explanation+"，可在下方查看已记录的停止原因。";
    }
    private static string Time(JToken? value)=>DateTimeOffset.TryParse(value?.Type==JTokenType.Date
        ? value.ToString(Newtonsoft.Json.Formatting.None).Trim('"') : S(value),out var date)
        ? date.ToLocalTime().ToString("yyyy-MM-dd HH:mm:ss") : "未记录";
    private void ArrangePreview()
    {
        var split=jpeg!=null&&comparison.Bounds.Width>=660;
        if(sideBySide==split)return;
        sideBySide=split;
        comparison.ColumnDefinitions=new(split?"*,292":"*");
        comparison.RowDefinitions=new(split?"Auto":"Auto,Auto");
        Grid.SetColumn(comparison.Children[1],split?1:0);
        Grid.SetRow(comparison.Children[1],split?0:1);
        preview.MaxHeight=split?363:jpeg==null?300:210;
        preview.Height=split?363:double.NaN;
        image.Height=split?304:285;
    }

    private void Buttons()
    {
        var ready=!busy&&!disposed&&!StrategyPackCatalog.IsSessionLaunch&&reportId!=null;
        copy.IsEnabled=!busy&&!disposed&&!StrategyPackCatalog.IsSessionLaunch&&previewText!=null;
        submit.IsEnabled=ready&&!sent;
        submit.Content=sent?"已提交":"一键提交报告";
        attach.IsVisible=jpeg!=null&&!sent;
        attach.IsEnabled=ready&&!sent&&jpeg!=null;
        privacy.IsVisible=!sent&&(reportId!=null||previewText==null);
        privacy.Text=jpeg==null?"只有点击提交，维护者才会在奇宝子工单中看到下方文字。":
            "报告仅供维护者排查。截图不会自动打码，勾选前请核对昵称和账号信息。";
        ArrangePreview();
        save.IsVisible=zoom.IsVisible=jpeg!=null;
        save.IsEnabled=zoom.IsEnabled=jpeg!=null&&!disposed&&!busy;
        copyId.IsVisible=receipt.IsVisible=sent;
    }

    public void SetReport(string mode,string? runId,string? message,string? details)
    {
        if(busy||disposed)return;
        this.mode=mode;this.runId=runId??"";this.message=Limited(message,8000);this.details=Limited(details,24000);
        localRequest=context=unsavedLaunch=null;
        previewSha=reportId=previewText=frozenImageReport=imageSha=null;
        sent=false;attach.IsChecked=false;receipt.Text=null;
        zoomWindow?.Close();zoomWindow=null;
        jpeg=null;image.IsVisible=false;image.Source=null;bitmap?.Dispose();bitmap=null;
        Buttons();
    }

    public void SetDailyFailure() => SetDailyFailure(null);

    internal void SetDailyFailure(JObject? current)
    {
        if(busy||disposed)return;
        SetReport("daily",null,null,null);
        localRequest=new JObject {["action"]="prepare_task_failure",["app_version"]=AppVersion()};
        if(current!=null)localRequest["launch_context"]=current.DeepClone();
    }

    // The reporter itself may be the missing component. Permit copying a
    // minimal local summary, but never simulate a submission or a receipt.
    private bool ShowLocalFailure()
    {
        if(mode!="daily"||localRequest?["launch_context"] is not JObject current)return false;
        var summary=DailyFailureAttempt.Summary(current);
        preview.Text=previewText="MaaUma 日活失败报告\n版本："+AppVersion()+
            "\n失败时间："+Time(current["failed_at"])+"\n"+summary;
        status.Text="报告组件暂不可用。可以复制下方文字反馈。";
        imageNotice.Text="未读取当前屏幕，未提交任何内容。";
        return true;
    }

    public void SetUafFailure(string run,int round,string stamp)
    {
        if(busy||disposed)return;
        SetReport("uaf",run,null,null);
        localRequest=new JObject {["action"]="prepare_uaf_failure",["app_version"]=AppVersion(),
            ["run_id"]=run,["round"]=round,["paused_at"]=stamp};
    }

    private string AppVersion()
    {
        try {
            var value=S(JObject.Parse(File.ReadAllText(Path.Combine(packageRoot,"interface.json"),Encoding.UTF8))["version"],64);
            return System.Text.RegularExpressions.Regex.IsMatch(value,@"\A[0-9A-Za-z.+_-]{1,64}\z")?value:"unknown";
        }catch{return "unknown";}
    }

    private void ShowImage(JObject result)
    {
        if(result["image"] is not JObject saved)
        {
            imageNotice.Text=MissingImage(result);
            return;
        }
        if(localRequest==null && S(context?["frame_relation"]) is not ("at_stop" or "last_observed"))
        {
            imageNotice.Text="留档图来自更早的操作，无法对应本次停机。此处只提供文字报告。";
            return;
        }
        var data=Convert.FromBase64String((string?)saved["data_base64"]??"");
        var hash=Convert.ToHexString(SHA256.HashData(data)).ToLowerInvariant();
        if(S(saved["media_type"])!="image/jpeg" || data.Length is < 4 or > 8388608
           || data[0]!=0xff || data[1]!=0xd8 || data[2]!=0xff || data[^2]!=0xff || data[^1]!=0xd9
           || hash!=S(saved["sha256"]) || localRequest==null&&hash!=S(context?["frame_sha256"]))
            throw new IOException();
        using var stream=new MemoryStream(data,false);
        var candidate=new Bitmap(stream);
        if(candidate.PixelSize.Width!=(int?)saved["width"] || candidate.PixelSize.Height!=(int?)saved["height"]
           || candidate.PixelSize.Width is <1 or >1600 || candidate.PixelSize.Height is <1 or >1600)
        {candidate.Dispose();throw new IOException();}
        bitmap=candidate;image.Source=bitmap;image.IsVisible=true;
        jpeg=data;imageSha=hash;
        imageNotice.Text=mode=="uaf"?"本局暂停时留存的最后一张游戏画面，实际停机页面可能已变化。":
            mode=="daily"?"停止前的游戏画面\n"+Time(saved["captured_at"]):
            (S(context?["frame_relation"])=="at_stop"?"停机时保存的游戏画面":"停止前最后观察到的游戏画面，页面可能已变化")+
            "\n停止时间 "+Time(context?["stop_recorded_at"])+" · 截图时间 "+Time(context?["captured_at"]);
    }

    private JObject PacerDraft(bool include)=>new() {["action"]="prepare_runtime_stop_report",["mode"]=mode,["run_id"]=runId,
        ["context"]=context?.DeepClone(),["include_screenshot"]=include,["app_version"]=AppVersion(),
        ["message"]=message,["stack_trace"]=details};

    private static string ReportKey(JObject response)
    {
        if((bool?)response["ok"]!=true||!Guid.TryParseExact(S(response["report_id"]),"D",out var id))throw new IOException();
        return id.ToString("D");
    }

    public async Task LoadEvidenceAsync()
    {
        if(busy||disposed||reportId!=null)return;
        busy=true;Buttons();
        try
        {
            JObject evidence,draft;
            if(localRequest!=null)
            {
                evidence=draft=await request((JObject)localRequest.DeepClone());
            }
            else
            {
                try { evidence=await request(new JObject {["action"]="runtime_stop_evidence",["mode"]=mode,["run_id"]=runId}); }
                catch {evidence=new JObject();}
                if(disposed)return;
                context=(evidence["context"] as JObject)?.DeepClone() as JObject;
                draft=await request(PacerDraft(false));
            }
            if(disposed)return;
            if((bool?)draft["ok"]!=true)
            {
                if(ShowLocalFailure())return;
                status.Text=S(draft["code"]) switch {
                    "error_feedback_no_task_failure"=>"尚无可查看的失败记录。",
                    "error_feedback_stop_changed"=>"本次停机记录已变化，请返回总览重新打开。",
                    _=>"未能读取本地报告，请关闭后重试。"};
                preview.Text="未提交任何内容。";imageNotice.Text="没有读取当前屏幕。";return;
            }
            var id=ReportKey(draft);
            var text=S(draft["preview_text"],65537);
            if(string.IsNullOrWhiteSpace(text)||text.Length>65536||localRequest==null&&(int?)draft["screenshot_count"]!=0)
                throw new IOException();
            previewSha=S(draft["preview_sha256"],64);
            preview.Text=previewText=text;
            reportId=id;
            try {ShowImage(evidence);}
            catch {imageNotice.Text="截图未能核对，只可提交文字。不会补截当前画面。";}
            if(mode=="daily"&&draft["launch_failure"]?.Value<bool>()==true)
                imageNotice.Text="本次没有关联的停机截图，提交时只发送上方文字。";
            status.Text=jpeg!=null?"本地预览 · 默认只提交文字":"本地预览 · 本次仅有文字";
            if(mode=="daily"&&draft["unsaved_launch"]?.Type==JTokenType.Boolean&&(bool)draft["unsaved_launch"]!
               &&localRequest?["launch_context"] is JObject snapshot)
            {
                unsavedLaunch=(JObject)snapshot.DeepClone();
                unsavedLaunch["app_version"]=localRequest["app_version"]?.DeepClone();
                status.Text="本机无法保存报告。仍可提交下方文字，请保留反馈单号。";
            }
            if(draft["acknowledgement"] is JObject ack)ShowReceipt(ack);
        }
        catch {
            if(!disposed&&!ShowLocalFailure()){
                status.Text="脱敏摘要暂时不可用，请重新打开报告。";
                preview.Text="未提交任何内容。";
            }
        }
        finally {busy=false;Buttons();}
    }

    private void ShowReceipt(JObject result)
    {
        var key=S(result["feedback_id"]);
        if((bool?)result["submission_confirmed"]!=true || key.Length!=39||!key.StartsWith("BF-",StringComparison.Ordinal)
           ||!Guid.TryParseExact(key[3..],"D",out _)||(int?)result["screenshot_count"] is not (0 or 1))
            throw new IOException();
        sent=true;
        receipt.Text=key;
        var included=(int?)result["screenshot_count"]==1;
        attach.IsChecked=included&&jpeg!=null;
        status.Text=(included?"报告已收到，含 1 张截图。":"文字报告已收到，未附截图。")+"请保留单号，奇宝子会按单号同步工单。";
    }

    public async Task SubmitCurrentAsync()
    {
        if(StrategyPackCatalog.IsSessionLaunch||busy||disposed||sent||reportId==null)return;
        var include=attach.IsChecked==true;
        if(include&&(jpeg==null||imageSha==null))return;
        busy=true;Buttons();submit.Content="正在提交…";
        try
        {
            JObject input;
            if(localRequest!=null)
            {
                input=new JObject {["action"]="submit",["report_id"]=reportId,
                    ["preview_sha256"]=previewSha,["include_screenshot"]=include};
                if(include)input["screenshot_sha256"]=imageSha;
                if(unsavedLaunch!=null)input["unsaved_launch"]=unsavedLaunch.DeepClone();
            }
            else
            {
                if(include&&frozenImageReport==null)
                {
                    var draft=await request(PacerDraft(true));
                    if(disposed)return;
                    if((bool?)draft["ok"]!=true||(int?)draft["screenshot_count"]!=1
                       || S(draft["screenshot_sha256"])!=imageSha||S(draft["preview_text"],65537)!=previewText)
                    {
                        status.Text="停机记录或图片已变化，未提交。请重新打开核对，或取消勾选后只提交已预览的文字。";
                        return;
                    }
                    frozenImageReport=ReportKey(draft);
                }
                input=new JObject {["action"]="submit_runtime_stop_report",["report_id"]=include?frozenImageReport:reportId};
            }
            status.Text=include?"正在提交文字和 1 张截图…":"正在提交文字…";
            var result=await upload(input);
            if(disposed)return;
            if((bool?)result["ok"]!=true)
            {
                status.Text=S(result["code"]) switch {
                    "error_feedback_stop_changed"=>"记录或截图已变化，未提交。请重新打开核对，或取消勾选后只发文字。",
                    "runtime_stop_report_rate_limited" or "error_feedback_rate_limited"=>"提交过于频繁，稍后可重试。",
                    "error_feedback_rejected" or "bug_feedback_too_large"=>"服务未接受这份报告，可复制文字反馈。",
                    _=>"尚未收到有效回执。可重试同一份报告，或复制文字反馈。"};
                return;
            }
            ShowReceipt(result);
        }
        catch {status.Text="暂未确认提交成功。可重试同一份报告，或复制文字反馈。";}
        finally {busy=false;Buttons();}
    }

    private async Task SaveImageAsync()
    {
        if(StrategyPackCatalog.IsSessionLaunch||busy||disposed||jpeg==null)return;
        try
        {
            var storage=TopLevel.GetTopLevel(this)?.StorageProvider??throw new IOException();
            var file=await storage.SaveFilePickerAsync(new FilePickerSaveOptions {
                Title="保存停机截图",SuggestedFileName="MaaUma-停机截图.jpg",DefaultExtension="jpg",
                FileTypeChoices=[new FilePickerFileType("JPEG 图片"){Patterns=["*.jpg"]}]});
            if(file==null||disposed)return;
            await using var stream=await file.OpenWriteAsync();
            if(stream.CanSeek)stream.SetLength(0);
            await stream.WriteAsync(jpeg);
            status.Text="已保存预览中的截图。";
        }
        catch {status.Text="截图保存失败，请换个位置重试。";}
    }

    public async Task CopyCurrentAsync(Func<string,Task> copyText)
    {
        if(StrategyPackCatalog.IsSessionLaunch||busy||disposed||previewText==null)return;
        try {await copyText(previewText);status.Text="已复制脱敏文字。";}
        catch {status.Text="复制失败，可直接选中预览中的文字复制。";}
    }

    public void Dispose()
    {
        if(disposed)return;
        disposed=true;zoomWindow?.Close();zoomWindow=null;
        image.Source=null;bitmap?.Dispose();bitmap=null;jpeg=null;Buttons();
    }
}
