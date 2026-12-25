using System;
using System.Collections.Generic;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed class UmaCareerPauseDates : UserControl
{
    private sealed record Row(string? Id,ComboBox Year,ComboBox Month,ComboBox Half,CheckBox Enabled,Control View);
    private readonly StackPanel rows=new(){Spacing=4};
    private readonly List<Row> values=new();
    private bool loading;
    public event Action? Changed;
    private static readonly string[] YearOptions = ["初级", "经典", "资深", "URA"];
    private static readonly string[] RegularMonthOptions = Enumerable.Range(1, 12).Select(i => $"{i} 月").ToArray();
    private static readonly string[] RegularHalfOptions = ["上半月", "下半月"];
    private static readonly string[] UraRoundOptions = ["预赛", "准决赛", "决赛"];
    private static readonly string[] UraHalfOptions = ["赛前训练", "比赛日"];

    public UmaCareerPauseDates()
    {
        var add=new Button {Name="PacerAddDateStop",Content="＋ 添加交接日期",HorizontalAlignment=HorizontalAlignment.Left};
        PacerPolishTheme.Secondary(add);
        add.FontSize=13;
        add.Click+=(_,_)=>{Add(null,3,12,"second",true);Changed?.Invoke();};
        Content=new StackPanel {Spacing=4,Children={rows,add}};
    }

    // Old race checkpoints carry different resumption semantics from dates.
    // Only an existing opt-in can expose the checkbox to remove that checkpoint.
    internal static void LoadLegacy(CheckBox box, bool enabled, bool terminal)
    {
        box.IsVisible=enabled;
        box.IsChecked=enabled;
        box.Content=terminal
            ? "旧停点 · 末次凯旋门前交接，由你手动收尾"
            : "旧停点 · 首次凯旋门前暂停，手动学技后继续";
        ToolTip.SetTip(box,"取消勾选可移除此停点。已暂停的育成不会自动继续。");
    }

    internal static string Describe(JToken? date)
    {
        if(date is not JObject)return "未核验";
        var year=(int?)date["year_index"];var month=(int?)date["month"];var half=(string?)date["half"];
        if(year==4 && month is >=1 and <=3 && half is "first" or "second")
            return $"URA {UraRoundOptions[month.Value-1]}{(half=="first"?"赛前训练":"比赛日")}";
        if(year is not (1 or 2 or 3)||month is <1 or >12||month==null||half is not ("first" or "second"))return "未核验";
        return new[]{"初级","经典","资深"}[year.Value-1]+$" {month} 月"+(half=="first"?"上半月":"下半月");
    }

    private void Add(string? id,int year,int month,string half,bool enabled)
    {
        var validRegular = year is >=1 and <=3 && month is >=1 and <=12;
        var validUra = year == 4 && month is >=1 and <=3;
        if(loading && (!(validRegular || validUra) || half is not ("first" or "second")))
            throw new FormatException("停点日期读取未完成，请重新读取计划。");
        ComboBox Field(string name,string placeholder,string[] options,int selected,double width)=>new()
        {
            Name=name,PlaceholderText=placeholder,ItemsSource=options,SelectedIndex=selected,
            Width=width,MinHeight=32,Margin=new Thickness(0,0,5,2),VerticalAlignment=VerticalAlignment.Center
        };
        var isUra = year == 4;
        var y=Field("PauseDateYear","年级",YearOptions,year-1,98);
        var m=Field("PauseDateMonth",isUra?"轮次":"月份",isUra?UraRoundOptions:RegularMonthOptions,month-1,98);
        var h=Field("PauseDateHalf",isUra?"时机":"半月",isUra?UraHalfOptions:RegularHalfOptions,half=="second"?1:half=="first"?0:-1,115);
        var on=new CheckBox {Name="PauseDateEnabled",Content="启用",IsChecked=enabled,
            Margin=new Thickness(4,0,10,2),VerticalAlignment=VerticalAlignment.Center};
        var remove=new Button {Name="PauseDateRemove",Content="删除",VerticalAlignment=VerticalAlignment.Center};
        PacerPolishTheme.Secondary(remove);
        remove.Padding=new Thickness(10,3);remove.FontSize=13;
        var grid=new WrapPanel {Children={y,m,h,on,remove}};
        var row=new Row(id,y,m,h,on,grid);values.Add(row);rows.Children.Add(grid);
        var syncing=false;
        void SyncLabelsForYear()
        {
            var ura=y.SelectedIndex==3;
            var targetMonths=ura?UraRoundOptions:RegularMonthOptions;
            var targetHalves=ura?UraHalfOptions:RegularHalfOptions;
            var prevM=m.SelectedIndex;
            var prevH=h.SelectedIndex;
            syncing=true;
            try
            {
                m.PlaceholderText=ura?"轮次":"月份";
                m.ItemsSource=targetMonths;
                m.SelectedIndex=prevM<0?0:Math.Min(prevM,targetMonths.Length-1);
                h.PlaceholderText=ura?"时机":"半月";
                h.ItemsSource=targetHalves;
                h.SelectedIndex=prevH<0?0:Math.Min(prevH,targetHalves.Length-1);
            }
            finally { syncing=false; }
        }
        y.SelectionChanged+=(_,_)=>{
            if(syncing)return;
            SyncLabelsForYear();
            if(!loading)Changed?.Invoke();
        };
        foreach(var choice in new[]{m,h})choice.SelectionChanged+=(_,_)=>{if(!loading&&!syncing)Changed?.Invoke();};
        on.IsCheckedChanged+=(_,_)=>{if(!loading)Changed?.Invoke();};
        remove.Click+=(_,_)=>{values.Remove(row);rows.Children.Remove(grid);Changed?.Invoke();};
    }
    public void Load(JArray? dates)
    {
        loading=true;
        try {values.Clear();rows.Children.Clear();foreach(var date in (dates??new JArray()).OfType<JObject>())
            Add((string?)date["id"],(int?)date["year_index"]??0,(int?)date["month"]??0,
                (string?)date["half"]??"",(bool?)date["enabled"]!=false);}
        finally {loading=false;}
    }
    public JArray Read()
    {
        var result=new JArray();foreach(var row in values){
            if(row.Year.SelectedIndex<0 && row.Month.SelectedIndex<0 && row.Half.SelectedIndex<0)
                continue;
            var ura=row.Year.SelectedIndex==3;
            var maxMonth=ura?2:11;
            if(row.Year.SelectedIndex is <0 or >3||row.Month.SelectedIndex<0||row.Month.SelectedIndex>maxMonth||row.Half.SelectedIndex is <0 or >1)
                throw new FormatException(ura?"请选择 URA 轮次和时机（赛前训练或比赛日）。":"请选择年级、月份和上半月或下半月。");
            var date=new JObject {["year_index"]=row.Year.SelectedIndex+1,["month"]=row.Month.SelectedIndex+1,
                ["half"]=row.Half.SelectedIndex==1?"second":"first",["enabled"]=row.Enabled.IsChecked==true};
            if(!string.IsNullOrWhiteSpace(row.Id))date["id"]=row.Id;result.Add(date);
        }return result;
    }
}
