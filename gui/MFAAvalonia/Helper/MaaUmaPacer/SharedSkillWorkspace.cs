using System;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

internal static class SharedSkillWorkspace
{
    internal static Button Button(string caption, bool primary=false)
    {
        var button=new Button {Content=caption,HorizontalContentAlignment=HorizontalAlignment.Center};
        if(primary) PacerPolishTheme.Primary(button); else PacerPolishTheme.Secondary(button);
        return button;
    }

    internal static async Task EditDialog(Window owner, string? listId)
    {
        var view=new SharedSkillLibraryView();
        var dialog=new Window {Title="技能清单",Content=view,Width=Math.Clamp(owner.Bounds.Width-40,800,1320),
            Height=Math.Clamp(owner.Bounds.Height-40,580,940),MinWidth=580,MinHeight=450,
            WindowStartupLocation=WindowStartupLocation.CenterOwner};
        if(!string.IsNullOrWhiteSpace(listId))view.SelectList(listId);
        var allowClose=false;
        dialog.Closing+=async (_,args)=>{
            if(allowClose||!view.HasChanges)return;
            args.Cancel=true;
            if(await DiscardDraft(dialog))
            {
                allowClose=true;
                dialog.Close();
            }
        };
        await dialog.ShowDialog(owner);
    }

    internal static Task<bool> DiscardDraft(Window owner) => Confirm(owner,"清单尚未保存",
        "关闭将放弃这份技能清单的修改。需要保留时请先返回保存。","放弃修改");

    internal static Task<bool> Confirm(Window owner,string title,string message,string accept)
    {
        var ok=Button(accept,true);
        var back=Button("取消");
        var view=new StackPanel {Spacing=18, Margin=new Thickness(24),Children={
            new TextBlock {Text=title,FontSize=18,FontWeight=FontWeight.SemiBold},
            new TextBlock {Text=message,TextWrapping=TextWrapping.Wrap,FontSize=14},
            new StackPanel { Orientation=Orientation.Horizontal,HorizontalAlignment=HorizontalAlignment.Right,
                Spacing=10,Children={back,ok} }
        }};
        PacerPolishTheme.Install(view);
        var dialog=new Window {Title=title,Width=466,MaxHeight=650,SizeToContent=SizeToContent.Height,
            Content=new ScrollViewer {Content=view},WindowStartupLocation=WindowStartupLocation.CenterOwner};
        ok.Click+=(_,_)=>dialog.Close(true);
        back.Click+=(_,_)=>dialog.Close(false);
        return dialog.ShowDialog<bool>(owner);
    }

}

