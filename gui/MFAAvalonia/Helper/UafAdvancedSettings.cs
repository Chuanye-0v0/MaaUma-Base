using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

// This is a per-plan edit. Opening a page never materializes neutral defaults.
internal static class UafAdvancedSettings
{
    internal const string Key = "uaf_advanced";
    internal static readonly string[] Grades = ["G1","G2","G3"];
    internal static bool Supports(string id) => id is UafRunOptions.AceN1 or "uaf.n1p0.gauge_ue"
        or "uaf.r3.reserve" or "uaf.r3.vote" or "uaf.w2.regular" or "uaf.r5.reserve";
    internal sealed record Field(string Group, string Key, string Label, decimal Min, decimal Max,
                                 decimal? Default, bool Whole = false);
    internal static readonly Field[] Fields = [
        new("consultation","max_per_turn","每回合上限",0,2,2,true),
        new("consultation","reserve","阶段预留次数",0,3,0,true),
        new("color","blue","蓝色",.5m,1.5m,1),
        new("color","red","红色",.5m,1.5m,1),
        new("color","yellow","黄色",.5m,1.5m,1),
        new("color","camp_blue","合宿蓝色",.5m,1.5m,1),
        new("color","camp_red","合宿红色",.5m,1.5m,1),
        new("color","camp_yellow","合宿黄色",.5m,1.5m,1),
        new("color","senior_red_heat","资深年红爆发",.5m,1.5m,1),
        new("energy","rest","普通休息",.5m,1.5m,1),
        new("energy","ryoka","凉花外出",.5m,1.5m,1),
        new("energy","camp_target","合宿前目标体力",0,120,0,true),
        new("race","max_extra","全局场次上限",0,30,null,true),
        new("race","min_gap","最小回合间隔",0,12,0,true),
        new("race","aggressiveness","加赛倾向",0,4,1)
    ];
    internal static readonly (string Key, string Label)[] Groups =
        [("consultation","商量"), ("color","颜色"), ("energy","体力"), ("race","自主加赛")];

    internal static JObject Read(JObject options)
    {
        var raw = options[Key];
        if(raw == null || raw.Type==JTokenType.Null) return new();
        if(raw is not JObject obj) throw new InvalidDataException("UAF 高级设置格式无效");
        if(obj["version"] is JToken v && (v.Type!=JTokenType.Integer || v.ToString()!="1"))
            throw new InvalidDataException("UAF 高级设置版本不受支持");
        var result=new JObject();
        foreach(var p in obj.Properties())
        {
            if(p.Name=="version")continue;
            if(p.Value is not JObject group || !Groups.Any(x=>x.Key==p.Name))
                throw new InvalidDataException("UAF 高级设置分组无效");
            var dst=new JObject();
            foreach(var item in group.Properties())
            {
                var token=item.Value;
                var k=item.Name;
                var field=Fields.FirstOrDefault(f=>f.Group==p.Name && f.Key==k);
                if(field!=null)
                {
                    if(token.Type==JTokenType.Null && field.Default==null)continue;
                    if((token.Type!=JTokenType.Integer && (field.Whole || token.Type!=JTokenType.Float))
                        || !decimal.TryParse(token.ToString(Newtonsoft.Json.Formatting.None),
                            System.Globalization.NumberStyles.Float,System.Globalization.CultureInfo.InvariantCulture,out var n)
                        || n<field.Min || n>field.Max)
                        throw new InvalidDataException($"{field.Label}须在 {field.Min}–{field.Max} 范围内");
                    if(n!=field.Default) dst[k]=token.DeepClone();
                }
                else if((p.Name,k) is ("consultation","allow_double_311") or ("race","enabled") or ("race","allow_consecutive"))
                {
                    if(token.Type!=JTokenType.Boolean)throw new InvalidDataException("UAF 高级设置中的开关无效");
                    if((bool)token!=(k!="enabled")) dst[k]=token.DeepClone();
                }
                else if(p.Name=="race" && k=="allowed_grades")
                {
                    if(token is not JArray list || list.Any(t=>t.Type!=JTokenType.String || !Grades.Contains((string)t!))
                       || list.Select(t=>t.ToString()).Distinct().Count()!=list.Count)
                        throw new InvalidDataException("自主加赛级别须为不重复的 G1、G2、G3");
                    if(list.Count!=Grades.Length)dst[k]=new JArray(Grades.Where(g=>list.Any(t=>t.ToString()==g)));
                }
                else throw new InvalidDataException("UAF 高级设置含未支持的选项");
            }
            if(dst.HasValues)result[p.Name]=dst;
        }
        if(result.HasValues)result["version"]=1;
        return result;
    }

