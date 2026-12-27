using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>Rules belong to the local factor library. Spending belongs to one task.</summary>
internal sealed class FactorPlanPicker : StackPanel
{
    private sealed record Choice(string Id,string Name) { public override string ToString()=>Name; }
    private static string StorePath=>Path.Combine(UmaPublicRuntime.BackendRoot,"runs","harvest-presets.json");
    private static event Action? LibraryChanged;
    private static readonly string[] Limits=["rerolls","tp_budget","jewel_budget"];
    private readonly ComboBox profiles=new(){HorizontalAlignment=HorizontalAlignment.Stretch,MinHeight=34};
    private readonly Button manage=new(){Content="管理因子方案 ›"};
    private readonly TextBlock summary=PacerPolishTheme.TextBlock("",13,PacerPolishTheme.Sub);
    private readonly TextBlock usage=PacerPolishTheme.TextBlock("",13,PacerPolishTheme.Sub);
    private readonly TextBlock feedback=PacerPolishTheme.TextBlock("",13,PacerPolishTheme.Warn);
    private readonly Grid sources=new(){ColumnDefinitions=new("*,*,*"),ColumnSpacing=5};
    private readonly ToggleSwitch free=new(),tp=new(),jewel=new();
    private readonly Button changeCap=new(){FontSize=12,Padding=new Thickness(6,2),HorizontalAlignment=HorizontalAlignment.Center};
    private readonly Func<bool>? running;
    private readonly bool daily;
    private readonly string prefix;
    private bool updating,working,autoFinish=true,explicitDisabled;
    private const int RegularLimit=4, WithFreeBonus=5;
    private int attemptLimit=WithFreeBonus;
    private JObject? snapshot;
    private JArray available=new();
    private string Id => (string?)snapshot?["factor_profile"]?["id"] ?? "";
    private JObject? Selected => Find(available,Id);
    internal event Action<JObject?>? Changed;

    internal FactorPlanPicker(string prefix, JObject? plan=null, Func<bool>? running=null, bool explicitDisabled=false)
    {
        this.prefix=prefix;
        this.running=running;
        this.explicitDisabled=explicitDisabled;
        daily=running!=null;
        Name=prefix+"FactorPlan";
        Spacing=9;
        PacerPolishTheme.Install(this);
        profiles.Name=prefix+"FactorProfile";
        manage.Name=prefix+"ManageFactors";
        usage.Name=prefix+"RerollBudget";
        summary.Name=prefix+"FactorRequirements";
        PacerPolishTheme.Secondary(manage);
        var title=PacerPolishTheme.TextBlock("因子与重抽",16);
        title.FontWeight=FontWeight.SemiBold;title.VerticalAlignment=VerticalAlignment.Center;
        var head=new DockPanel();
        DockPanel.SetDock(manage,Dock.Right);head.Children.Add(manage);head.Children.Add(title);
        Children.Add(head);Children.Add(profiles);Children.Add(summary);
        void AddSource(ToggleSwitch toggle,string suffix,string label,string? help=null)
        {
            toggle.Name=prefix+"Factor"+suffix;
            toggle.OnContent=toggle.OffContent="";
            toggle.HorizontalAlignment=HorizontalAlignment.Center;
            Avalonia.Automation.AutomationProperties.SetName(toggle,label);
            var caption=PacerPolishTheme.TextBlock(label,13);
            caption.TextAlignment=TextAlignment.Center;
            caption.HorizontalAlignment=HorizontalAlignment.Center;
            caption.VerticalAlignment=VerticalAlignment.Center;
            var cell=new StackPanel{Spacing=4,HorizontalAlignment=HorizontalAlignment.Center,Children={caption,toggle}};
            if(toggle==jewel)cell.Children.Add(changeCap);
            void Layout(double width)
            {
                var wide=width>=695;
                cell.Orientation=wide?Orientation.Horizontal:Orientation.Vertical;
                caption.MinHeight=wide?0:37;
                caption.Text=toggle==tp&&width<382?"体力重抽\n（30 TP）":label;
            }
            Layout(0);
            sources.SizeChanged+=(_,e)=>Layout(e.NewSize.Width);
            if(help!=null)ToolTip.SetTip(cell,help);
            var card=PacerPolishTheme.Card(cell,5);
            PacerPolishTheme.Bind(card,Border.BackgroundProperty,PacerPolishTheme.Side);
            Grid.SetColumn(card,sources.Children.Count);
            sources.Children.Add(card);
        }
        changeCap.Name=prefix+"FactorJewelLimit";
        AddSource(free,"Free","月卡免费重抽","只使用游戏标明免费的次数，含活动额外免费机会。不购买月卡。");
        AddSource(tp,"Tp","体力重抽（30 TP）","仅在游戏明确显示消耗 30 TP 时使用，每局最多一次，不自动补体。");
        AddSource(jewel,"Jewel","萝卜重抽","开启时选择单局萝卜总上限，按游戏实际价格扣减。");
        Children.Add(sources);Children.Add(usage);Children.Add(feedback);
        snapshot=plan?.DeepClone() as JObject;
        if((int?)snapshot?["rerolls"] is int prior && prior is >0 and <=WithFreeBonus)attemptLimit=prior;
        Reload();
        profiles.SelectionChanged+=async(_,_)=>{
            if(updating||working||!autoFinish||profiles.SelectedItem is not Choice selected||selected.Id==Id)return;
            var profile=Find(available,selected.Id);
            // A new profile starts with free attempts only.
            await Commit(profile==null?null:Plan(profile,true,false,0,WithFreeBonus));
        };
        free.IsCheckedChanged+=async(_,_)=>await ChangeSource(free);
        tp.IsCheckedChanged+=async(_,_)=>await ChangeSource(tp);
        jewel.IsCheckedChanged+=async(_,_)=>await ChangeSource(jewel);
        changeCap.Click+=async(_,_)=>await ChangeSource(jewel);
        manage.Click+=async(_,_)=>{
            if(working||TopLevel.GetTopLevel(this) is not Window owner)return;
            if(running?.Invoke()==true){Alert("任务结束后可编辑因子方案。");return;}
            try
            {
                working=true;
                await ManageAsync(owner,Id);
                Reload();
            }
            catch(Exception ex){Alert("因子方案未保存。"+ex.Message);}
            finally {working=false;}
        };
        AttachedToVisualTree+=(_,_)=>{LibraryChanged+=Reload;Reload();};
        DetachedFromVisualTree+=(_,_)=>LibraryChanged-=Reload;
    }

