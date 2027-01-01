using System;
using System.Collections.Generic;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

namespace UmaCutPanel;

public sealed partial class EventPreferenceEditor
{
    private readonly (string Key, string Label)[] breakChainOptions;
    private readonly ComboBox breakChainCombo;
    private string? customBreakChainValue;
    private readonly ToggleSwitch meiGamble;
    private readonly string[] withChars;
    private readonly List<string> withPriorityList;
    private readonly StackPanel withListPanel;
    private readonly StackPanel withCard;
    private readonly List<Control> larcEventControls = new();
    private bool useLarcEvents = true;

    internal void SetLarcEventRules(bool enabled)
    {
        if (useLarcEvents == enabled) return;
        useLarcEvents = enabled;
        if(mealBox!=null)mealBox.IsVisible=!enabled;
        foreach (var control in larcEventControls) control.IsVisible = enabled;
        RenderHints();
        // The keys are shared. Leave scenario-specific milestones out of UAF.
        var previous = updating;
        var selected = breakChainCombo.SelectedIndex;
        updating = true;
        try
        {
            breakChainCombo.ItemsSource = breakChainOptions.Select(option => enabled ? option.Label : option.Key switch
            {
                "senior_6_first" => "资深级 6 月上起",
                "classic_10_second" => "经典级 10 月下起",
                _ => option.Label
            }).ToArray();
            breakChainCombo.SelectedIndex = selected;
        }
        finally { updating = previous; }
    }

    private readonly Button withClearBtn;
    private readonly ComboBox withAddCombo;
    private readonly TextBox withCustomInput;
    private readonly TextBlock withStatus;
    private JObject inlineAcupuncture;
    private readonly ComboBox needleCombo;
    private readonly HyperlinkButton needle;

    private void LoadBreakChain(JObject? src)
    {
        var raw=(string?)src?["target_skill_break_chain_from"];
        var key=string.IsNullOrWhiteSpace(raw) ? "senior_4_second" : raw.Trim().ToLowerInvariant();
        var idx=Array.FindIndex(breakChainOptions,x=>x.Key==key);
        if(idx>=0){customBreakChainValue=null;breakChainCombo.SelectedIndex=idx;}
        else{customBreakChainValue=key;breakChainCombo.SelectedIndex=-1;}
    }

    private string SelectedBreakChainKey()=>breakChainCombo.SelectedIndex is >=0 and var i && i<breakChainOptions.Length
        ? breakChainOptions[i].Key : (customBreakChainValue ?? "senior_4_second");

    private void LoadWithList(JObject? src)
    {
        withPriorityList.Clear();
        if(src?["with_priority"] is JArray arr)
        {
            foreach(var v in arr)
                if(v.Type==JTokenType.String&&!string.IsNullOrWhiteSpace((string?)v)&&!withPriorityList.Contains(((string)v!).Trim()))
                    withPriorityList.Add(((string)v!).Trim());
        }
        else if(src?["with_target"] is JValue lv&&!string.IsNullOrWhiteSpace((string?)lv))
            withPriorityList.Add(((string)lv!).Trim());
    }

    private static int NeedleComboIndex(JObject pol)
    {
        var m=(string?)pol["mode"];
        if(m=="rules")return 5;
        if(m=="fixed")return Math.Clamp((int?)pol["fixed_choice"]??5,1,5) switch {1=>1,2=>2,3=>3,4=>4,_=>0};
        return 0;
    }

    private void RefreshNeedleTip()=>ToolTip.SetTip(needle,"针灸："+AcupuncturePolicyWindow.Summary(new JObject { ["acupuncture_policy"]=inlineAcupuncture }));

