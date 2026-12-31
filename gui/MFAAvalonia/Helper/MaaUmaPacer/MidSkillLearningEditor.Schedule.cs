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

public sealed partial class MidSkillLearningEditor
{
    private sealed record DateRow(ComboBox Year,ComboBox Month,ComboBox Half,JObject Data,
        SharedSkillSelector Selector,TextBlock Hint,Action RefreshLimits)
    {
        public int Ordinal => Year.SelectedIndex*24+Month.SelectedIndex*2+Half.SelectedIndex;
        public bool Complete => Year.SelectedIndex>=0 && Month.SelectedIndex>=0 && Half.SelectedIndex>=0;
    }

    private int dateSequence;
    private bool legacyInterval,legacyRace;
    private readonly WrapPanel legacyRow = new(){Name="MidSkillLegacyTriggers"};
    private readonly Grid defaultRow = new(){Name="MidSkillDefaultList",ColumnDefinitions=new("Auto,*"),ColumnSpacing=10};
    private readonly CheckBox interval = new(){Name="MidSkillIntervalEnabled"};
    private readonly NumericUpDown intervalTurns = Number("MidSkillIntervalTurns",6,1,int.MaxValue);
    private readonly CheckBox beforeRace = new(){Name="MidSkillBeforeRace"};
    private readonly SharedSkillSelector raceList = new("midRace","沿用默认清单")
        {Compact=true,ShowManage=false,IsVisible=false};
    private JObject raceData = new();

    private string ScheduleSummary()
    {
        if(enabled.IsChecked!=true)return dates.Count==0?"未启用":"已关闭，保留原有日期";
        var incomplete=dates.Count(row=>!row.Complete);
        if(incomplete>0)return $"已添加 {dates.Count} 行 · 还有 {incomplete} 行待选日期，保存前请补全或删除。";
        if(HasDuplicateDates())return "日期重复，请为每个日期保留一项学习计划。";
        bool legacyActive=interval.IsChecked==true || beforeRace.IsChecked==true;
        bool fullOn=fullDiscountEnabled.IsChecked==true;
        bool uniqueOn=supportUniqueEnabled.IsChecked==true;
        if(dates.Count==0 && !legacyActive && !fullOn && !uniqueOn)return "未添加日期，跳过中途购买。";
        var labels=new List<string>();
        if(dates.Count>0)labels.Add($"{dates.Count} 个日期");
        if(fullOn)labels.Add($"满折即学 ≥{fullDiscountMin.Value:0.##}%");
        if(uniqueOn)labels.Add("支援卡固有优先");
        int usable=dates.Count(d=>d.Selector.SelectedId!=null
            ? SharedSkillUse.Skills(d.Selector.Selected).Any()
            : shared.SelectedId!=null ? SharedSkillUse.Skills(shared.Selected).Any() : skills.Count>0);
        if(usable<dates.Count)labels.Add($"{dates.Count-usable} 个日期没有可买项，会跳过");
        if(legacyActive)labels.Add("沿用旧计划");
        if(labels.Count==1 && dates.Count>0)labels.Add("各日期可单独设折扣、数量与 Pt 限制，包含所选档位");
        return string.Join(" · ",labels);
    }

    private static void WriteSelection(JObject settings, JObject? selection)
    {
        if(selection==null)settings.Remove("skill_list");
        else settings["skill_list"]=selection.DeepClone();
    }

    private Control LegacyTriggers()
    {
        var label=PacerPolishTheme.TextBlock("旧计划，取消勾选即可停用",13,PacerPolishTheme.Warn);
        label.Margin=new Thickness(0,0,14,0);
        legacyRow.Children.Add(label);
        foreach(var check in new[]{interval,beforeRace})
        {
            check.Margin=new Thickness(0,0,12,0);
            check.FontSize=13;
            check.IsCheckedChanged+=(_,_)=>Notify();
            legacyRow.Children.Add(check);
        }
        // Keep these legacy control names accessible for older host integrations.
        intervalTurns.IsVisible=false;
        legacyRow.Children.Add(intervalTurns);
        legacyRow.Children.Add(raceList);
        raceList.Refreshed+=RefreshLegacyLabel;
        raceList.Changed+=snapshot=>{WriteSelection(raceData,snapshot);RefreshLegacyLabel();Notify();};
        return legacyRow;
    }