    internal static JObject? Find(JArray? catalog,string id)=>catalog?.OfType<JObject>()
        .FirstOrDefault(p=>p["id"]?.ToString()==id&&!string.IsNullOrEmpty(id));
    private static JObject Permissions(bool free,bool tp,bool jewel)=>new()
        {["free"]=free,["tp"]=tp,["jewel"]=jewel};

    // A fifth opportunity only exists with an explicit free switch. The
    // executor still verifies the price and caps paid uses at four or fewer.
    internal static int EffectiveAttempts(JObject? plan)
    {
        var count=(int?)plan?["rerolls"]??0;
        if (count<=0 || plan?["factor_profile"] is not JObject profile || !HasRerollGoal(profile))return 0;
        var (allowFree,allowTp,cap)=EnabledSources(plan);
        if(!allowFree&&!allowTp&&cap==0)return 0;
        return count>=RegularLimit && allowFree && plan["reroll_sources"]!=null
            ? WithFreeBonus : Math.Min(count, RegularLimit);
    }

    internal static bool WhiteOnly(JObject profile) => (string?)profile["score_scope"] == "white";

    internal static IEnumerable<JObject> ScoredRows(JObject profile)
    {
        var rows = (profile["weights"] as JArray ?? new JArray()).OfType<JObject>();
        if (!WhiteOnly(profile)) return rows;
        return rows.Where(row => (string?)row["key"] is string key &&
            (key.StartsWith("white:", StringComparison.Ordinal) || key.StartsWith("custom:", StringComparison.Ordinal)));
    }

    private static bool HasRerollGoal(JObject profile)
    {
        if(profile["requirements"] is JObject {Count: > 0})return true;
        var scale=profile["star_weights"] as JArray;
        foreach(var row in ScoredRows(profile))
        {
            var skip=Math.Max(0,((int?)row["min_stars"]??1)-1);
            if(row["scores"] is JArray scores)
            {
                if(scores.Skip(skip).Any(n=>(double?)n>0))return true;
            }
            else if((double?)row["weight"]>0 && scale?.Skip(skip).Any(n=>(double?)n>0)==true)return true;
        }
        return false;
    }

