using System;
using System.IO;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.VisualTree;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>A stage keeps a list reference and its own inclusive cutoff.</summary>
internal sealed class SharedSkillSelector : StackPanel
{
    private sealed record Choice(string Id, string Title)
    {
        public override string ToString() => Title;
    }
    private readonly ComboBox picker = new() { HorizontalAlignment = HorizontalAlignment.Stretch, MinHeight = 34 };
    private readonly WrapPanel segments = new();
    private readonly WrapPanel chips = new();
    private readonly Grid line = new() {ColumnSpacing=10};
    private readonly WrapPanel bar = new() {Orientation=Orientation.Horizontal,VerticalAlignment=VerticalAlignment.Center};
    private readonly Button edit = new() { Content="管理清单 ›", Padding=new Thickness(11,4) };
    private readonly Button details = new() { Padding=new Thickness(6,3),MinHeight=26,FontSize=13,
        Background=Brushes.Transparent,BorderThickness=new Thickness(0),IsVisible=false };
    private bool expanded;
    private int layoutMode=-1;
    private bool compact;
    internal bool ShortSummary {get;init;}
    private string? shortCount;
    private void UpdateDetails()
    {
        details.Content=(ShortSummary && Bounds.Width<520 ? shortCount : note.Text)+(expanded?" ▴":" ▾");
    }
    internal bool ShowManage { get=>edit.IsVisible; set=>edit.IsVisible=value; }
    internal bool Compact
    {
        get=>compact;
        set { if(compact==value)return; compact=value; LayoutLine(); Render(); }
    }
    private void LayoutLine()
    {
        var mode=!compact?0:Bounds.Width>=520?2:ShortSummary&&Bounds.Width>=380?1:0;
        if(layoutMode==mode)return;
        layoutMode=mode;
        if(ShortSummary)UpdateDetails();
        var inline=mode>0;
        line.ColumnDefinitions=mode switch {2=>new("2*,3*"),1=>new("*,244"),_=>new("*")};
        line.RowDefinitions=inline?new("Auto"):new("Auto,Auto");
        Grid.SetColumn(bar,inline?1:0);
        Grid.SetRow(bar,inline?0:1);
        bar.Margin=inline?default:new Thickness(0,6,0,0);
    }
    private readonly TextBlock note = PacerPolishTheme.TextBlock("",13,PacerPolishTheme.Sub);
    private readonly TextBlock error = PacerPolishTheme.TextBlock("",13,PacerPolishTheme.Bad);
    private readonly string fallback;
    private readonly bool local;
    private bool loading;
    private bool firstOnly;
    internal void LimitToFirst(bool value)
    {
        if(firstOnly==value)return;
        firstOnly=value;
        Reload();
    }
    private JObject? saved;
    private JArray lists = new();
    internal string Stage { get; }
    internal string? SelectedId => (string?)saved?["id"];
    internal JObject? Selected { get; private set; }
    internal event Action<JObject?>? Changed;
    internal event Action? Refreshed;