    internal static void DropRaceSwitch(JObject? options)
    {
        if(options?[Key] is not JObject obj || obj["race"] is not JObject races)return;
        races.Remove("enabled");
        if(!races.HasValues)obj.Remove("race");
        if(!obj.Properties().Any(p=>p.Name!="version")) options.Remove(Key);
    }

    internal static JObject ForRequest(JObject options,string id)
    {
        if(!Supports(id))return new();
        var result=Read(options);
        if(id==UafRunOptions.AceN1 || id!=(options.Str("uaf_strategy_id")??"uaf.r3.reserve"))
        {
            var copy=new JObject{[Key]=result};
            DropRaceSwitch(copy);
            return copy[Key] as JObject ?? new();
        }
        return result;
    }

    internal static string[] Describe(JObject options,string id)
    {
        JObject settings;
        try { settings=ForRequest(options,id); }
        catch(InvalidDataException){ return ["配置无效，请重置高级设置"]; }
        var rows=new List<string>();
        foreach(var (key,label) in Groups)
        {
            if(settings[key] is not JObject group)continue;
            var parts=new List<string>();
            foreach(var f in Fields.Where(f=>f.Group==key))
                if(group[f.Key] is JToken v) parts.Add(f.Label+" "+v.ToString());
            if(group["allow_double_311"]!=null)parts.Add("禁用 311 双转");
            if(group["enabled"]!=null)parts.Add("已开启");
            if(group["allow_consecutive"]!=null)parts.Add("避开相邻比赛");
            if(group["allowed_grades"] is JArray grades)
                parts.Add(grades.Count==0?"不加赛":string.Join("、",grades.Values<string>()));
            if(key=="race" && !RaceOn(options,id))parts.Insert(0,"已关闭");
            rows.Add(label+" · "+string.Join("，",parts));
        }
        return rows.ToArray();
    }

    internal static bool RaceOn(JObject options,string id)
    {
        if(id!=UafRunOptions.AceN1)
            return (options.Str("uaf_strategy_id")??"uaf.r3.reserve")==id && options[Key] is JObject adv &&
                   adv["race"] is JObject r && r["enabled"] is JValue {Value:true};
        var pt=UafRunOptions.ReadPtSettings(options);
        return pt.ExtraRaces && !pt.Inactive;
    }
}

internal sealed class UafAdvancedEditor : StackPanel
{
    private readonly JObject options;
    private readonly string prefix;
    private readonly Action changed;
    private readonly bool standalone;
    private readonly TextBlock summary;
    private readonly Button reset;
    private readonly StackPanel pages = new();
    private string strategy;
    private CheckBox? extra;
    private StackPanel? raceFields;
    private TextBlock? raceNote;
    private JObject settings = new();
    private bool syncing;
    internal UafAdvancedEditor(JObject options,string strategy,string prefix,Action changed,bool standalone=false)
    {
        this.options=options;
        this.strategy=strategy;
        this.prefix=prefix+"UafAdvanced_";
        this.changed=changed;
        this.standalone=standalone;
        Spacing=10;
        summary=Hint("");
        summary.Name=this.prefix+"Summary";
        reset=new Button{Name=this.prefix+"Reset", Content="仅重置策略微调"};
        PacerPolishTheme.Secondary(reset);
        reset.Click+=(_,_)=>{
            options.Remove(UafAdvancedSettings.Key);
            Build();
            changed();
        };
        Children.Add(pages);
        if(standalone)
        {
            var footer=new Grid{ColumnDefinitions=new("*,Auto"),ColumnSpacing=10,Margin=new Thickness(0,6,0,0)};
            summary.VerticalAlignment=VerticalAlignment.Center;
            reset.VerticalAlignment=VerticalAlignment.Center;
            Grid.SetColumn(reset,1);
            footer.Children.Add(summary);
            footer.Children.Add(reset);
            Children.Add(footer);
        }
        else
        {
            Children.Add(summary);
            Children.Add(reset);
        }
        Build();
    }

