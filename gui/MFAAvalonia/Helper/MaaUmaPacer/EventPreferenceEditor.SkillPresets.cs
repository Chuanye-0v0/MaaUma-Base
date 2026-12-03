using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;

namespace UmaCutPanel;

public sealed partial class EventPreferenceEditor
{
    private readonly EventSkillPicker targets;
    private readonly EventSkillPicker ignored;
    private readonly TextBlock priorityCount;
    private readonly TextBlock ignoredCount;
    private readonly Border priorityConflictBanner;
    private readonly TextBlock priorityConflictText;
    private readonly Border ignoredConflictBanner;
    private readonly TextBlock ignoredConflictText;

    private static (Border Banner, TextBlock Text) CreateConflictBanner(string name)
    {
        var text=PacerPolishTheme.TextBlock("",13,PacerPolishTheme.Text);
        text.TextWrapping=TextWrapping.Wrap;
        var banner=new Border {
            Name=name,
            IsVisible=false,
            CornerRadius=new CornerRadius(8),
            BorderThickness=new Thickness(1),
            Padding=new Thickness(10,6),
            Child=text
        };
        PacerPolishTheme.Bind(banner,Border.BackgroundProperty,PacerPolishTheme.AccentSoft);
        PacerPolishTheme.Bind(banner,Border.BorderBrushProperty,PacerPolishTheme.Accent);
        return (banner,text);
    }

    private void RefreshSkillCounts()
    {
        priorityCount.Text=$"{targets.Count} 个技能";
        ignoredCount.Text=$"{ignored.Count} 个技能";
        ignoredCount.IsVisible=ignored.Count>0;
    }

    private void ClearConflictNotices()
    {
        priorityConflictBanner.IsVisible=false;
        priorityConflictText.Text="";
        ignoredConflictBanner.IsVisible=false;
        ignoredConflictText.Text="";
    }

    private void BindSkillLists()
    {
        var resolvingConflict=false;
        targets.SkillAdded+=(raw,display)=>{
            if(updating||resolvingConflict)return;
            resolvingConflict=true;
            try {
                if(ignored.RemoveMatching(raw,out _)) {
                    priorityConflictText.Text=$"「{display}」已在「不学习的技能」中，已自动从「不学习的技能」移除并加入「优先学习」。";
                    priorityConflictBanner.IsVisible=true;
                } else {
                    priorityConflictBanner.IsVisible=false;
                }
                ignoredConflictBanner.IsVisible=false;
                RefreshSkillCounts();
            } finally { resolvingConflict=false; }
        };
        ignored.SkillAdded+=(raw,display)=>{
            if(updating||resolvingConflict)return;
            resolvingConflict=true;
            try {
                if(targets.RemoveMatching(raw,out _)) {
                    ignoredConflictText.Text=$"「{display}」已在「优先学习」中，已自动从「优先学习」移除并加入「不学习的技能」。";
                    ignoredConflictBanner.IsVisible=true;
                } else {
                    ignoredConflictBanner.IsVisible=false;
                }
                priorityConflictBanner.IsVisible=false;
                RefreshSkillCounts();
            } finally { resolvingConflict=false; }
        };
        targets.Changed+=()=>{RefreshSkillCounts();Changed();};
        ignored.Changed+=()=>{RefreshSkillCounts();Changed();};
    }

