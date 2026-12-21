using System;
using System.Collections.Generic;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using Palette = UmaCutPanel.PacerPolishTheme;

namespace MFAAvalonia.Helper;

public sealed partial class UmaUafReferenceView
{
    private static Border Badge(string label,string color,string background)
    {
        var chip=new Border {Child=Palette.TextBlock(label,12,color),VerticalAlignment=VerticalAlignment.Center,
            Padding=new Thickness(7,3),CornerRadius=new CornerRadius(5),Margin=new Thickness(0,0,4,0)};
        Palette.Bind(chip,Border.BackgroundProperty,background);
        return chip;
    }

    private static Border SourceTag(string locale)=>locale switch
    {
        "cn"=>Badge("简中资料",Palette.Ok,Palette.OkSoft),
        "tw"=>Badge("繁中参考",Palette.Accent,Palette.AccentSoft),
        _=>Badge("日文待译",Palette.Warn,Palette.WarnSoft)
    };

    private void Heading(string text)
    {
        var block=Palette.TextBlock(text,14);
        block.FontWeight=FontWeight.SemiBold;
        block.Margin=new Thickness(0,6,0,0);
        info.Children.Add(block);
    }

    private void Note(string text)=>info.Children.Add(Palette.TextBlock(text,13,Palette.Sub));

    private void Field(string label,string? value)
    {
        if(string.IsNullOrWhiteSpace(value))return;
        var name=Palette.TextBlock(label,13,Palette.Sub);
        name.VerticalAlignment=VerticalAlignment.Top;
        var text=Palette.TextBlock(value,14);
        var row=new Grid{ColumnDefinitions=new("66,*"),ColumnSpacing=6,Children={name,text}};
        SetColumn(text,1);
        info.Children.Add(row);
    }

    private Button Link(Kind kind,string id,string label)
    {
        var button=ButtonOf("UafLink"+kind+id,label);
        button.MaxWidth=245;
        button.Content=Palette.TextBlock(label,13,Palette.Accent);
        button.Margin=new Thickness(0,0,6,5);
        button.Padding=new Thickness(8,3);button.MinHeight=26;
        button.Click+=(_,_)=>Open(kind,id);
        ToolTip.SetTip(button,"查看"+Tabs[(int)kind]+" · "+id);
        return button;
    }

    private void Links(string label,Kind kind,IEnumerable<string> ids)
    {
        var items=ids.Distinct().ToArray();
        if(items.Length==0)return;
        if(label!="")Heading(label);
        var panel=new WrapPanel();
        foreach(var id in items)
        {
            var item=library[kind].GetValueOrDefault(id);
            if(item==null)
                panel.Children.Add(Palette.TextBlock("#"+id+"　",13,Palette.Sub));
            else panel.Children.Add(Link(kind,id,kind==Kind.Trainee?Joined(item.Title,item.Caption):item.Title));
        }
        info.Children.Add(panel);
    }

    private void ShowDetails(Entry entry)
    {
        info.Children.Clear();
        detailScroll.Offset=default;
        var row=entry.Row;
        var badges=new WrapPanel{Children={SourceTag(entry.Source)}};
        if(entry.Added)badges.Children.Add(Badge("UAF 新增",Palette.Warn,Palette.WarnSoft));
        badges.Children.Add(Palette.TextBlock("#"+entry.Id,13,Palette.Mute));
        info.Children.Add(badges);
        var title=Palette.TextBlock(entry.Title,21);
        title.FontWeight=FontWeight.Bold;
        info.Children.Add(title);
        var caption=entry.Caption;
        if(category==Kind.Trainee)caption=Joined(caption,"初始 "+row.Str("rarity")+" 星");
        if(category==Kind.Skill&&row.Str("cost") is {} cost)caption=Joined(caption,"基础 "+cost+" Pt");
        info.Children.Add(Palette.TextBlock(caption,14,Palette.Accent));
        switch(category)
        {
            case Kind.Trainee: TraineeDetails(entry);break;
            case Kind.Support:
                info.Children.Add(Link(Kind.Event,entry.Id,"查看这张卡的事件 ›"));
                var hints=Ids(row,"training_skills");
                if(hints.Length>0)Links("训练提示",Kind.Skill,hints);
                else Note("暂无训练技能资料。");
                break;
            case Kind.Skill: SkillDetails(entry);break;
            case Kind.Event: EventDetails(row);break;
        }
        var aliases=Ids(row,"aliases").Except(new[]{entry.Title,entry.Caption,row.Str("name_tw"),row.Str("name_ja")});
        Heading("名称对照");
        string NameIn(string locale)=>Joined(row.Str("name_"+locale),row.Str("outfit_"+locale));
        Field("繁中",NameIn("tw"));
        Field("日文",NameIn("ja"));
        Field("其他别名",string.Join("、",aliases));
    }