    private static TextBlock Hint(string text)
    {
        var t=PacerPolishTheme.TextBlock(text,13,PacerPolishTheme.Sub);
        t.TextWrapping=TextWrapping.Wrap;
        return t;
    }

    internal void StrategyChanged(string next)
    {
        if(next==strategy)return;
        UafAdvancedSettings.DropRaceSwitch(options);
        strategy=next;
        Build();
    }

    internal void Refresh()
    {
        if(extra==null || raceFields==null || raceNote==null)return;
        var ace=strategy==UafRunOptions.AceN1;
        extra.IsVisible=!ace || standalone;
        raceFields.IsEnabled=UafAdvancedSettings.RaceOn(options,strategy);
        var aceNote=standalone
            ? "与「目标与策略」共用战马 N1 的加赛开关。请在该页设置 Pt 优先度或目标 Pt。"
            : "沿用上方战马 N1 开关，需设置 Pt 优先度或目标 Pt。";
        raceNote.Text=(ace?aceNote:"")+
            "只影响主动赚 Pt 的比赛。目标赛、预约赛和补粉丝、补战绩照常执行。"+
            (ace?"超过 2.0 后，两个设置取较高值，不会相乘。":"超过 2.0 更倾向于放弃训练去加赛。")+"可能降低最终属性或评分。";
        var lines=UafAdvancedSettings.Describe(options,strategy);
        summary.Text=lines.Length==0 ? "当前使用默认设置" : string.Join("\n",lines);
        reset.IsEnabled=options.Property(UafAdvancedSettings.Key)!=null;
    }

    private void Set(string group,string key,JToken? value)
    {
        if(syncing)return;
        var row=settings[group] as JObject ?? new JObject();
        if(value==null)row.Remove(key); else row[key]=value;
        settings[group]=row;
        var compact=UafAdvancedSettings.Read(new JObject{[UafAdvancedSettings.Key]=settings.DeepClone()});
        if(compact.HasValues)options[UafAdvancedSettings.Key]=compact;
        else options.Remove(UafAdvancedSettings.Key);
        Refresh();
        changed();
    }

    private CheckBox Flag(string group,string key,string caption,bool fallback)
    {
        var cb = new CheckBox{Name=prefix+key, Content=caption, IsChecked=(bool?)settings[group]?[key]??fallback};
        cb.IsCheckedChanged+=(_,_)=>Set(group,key,new JValue(cb.IsChecked==true));
        return cb;
    }

    private Grid Row(string caption,Control editor)
    {
        var g=new Grid {ColumnDefinitions=new("*,Auto"),ColumnSpacing=10};
        var label=PacerPolishTheme.TextBlock(caption,14);
        label.TextWrapping=TextWrapping.Wrap;
        label.VerticalAlignment=VerticalAlignment.Center;
        g.Children.Add(label);
        Grid.SetColumn(editor,1);
        g.Children.Add(editor);
        return g;
    }

    private Control Number(UafAdvancedSettings.Field field)
    {
        var initial=(decimal?)settings[field.Group]?[field.Key]??field.Default;
        if(field.Whole)
        {
            var labels=Enumerable.Range(0,(int)field.Max+1).Select(i=>i==0 && (field.Key is "camp_target" or "min_gap")
                ? "自动" : i==0 && field.Key=="max_extra" ? "0 场" : i.ToString()).ToList();
            var offset=field.Default==null ? 1 : 0;
            if(offset==1)labels.Insert(0,"不限");
            var select=new ComboBox{Name=prefix+field.Key,Width=120,ItemsSource=labels,
                SelectedIndex=initial==null ? 0 : (int)initial+offset};
            select.SelectionChanged+=(_,_)=>{
                if(select.SelectedIndex<0)return;
                var value=select.SelectedIndex-offset;
                Set(field.Group,field.Key,value<0?null:new JValue(value));
            };
            return Row(field.Label,select);
        }
        var box = new NumericUpDown{Name=prefix+field.Key,Width=120,Minimum=field.Min,Maximum=field.Max,
            Increment=.05m,FormatString="0.0###",Value=initial,ClipValueToMinMax=true};
        box.ValueChanged+=(_,_)=>{
            if(syncing)return;
            if(!box.Value.HasValue){box.Value=field.Default;return;}
            var value=decimal.Round(box.Value.Value,4);
            if(value>=field.Min && value<=field.Max)Set(field.Group,field.Key,new JValue(value));
        };
        return Row(field.Label,box);
    }