    private Control EventTriggersSection()
    {
        var fdFields=new WrapPanel { Children={Field("最低折扣（%）",fullDiscountMin), Field("目标清单（可选）",fullDiscountList)} };
        fullDiscountBody.Children.Add(fdFields);
        fullDiscountBody.Children.Add(Note("单独选的满折目标（可选）"));
        fullDiscountBody.Children.Add(fullDiscountTargets);
        fullDiscountBody.Children.Add(Note("按实际提升级数计算。例如 Lv.2 一次升 3 级就可触发核对。以技能页显示的折扣为准，未读到折扣时不按满折购买。"));
        var fdBox=new Border {
            CornerRadius=new CornerRadius(9), Padding=new Thickness(12,10), BorderThickness=new Thickness(1),
            Child=new StackPanel { Spacing=6, Children={fullDiscountEnabled, fullDiscountBody} }
        };
        PacerPolishTheme.Bind(fdBox,Border.BorderBrushProperty,PacerPolishTheme.Line);

        var suFields=new WrapPanel { Children={Field("最低折扣（%）",supportUniqueMinDiscount), Field("候选清单（可选）",supportUniqueList)} };
        supportUniqueBody.Children.Add(suFields);
        supportUniqueBody.Children.Add(Note("按真实编成与本地卡号匹配：30134 智高峰（速度×5）、30154 速善信（回复×3）。仅在清单、折扣与预算内补缺口，达标即停。"));
        var suBox=new Border {
            CornerRadius=new CornerRadius(9), Padding=new Thickness(12,10), BorderThickness=new Thickness(1),
            Child=new StackPanel { Spacing=6, Children={supportUniqueEnabled, supportUniqueBody} }
        };
        PacerPolishTheme.Bind(suBox,Border.BorderBrushProperty,PacerPolishTheme.Line);

        var box=new StackPanel { Spacing=8, Children={fdBox, suBox} };
        var exp=new Expander { Name="MidSkillEventTriggers", Content=box };
        PacerPolishTheme.StyleContentExpander(exp,"按条件触发（可选，默认关闭）");
        return exp;
    }

    private void LoadEventTriggers(JObject? options)
    {
        var fd=options?["full_discount_trigger"] as JObject;
        fullDiscountEnabled.IsChecked=(bool?)fd?["enabled"]==true;
        fullDiscountMin.Value=(decimal?)fd?["min_discount"]??40;
        fullDiscountSelection=fd?["skill_list"] is JObject fdList?(JObject)fdList.DeepClone():null;
        fullDiscountList.Load(fullDiscountSelection);
        fullDiscountTargets.SetValues(fd?["target_skills"]);

        var su=options?["support_unique_trigger"] as JObject;
        supportUniqueEnabled.IsChecked=(bool?)su?["enabled"]==true;
        supportUniqueMinDiscount.Value=(decimal?)su?["min_discount"]??(decimal?)options?["min_discount"]??10;
        supportUniqueSelection=su?["skill_list"] is JObject suList?(JObject)suList.DeepClone():null;
        supportUniqueList.Load(supportUniqueSelection);
    }

    private void WriteEventTriggers(JObject result)
    {
        if(fullDiscountEnabled.IsChecked==true)
        {
            var fd=new JObject { ["enabled"]=true, ["min_discount"]=fullDiscountMin.Value??40 };
            if(fullDiscountSelection!=null)fd["skill_list"]=fullDiscountSelection.DeepClone();
            if(fullDiscountTargets.Values.Count>0)fd["target_skills"]=fullDiscountTargets.Values.DeepClone();
            result["full_discount_trigger"]=fd;
        }
        else result.Remove("full_discount_trigger");

        if(supportUniqueEnabled.IsChecked==true)
        {
            var su=new JObject { ["enabled"]=true, ["min_discount"]=supportUniqueMinDiscount.Value??discount.Value??10 };
            if(supportUniqueSelection!=null)su["skill_list"]=supportUniqueSelection.DeepClone();
            result["support_unique_trigger"]=su;
        }
        else result.Remove("support_unique_trigger");
    }

