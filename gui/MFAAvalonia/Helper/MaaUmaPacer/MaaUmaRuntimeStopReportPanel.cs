using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Threading;
using Avalonia.Threading;
using UmaCutPanel;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Media.Imaging;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

/// <summary>One user-opened RuntimeStop draft; previews only backend-bound saved game pixels.</summary>
public sealed class MaaUmaRuntimeStopReportPanel : StackPanel, IDisposable
{
    private readonly string packageRoot;
    private readonly Func<JObject,Task<JObject>> request;
    private readonly TextBlock status=Text("正在读取本次停止的本地留档…");
    private readonly TextBlock imageNotice=Text("没有读取当前画面或桌面。");
    private readonly Image image=new() {Name="PacerStopSavedImage",Height=320,MaxWidth=520,
        Stretch=Stretch.Uniform,HorizontalAlignment=HorizontalAlignment.Center,IsVisible=false};
    private readonly Button zoom=new() {Name="PacerStopEnlargeScreenshot",Content=Text("放大留档图"),IsEnabled=false};
    private readonly TextBox preview=new() {Name="PacerStopReportPreviewText",IsReadOnly=true,
        AcceptsReturn=true,TextWrapping=TextWrapping.Wrap,MinHeight=100,MaxHeight=180,
        Text="正在准备脱敏停止摘要……"};
    private readonly Button copy=new() {Name="PacerCopyStopReport",Content=Text("复制脱敏报告")};
    private JObject? context;
    private string mode="career",runId="",message="",details="";
    private string? reportId,previewText;
    private Bitmap? bitmap;
    private Window? zoomWindow;
    private bool busy,imageAvailable,disposed;