internal sealed class SharedSkillOnceView : ScrollViewer
{
    internal static async Task ShowAsync(Window owner)
    {
        var view=new SharedSkillOnceView();
        var window=new Window {
            Name="PacerSingleSkillDialog", Title="手动工具 · 单次学技",
            Width=Math.Clamp(owner.Bounds.Width-60,560,1060), Height=Math.Clamp(owner.Bounds.Height-80,420,680),
            MinWidth=440,MinHeight=390,WindowStartupLocation=WindowStartupLocation.CenterOwner,Content=view
        };
        window.Closing+=(_,e)=>{
            if(!view.busy)return;
            e.Cancel=true;
            view.status.Text="正在等待本次学技回执，完成后即可关闭。";
        };
        await window.ShowDialog(owner);
    }
    private readonly SharedSkillSelector selector=new(SharedSkillUse.Single,"请选择技能清单",local:true);
    private readonly CheckBox fill=new(){Name="SingleSpendDown",Content="用剩余 Pt 补技能"};
    private readonly Button start=SharedSkillWorkspace.Button("核对并学技",true);
    private readonly TextBlock status=PacerPolishTheme.TextBlock("",14,PacerPolishTheme.Sub);
    private readonly TextBlock target=PacerPolishTheme.TextBlock("",14,PacerPolishTheme.Sub);
    private readonly StackPanel scope=new() { Spacing=12 };
    private readonly Func<MaaUmaSharedConnection> connection;
    private readonly Func<JObject,Task<JArray>> submit;
    private bool busy;
    internal SharedSkillOnceView(Func<MaaUmaSharedConnection>? read=null, Func<JObject,Task<JArray>>? request=null)
    {
        connection=read??MaaUmaSharedConnection.ReadActive;
        submit=request??(payload=>UmaPublicRuntime.Request(payload,"desktop.skill_once"));
        Name="SingleSkillPage";
        PacerPolishTheme.Install(this);
        var refresh=SharedSkillWorkspace.Button("刷新设备");
        refresh.Click+=(_,_)=>Refresh();
        start.Name="SingleSkillCheck";
        start.Click+=async (_,_)=>{ if(TopLevel.GetTopLevel(this) is Window owner) await Learn(owner); };
        selector.Refreshed+=()=>{RenderRange();Refresh();};
        fill.IsChecked=SharedSkillUse.SpendDown(SharedSkillUse.Single);
        fill.IsCheckedChanged+=(_,_)=>SharedSkillUse.SaveSpendDown(SharedSkillUse.Single,fill.IsChecked==true);
        var form=new StackPanel {Spacing=14,Children={
            PacerPolishTheme.TextBlock("技能清单与范围",17),selector,fill,
            PacerPolishTheme.TextBlock("先按清单购买。开启后再用余下的 Pt 补学清单外的合适技能，禁买仍生效。",13,PacerPolishTheme.Sub),
            PacerPolishTheme.TextBlock("在游戏的育成结束确认页或技能获取页使用。请先处理已勾选的技能。",13,PacerPolishTheme.Sub),
            new WrapPanel{Children={target,refresh}}, start,status
        }};
        target.VerticalAlignment=VerticalAlignment.Center;target.Margin=new Thickness(0,0,12,0);
        status.Name="SingleSkillReceipt";
        var root=new StackPanel {Margin=new Thickness(20,14,20,20),Spacing=14,Children={
            PacerPolishTheme.TextBlock("单次学技",24),
            PacerPolishTheme.TextBlock("每次执行一批购买，完成后停下。不会结束育成或重抽因子。",14,PacerPolishTheme.Sub)
        }};
        var panels=new Grid {ColumnSpacing=16,RowSpacing=14};
        var setup=PacerPolishTheme.Card(form,20);
        var right=PacerPolishTheme.Card(scope,20);
        setup.VerticalAlignment=right.VerticalAlignment=VerticalAlignment.Top;
        panels.Children.Add(setup);panels.Children.Add(right);
        bool? wide=null;
        void LayoutCards(bool next)
        {
            if(wide==next)return;
            wide=next;
            panels.ColumnDefinitions=next?new("*,*"):new("*");
            panels.RowDefinitions=next?new("Auto"):new("Auto,Auto");
            Grid.SetColumn(right,next?1:0);Grid.SetRow(right,next?0:1);
        }
        LayoutCards(true);
        panels.SizeChanged+=(_,e)=>LayoutCards(e.NewSize.Width>=880);
        root.Children.Add(panels);
        Content=root;
        AttachedToVisualTree+=(_,_)=>Refresh();
    }