    private Control DefaultListRow()
    {
        defaultRow.Children.Add(Note("默认清单"));
        Grid.SetColumn(shared,1);
        defaultRow.Children.Add(shared);
        return defaultRow;
    }

    private void RefreshLegacyLabel()
    {
        beforeRace.Content=raceList.Selected is {} linked
            ? $"重要赛前 · {linked["name"]} · 前 {linked["through"]} 档"
            : raceList.SelectedId!=null?"重要赛前 · 原清单已移除":"重要赛前 · 默认清单";
    }

    private void LoadLegacySchedules(JObject? options)
    {
        // Legacy effective defaults count only for an already-enabled plan.
        // A disabled preset often still carries interval_enabled=true.
        var active=enabled.IsChecked==true;
        var configured=(bool?)options?["interval_enabled"];
        var legacyOnly=options?["interval_turns"]!=null && options["dates"] is not JArray { Count:>0 }
            && (bool?)options["before_race"]?["enabled"]!=true;
        legacyInterval=active && (configured??legacyOnly);
        intervalTurns.Value=(decimal?)options?["interval_turns"]??6;
        interval.Content=$"每 {intervalTurns.Value:0} 次行动";
        interval.IsChecked=legacyInterval;
        raceData=options?["before_race"] is JObject old ? (JObject)old.DeepClone() : new JObject();
        legacyRace=active && (bool?)raceData["enabled"]==true;
        beforeRace.IsChecked=legacyRace;
        if(legacyRace)raceList.Load(raceData["skill_list"] as JObject);
    }

    private void AddEmptyDate()
    {
        // Keep partially filled rows independent; no date is silently selected.
        // Carry over the chosen list and limits, never the calendar coordinates.
        var entry=new JObject();
        if(dates.LastOrDefault() is {} last)
            foreach(var field in new[]{"skill_list","min_discount","max_skills","max_cost","spend_percent","reserve_pt"})
                if(last.Data[field] is {} value)entry[field]=value.DeepClone();
        AddDate(entry);
        var first=dates[^1].Year;
        Notify();
        Avalonia.Threading.Dispatcher.UIThread.Post(()=>{
            if(!first.IsEffectivelyVisible)return;
            first.Focus();
            first.BringIntoView();
        },Avalonia.Threading.DispatcherPriority.Loaded);
    }

    internal bool HasPendingDate=>enabled.IsChecked==true &&
        (dates.Any(row=>!row.Complete)||HasDuplicateDates());

    private static ComboBox DateField(string name,string hint,string[] items,int selected,double width)=>new()
    {
        Name=name, PlaceholderText=hint, ItemsSource=items, SelectedIndex=selected,
        Width=width,MinWidth=0,MinHeight=32,FontSize=13,VerticalAlignment=VerticalAlignment.Center
    };