    internal SharedSkillSelector(string stage, string fallback, bool local = false)
    {
        this.fallback=fallback;
        this.local=local;
        Stage=stage;
        Name="SharedSkills_"+stage;
        Spacing=7;
        PacerPolishTheme.Install(this);
        picker.Name=Name+"_List";
        note.Name=Name+"_Summary";
        error.IsVisible=false;
        edit.Name=Name+"_Edit";
        details.Name=Name+"_Details";
        PacerPolishTheme.Bind(details,Button.ForegroundProperty,PacerPolishTheme.Accent);
        details.Click+=(_,_)=>{expanded=!expanded;chips.IsVisible=expanded;UpdateDetails();};
        PacerPolishTheme.Secondary(edit);
        var top=new Grid { ColumnDefinitions=new("*,Auto"),ColumnSpacing=8 };
        top.Children.Add(picker);Grid.SetColumn(edit,1);top.Children.Add(edit);
        line.Children.Add(top);
        bar.Children.Add(segments);
        note.VerticalAlignment=VerticalAlignment.Center;
        note.Margin=new Thickness(2,0,0,4);
        bar.Children.Add(note);
        bar.Children.Add(details);
        line.Children.Add(bar);
        Children.Add(line);
        LayoutLine();
        SizeChanged+=(_,_)=>LayoutLine();
        Children.Add(chips);
        Children.Add(error);
        picker.SelectionChanged+=(_,_)=>{
            if(loading || picker.SelectedItem is not Choice choice)return;
            Apply(choice.Id,1);
        };
        edit.Click+=async (_,_)=>{
            if(this.FindAncestorOfType<PacerCenterLayout>() is {} host)host.OpenSkillLibrary(SelectedId);
            else if (TopLevel.GetTopLevel(this) is Window owner)
                await SharedSkillWorkspace.EditDialog(owner,SelectedId);
        };
        AttachedToVisualTree+=(_,_)=>{
            SharedSkillLibraryStore.Changed+=Reload;
            if(local)SharedSkillUse.LocalChanged+=OnLocalChanged;
            Reload();
        };
        DetachedFromVisualTree+=(_,_)=>{
            SharedSkillLibraryStore.Changed-=Reload;
            if(local)SharedSkillUse.LocalChanged-=OnLocalChanged;
        };
        if (local) Reload();
    }

    private void OnLocalChanged(string key) { if(key==Stage)Reload(); }
    internal void Load(JObject? binding) { saved=binding; Reload(); }
    internal void Reload()
    {
        loading=true;
        try
        {
            error.IsVisible=false;
            if(local)saved=SharedSkillUse.Local(Stage);
            lists=SharedSkillLibraryStore.Lists();
            Selected=SharedSkillUse.Resolve(saved,lists);
            if(firstOnly && Selected!=null) Selected["through"]=1;
            var items=lists.OfType<JObject>().Select(r=>new Choice((string)r["id"]!,(string)r["name"]!)).ToList();
            items.Insert(0,new Choice("",fallback));
            if(saved!=null&&Selected==null)items.Add(new Choice(SelectedId??"missing","清单已移除 · 请重新选择"));
            picker.ItemsSource=items;
            picker.SelectedItem=items.FirstOrDefault(x=>x.Id==(SelectedId??""))??items[0];
            if(SharedSkillLibraryStore.LoadError is string warning)ShowError(warning);
            Render();
        }
        catch(Exception ex) when(ex is IOException or JsonException or UnauthorizedAccessException)
        { Selected=null; ShowError("无法读取技能清单。"+ex.Message); }
        finally { loading=false; }
        Refreshed?.Invoke();
    }

    internal void Apply(string id, int through)
    {
        var next=string.IsNullOrEmpty(id)?null:SharedSkillLibraryStore.Snapshot(id,through);
        if(!string.IsNullOrEmpty(id)&&next==null){Reload();ShowError("清单已更改，请重新选择。");return;}
        if(local)
        {
            try{SharedSkillUse.SaveLocal(Stage,next);}
            catch(Exception ex) when(ex is IOException or JsonException or UnauthorizedAccessException)
            { Reload();ShowError("清单选择未保存。"+ex.Message);return; }
        }
        saved=next;
        expanded=false;
        Reload();
        Changed?.Invoke(next);
    }