    private void BindSkillPreset(Button preset)
    {
        void ApplySkillPreset(string mode,string presetTitle,string[] presetTargets,string[] presetIgnored)
        {
            if(mode=="replace") {
                targets.SetValues(new JArray(presetTargets));
                ignored.SetValues(new JArray(presetIgnored));
                conserve.IsChecked=true;
                preserve.IsChecked=true;
                ClearConflictNotices();
                RefreshSkillCounts();
                Changed();
                message($"已用预设「{presetTitle}」替换当前技能列表；点击保存生效，事件指定仍然优先。");
            } else if(mode=="append") {
                var movedFromIgnored=new List<string>();
                var movedFromTargets=new List<string>();
                foreach(var t in presetTargets) {
                    if(ignored.RemoveMatching(t,out var removedName))
                        movedFromIgnored.Add(removedName ?? targets.FormatDisplay(t));
                    targets.AppendValue(t);
                }
                foreach(var ig in presetIgnored) {
                    if(targets.RemoveMatching(ig,out var removedName))
                        movedFromTargets.Add(removedName ?? ignored.FormatDisplay(ig));
                    ignored.AppendValue(ig);
                }
                conserve.IsChecked=true;
                preserve.IsChecked=true;
                ClearConflictNotices();
                if(movedFromIgnored.Count>0) {
                    priorityConflictText.Text=$"追加预设时已将 {string.Join("、",movedFromIgnored.Distinct())} 从「不学习的技能」移至「优先学习」。";
                    priorityConflictBanner.IsVisible=true;
                }
                if(movedFromTargets.Count>0) {
                    ignoredConflictText.Text=$"追加预设时已将 {string.Join("、",movedFromTargets.Distinct())} 从「优先学习」移至「不学习的技能」。";
                    ignoredConflictBanner.IsVisible=true;
                }
                RefreshSkillCounts();
                Changed();
                message($"已将预设「{presetTitle}」追加到当前列表末尾；点击保存生效。");
            }
        }
        async Task ApplySkillPresetWithConfirmAsync(string presetTitle,string summary,string[] presetTargets,string[] presetIgnored)
        {
            var owner=TopLevel.GetTopLevel(preset) as Window;
            if(owner==null) {
                ApplySkillPreset("replace",presetTitle,presetTargets,presetIgnored);
                return;
            }
            var dialog=new Window {
                Name="SkillPresetConfirmDialog",
                Title=$"套用预设 · {presetTitle}",
                Width=460,
                SizeToContent=SizeToContent.Height,
                MinHeight=180,
                CanResize=false,
                WindowStartupLocation=WindowStartupLocation.CenterOwner
            };
            PacerPolishTheme.Install(dialog);
            PacerPolishTheme.Bind(dialog,TemplatedControl.BackgroundProperty,PacerPolishTheme.Bg);
            PacerPolishTheme.Bind(dialog,TemplatedControl.ForegroundProperty,PacerPolishTheme.Text);
            var title=PacerPolishTheme.TextBlock($"套用预设「{presetTitle}」",18);title.FontWeight=FontWeight.SemiBold;
            var info=PacerPolishTheme.TextBlock(summary,13.5,PacerPolishTheme.Sub);info.TextWrapping=TextWrapping.Wrap;
            var question=PacerPolishTheme.TextBlock("请选择要如何更新当前的技能列表：",14);
            var replaceBtn=new Button {Name="PresetConfirmReplace",Content="替换当前列表",IsDefault=true};PacerPolishTheme.Primary(replaceBtn);
            var appendBtn=new Button {Name="PresetConfirmAppend",Content="追加到末尾"};PacerPolishTheme.Secondary(appendBtn);
            var cancelBtn=new Button {Name="PresetConfirmCancel",Content="取消",IsCancel=true};PacerPolishTheme.Secondary(cancelBtn);
            replaceBtn.Click+=(_,_)=>dialog.Close("replace");
            appendBtn.Click+=(_,_)=>dialog.Close("append");
            cancelBtn.Click+=(_,_)=>dialog.Close("cancel");
            dialog.Content=new StackPanel {
                Margin=new Thickness(20),
                Spacing=12,
                Children={
                    title,
                    info,
                    question,
                    new StackPanel {
                        Orientation=Orientation.Horizontal,
                        HorizontalAlignment=HorizontalAlignment.Right,
                        Spacing=8,
                        Children={cancelBtn,appendBtn,replaceBtn}
                    }
                }
            };
            var answer=await dialog.ShowDialog<string?>(owner);
            if(answer is "replace" or "append")
                ApplySkillPreset(answer,presetTitle,presetTargets,presetIgnored);
        }
        var milePresetItem=new MenuItem {Name="PresetMenuItem_MileLoh",Header="英里 LOH 取向"};
        milePresetItem.Click+=async(_,_)=>await ApplySkillPresetWithConfirmAsync(
            "英里 LOH 取向",
            "将套用：优先学习「斗志高昂」；不学习的技能「777」「准备突围」；并开启「事件里优先节约额外体力」与「优先保留目标技能路线」。",
            new[]{"斗志高昂"},
            new[]{"777","准备突围"});
        preset.Flyout=new MenuFlyout {Items={milePresetItem}};
    }
}