    private void RefreshWithList()
    {
        withListPanel.Children.Clear();
        withClearBtn.IsEnabled=withPriorityList.Count>0;
        withStatus.Text=withPriorityList.Count==0
            ? "当前：自动选择（按卡组与金技适配评分）"
            : "当前顺位："+string.Join(" → ",withPriorityList);
        if(withPriorityList.Count==0)
        {
            withListPanel.Children.Add(PacerPolishTheme.TextBlock("可在下方添加偏好的同行角色。",13,PacerPolishTheme.Sub));
        }
        else
        {
            for(var i=0;i<withPriorityList.Count;i++)
            {
                var idx=i;
                var charName=withPriorityList[i];
                var rowDock=new DockPanel {Margin=new Thickness(0,1)};
                var upBtn=new Button {Content="↑",Width=26,Height=24,Padding=new Thickness(0),FontSize=11,IsEnabled=idx>0,Margin=new Thickness(4,0,0,0)};
                var dnBtn=new Button {Content="↓",Width=26,Height=24,Padding=new Thickness(0),FontSize=11,IsEnabled=idx<withPriorityList.Count-1,Margin=new Thickness(4,0,0,0)};
                var delBtn=new Button {Content="✕",Width=26,Height=24,Padding=new Thickness(0),FontSize=11,Margin=new Thickness(4,0,0,0)};
                upBtn.Click+=(_,_)=>{
                    if(idx<=0)return;
                    (withPriorityList[idx-1],withPriorityList[idx])=(withPriorityList[idx],withPriorityList[idx-1]);
                    RefreshWithList();Changed();
                };
                dnBtn.Click+=(_,_)=>{
                    if(idx>=withPriorityList.Count-1)return;
                    (withPriorityList[idx],withPriorityList[idx+1])=(withPriorityList[idx+1],withPriorityList[idx]);
                    RefreshWithList();Changed();
                };
                delBtn.Click+=(_,_)=>{
                    withPriorityList.RemoveAt(idx);
                    RefreshWithList();Changed();
                };
                var btnStrip=new StackPanel {Orientation=Orientation.Horizontal,Children={upBtn,dnBtn,delBtn}};
                DockPanel.SetDock(btnStrip,Dock.Right);
                rowDock.Children.Add(btnStrip);
                rowDock.Children.Add(new TextBlock {
                    Text=$"#{idx+1}  {charName}",
                    FontSize=12,
                    FontWeight=FontWeight.SemiBold,
                    VerticalAlignment=VerticalAlignment.Center
                });
                var itemBox=new Border {
                    CornerRadius=new CornerRadius(6),
                    BorderThickness=new Thickness(1),
                    Padding=new Thickness(8,4),
                    Child=rowDock
                };
                itemBox.Bind(Border.BorderBrushProperty,new Avalonia.Markup.Xaml.MarkupExtensions.DynamicResourceExtension("SukiControlBorderBrush"));
                withListPanel.Children.Add(itemBox);
            }
        }
        var remaining=withChars.Where(c=>!withPriorityList.Contains(c)).ToArray();
        withAddCombo.ItemsSource=remaining.Length>0?remaining:new[]{"均已添加"};
        withAddCombo.SelectedIndex=0;
        withAddCombo.IsEnabled=remaining.Length>0;
    }

    private void BindAutomaticPolicies(Button withAddBtn)
    {
        withAddBtn.Click+=(_,_)=>{
            var custom=withCustomInput.Text?.Trim();
            var name=!string.IsNullOrEmpty(custom)?custom:(withAddCombo.SelectedItem as string);
            if(string.IsNullOrWhiteSpace(name)||name=="均已添加")return;
            if(withPriorityList.Contains(name))return;
            withPriorityList.Add(name);
            withCustomInput.Text="";
            RefreshWithList();Changed();
        };
        withClearBtn.Click+=(_,_)=>{
            if(withPriorityList.Count==0)return;
            withPriorityList.Clear();
            RefreshWithList();Changed();
        };
        needleCombo.SelectionChanged+=(_,_)=>{
            if(updating||needleCombo.SelectedIndex<0)return;
            var sel=needleCombo.SelectedIndex;
            if(sel==0){inlineAcupuncture["mode"]="decline";inlineAcupuncture["fixed_choice"]=5;}
            else if(sel is >=1 and <=4){inlineAcupuncture["mode"]="fixed";inlineAcupuncture["fixed_choice"]=sel;}
            else inlineAcupuncture["mode"]="rules";
            RefreshNeedleTip();
            Changed();
        };
        needle.Click+=async(_,_)=> {
            if(TopLevel.GetTopLevel(choicesBody) is not Window parent)return;
            needle.IsEnabled=false;
            try {
                var seed=BuildCurrentPayload();
                var window=new AcupuncturePolicyWindow(seed,async policy=> {
                    var checkedValue=await bridge.Request(new JObject {["action"]="validate_event_preferences",["preferences"]=new JObject {["acupuncture_policy"]=policy}});
                    var normalized=checkedValue.Obj("preferences").Obj("acupuncture_policy")??throw new InvalidOperationException("后台没有确认针灸设置，尚未保存。");
                    inlineAcupuncture=(JObject)normalized.DeepClone();
                    updating=true;
                    needleCombo.SelectedIndex=NeedleComboIndex(inlineAcupuncture);
                    RefreshNeedleTip();
                    updating=false;
                    if(writeProfileDraft!=null) { Changed(); }
                    else PersistPortableFallback(BuildCurrentPayload());
                    message(writeProfileDraft!=null?"针灸条件规则已写入当前配置草稿；请使用保存条提交。":"针灸设置已保存，对后续针灸事件生效。");
                    PreferencesChanged?.Invoke();
                });
                await window.ShowDialog<bool>(parent);
            } finally {needle.IsEnabled=true;}
        };
    }

}
