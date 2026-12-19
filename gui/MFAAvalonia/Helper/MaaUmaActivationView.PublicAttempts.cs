using System;
using System.IO;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class MaaUmaActivationView
{
    private readonly Button inspectAttempt = new() { Name="MaaUmaInspectPublicAttempt", Content="查看日活占用", Margin=new Thickness(0,0,12,8) };
    private readonly TextBlock attemptSummary = new() { Name="MaaUmaPublicAttemptSummary", TextWrapping=TextWrapping.Wrap };
    private readonly TextBlock attemptHint = new() { Name="MaaUmaPublicAttemptHint", TextWrapping=TextWrapping.Wrap, FontSize=13 };
    private readonly CheckBox attemptHandled = new() { Name="MaaUmaPublicAttemptHandled", Content="我已手动处理并核对游戏结果" };
    private readonly Button archiveAttempt = new() { Name="MaaUmaArchivePublicAttempt", Content="归档并解除占用" };
    private readonly StackPanel attemptDetails = new() { Name="MaaUmaPublicAttemptDetails", Spacing=6, IsVisible=false };
    private readonly StackPanel attemptConfirmation = new() { Spacing=6, IsVisible=false };
    private string? attemptToken;

    private bool IsCommunityPackage()
    {
        foreach (var file in new[] { "maauma-edition.json", "maauma-suite.json", "public-package-manifest.json" })
        {
            var path=Path.Combine(root,file);
            if (!File.Exists(path)) continue;
            try
            {
                if ((string?)JObject.Parse(File.ReadAllText(path))["edition"]=="community") return true;
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or Newtonsoft.Json.JsonException)
            {
                return false;
            }
        }
        return false;
    }

    private Control BuildAttemptDetails()
    {
        PacerPolishTheme.Secondary(inspectAttempt);
        PacerPolishTheme.Secondary(archiveAttempt);
        PacerPolishTheme.Bind(attemptSummary,TextBlock.ForegroundProperty,PacerPolishTheme.Text);
        PacerPolishTheme.Bind(attemptHint,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
        PacerPolishTheme.Bind(attemptHandled,CheckBox.ForegroundProperty,PacerPolishTheme.Text);
        attemptConfirmation.Children.Add(PacerPolishTheme.TextBlock(
            "归档会保留记录并解除占用，原任务将无法自动续跑。不会操作游戏、补发或消耗门票。",
            PacerPolishTheme.HintSize,PacerPolishTheme.Warn));
        attemptHandled.Margin=new Thickness(0,0,12,0);
        attemptConfirmation.Children.Add(new WrapPanel { Children={attemptHandled,archiveAttempt} });
        attemptDetails.Children.Add(attemptSummary);
        attemptDetails.Children.Add(attemptHint);
        attemptDetails.Children.Add(attemptConfirmation);
        inspectAttempt.Click+=async (_,_)=>await ReviewPublicAttempt(false);
        archiveAttempt.Click+=async (_,_)=>await ReviewPublicAttempt(true);
        attemptHandled.IsCheckedChanged+=(_,_)=>UpdateAttemptButtons();
        Unloaded+=(_,_)=>ClearAttemptDetails();
        UpdateAttemptButtons();
        return attemptDetails;
    }

    private void ClearAttemptDetails()
    {
        attemptToken=null;
        attemptHandled.IsChecked=false;
        attemptSummary.Text=attemptHint.Text="";
        attemptConfirmation.IsVisible=attemptDetails.IsVisible=false;
    }

    private void UpdateAttemptButtons()
    {
        inspectAttempt.IsEnabled=!busy && !StrategyPackCatalog.IsSessionLaunch;
        if (!currentIdle) attemptHandled.IsChecked=false;
        attemptHandled.IsEnabled=inspectAttempt.IsEnabled && currentIdle && attemptToken!=null;
        archiveAttempt.IsEnabled=attemptHandled.IsEnabled && attemptHandled.IsChecked==true;
    }

    private void ShowPublicAttempt(JObject result)
    {
        var status=(string?)result["status"];
        var task=(string?)result["task_label"] ?? (string?)result["task"] ?? "未知任务";
        var pending=(bool?)result["pending"] switch { true=>"有", false=>"无", null=>"未知" };
        var hint=(string?)result["hint"];
        attemptSummary.Text=status switch
        {
            "active" => $"上次日活 · {task}  ·  {(string?)result["started_at"] ?? "时间未记录"}  ·  {(string?)result["endpoint"] ?? "端口未记录"}\n" +
                        $"停止原因  {(string?)result["reason"] ?? "未记录"}  ·  待核实操作  {pending}",
            "busy" when result["task"]!=null => $"设备占用中 · {task}  ·  {result["endpoint"]}",
            _ when !string.IsNullOrWhiteSpace(hint) => hint,
            "idle" => "当前没有未结束的日活记录。",
            "archived" => "已归档上次日活记录，日活占用已解除。",
            "busy" => "有任务正在运行，请在任务停止后重新查看。",
            "changed" => "日活记录已变化，请重新查看并核对。",
            "unreadable" => "无法读取上次日活记录。请保留记录并提交问题反馈。",
            _ => "暂时无法核对日活占用，请稍后重新查看。"
        };
        attemptHint.Text=hint;
        if (status=="active" && (bool?)result["can_resume"]==true && string.IsNullOrWhiteSpace(attemptHint.Text))
            attemptHint.Text=$"如需继续，请连接上述模拟器，按原设置单独启动「{task}」。";
        attemptHint.IsVisible=!string.IsNullOrWhiteSpace(attemptHint.Text) && attemptHint.Text!=attemptSummary.Text;
        if (status=="active" && (bool?)result["can_archive"]==true && result["token"]?.Type==JTokenType.String
            && !string.IsNullOrWhiteSpace((string?)result["token"]))
        {
            attemptToken=(string?)result["token"];
            attemptConfirmation.IsVisible=true;
        }
    }

    private async Task ReviewPublicAttempt(bool archive)
    {
        if (busy || StrategyPackCatalog.IsSessionLaunch || !IsCommunityPackage()) return;
        var token=attemptToken;
        if (archive && (!currentIdle || token==null || attemptHandled.IsChecked!=true)) return;
        ClearAttemptDetails();
        Busy(true);
        attemptDetails.IsVisible=true;
        attemptSummary.Text=archive?"正在核对并归档日活记录…":"正在读取日活记录…";
        try
        {
            if (archive && !await CheckIdleAsync())
            {
                attemptSummary.Text="仍有任务运行或状态未确认，未归档。请停止任务后重新查看。";
                return;
            }
            var input=archive
                ? new JObject {["action"]="archive_public_attempt", ["token"]=token, ["confirmed"]=true}
                : new JObject {["action"]="inspect_public_attempt"};
            ShowPublicAttempt(await request(input));
        }
        catch
        {
            attemptSummary.Text=archive?"归档结果未确认，请重新查看日活占用。":"无法读取日活占用，请稍后重试。";
        }
        finally { Busy(false); await UpdateIdle(); }
    }
}