    private static JObject Plan(JObject profile,bool allowFree,bool allowTp,int cap,int count)
    {
        var plan=new JObject
        {
            ["factor_profile"]=profile.DeepClone(),["rerolls"]=count,
            ["tp_budget"]=allowTp?30:0,["jewel_budget"]=cap,
            ["reroll_sources"]=Permissions(allowFree,allowTp,cap>0)
        };
        ClampSpend(plan);
        return plan;
    }

    // An existing numeric-only plan is never rewritten just by opening a page.
    // Only a deliberate switch edit opts it into the source-specific schema.
    private static (bool Free,bool Tp,int Cap) EnabledSources(JObject? plan)
    {
        if((int?)plan?["rerolls"] is not >0)return (false,false,0);
        bool On(string key)=>plan["reroll_sources"]==null ||
            (plan["reroll_sources"] is JObject allowed && allowed[key]?.Type==JTokenType.Boolean && (bool?)allowed[key]==true);
        return (On("free"),On("tp") && (int?)plan["tp_budget"]>=30,
            On("jewel")?(int?)plan["jewel_budget"]??0:0);
    }

    internal static void ClearSpend(JObject config)
    {
        foreach(var key in Limits)config[key]=0;
        if(config["reroll_sources"]!=null)config["reroll_sources"]=Permissions(false,false,false);
    }

    private static readonly HashSet<string> AllowedPlanKeys = new(StringComparer.Ordinal)
        {"factor_profile","rerolls","tp_budget","jewel_budget","reroll_sources"};

    // Daily harvest snapshots also carry the skill list and schema version.
    // Only the standalone factor plan sent to Pacer needs this projection.
    private static JObject FactorSnapshot(JObject source,JObject profile)
    {
        var plan=new JObject { ["factor_profile"]=profile.DeepClone() };
        foreach(var key in AllowedPlanKeys)
            if(key!="factor_profile" && source[key] is JToken value)plan[key]=value.DeepClone();
        ClampSpend(plan);
        return plan;
    }

    internal static void ClampSpend(JObject plan)
    {
        var count=EffectiveAttempts(plan);
        if(count==0)
        {
            ClearSpend(plan);
            return;
        }
        plan["rerolls"]=count;
        if(plan["reroll_sources"]==null)return;
        var (allowFree,allowTp,cap)=EnabledSources(plan);
        plan["reroll_sources"]=Permissions(allowFree,allowTp,cap>0);
        plan["tp_budget"]=allowTp?30:0;
        plan["jewel_budget"]=cap;
    }
    internal static void ClearTransferSpend(JObject build)
    {
        foreach(var p in build.Descendants().OfType<JProperty>().Where(p=>p.Name=="factor_plan").ToArray())
            if(p.Value is JObject plan)ClearSpend(plan);
    }

    private static JObject? LoadStore()=>File.Exists(StorePath)?JObject.Parse(File.ReadAllText(StorePath)):null;

    internal static JObject? SharedSelectionPlan(JObject? store=null)
    {
        try
        {
            store??=LoadStore();
            if(store?["selection"] is not JObject settings)return null;
            var profile=Find(store["factors"] as JArray,(string?)settings["factor_profile_id"]??"");
            return profile==null?null:FactorSnapshot(settings,profile);
        }
        catch(Exception e) when(e is IOException or JsonException or UnauthorizedAccessException)
        { return null; }
    }

    internal static JObject? EffectiveCareerPlan(JObject? options,JObject? store=null,bool forceAutoFinish=false)
    {
        if(options==null || (bool?)options["factor_plan_disabled"]==true)return null;
        var automatic=(bool?)options["terminal_skills"];
        var explicitPlan=options["factor_plan"] as JObject;
        if(automatic==false && !forceAutoFinish)return null;
        try
        {
            store??=LoadStore();
            if(store==null)return null;
            JObject? plan;
            if(explicitPlan!=null)
            {
                // A removed profile must not spend its former budget or use another profile.
                var latest=Find(store["factors"] as JArray,(string?)explicitPlan.SelectToken("factor_profile.id")??"");
                if(latest==null)return null;
                plan=FactorSnapshot(explicitPlan,latest);
            }
            else plan=SharedSelectionPlan(store);
            return plan;
        }
        catch(Exception e) when(e is IOException or JsonException or UnauthorizedAccessException)
        { return null; }
    }

