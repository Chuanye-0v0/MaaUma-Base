using System;
using System.IO;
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

/// <summary>The local toolbox profile is independent of the emulator login and of workflow drafts.</summary>
internal static class UmaProfileContext
{
    internal static string Root => AppContext.GetData("MaaUma.DeckInventoryRoot") as string ??
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"MaaUmaToolbox","local-store");
    internal static event Action? Changed;

    internal static (string? Id,string Label) Current()
    {
        var file=Path.Combine(Root,"accounts.json");
        if(!File.Exists(file))return ("default","默认资料");
        try
        {
            var reg=JObject.Parse(File.ReadAllText(file));
            var id=reg["active_account"]?.ToString();
            if(!string.IsNullOrWhiteSpace(id) && reg["accounts"] is JObject records && records[id] is JObject account)
                return (id,account["label"]?.ToString()??id);
        }
        catch(Exception e) when(e is IOException or UnauthorizedAccessException or Newtonsoft.Json.JsonException) { }
        return (null,"资料未读取");
    }

    internal static string? ActiveId => Current().Id;
    // The same workflow can stay selected across different local accounts.
    // Only a fresh start with library-backed parents needs an ownership check.
    internal static async Task<string?> VerifyParentsForStartAsync(JObject? parents,Func<JObject,Task<JObject>> read)
    {
        if(parents==null)return null;
        var picked=new[]{"left","right"}.Select(side=>parents[side] as JObject)
            .OfType<JObject>().Where(row=>!string.IsNullOrWhiteSpace(row["entry_id"]?.ToString())).ToArray();
        if(picked.Length==0)return null;
        var account=ActiveId??throw new InvalidOperationException("请先确认资料账号，再选择种马。");
        var result=await read(new JObject {
            ["action"]="parent_library_picker_snapshot", ["expected_account_id"]=account,
            ["entry_ids"]=new JArray(picked.Select(row=>row["entry_id"]!.ToString()).Distinct())
        });
        var entries=(result["snapshot"]?["entries"] as JArray)?.OfType<JObject>().ToArray()??Array.Empty<JObject>();
        if(result["account_id"]?.ToString()!=account || picked.Any(saved=>!entries.Any(row=>
            UmaWorkflowRunConfigurationEditor.ParentRecordMatches(saved,row))))
            throw new InvalidOperationException("指定的种马与当前资料库不符，请在「马娘与卡组」重新选择，或改为沿用游戏。");
        return account;
    }

    private static (string? Id,string Label)? previous;
    internal static void Notify()
    {
        previous=Current();
        Changed?.Invoke();
    }
    internal static void Refresh()
    {
        var current=Current();
        if(previous.HasValue && previous.Value!=current)Notify();
        else previous=current;
    }
}

/// <summary>One-click access to the same registry used by 资料与规划. No game RPC.</summary>
internal sealed class UmaPacerProfileButton : Button
{
    private readonly Func<JObject,Task<JObject>> call;
    private readonly TextBlock value=PacerPolishTheme.TextBlock("",13,PacerPolishTheme.Accent);
    private readonly StackPanel rows=new(){Spacing=4,Name="PacerDataAccountRows"};
    private readonly TextBlock notice=PacerPolishTheme.TextBlock("",12,PacerPolishTheme.Sub);
    private readonly Flyout menu;
    private Window? owner;
    internal Func<Task<bool>>? BeforeSwitch { get; init; }
    private bool switching;
    private int query;

    internal UmaPacerProfileButton(Func<JObject,Task<JObject>>? send=null)
    {
        call=send??UmaAccountManageDialog.CallHubApiAsync;
        Name="PacerDataAccount";
        PacerPolishTheme.Secondary(this);
        Height=32;MinHeight=30;MaxWidth=177;Padding=new Thickness(9,2);
        PacerPolishTheme.Bind(this,BackgroundProperty,PacerPolishTheme.AccentSoft);
        value.MaxWidth=132;
        value.TextWrapping=TextWrapping.NoWrap;
        value.TextTrimming=TextTrimming.CharacterEllipsis;
        var line=new StackPanel{Spacing=8,Orientation=Orientation.Horizontal,VerticalAlignment=VerticalAlignment.Center};
        line.Children.Add(value);line.Children.Add(PacerPolishTheme.TextBlock("▾",12,PacerPolishTheme.Accent));
        Content=line;
        ToolTip.SetTip(this,"切换工具箱的马娘、支援卡和种马资料。保留当前方案和草稿，不登录或切换游戏账号。");

        var body=new StackPanel{Width=305,Spacing=8};
        var surface=PacerPolishTheme.Card(body,12);
        PacerPolishTheme.Install(surface);
        var heading=PacerPolishTheme.TextBlock("选择资料档案",16);
        heading.FontWeight=FontWeight.SemiBold;
        body.Children.Add(heading);
        body.Children.Add(PacerPolishTheme.TextBlock("仅切换本地资料，游戏账号和培养方案保持不变。",12,PacerPolishTheme.Sub));
        body.Children.Add(new ScrollViewer {Content=rows,MaxHeight=308,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled});
        body.Children.Add(notice);
        var manage=new Button{Name="PacerManageDataAccounts",Content="管理资料档案…",
            HorizontalAlignment=HorizontalAlignment.Stretch};
        PacerPolishTheme.Secondary(manage);manage.FontSize=13;
        body.Children.Add(manage);
        menu=new Flyout{Content=surface,Placement=PlacementMode.BottomEdgeAlignedLeft};
        Flyout=menu;
        menu.Opened+=async (_,_)=>await LoadListAsync();
        menu.Closed+=(_,_)=>query++;
        manage.Click+=async (_,_)=>{
            if(switching||TopLevel.GetTopLevel(this) is not Window window)return;
            menu.Hide();
            var dialog=new UmaAccountManageDialog();
            await dialog.ShowDialog(window);
            if(dialog.Changed)UmaProfileContext.Notify();
        };
        Loaded+=(_,_)=>{
            UmaProfileContext.Changed+=Display;
            owner=TopLevel.GetTopLevel(this) as Window;
            if(owner!=null)owner.Activated+=OnActivated;
            UmaProfileContext.Refresh();
            Display();
        };
        Unloaded+=(_,_)=>{
            UmaProfileContext.Changed-=Display;
            if(owner!=null)owner.Activated-=OnActivated;
            owner=null;
        };
        Display();
    }
    private void OnActivated(object? sender,EventArgs args)=>UmaProfileContext.Refresh();

