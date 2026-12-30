using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWorkflowLibraryView
{
    private static readonly (string Key,string Label,string[] Setup,string[] Recipe)[] CopyParts =
    {
        ("Horse","育成马娘与衣装", ["character_id","character_name","validation_character_name"], []),
        ("Deck","卡组与好友借卡", ["support_deck","borrow_card_id","borrow_min_level","borrow_min_break"], ["support_profile"]),
        ("Parents","种马", ["parent_selection"], []),
        ("Races","自选赛程与跑法", [], ["custom_races","running_style","race_running_styles"]),
        ("Skills","学技清单与日期", [], ["shared_skill_lists","mid_skill_learning","early_skill_allowlist","arc_policy"])
    };

    private IEnumerable<JObject> CopySources => (savedLibrary["builds"] as JArray??new()).OfType<JObject>()
        .Where(b=>b.Str("id")!=buildId && IsVisiblePlan(b) && ScenarioOf(b)==ScenarioId);

    internal bool CanCopyPlan => initialized && v2BuiltinMode && !needsPurpose && CopySources.Any();
    internal bool CopyPlanFields(string sourceId,IReadOnlySet<string> selected)
    {
        if(!CanCopyPlan||busy||buildId==null||!CommitOrdinary())return false;
        CaptureEditor();
        var source=CopySources.SingleOrDefault(s=>s.Str("id")==sourceId);
        if(source?["recipe"] is not JObject recipe)return false;
        var current=EnsureBuildDraft(buildId);
        var next=(JObject)current.DeepClone();
        var target=OrdinaryObject(next,"recipe");
        var raceOwner = (selected.Contains("Races") ? recipe : target).SelectToken("setup.character_id")?.ToString();
        static void Transfer(JObject? source,JObject target,string[] keys)
        {
            foreach(var key in keys){
                if(source?[key] is JToken value)target[key]=value.DeepClone();
                else target.Remove(key);
            }
        }
        foreach(var part in CopyParts)
        {
            if(!selected.Contains(part.Key) || part.Key=="Races" && (modeId=="cut_preserve"))continue;
            if(part.Setup.Length>0)Transfer(recipe["setup"] as JObject,OrdinaryObject(target,"setup"),part.Setup);
            Transfer(recipe,target,part.Recipe);
        }
        if (ScenarioId=="uaf" && (selected.Contains("Horse") || selected.Contains("Races"))
            && (raceOwner is null or "" or "current" || raceOwner != target.SelectToken("setup.character_id")?.ToString()))
            UmaCustomRaceCalendarEditor.ClearUafGoalStyles(target);
        if(JToken.DeepEquals(next,current))return false;
        buildDrafts[buildId]=next;
        LoadSelection();
        MarkDirty();
        return true;
    }

    internal async Task OpenPlanCopyAsync()
    {
        if(!CanCopyPlan || TopLevel.GetTopLevel(SelectorBar) is not Window owner)return;
        var sources=CopySources.Select(b=>new LibraryChoice((string)b["id"]!,TaggedName(b))).ToArray();
        var box=new ComboBox{Name="PlanCopySource",ItemsSource=sources,SelectedIndex=0,HorizontalAlignment=HorizontalAlignment.Stretch};
        var prompt=new Window{Name="PlanCopyWindow",Title="从其他方案复制",Width=456,MaxHeight=Math.Max(320,owner.Bounds.Height-32),
            SizeToContent=SizeToContent.Height,WindowStartupLocation=WindowStartupLocation.CenterOwner,CanResize=false};
        PacerPolishTheme.Install(prompt);
        PacerPolishTheme.Bind(prompt,TemplatedControl.BackgroundProperty,PacerPolishTheme.Bg);
        PacerPolishTheme.Bind(prompt,TemplatedControl.ForegroundProperty,PacerPolishTheme.Text);
        var checks=new Dictionary<string,CheckBox>();
        var fields=new StackPanel{Spacing=4};
        var note=Note($"覆盖「{SelectedConfigurationLabel}」草稿里选中的部分。原方案保持不变。");
        var body=new StackPanel{Spacing=12,Margin=new Thickness(20),Children={PacerPolishTheme.TextBlock("复制已保存的方案内容",17),box,note,fields}};
        foreach(var part in CopyParts){
            if(part.Key=="Races"&&(modeId=="cut_preserve"))continue;
            var c=new CheckBox{Name="CopyPlan"+part.Key,Content=part.Label,IsChecked=part.Key=="Deck"};
            fields.Children.Add(c);checks.Add(part.Key,c);
        }
        body.Children.Add(Note("不复制连续局数、收尾方式、重抽与补给权限。来源为空的选中项会清空当前对应设置。"));
        var accept=new Button{Name="CopyPlanConfirm",Content="复制到草稿"};
        var cancel=new Button{Content="取消"};
        PacerPolishTheme.Primary(accept);PacerPolishTheme.Secondary(cancel);
        foreach(var c in checks.Values)c.IsCheckedChanged+=(_,_)=>accept.IsEnabled=checks.Values.Any(v=>v.IsChecked==true);
        accept.Click+=(_,_)=>prompt.Close(true);cancel.Click+=(_,_)=>prompt.Close(false);
        body.Children.Add(new StackPanel{Orientation=Orientation.Horizontal,HorizontalAlignment=HorizontalAlignment.Right,Spacing=8,Children={cancel,accept}});
        prompt.Content=new ScrollViewer{Content=body,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled};
        if(await prompt.ShowDialog<bool>(owner) && box.SelectedItem is LibraryChoice from){
            var changed=CopyPlanFields(from.Id,checks.Where(c=>c.Value.IsChecked==true).Select(c=>c.Key).ToHashSet());
            ToastRequested?.Invoke(changed?"已复制到草稿，请核对后保存。":"没有可应用的变更。",false,"info");
        }
    }
}