    internal static void Freeze(JObject document)
    {
        if((string?)document["purpose_id"]!="parent_career")
        {
            foreach(var item in document.Descendants().OfType<JProperty>().Where(p=>p.Name=="factor_plan").ToArray())
                item.Remove();
            return;
        }
        JObject? store;
        try { store=LoadStore(); }
        catch(Exception e) when(e is IOException or JsonException or UnauthorizedAccessException)
        { store=null; }
        if(document["policies"] is JObject policies)
        {
            foreach(var policy in policies.Properties().Select(p=>p.Value).OfType<JObject>())
            {
                if(policy["career_options"] is not JObject careerOpts)continue;
                var resolved=store==null?null:EffectiveCareerPlan(careerOpts,store);
                if(resolved!=null)careerOpts["factor_plan"]=resolved;
                else careerOpts.Remove("factor_plan");
            }
        }
    }

    internal void SetFinish(bool automatic)
    {
        autoFinish=automatic;
        Render();
    }

    private void Reload()
    {
        try
        {
            var store=LoadStore();
            available=store?["factors"] as JArray??new JArray();
            if(daily || (!explicitDisabled && snapshot==null))
            {
                var shared=SharedSelectionPlan(store);
                if(Id!=(string?)shared?["factor_profile"]?["id"])attemptLimit=WithFreeBonus;
                snapshot=shared;
                if((int?)snapshot?["rerolls"] is int prior && prior is >0 and <=WithFreeBonus)attemptLimit=prior;
            }
            Render();
        }
        catch(Exception e) when(e is IOException or JsonException or UnauthorizedAccessException)
        { Alert("读取因子方案失败。"+e.Message); }
    }

    private void Render()
    {
        updating=true;
        try
        {
            feedback.IsVisible=false;
            var choices=available.OfType<JObject>().Select(r=>new Choice((string)r["id"]!,(string)r["name"]!)).ToList();
            choices.Insert(0,new Choice("","保留初次因子 · 不重抽"));
            if(Selected==null&&Id!="")choices.Add(new Choice(Id,"原方案已移除 · 不重抽"));
            profiles.ItemsSource=choices;
            profiles.SelectedItem=choices.First(c=>c.Id==Id);
            profiles.IsVisible=autoFinish;
            summary.IsVisible=autoFinish&&Selected!=null;
            sources.IsVisible=autoFinish&&Selected is JObject active&&HasRerollGoal(active);
            if(Selected is JObject current)summary.Text=Describe(current);
            var (allowFree,allowTp,cap)=EnabledSources(sources.IsVisible?snapshot:null);
            free.IsChecked=allowFree;
            tp.IsChecked=allowTp;
            jewel.IsChecked=cap>0;
            changeCap.IsVisible=cap>0;
            changeCap.Content=$"上限 {cap} ›";
            ToolTip.SetTip(changeCap,"更改每局萝卜总上限");
            var attempts=EffectiveAttempts(snapshot);
            usage.Text=!autoFinish?"手动收尾期间不自动选择或重抽因子。"
                :!sources.IsVisible||(!allowFree&&!allowTp&&cap==0)?"保留初次结果，不额外重抽。"
                :$"每局最多 {attempts} 次，按游戏实际可用次数，达标即停。"
                 +(attempts==WithFreeBonus?"含活动额外免费机会，付费次数不增加。":"")
                 +(allowFree?"不购买月卡。":"")
                 +(allowTp?"体力每局限 1 次，不补体。":"")
                 +(cap>0?$"每局最多消耗 {cap} 萝卜。":"");
        }
        finally{updating=false;}
    }

    internal static string Describe(JObject profile)
    {
        var sections=new List<string>();
        var req=profile["requirements"] as JObject;
        foreach(var (key,kind) in new[]{("blue","蓝"),("pink","红"),("green","绿")})
        {
            if(req?[key] is not JObject rule)continue;
            var keys=(rule["keys"] as JArray)?.Values<string>().OfType<string>()
                .Select(x=>x[(x.IndexOf(':')+1)..]).ToArray()??Array.Empty<string>();
            sections.Add(kind+" "+string.Join(" / ",keys)+" ≥ "+rule["min_stars"]+"★");
        }
        if(req?["white"] is JObject white)
            sections.Add($"白因子 {white["min_groups"]} / {(white["groups"] as JArray)?.Count??0} 组");
        var scores=ScoredRows(profile).Count();
        var description=sections.Count==0
            ? (!HasRerollGoal(profile)?"未设达标条件或有效评分项，保留初次结果。":$"仅评分 · {scores} 项，保留最高分，同分保留原结果。")
            : string.Join("　",sections)+"。全部达标即停本局重抽。"+(scores>0?$"未达标按 {scores} 项评分。":"未达标同分保留原结果。");
        if (WhiteOnly(profile)) description += " 只计白因子分。";
        if(profile["designated_factor"]?.ToString() is not {Length:>0} designated)return description;
        var red=designated.StartsWith("pink:",StringComparison.Ordinal);
        var name=designated[(designated.IndexOf(':')+1)..];
        var category=red?"红因子":"蓝因子";
        return $"{description}\n因子指定卡 · {category}「{name}」 · 星级随机"+
            (red?" · 最终适性需 A 以上":"")+"。仅用已有通行证免费机会，国服实机待验证。";
    }