    private void Display()
    {
        value.Text=UmaProfileContext.Current().Label;
        Avalonia.Automation.AutomationProperties.SetName(this,"资料账号 "+value.Text);
    }

    private async Task LoadListAsync()
    {
        var requested=++query;
        rows.Children.Clear();
        Status("读取资料中…");
        try
        {
            var result=await call(new JObject{["action"]="accounts.list"});
            if(requested!=query)return;
            var (active,accounts)=UmaAccountManageDialog.ParseAccounts(result);
            UmaProfileContext.Refresh();
            foreach(var choice in accounts)
            {
                var data=(result["accounts"] as JArray)?.OfType<JObject>()
                    .FirstOrDefault(row=>((string?)row["id"]??(string?)row["account_id"])==choice.AccountId);
                var current=choice.AccountId==active;
                var label=PacerPolishTheme.TextBlock(choice.Name,14,current?PacerPolishTheme.Accent:PacerPolishTheme.Text);
                label.FontWeight=FontWeight.SemiBold;
                label.TextWrapping=TextWrapping.NoWrap;
                label.TextTrimming=TextTrimming.CharacterEllipsis;
                var title=new StackPanel{Spacing=2,Children={label}};
                if(data?["uma_count"]!=null)
                    title.Children.Add(PacerPolishTheme.TextBlock(
                        $"马娘 {data["uma_count"]}   ·   支援卡 {data["support_count"]}   ·   种马 {data["parent_count"]}",
                        12,PacerPolishTheme.Sub));
                var grid=new Grid{ColumnDefinitions=new("*,Auto"),ColumnSpacing=6,Children={title}};
                if(current)
                {
                    var check=PacerPolishTheme.TextBlock("✓ 当前",12,PacerPolishTheme.Accent);
                    Grid.SetColumn(check,1);grid.Children.Add(check);
                }
                var button=new Button {Content=grid,Padding=new Thickness(10,6),
                    HorizontalContentAlignment=HorizontalAlignment.Stretch,
                    HorizontalAlignment=HorizontalAlignment.Stretch,CornerRadius=new CornerRadius(8)};
                PacerPolishTheme.Bind(button,BackgroundProperty,current?PacerPolishTheme.AccentSoft:PacerPolishTheme.Panel2);
                button.Click+=async (_,_)=>{
                    if(current){menu.Hide();return;}
                    await SwitchAsync(choice.AccountId);
                };
                rows.Children.Add(button);
            }
            Status(accounts.Length==0?"尚无资料，请先创建账号。":"");
        }
        catch(Exception ex)
        {
            if(requested==query)Status("读取失败，"+ex.Message);
        }
    }

    private void Status(string text)
    {
        notice.Text=text;
        notice.IsVisible=text.Length>0;
    }

    private async Task SwitchAsync(string id)
    {
        if(switching)return;
        switching=true;rows.IsEnabled=false;
        Status("正在切换资料…");
        try
        {
            if(BeforeSwitch!=null&&!await BeforeSwitch()){Status("已取消切换，保留当前资料档案。");return;}
            var response=await call(new JObject{["action"]="accounts.switch",["account_id"]=id});
            if(UmaAccountManageDialog.ParseAccounts(response).ActiveId!=id||UmaProfileContext.ActiveId!=id)
                throw new InvalidOperationException("当前资料已变化，请重新选择。");
            UmaProfileContext.Notify();
            Display();
            menu.Hide();
        }
        catch(Exception ex)
        {
            UmaProfileContext.Refresh();
            Status("切换资料未完成，"+ex.Message);
        }
        finally{switching=false;rows.IsEnabled=true;}
    }
}