    private void AddDate(JObject saved)
    {
        var key="midDate"+(++dateSequence);
        var y=DateField(key+"Year","年级",new[]{"初级","经典","资深"},((int?)saved["year_index"]??0)-1,80);
        var m=DateField(key+"Month","月份",Enumerable.Range(1,12).Select(i=>$"{i}月").ToArray(),((int?)saved["month"]??0)-1,74);
        var h=DateField(key+"Half","时段",new[]{"上半月","下半月"},(string?)saved["half"] switch{"second"=>1,"first"=>0,_=>-1},86);
        var when=new StackPanel{Orientation=Orientation.Horizontal,Spacing=1,VerticalAlignment=VerticalAlignment.Center,
            Children={y,m,h}};
        var remove=new Button{Name=key+"Remove",Content="删除",FontSize=13,Padding=new Thickness(6,4),
            Background=Brushes.Transparent,BorderThickness=new Thickness(0),MinWidth=0,VerticalAlignment=VerticalAlignment.Center};
        PacerPolishTheme.Bind(remove,Button.ForegroundProperty,PacerPolishTheme.Sub);
        var selector=new SharedSkillSelector(key,shared.SelectedId!=null || haveLegacyManual?"沿用默认清单":"请选择技能清单")
            {ShortSummary=true,Compact=true,ShowManage=false,VerticalAlignment=VerticalAlignment.Center};
        var data=(JObject)saved.DeepClone();
        selector.Load(data["skill_list"] as JObject);
        var limits=DateBudget(key,data);
        var actions=new StackPanel {Orientation=Orientation.Horizontal,Spacing=4,VerticalAlignment=VerticalAlignment.Top,
            Margin=new Thickness(0,20,0,0),
            Children={limits.Toggle,remove}};
        var line=new Grid {ColumnSpacing=8,RowSpacing=9};
        var dateField=Column("育成日期",when);
        var selected=Column("技能清单与档位",selector);
        var quick=limits.Quick;
        line.Children.Add(dateField);
        line.Children.Add(selected);
        line.Children.Add(quick);
        line.Children.Add(actions);

        int layout=-1;
        void LayoutLine(double width)
        {
            // Keep the list and its tier selector together when the side summary is visible.
            var mode=width>=945?3:width>=750?2:width>=560?1:0;
            if(mode==layout)return;
            layout=mode;
            line.ColumnDefinitions=mode switch {
                3=>new("Auto,*,Auto,Auto"),2=>new("Auto,*,Auto"),_=>new("*,Auto")};
            line.RowDefinitions=mode switch {
                3=>new("Auto"),2=>new("Auto,Auto"),1=>new("Auto,Auto"),_=>new("Auto,Auto,Auto")};
            static void Place(Control c,int row,int col,int span=1) {
                Grid.SetRow(c,row);Grid.SetColumn(c,col);Grid.SetColumnSpan(c,span);
            }
            Place(dateField,0,0,mode==0?2:1);
            if(mode==3) {
                Place(selected,0,1);Place(quick,0,2);Place(actions,0,3);
            } else if(mode==2) {
                Place(selected,0,1,2);Place(quick,1,0,2);Place(actions,1,2);
            } else if(mode==1) {
                Place(selected,1,0);Place(quick,0,1);Place(actions,1,1);
            } else {
                Place(selected,1,0,2);Place(quick,2,0);Place(actions,2,1);
            }
        }
        LayoutLine(0);
        line.SizeChanged+=(_,args)=>LayoutLine(args.NewSize.Width);
        var hint=PacerPolishTheme.TextBlock("",13,PacerPolishTheme.Warn);
        hint.Name=key+"Hint";
        var body=new StackPanel {Spacing=6,Children={line,limits.More,hint}};
        var box=new Border{Name=key,CornerRadius=new CornerRadius(9),Padding=new Thickness(12,10),
            BorderThickness=new Thickness(1),Child=body};
        PacerPolishTheme.Bind(box,Border.BorderBrushProperty,PacerPolishTheme.Line);
        var item=new DateRow(y,m,h,data,selector,hint,limits.Refresh);
        dates.Add(item);
        dateRows.Children.Add(box);
        selector.Changed+=value=>{WriteSelection(data,value);Notify();};
        selector.Refreshed+=RefreshStatus;
        foreach(var choice in new[]{y,m,h})choice.SelectionChanged+=(_,_)=>Notify();
        remove.Click+=(_,_)=>{
            dates.Remove(item);dateRows.Children.Remove(box);
            Notify();
        };
    }

    private static Control Column(string label,Control field) =>
        new StackPanel {Spacing=4,VerticalAlignment=VerticalAlignment.Top,Children={Note(label),field}};

    private sealed record DayControls(Control Quick, Button Toggle, Control More, Action Refresh);