    private void Build()
    {
        syncing=true;
        try
        {
            pages.Children.Clear();
            extra=null;raceFields=null;raceNote=null;
            try { settings=UafAdvancedSettings.Read(options); }
            catch(InvalidDataException error)
            {
                reset.IsEnabled=true;
                summary.Text=error.Message+"。请重置高级设置后重新选择。";
                return;
            }
            var tabs=new TabControl{Name=prefix+"Tabs",HorizontalContentAlignment=HorizontalAlignment.Stretch};
            var items=new List<TabItem>();
            foreach(var (group,title) in UafAdvancedSettings.Groups)
            {
                var panel=new StackPanel{Spacing=8,Margin=new Thickness(4,10,4,4)};
                var fields=panel;
                switch(group)
                {
                    case "consultation":
                        panel.Children.Add(Hint("设为 0 则不商量。阶段预留次数会在最后一个可训练日释放。"));
                        panel.Children.Add(Flag(group,"allow_double_311","允许 3＋1＋1 通过两次商量转成同色",true));
                        break;
                    case "color":
                        panel.Children.Add(Hint("1.0 为中性，调高更偏好。合宿偏好与平时叠加，红爆发偏好仅在资深年有后续训练机会时生效。"));
                        break;
                    case "energy":
                        panel.Children.Add(Hint("1.0 为中性。凉花外出只在已解锁时参与比较，合宿前体力目标不会强制休息。"));
                        break;
                    case "race":
                        const string raceCaption="训练收益低时自主加赛赚取 Pt";
                        if(standalone && strategy==UafRunOptions.AceN1)
                        {
                            var toggle=new CheckBox{Name=prefix+"AceExtraRaces",Content=raceCaption,
                                IsChecked=UafRunOptions.ReadPtSettings(options).ExtraRaces};
                            toggle.IsCheckedChanged+=(_,_)=>{
                                if(syncing)return;
                                if(toggle.IsChecked==true)options["extra_races"]=true;
                                else options.Remove("extra_races");
                                Refresh();
                                changed();
                            };
                            extra=toggle;
                        }
                        else extra=Flag(group,"enabled",raceCaption,false);
                        panel.Children.Add(extra);
                        raceNote=Hint("");
                        panel.Children.Add(raceNote);
                        raceFields=fields=new StackPanel{Spacing=8,Name=prefix+"RaceFields"};
                        panel.Children.Add(fields);
                        var gradeBoxes=new List<CheckBox>();
                        var grades=new WrapPanel();
                        var selected=settings["race"]?["allowed_grades"] as JArray;
                        foreach(var grade in UafAdvancedSettings.Grades)
                        {
                            var cb=new CheckBox{Name=prefix+grade,Content=grade,Margin=new Thickness(0,0,12,0),
                                IsChecked=selected==null||selected.Any(v=>v.ToString()==grade)};
                            gradeBoxes.Add(cb);
                            grades.Children.Add(cb);
                            cb.IsCheckedChanged+=(_,_)=>Set("race","allowed_grades",new JArray(
                                gradeBoxes.Where(x=>x.IsChecked==true).Select(x=>x.Content!.ToString())));
                        }
                        fields.Children.Add(Row("允许级别",grades));
                        fields.Children.Add(Flag(group,"allow_consecutive","允许与前后比赛相邻，仍遵守原连战限制",true));
                        fields.Children.Add(Hint("间隔按两次加赛的回合数之差计算。级别全不选、上限为 0 或倾向为 0 都会禁用主动加赛。"));
                        break;
                }
                foreach(var f in UafAdvancedSettings.Fields.Where(f=>f.Group==group))
                    fields.Children.Add(Number(f));
                var tab=new TabItem{Header=title,Content=panel};
                if(standalone)
                {
                    tab.FontSize=15;
                    tab.Padding=new Thickness(8,4);
                    tab.FontWeight=FontWeight.Medium;
                }
                items.Add(tab);
            }
            tabs.ItemsSource=items;
            tabs.SelectedIndex=0;
            pages.Children.Add(tabs);
            Refresh();
        }
        finally { syncing=false; }
    }
}