    private void Alert(string msg){feedback.Text=msg;feedback.IsVisible=true;}
    private async Task<int> ChooseJewelCap()
    {
        if(TopLevel.GetTopLevel(this) is not Window { IsVisible:true } owner)return 0;
        var dialog=new Window{Name=prefix+"FactorJewelDialog",Title="萝卜重抽 · 单局总上限",
            Width=448,SizeToContent=SizeToContent.Height,CanResize=false,WindowStartupLocation=WindowStartupLocation.CenterOwner};
        PacerPolishTheme.Install(dialog);
        PacerPolishTheme.Bind(dialog,Window.BackgroundProperty,PacerPolishTheme.Panel);
        var choices=new WrapPanel();
        foreach(int amount in new[]{10,30,50,100})
        {
            var button=SharedSkillWorkspace.Button($"最多 {amount}");
            button.Name=prefix+"FactorJewelCap"+amount;
            button.Margin=new Thickness(0,0,6,4);
            button.Click+=(_,_)=>dialog.Close(amount);
            choices.Children.Add(button);
        }
        var cancel=SharedSkillWorkspace.Button("取消");
        cancel.Name=prefix+"FactorJewelCancel";
        cancel.IsCancel=true;
        cancel.HorizontalAlignment=HorizontalAlignment.Right;
        cancel.Click+=(_,_)=>dialog.Close(0);
        var title=PacerPolishTheme.TextBlock("每局最多允许消耗多少萝卜？",17);
        title.FontWeight=FontWeight.SemiBold;
        dialog.Content=new StackPanel{Margin=new Thickness(18),Spacing=12,Children={
            title,PacerPolishTheme.TextBlock("点选即授权。每局重新计数，按游戏显示价格扣减。超过剩余额度就停止重抽。",14,PacerPolishTheme.Sub),
            choices,cancel}};
        return await dialog.ShowDialog<int>(owner);
    }

    private async Task ChangeSource(ToggleSwitch toggle)
    {
        if(updating||working||!autoFinish||Selected is not JObject profile)return;
        var prior=snapshot;
        int cap=EnabledSources(snapshot).Cap;
        if(toggle==jewel)
        {
            if(jewel.IsChecked!=true)cap=0;
            else
            {
                working=true;
                try {cap=await ChooseJewelCap();}
                finally {working=false;}
                if(cap==0||!ReferenceEquals(prior,snapshot)||!autoFinish){Render();return;}
            }
        }
        // Old numeric presets could exceed the new per-game paid limit.
        // Never carry one into a switch-based authorization.
        var oldHighLimit=cap>100;
        await Commit(Plan(profile,free.IsChecked==true,tp.IsChecked==true,oldHighLimit?0:cap,attemptLimit));
        if(oldHighLimit && jewel.IsChecked!=true)
            Alert("旧萝卜上限超过 100，本次已关闭萝卜重抽。需要时请重新选择上限。");
    }

    private async Task Commit(JObject? plan)
    {
        if(daily)await SaveDaily(plan);
        else
        {
            explicitDisabled = plan == null;
            if((string?)plan?["factor_profile"]?["id"]!=Id)attemptLimit=WithFreeBonus;
            snapshot=plan;
            Render();
            Changed?.Invoke(plan);
            if(plan!=null)
            {
                try
                {
                    var store=LoadStore();
                    if(store?["selection"] is JObject selection)
                    {
                        SetSelection(selection,plan);
                        var temp=StorePath+"."+Guid.NewGuid().ToString("N")+".tmp";
                        File.WriteAllText(temp,store.ToString(Formatting.Indented));
                        File.Move(temp,StorePath,true);
                        LibraryChanged?.Invoke();
                    }
                }
                catch(Exception e) when(e is IOException or JsonException or UnauthorizedAccessException)
                { /* Non-fatal: per-build choice still applies via Changed */ }
            }
        }
    }

