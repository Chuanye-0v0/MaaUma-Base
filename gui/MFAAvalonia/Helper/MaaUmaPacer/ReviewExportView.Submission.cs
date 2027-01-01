using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using T = UmaCutPanel.PacerPolishTheme;

namespace UmaCutPanel;

internal sealed partial class ReviewExportView
{
    private Func<JObject,Task<JObject>>? sendReview;

    // Only displayed game values. Never serialize the run, plan, raw events or paths.
    private static string ReviewValue(object? value)
    {
        var text=Regex.Replace(value?.ToString()??"", @"\s+", " ").Trim();
        return Regex.IsMatch(text,@"(?i)(?:[a-z]:[\\/]|\\\\|https?://|[\w.+-]+@[\w.-]+|\d{7,}|\b(?:\d{1,3}\.){3}\d{1,3}\b|token|密码|验证码|账号|密钥)")
            ?"［已隐藏］":text;
    }

    private static string ReviewLines(IEnumerable<string> items)
    {
        var result=new StringBuilder();
        foreach(var line in items){
            if(result.Length+line.Length+1>3980){
                result.Append("…（其余内容未附带）");
                break;
            }
            result.Append(line).Append('\n');
        }
        return result.Length==0?"未记录":result.ToString().TrimEnd();
    }