    public MaaUmaRuntimeStopReportPanel(string packageRoot,Func<JObject,Task<JObject>> request)
    {
        this.packageRoot=Path.GetFullPath(packageRoot);
        this.request=request;
        Name="PacerRuntimeStopReportPanel";Spacing=12;
        PacerPolishTheme.Install(this);
        PacerPolishTheme.Bind(this,BackgroundProperty,PacerPolishTheme.Bg);
        status.Name="PacerStopReportStatus";imageNotice.Name="PacerStopScreenshotNotice";
        status.FontWeight=FontWeight.SemiBold;
        imageNotice.FontSize=PacerPolishTheme.HintSize;
        PacerPolishTheme.Bind(imageNotice,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
        PacerPolishTheme.Secondary(zoom);
        PacerPolishTheme.Secondary(copy);
        preview.FontSize=PacerPolishTheme.BodySize;
        PacerPolishTheme.Bind(preview,TextBox.BackgroundProperty,PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(preview,TextBox.ForegroundProperty,PacerPolishTheme.Text);
        PacerPolishTheme.Bind(preview,TextBox.BorderBrushProperty,PacerPolishTheme.Line);
        Children.Add(PacerPolishTheme.Card(status));
        var imageHeading=PacerPolishTheme.TextBlock("留档游戏画面",PacerPolishTheme.SectionSize);
        imageHeading.FontWeight=FontWeight.SemiBold;
        Children.Add(PacerPolishTheme.Card(new StackPanel {Spacing=10,Children={imageHeading,imageNotice,image,zoom}}));
        var textPreview=new Expander {Header=Text("脱敏文字预览"),Content=PacerPolishTheme.Card(preview,12),IsExpanded=true,
            FontSize=PacerPolishTheme.BodySize,HorizontalContentAlignment=HorizontalAlignment.Stretch};
        PacerPolishTheme.Bind(textPreview,Expander.ForegroundProperty,PacerPolishTheme.Text);
        PacerPolishTheme.Bind(textPreview,Expander.BackgroundProperty,PacerPolishTheme.Panel);
        PacerPolishTheme.Bind(textPreview,Expander.BorderBrushProperty,PacerPolishTheme.Line);
        Children.Add(textPreview);
        if(!StrategyPackCatalog.IsSessionLaunch)Children.Add(copy);
        copy.Click+=async(_,_)=> {
            if(TopLevel.GetTopLevel(this)?.Clipboard is { } clipboard)await CopyCurrentAsync(clipboard.SetTextAsync);
        };
        zoom.Click+=(_,_)=> {
            if(bitmap==null)return;
            zoomWindow?.Close();
            zoomWindow=new Window {Title="本次停止的留档游戏画面",Width=500,Height=850,
                WindowStartupLocation=WindowStartupLocation.CenterOwner,
                Content=new Image {Source=bitmap,Stretch=Stretch.Uniform}};
            PacerPolishTheme.Install(zoomWindow);
            PacerPolishTheme.Bind(zoomWindow,TemplatedControl.BackgroundProperty,PacerPolishTheme.Bg);
            PacerPolishTheme.Bind(zoomWindow,TemplatedControl.ForegroundProperty,PacerPolishTheme.Text);
            if(TopLevel.GetTopLevel(this) is Window owner&&owner.IsVisible)zoomWindow.Show(owner);else zoomWindow.Show();
        };
        Buttons();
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
    private void Buttons()
    {
        copy.IsEnabled=!busy&&!disposed;
        zoom.IsEnabled=imageAvailable&&!disposed;
    }
    public void SetReport(string mode,string? runId,string? message,string? details)
    {
        if(busy)return;
        this.mode=mode;this.runId=runId??"";this.message=Limited(message,8000);this.details=Limited(details,24000);
        reportId=previewText=null;context=null;
        imageAvailable=false;image.IsVisible=false;image.Source=null;bitmap?.Dispose();bitmap=null;
        Buttons();
    }
    private string AppVersion()
    {
        try {
            var value=S(JObject.Parse(File.ReadAllText(Path.Combine(packageRoot,"interface.json"),Encoding.UTF8))["version"],64);
            return Regex.IsMatch(value,@"\A[0-9A-Za-z.+_-]{1,64}\z")?value:"unknown";
        }catch{return "unknown";}
    }

    public async Task LoadEvidenceAsync()
    {
        if(busy||disposed)return;
        busy=true;Buttons();
        try {
            var result=await request(new JObject {["action"]="runtime_stop_evidence",["mode"]=mode,["run_id"]=runId});
            if(disposed)return;
            context=(result["context"] as JObject)?.DeepClone() as JObject;
            if((bool?)result["ok"]==true && S(result["status"])=="available" && result["image"] is JObject saved) {
                var encoded=saved["data_base64"]?.Type==JTokenType.String?saved["data_base64"]!.Value<string>()??"":"";
                var data=Convert.FromBase64String(encoded);
                if(S(saved["media_type"])!="image/jpeg" || data.Length<=0
                    || data.Length<3 || data[0]!=0xff || data[1]!=0xd8 || data[2]!=0xff
                    || !string.Equals(Convert.ToHexString(SHA256.HashData(data)),S(saved["sha256"],64),StringComparison.OrdinalIgnoreCase))
                    throw new IOException();
                using var stream=new MemoryStream(data,false);
                var candidate=new Bitmap(stream);
                if(candidate.PixelSize.Width!=(int?)saved["width"] || candidate.PixelSize.Height!=(int?)saved["height"]
                    || candidate.PixelSize.Width<=0 || candidate.PixelSize.Height<=0) {candidate.Dispose();throw new IOException();}
                bitmap=candidate;image.Source=bitmap;image.IsVisible=true;imageAvailable=true;
                var cached=S(context?["frame_scope"]).Contains("before",StringComparison.OrdinalIgnoreCase);
                var relation=S(context?["frame_relation"]);
                var historical=relation is "historical_context" or "legacy_unverified";
                var age=(double?)context?["frame_age_seconds"];
                var warning=S(context?["frame_warning"]) switch {
                    "turn_changed_since_frame"=>"画面采集后脚本回合序号已变化，无法对应停止步骤。",
                    "earlier_observation"=>"这是停止前已观察的画面，不能据此确认停止瞬间页面。",
                    "capture_binding_not_recorded"=>"旧留档没有连续观察来源，无法确认停止步骤。",
                    "owner_turn_not_recorded"=>"画面对应的脚本回合序号未记录。",
                    _=>""
                };
                imageNotice.Text=(historical?"历史游戏画面，仅作上下文；不是停机现场。":
                    cached?"停止前最近已观察的游戏画面（非实时；页面可能已变化）。":"当时保存的游戏画面。")+
                    "\n停止记录："+Time(context?["stop_recorded_at"])+"；画面采集："+Time(context?["captured_at"])+
                    (age.HasValue?"\n画面早于停止记录 "+age.Value.ToString("0.###")+" 秒。":"")+
                    (warning.Length>0?"\n"+warning:"")+
                    "\n局号："+S(context?["run_id"],160)+"；停止原因："+S(context?["stop_reason"],160)+
                    "\n此图来自已存的游戏画面，不会截取当前游戏或桌面。";
            } else {
                imageNotice.Text=MissingImage(result);
            }
        }catch {
            imageAvailable=false;image.Source=null;image.IsVisible=false;bitmap?.Dispose();bitmap=null;
            imageNotice.Text="留档图暂未读取或未能核对，不会采现在的画面替代。";
        }
        try {await PrepareAsync();}
        catch {status.Text="脱敏摘要暂未准备好，可稍后重试复制。";}
        finally {busy=false;Buttons();}
    }

    private async Task<bool> PrepareAsync()
    {
        if(reportId!=null&&previewText!=null)return true;
        const bool wanted=false;
        var response=await request(new JObject {["action"]="prepare_runtime_stop_report",["mode"]=mode,["run_id"]=runId,
            ["context"]=context?.DeepClone(),["include_screenshot"]=wanted,["app_version"]=AppVersion(),
            ["message"]=message,["stack_trace"]=details});
        var count=(int?)response["screenshot_count"];
        if((bool?)response["ok"]!=true || !Guid.TryParseExact(S(response["report_id"]),"D",out var id)
            || response["preview_text"]?.Type!=JTokenType.String || count is not (0 or 1)
            || !wanted&&count==1)throw new IOException();
        var text=S(response["preview_text"],65537);
        if(string.IsNullOrWhiteSpace(text)||text.Length>65536)throw new IOException();
        reportId=id.ToString("D");previewText=text;preview.Text=text;
        status.Text="已准备本地脱敏摘要，不会上传。";
        return true;
    }

    public async Task CopyCurrentAsync(Func<string,Task> copyText)
    {
        if(StrategyPackCatalog.IsSessionLaunch||busy||disposed)return;
        busy=true;Buttons();
        try {
            await PrepareAsync();await copyText(previewText!);
            status.Text="已复制脱敏文字报告。";
        }catch {status.Text="脱敏报告暂未准备好，可稍后重试复制。";}
        finally {busy=false;Buttons();}
    }
    public void Dispose()
    {
        if(disposed)return;disposed=true;zoomWindow?.Close();zoomWindow=null;
        image.Source=null;bitmap?.Dispose();bitmap=null;Buttons();
    }
}