    private void TraineeDetails(Entry entry)
    {
        var row=entry.Row;
        info.Children.Add(Link(Kind.Event,entry.Id,"查看这套衣装及角色通用事件 ›"));
        var aptitude=Ids(row,"aptitude");
        if(aptitude.Length==10)
        {
            Heading("初始适性");
            Field("场地",$"草地 {aptitude[0]}　泥地 {aptitude[1]}");
            Field("距离",$"短 {aptitude[2]}　英 {aptitude[3]}　中 {aptitude[4]}　长 {aptitude[5]}");
            Field("跑法",$"领 {aptitude[6]}　跟 {aptitude[7]}　居 {aptitude[8]}　后 {aptitude[9]}");
        }
        string[] stats=["速度","耐力","力量","毅力","智力"];
        var growth=row.Arr("stat_bonus")?.Values<int>().ToArray();
        if(growth?.Length==5)Field("成长率",string.Join("　",stats.Select((s,i)=>growth[i]>0?$"{s} +{growth[i]}%":null).OfType<string>()));
        Links("固有技能",Kind.Skill,Ids(row,"unique"));
        if(row.Obj("ability") is { } ability)
            foreach(var item in ability.Properties())
                Links(item.Name=="0"?"初始技能":"觉醒 Lv."+item.Name,Kind.Skill,Ids(ability,item.Name));
    }

    private void SkillDetails(Entry entry)
    {
        var row=entry.Row;
        info.Children.Add(Palette.TextBlock((row.Str("description")??"暂无技能说明").Replace("\n",""),15));
        if(row.Str("inherited_from") is { } origin)Links("继承自",Kind.Skill,[origin]);
        var skills=library[Kind.Skill].Values;
        Links("继承技能",Kind.Skill,skills.Where(s=>s.Row.Str("inherited_from")==entry.Id).Select(s=>s.Id));
        if(row.Str("group") is { } group)
            Links("同组技能",Kind.Skill,skills.Where(s=>s.Id!=entry.Id&&s.Row.Str("group")==group).Select(s=>s.Id));
        Links("相关衣装",Kind.Trainee,library[Kind.Trainee].Values.Where(e=>
            Ids(e.Row,"unique").Contains(entry.Id)||e.Row.Obj("ability")?.Properties().Any(p=>Ids(e.Row.Obj("ability")!,p.Name).Contains(entry.Id))==true)
            .Select(e=>e.Id));
        Links("可提供训练提示的支援卡",Kind.Support,library[Kind.Support].Values
            .Where(e=>Ids(e.Row,"training_skills").Contains(entry.Id)).Select(e=>e.Id));
    }

    private void EventDetails(JObject row)
    {
        var trainees=Ids(row,"trainee_ids");
        if(trainees.Length>0)Links("关联衣装",Kind.Trainee,trainees);
        else
        {
            var names=Ids(row,"character_ids").Select(id=>library.Character(id).FirstOrDefault()?.Title??"#"+id);
            Field("关联角色",string.Join("、",names));
        }
        Heading("选项与效果");
        if(row.Arr("variants") is { Count: >0 } variants)
        {
            Note("不同支援卡的选项有差异，按卡分别列出。");
            foreach(var variant in variants.OfType<JObject>())
            {
                Links("",Kind.Support,Ids(variant,"support_ids"));
                Options(variant);
            }
        }
        else
        {
            Links("",Kind.Support,Ids(row,"support_ids"));
            Options(row);
        }
    }

    private void Options(JObject row)
    {
        if(row.Arr("options") is not {Count:>0} choices)
        {
            Note("暂未收录可核对的选项。");
            return;
        }
        var effectOnly=choices.Count==1&&string.IsNullOrWhiteSpace(choices[0].Str("text_ja"));
        Note(effectOnly?"参考效果":"以下为日文选项与参考效果，实际以游戏为准。");
        foreach(var option in choices.OfType<JObject>())
        {
            var text=UmaUafPreviewCatalog.First(option.Str("text_ja"),"未收录选项文本");
            if(!effectOnly)info.Children.Add(Palette.TextBlock(option.Str("index")+"．"+text,14));
            var effects=option.Arr("reference_effects")?.OfType<JArray>().ToArray()??[];
            // Only present simple, unconditional changes. Branch and random
            // outcomes must not be displayed as simultaneous guaranteed gains.
            var changes=effects.Select(effect=>effect.Count>=2 ? effect[0]?.ToString() switch
            {
                "sp"=>"速度 "+effect[1], "st"=>"耐力 "+effect[1], "po"=>"力量 "+effect[1],
                "gu"=>"毅力 "+effect[1], "in"=>"智力 "+effect[1], "en"=>"体力 "+effect[1],
                "bo"=>"羁绊 "+effect[1], "pt"=>"技能 Pt "+effect[1], "mo"=>"干劲 "+effect[1],
                "sk"=>"", _=>null
            } : null).ToArray();
            if(changes.Contains(null))Note("含特殊条件或多种结果，未展开数值。");
            else if(changes.Any(s=>s!=""))Note(string.Join("　",changes.Where(s=>s!="")));
            Links("",Kind.Skill,Ids(option,"skill_ids"));
        }
    }
}