    private void ShowError(string text){error.Text=text;error.IsVisible=true;}
    private void Render()
    {
        chips.Children.Clear();
        segments.Children.Clear();
        bar.IsVisible=saved!=null;
        chips.IsVisible=Selected!=null&&(!compact||expanded)&&Stage!=SharedSkillUse.Single;
        segments.IsVisible=Selected!=null;
        note.IsVisible=saved!=null&&(!compact||Selected==null);
        details.IsVisible=compact&&Selected!=null;
        if(Selected?["tiers"] is not JArray tiers)
        {
            note.Text="原清单未找到，不会改用其他清单。";
            return;
        }
        var through=(int)Selected["through"]!;
        var ids=SharedSkillUse.Skills(Selected).ToList();
        for(int i=0;i<tiers.Count;i++)
        {
            var n=i+1;
            var b=new Button {Name=Name+"_Through"+n,Content=(string?)tiers[i]["label"]??$"第 {n} 档",
                Margin=new Thickness(0,0,5,4) };
            if(n==through)PacerPolishTheme.Primary(b);else PacerPolishTheme.Secondary(b);
            if(n<through)
            {
                PacerPolishTheme.Bind(b,Button.BackgroundProperty,PacerPolishTheme.AccentSoft);
                PacerPolishTheme.Bind(b,Button.ForegroundProperty,PacerPolishTheme.Accent);
            }
            b.Padding=new Thickness(compact?8:10,4);b.Height=30;b.MinHeight=30;b.FontSize=13;
            if(compact)b.Margin=new Thickness(0,2,4,2);
            b.IsEnabled=!firstOnly||n==1;
            b.Click+=(_,_)=>Apply(SelectedId!,n);
            ToolTip.SetTip(b,Stage=="events"?$"优先获取第 1 至 {n} 档的技能提示":
                b.IsEnabled?$"学习第 1 至 {n} 档，包含本档":"当前模式仅允许必学组。");
            segments.Children.Add(b);
        }
        var banned=(Selected["avoid"] as JArray)?.Count??0;
        note.Text=ids.Count==0?"所选范围为空，不购买":$"前 {through} 档 · {ids.Count} 项"+(banned>0?$" · 禁买 {banned} 项":"");
        if(Stage=="events")note.Text=(ids.Count==0?"没有优先提示":$"前 {through} 档 · {ids.Count} 项提示")
            +(banned>0?$" · 忽略 {banned} 项":ids.Count==0?"，按普通事件判断":"");
        if(Stage==SharedSkillUse.Single)return;
        if(compact)
        {
            shortCount=ids.Count==0?"空清单":$"{ids.Count} 项";
            UpdateDetails();
            details.IsEnabled=ids.Count>0;
            ToolTip.SetTip(details,note.Text+"，点击查看技能");
        }
        foreach(var id in ids.Take(local?24:8))
        {
            var item=new StackPanel {Orientation=Orientation.Horizontal,Spacing=5,
                Children={SharedSkillAssets.Icon(id,21),PacerPolishTheme.TextBlock(SharedSkillAssets.Name(id),13)}};
            var box=new Border {Child=item,Margin=new Thickness(0,0,6,5),Padding=new Thickness(6,4),CornerRadius=new CornerRadius(7)};
            PacerPolishTheme.Bind(box,Border.BackgroundProperty,PacerPolishTheme.Panel2);
            chips.Children.Add(box);
        }
        var rest=ids.Count-chips.Children.Count;
        if(rest>0)
        {
            var more=new Button {Content=$"查看全部 {ids.Count} 项",FontSize=12};
            more.Click+=async (_,_)=>{
                if(TopLevel.GetTopLevel(this) is not Window owner)return;
                var full=new StackPanel{Margin=new Thickness(20),Spacing=8};
                for(int i=0;i<through;i++){
                    full.Children.Add(PacerPolishTheme.TextBlock($"{i+1} · {tiers[i]["label"]}",16));
                    foreach(var sid in (tiers[i]["skills"] as JArray??new JArray()).Values<string>().OfType<string>().Where(ids.Contains))
                        full.Children.Add(new StackPanel{Orientation=Orientation.Horizontal,Spacing=8,
                            Children={SharedSkillAssets.Icon(sid,24),new TextBlock{Text=SharedSkillAssets.Name(sid)}}});
                }
                var win=new Window{Title=Stage=="events"?"事件目标技能":"可购买清单",Width=420,Height=540,Content=new ScrollViewer{Content=full},WindowStartupLocation=WindowStartupLocation.CenterOwner};
                await win.ShowDialog(owner);
            };
            chips.Children.Add(more);
        }
    }
}