    private string? PauseReason(ReviewRun run)
    {
        if(!run.Uaf||run.Status!="已暂停")return null;
        const string unavailable="未附带";
        try {
            // The batch root also receives markers for later rounds. Never fall back to it or an older pause.
            if(run.Folder==null||run.Index is not int round||round<1)return unavailable;
            var batch=run.Id.Split('/');
            if(batch.Length!=3||run.Id!=$"uaf/{batch[1]}/{round}")return unavailable;
            var relative="runs/uaf-cn/"+batch[1]+(round==1?"":$"/round-{round:D4}");
            if(CareerReviewData.Subfolder(packageRoot,relative)!=run.Folder)return unavailable;
            var path=Path.Combine(run.Folder,"trace.jsonl");
            if(!File.Exists(path)||!CareerReviewData.Local(path))return unavailable;
            using var file=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete);
            var size=file.Length;
            var tail=new byte[(int)Math.Min(size,4096)];
            file.Position=size-tail.Length;
            file.ReadExactly(tail);
            if(tail.Length<2||tail[^1]!='\n'||file.Length!=size)return unavailable;
            var start=Array.LastIndexOf(tail,(byte)'\n',tail.Length-2)+1;
            if(start==0&&size>tail.Length)return unavailable;
            var row=JObject.Parse(Encoding.UTF8.GetString(tail,start,tail.Length-start),
                new JsonLoadSettings{DuplicatePropertyNameHandling=DuplicatePropertyNameHandling.Error});
            if(row["kind"] is not JValue {Value:"pause"}||row["at"] is not JValue {Value:string at}
                ||!DateTime.TryParseExact(at,"yyyy-MM-dd HH:mm:ss",CultureInfo.InvariantCulture,DateTimeStyles.None,out _)
                ||row["message"] is not JValue {Value:string message})return unavailable;
            // Only fixed runtime prompts. Free-form errors, filenames and frame references stay local.
            return message switch {
                "已按要求暂停" or "检测到本局养成目标未达成，已暂停并保留现场" or
                "已取消重赛，等待返回结果页" or "重赛窗口尚未打开，请查看比赛结果" or
                "重赛已提交，等待比赛画面更新" or "闹钟重赛已提交，等待次数更新" or
                "重赛弹窗未核实，未消耗闹钟" or "上次闹钟使用结果未确认，未重复提交" or
                "重赛需单独确认" or "比赛重试页面，请核对资源选项" or
                "请手动确认或取消重赛，再点继续原局" or
                "检测到网络连接异常，已暂停并保留现场，请在游戏内重试后点继续"=>message,
                _=>unavailable
            };
        } catch(Exception e) when(e is IOException or UnauthorizedAccessException or ArgumentException or Newtonsoft.Json.JsonException){
            return unavailable;
        }
    }

    private static IEnumerable<string> OutcomeLines(CareerReviewData data,string? pause)
    {
        if(pause!=null)yield return "暂停原因 · "+pause;
        yield return $"已学技能 · {SkillCount(data)} 项";
        foreach(var b in data.Skills.OfType<JObject>()){
            yield return $"{ReviewValue(b["label"])}　{BatchSummary(b)}";
            yield return string.Join("、",(b["skills"] as JArray??[]).OfType<JObject>()
                .Select(s=>ReviewValue(s["name"])+(s["cost"]?.Type==JTokenType.Integer?$" {s["cost"]}Pt":"")));
        }
        yield return "\n因子对比 · "+ReviewValue(data.FactorNote);
        if(data.Factors.Length==0)yield return "未记录";
        bool selected=data.Factors.Any(g=>g.Selected);
        foreach(var g in data.Factors.OrderByDescending(g=>g.Selected)){
            yield return $"【{(g.Selected?"保留":selected?"放弃":"记录")}】{g.Label} · {g.Total}";
            yield return g.Rows.Length==0?"记录不完整":string.Join("、",g.Rows.Select(f=>
                $"{f.Stars}★{ReviewValue(f.Name)}"+(f.Points.HasValue?$"={f.Points:0.####}":"")));
        }
    }

    private void PreviewSubmission(ReviewRun run,CareerReviewData data)
    {
        var upload=sendReview;
        var ticket=generation;
        bool SameRun()=>ticket==generation && ReferenceEquals(current,data) && ReferenceEquals(records.SelectedItem,run);
        if(busy||upload==null||!SameRun())return;
        var title=$"育成复盘 · {run.Scenario} · {ReviewValue(run.Title)} {run.Started:MM-dd HH:mm} {run.Round} {ReviewValue(run.Status)}".Trim();
        if(title.Length>160)title=$"育成复盘 · {run.Scenario} · {run.Started:MM-dd HH:mm} {run.Round}".Trim();
        var steps=ReviewLines(data.Turns.OfType<JObject>().Select(r=>{
            var extra=ReviewValue(r["detail"]);
            if(extra is "已确认执行" or "回合已推进" or "已点击")extra="";
            return $"{r["turn"]??"–"} {ReviewValue(r["title"])} {extra}".TrimEnd();
        }));
        var pause=PauseReason(run);
        var outcome=ReviewLines(OutcomeLines(data,pause));
        var grid=new Grid{Name="ReviewSubmission",RowDefinitions=new("Auto,*,Auto"),RowSpacing=10};
        var head=new StackPanel{Spacing=6,Children={
            Heading("提交复盘 · 本地预览",18),
            T.TextBlock("确认后向维护者发送下方文字、补充说明和版本号。不会附带图片、配置或原始日志。",13,T.Sub)
        }};
        grid.Children.Add(head);
        var body=new StackPanel{Spacing=12};
        body.Children.Add(Heading(title,15));
        var note=new TextBox{Name="FeedbackDescription",Watermark="补充说明（可选，请勿填写个人信息）",
            AcceptsReturn=true,MinHeight=64,MaxHeight=110,MaxLength=2000,TextWrapping=TextWrapping.Wrap};
        body.Children.Add(note);
        body.Children.Add(Heading(pause==null?"技能与因子":"暂停原因、技能与因子",15));
        var rows=T.TextBlock(outcome,14,T.Text);rows.Name="FeedbackOutcome";body.Children.Add(rows);
        body.Children.Add(Heading("回合记录",15));
        var timeline=T.TextBlock(steps,14,T.Text);timeline.Name="FeedbackSteps";body.Children.Add(timeline);
        var scroll=Scroll("FeedbackPreview",T.Card(body,14));
        Grid.SetRow(scroll,1);grid.Children.Add(scroll);
        var consent=new CheckBox{Name="ConfirmFeedback",Content="已核对本局内容，同意提交"};
        var submit=new Button{Name="SubmitFeedback",Content="确认提交",IsEnabled=false};
        var cancel=new Button{Name="CancelFeedback",Content="返回复盘"};
        T.Primary(submit);T.Secondary(cancel);
        var message=T.TextBlock("",13,T.Sub);message.Name="ReviewSubmissionStatus";
        var footer=new StackPanel{Spacing=7,Children={consent,message,
            new StackPanel{Orientation=Orientation.Horizontal,Spacing=10,Children={submit,cancel}}}};
        Grid.SetRow(footer,2);grid.Children.Add(footer);
        detail.Content=grid;
        cancel.Click+=(_,_)=>{if(!busy&&SameRun())ShowRun(run,data);};
        bool sent=false;
        var id=Guid.NewGuid().ToString("D");
        consent.IsCheckedChanged+=(_,_)=>submit.IsEnabled=!sent&&!busy&&SameRun()&&consent.IsChecked==true;
        note.TextChanged+=(_,_)=>{consent.IsChecked=false;id=Guid.NewGuid().ToString("D");};
        submit.Click+=async(_,_)=>{
            if(busy||sent||consent.IsChecked!=true||!SameRun()||detail.Content!=grid)return;
            Busy(true);
            submit.IsEnabled=cancel.IsEnabled=consent.IsEnabled=note.IsEnabled=false;
            message.Text="正在提交本局复盘…";
            try {
                var result=await upload(new JObject{
                    ["action"]="submit_career_review",["submission_id"]=id,["title"]=title,
                    ["steps"]=steps,["actual"]=outcome,["expected"]=note.Text??""
                });
                var number=(string?)result["feedback_id"];
                sent=result["ok"]?.Type==JTokenType.Boolean&&(bool)result["ok"]! &&
                    result["submission_confirmed"]?.Type==JTokenType.Boolean&&(bool)result["submission_confirmed"]! &&
                    number!=null&&number.StartsWith("BF-",StringComparison.OrdinalIgnoreCase)&&Guid.TryParseExact(number[3..],"D",out _);
                if(sent){
                    message.Text="提交成功，工单号已生成。";
                    footer.Children.Add(new TextBox{Name="ReviewFeedbackId",Text=number,IsReadOnly=true});
                    submit.Content="已提交";
                } else message.Text=(string?)result["code"] switch {
                    "career_review_rate_limited"=>"提交过于频繁，请稍后再试。",
                    "career_review_local_only"=>"当前版本只支持本地查看。",
                    "career_review_invalid"=>"复盘内容或长度不符合要求，请检查补充说明。",
                    _=>"尚未收到提交回执，可重试同一份复盘。"
                };
            } catch(Exception) {
                message.Text="未能确认提交结果，请检查网络或安装文件后重试。";
            } finally {
                Busy(false);
                cancel.IsEnabled=true;
                note.IsEnabled=consent.IsEnabled=!sent;
                consent.IsChecked=false;
            }
        };
    }
}