    private void RenderRange()
    {
        scope.Children.Clear();
        scope.Children.Add(PacerPolishTheme.TextBlock("本次候选",17));
        if(selector.Selected is not JObject list)
        {
            scope.Children.Add(PacerPolishTheme.TextBlock("请先挑选一份清单。尚未创建时，点「管理清单」新建或导入。",14,PacerPolishTheme.Sub));
            return;
        }
        var ids=SharedSkillUse.Skills(list).ToHashSet();
        void Group(string name,JArray entries,bool banned)
        {
            var flow=new WrapPanel();
            foreach(var id in entries.Values<string>().OfType<string>().Where(id=>banned||ids.Contains(id)))
            {
                var item=new StackPanel {Orientation=Orientation.Horizontal,Spacing=6,Children={
                    SharedSkillAssets.Icon(id,25),PacerPolishTheme.TextBlock(SharedSkillAssets.Name(id),14)}};
                var chip=new Border{Padding=new Thickness(8,5),Margin=new Thickness(0,0,6,6),CornerRadius=new CornerRadius(7),Child=item};
                PacerPolishTheme.Bind(chip,Border.BackgroundProperty,banned?PacerPolishTheme.BadSoft:PacerPolishTheme.Panel2);
                flow.Children.Add(chip);
            }
            if(flow.Children.Count==0)return;
            scope.Children.Add(PacerPolishTheme.TextBlock(name+" · "+flow.Children.Count,14,banned?PacerPolishTheme.Bad:PacerPolishTheme.Accent));
            scope.Children.Add(flow);
        }
        var count=(int)list["through"]!;
        for(int i=0;i<count;i++)
        {
            var tier=list["tiers"]![i]!;
            Group($"{i+1:D2}  {tier["label"]}",(JArray)tier["skills"]!,false);
        }
        Group("禁买",(JArray)list["avoid"]!,true);
        scope.Children.Add(PacerPolishTheme.TextBlock("实际购买取决于解锁情况、可用 Pt 和游戏显示的价格。上位技能可能包含必要下位。",13,PacerPolishTheme.Sub));
    }

    private void Refresh()
    {
        start.IsEnabled=false;
        if(busy)return;
        try
        {
            var device=connection();
            target.Text="当前设备  "+device.Endpoint;
            start.IsEnabled=SharedSkillUse.Skills(selector.Selected).Any();
        }
        catch(InvalidOperationException ex) when(ex.Message.StartsWith("请",StringComparison.Ordinal)) { target.Text=ex.Message; }
        catch(Exception) { target.Text="尚未连接设备，请在日活页选择模拟器后刷新。"; }
    }

    private async Task Learn(Window owner)
    {
        if(busy||selector.Selected is not JObject selected)return;
        var snapshot=(JObject)selected.DeepClone();
        var spendDown=fill.IsChecked==true;
        var items=SharedSkillUse.Skills(snapshot).Select(SharedSkillAssets.Name).ToArray();
        if(items.Length==0)return;
        busy=true;selector.IsEnabled=false;start.IsEnabled=false;
        try
        {
            var device=connection();
            var message=$"当前设备  {device.Endpoint}\n「{snapshot["name"]}」前 {snapshot["through"]} 档，候选 {items.Length} 项\n\n"
                +string.Join("、",items)+(spendDown?"\n清单优先，剩余 Pt 可补学清单外技能。":"\n仅购买清单内技能。")+"\n\n确认后会实际消耗技能 Pt，购买上位时可能连带必要下位。不会结束育成或重抽因子。";
            if(!await SharedSkillWorkspace.Confirm(owner,"确认本次学技",message,"确认学技"))return;
            if(!device.SameTarget(connection()))throw new InvalidOperationException("设备选择已改变，请重新核对。");
            status.Text="正在读取技能页并学技，请保持游戏画面，等候本次结果。";
            var result=await submit(new JObject { ["action"]="learn_once",["confirm"]=true,
                ["connection"]=new JObject {["endpoint"]=device.Endpoint,["adb_path"]=device.AdbPath},["skill_list"]=snapshot,["spend_down"]=spendDown });
            var row=result.OfType<JObject>().FirstOrDefault()??throw new InvalidOperationException("未收到本次学技回执，请核对游戏画面。");
            status.Text=(string?)row["message"]??(string?)row["reason"]??"学技已完成。";
            if(row["learned_count"]?.Type==JTokenType.Integer)status.Text+=$" 已学习 {row["learned_count"]} 项。";
            if(row["remaining_skill_points"]?.Type==JTokenType.Integer)status.Text+=$" 剩余 {row["remaining_skill_points"]} Pt。";
        }
        catch(Exception ex) { status.Text="单次学技未完成。"+ex.Message; }
        finally {busy=false;selector.IsEnabled=true;Refresh();}
    }
}