    internal static void SetSelection(JObject selection,JObject? plan)
    {
        selection["factor_profile_id"]=(string?)plan?["factor_profile"]?["id"]??"";
        foreach(var key in Limits)selection[key]=(int?)plan?[key]??0;
        selection["reroll_sources"]=plan?["reroll_sources"]?.DeepClone()??Permissions(false,false,false);
    }

    private async Task SaveDaily(JObject? plan)
    {
        if(running?.Invoke()==true){Render();Alert("任务运行中，无法修改收菜设置。");return;}
        working=true;IsEnabled=false;
        try
        {
            var store=LoadStore()??throw new InvalidOperationException("请先保存因子方案。");
            var selection=store.RequireObj("selection");
            SetSelection(selection,plan);
            await UmaPublicRuntime.Request(new JObject {["action"]="save",["store"]=store},"desktop.umaa_public_presets");
            LibraryChanged?.Invoke();
            Alert("已保存收菜设置，下次启动任务时生效。");
        }
        catch(Exception ex){Reload();Alert("未保存收菜设置。"+ex.Message);}
        finally{working=false;IsEnabled=true;}
    }

    internal static async Task ManageAsync(Window owner,string? selectedId=null)
    {
        var data=await UmaPublicRuntime.Request(new JObject { ["action"]="load" },"desktop.umaa_public_presets");
        var payload=data.FirstOrDefault();
        var editor=EditorWindow(payload.RequireObj("store"),payload.RequireObj("catalog"),selectedId,async draft=>{
            await UmaPublicRuntime.Request(new JObject { ["action"]="save",["store"]=draft },"desktop.umaa_public_presets");
            LibraryChanged?.Invoke();
        });
        editor.Width=Math.Clamp(owner.Bounds.Width-42,920,1280);
        editor.Height=Math.Clamp(owner.Bounds.Height-50,650,900);
        await editor.ShowDialog(owner);
    }
    internal static Window EditorWindow(JObject original,JObject catalog,string? selectedId,Func<JObject,Task> persist)
    {
        var view=new SharedFactorEditor((JObject)original.DeepClone(),catalog,selectedId);
        var title=PacerPolishTheme.TextBlock("因子方案",21);
        title.FontWeight=FontWeight.SemiBold;
        var hint=PacerPolishTheme.TextBlock("日活和育成中心共用因子方案与默认重抽选择；也可在单个种马方案中单独切换为保留初次。",13,PacerPolishTheme.Sub);
        var save=SharedSkillWorkspace.Button("保存方案",true);
        save.Name="HarvestSaveFactors";
        var cancel=SharedSkillWorkspace.Button("取消");
        var grid=new Grid {Margin=new Thickness(20),RowDefinitions=new("Auto,*,Auto"),RowSpacing=14};
        PacerPolishTheme.Install(grid);
        var footer=new DockPanel();
        var actions=new StackPanel{Orientation=Orientation.Horizontal,Spacing=8,Children={cancel,save}};
        DockPanel.SetDock(actions,Dock.Right);footer.Children.Add(actions);
        hint.VerticalAlignment=VerticalAlignment.Center;footer.Children.Add(hint);
        grid.Children.Add(title);Grid.SetRow(view,1);grid.Children.Add(view);Grid.SetRow(footer,2);grid.Children.Add(footer);
        var window=new Window { Title="因子方案 · 日活与 Pacer 共用",Width=1140,Height=810,
            MinWidth=820,MinHeight=580,WindowStartupLocation=WindowStartupLocation.CenterOwner,Content=grid };
        PacerPolishTheme.Bind(grid,BackgroundProperty,PacerPolishTheme.Bg);
        var saving=false;
        window.Closing+=(_,e)=>{if(saving)e.Cancel=true;};
        save.Click+=async(_,_)=>{
            saving=true;save.IsEnabled=cancel.IsEnabled=false;
            try{
                var draft=view.ReadStore();
                await persist(draft);
                saving=false;
                window.Close();
            }
            catch(Exception ex){hint.Text="未保存。"+ex.Message;PacerPolishTheme.Bind(hint,TextBlock.ForegroundProperty,PacerPolishTheme.Bad);}
            finally{saving=false;save.IsEnabled=cancel.IsEnabled=true;}
        };
        cancel.Click+=(_,_)=>window.Close();
        return window;
    }
}