    private DayControls DateBudget(string key,JObject data)
    {
        var fields=new Dictionary<string,(NumericUpDown Input,NumericUpDown Default)>();
        bool syncing=false;
        var reset=new Button{Name=key+"Reset",Content="恢复默认限制",VerticalAlignment=VerticalAlignment.Bottom};
        PacerPolishTheme.Secondary(reset);
        var toggle=new Button{Name=key+"More",Content="更多",MinWidth=0,Width=76,HorizontalContentAlignment=HorizontalAlignment.Center};
        PacerPolishTheme.Secondary(toggle);
        toggle.FontSize=13;
        toggle.Padding=new Thickness(4,4);
        var extra=new WrapPanel {Name=key+"Limits", IsVisible=false};
        var quick=new StackPanel { Orientation=Orientation.Horizontal,Spacing=6 };
        void UpdateLabel()
        {
            reset.IsEnabled=fields.Keys.Any(k=>data[k]!=null);
            var custom=fields.Keys.Any(k=>(k is "max_cost" or "spend_percent" or "reserve_pt") && data[k]!=null);
            var skipped=new[]{"max_cost","spend_percent","max_skills"}.Any(k=>fields[k].Input.Value==0);
            toggle.Content=extra.IsVisible?"收起 ▴":skipped?"将跳过 ▾":custom?"已自定义 ▾":"更多设置 ▾";
            ToolTip.SetTip(toggle,$"单技能最多 {fields["max_cost"].Input.Value:0} Pt，最多用当前 Pt 的 {fields["spend_percent"].Input.Value:0.##}%，至少留 {fields["reserve_pt"].Input.Value:0} Pt");
        }
        void Refresh()
        {
            syncing=true;
            try {
                foreach(var (field,pair) in fields)
                    pair.Input.Value=(decimal?)data[field]??pair.Default.Value;
            }
            finally {syncing=false;}
            UpdateLabel();
        }
        NumericUpDown Override(string field,NumericUpDown common,double width)
        {
            var input=Number(key+field,(decimal?)data[field]??common.Value??0,0,common.Maximum);
            input.MinWidth=0;
            input.Width=width;
            input.MinHeight=34;
            input.HorizontalAlignment=HorizontalAlignment.Left;
            fields.Add(field,(input,common));
            input.ValueChanged+=(_,_)=>{
                if(syncing || loading)return;
                if(input.Value==null || input.Value==common.Value)data.Remove(field);
                else data[field]=NumberValue(input,0);
                UpdateLabel();
                Notify();
            };
            input.LostFocus+=(_,_)=>{if(input.Value==null)Refresh();};
            return input;
        }

        var sale=Override("min_discount",discount,88);
        ToolTip.SetTip(sale,"0% 可按原价学。要求折扣时，只买能确认达到折扣的技能。");
        var count=Override("max_skills",maxSkills,80);
        ToolTip.SetTip(count,"只限制这个日期。填 0 时跳过。");
        quick.Children.Add(Column("最低折扣 %",sale));
        quick.Children.Add(Column("最多学几个",count));
        extra.Children.Add(Field("单技能最高 Pt",Override("max_cost",maxCost,130)));
        extra.Children.Add(Field("最多用当前 Pt（%）",Override("spend_percent",spend,155)));
        extra.Children.Add(Field("至少保留 Pt",Override("reserve_pt",reserve,130)));
        reset.Margin=new Thickness(0,0,0,6);
        extra.Children.Add(reset);
        reset.Click+=(_,_)=>{
            foreach(var name in fields.Keys)data.Remove(name);
            Refresh();
            Notify();
        };
        toggle.Click+=(_,_)=>{extra.IsVisible=!extra.IsVisible;UpdateLabel();};
        Refresh();
        return new(quick,toggle,extra,Refresh);
    }

    private bool HasDuplicateDates()=>dates.Where(row=>row.Complete).GroupBy(row=>row.Ordinal).Any(group=>group.Count()>1);

    private void WriteSchedule(JObject result)
    {
        var list=new JArray();
        foreach(var row in dates.Where(r=>r.Complete).OrderBy(d=>d.Ordinal))
        {
            var item=(JObject)row.Data.DeepClone();
            item["year_index"]=row.Year.SelectedIndex+1;
            item["month"]=row.Month.SelectedIndex+1;
            item["half"]=row.Half.SelectedIndex==1?"second":"first";
            list.Add(item);
        }
        result["dates"]=list;
        result["interval_enabled"]=legacyInterval && interval.IsChecked==true;
        if(legacyInterval)result["interval_turns"]=NumberValue(intervalTurns,6);
        if(raceData.HasValues)
        {
            var item=(JObject)raceData.DeepClone();
            item["enabled"]=legacyRace && beforeRace.IsChecked==true;
            result["before_race"]=item;
        }
        WriteEventTriggers(result);
    }
}
