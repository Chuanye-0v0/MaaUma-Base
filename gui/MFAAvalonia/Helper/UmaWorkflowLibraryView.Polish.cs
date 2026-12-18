using System;
using System.Collections.Generic;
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

// Presentation only: the existing library, its draft objects and save/clone
// methods remain the source of truth. No change to the serialized documents.
public sealed partial class UmaWorkflowLibraryView
{
    private sealed record PolishChange(string Label, int Section, bool Shared);
    private readonly Border polishDirtyDot = new() { Width=8, Height=8, CornerRadius=new CornerRadius(4), IsVisible=false, VerticalAlignment=VerticalAlignment.Center };
    private readonly Border polishSaveBar = new() { Name="WorkflowUnifiedSaveBar", IsVisible=false, CornerRadius=new CornerRadius(10), BorderThickness=new Thickness(1), Padding=new Thickness(12,6) };
    private readonly TextBlock polishSaveDescription = new() { Name="WorkflowUnifiedSaveSummary", TextWrapping=TextWrapping.Wrap, MaxLines=2, TextTrimming=TextTrimming.CharacterEllipsis, FontSize=15, VerticalAlignment=VerticalAlignment.Center };
    private readonly TextBlock polishSaveFields = new() { Name="WorkflowUnifiedSaveFields", TextWrapping=TextWrapping.NoWrap, FontSize=13, MaxLines=1, TextTrimming=TextTrimming.CharacterEllipsis };
    private Button? polishSaveAs;
    private readonly Dictionary<string, Func<IReadOnlyList<string>>> polishPendingReaders = new();
    private readonly HashSet<string> polishTransientDirtySelections = new();
    private bool polishSwitching;
    private Window? polishProfileManager;
    private EventPreferenceEditor? polishEventEditor;
    public Control PolishSaveBar => polishSaveBar;
    public event Action? PolishDirtyChanged;
    public JObject PrimaryOverviewOptions => (JObject)PrimaryOptions(ResolveCurrentDocument()).DeepClone();
    public bool HasPolishUnsavedChanges => initialized && HasValidSelection() && (v2BuiltinMode ? buildId!=null&&dirtyBuilds.Contains(buildId) : dirty.Contains(Key)) || polishEventEditor?.HasPolishUnsavedChanges == true;
    public bool HasAnyPolishUnsavedChanges => dirty.Count!=0 || dirtyBuilds.Count!=0 || HasPolishUnsavedChanges;
    public bool PolishBusy => busy || polishEventEditor?.PolishSaving==true;

    private JObject? SavedVisualDocument()
    {
        if(v2BuiltinMode && modeId!=null && SavedBuild(buildId) is JObject saved)
        {
            // Mirror the existing load-time migration on a private copy for display.
            // Comparing the raw saved recipe with its migrated/compiled draft would
            // report unrelated default SS and phase-horizon fields as edits.
            var displayLibrary=new JObject { ["builds"]=new JArray { saved.DeepClone() } };
            UmaWorkflowLibraryModel.MigrateLegacySsSieveIntoAce(displayLibrary);
            return UmaWorkflowLibraryModel.CompileV2((JObject)displayLibrary["builds"]![0]!,modeId,builtinTemplates);
        }
        var sm=((isV2?savedLibrary["custom_modes"]:savedLibrary["modes"]) as JArray??new()).OfType<JObject>().FirstOrDefault(x=>(string?)x["id"]==modeId);
        var sp=(sm?["profiles"] as JArray??new()).OfType<JObject>().FirstOrDefault(x=>(string?)x["id"]==profileId);
        return sm!=null&&sp!=null?UmaWorkflowLibraryModel.Resolve(sm,sp):null;
    }

    private void InitializePolishSaveBar()
    {
        PacerPolishTheme.Bind(polishDirtyDot,Border.BackgroundProperty,PacerPolishTheme.Warn);
        PacerPolishTheme.Bind(polishSaveBar,Border.BackgroundProperty,PacerPolishTheme.Panel);
        PacerPolishTheme.Bind(polishSaveBar,Border.BorderBrushProperty,PacerPolishTheme.Warn);
        PacerPolishTheme.Bind(polishSaveDescription,TextBlock.ForegroundProperty,PacerPolishTheme.Warn);
        PacerPolishTheme.Bind(polishSaveFields,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
        polishSaveAs=ActionButton("WorkflowSaveAsFromUnifiedBar","另存为新配置…",OpenPolishSaveAsAsync);
        save.Margin=discardChanges.Margin=polishSaveAs.Margin=new Thickness(0);
        PacerPolishTheme.Primary(save);
        PacerPolishTheme.Secondary(discardChanges);
        PacerPolishTheme.Secondary(polishSaveAs);
        var summaryBox=new StackPanel { Spacing=3, VerticalAlignment=VerticalAlignment.Center, Children={polishSaveDescription,polishSaveFields} };
        var actionsBox=new WrapPanel { Orientation=Orientation.Horizontal, VerticalAlignment=VerticalAlignment.Center, HorizontalAlignment=HorizontalAlignment.Right };
        foreach(var b in new[]{discardChanges,polishSaveAs,save}) { b.Height=double.NaN;b.MinHeight=36;b.VerticalContentAlignment=VerticalAlignment.Center;b.Margin=new Thickness(0,0,6,0);actionsBox.Children.Add(b); }
        var grid=new Grid { ColumnDefinitions=new("*,Auto"), ColumnSpacing=10, RowSpacing=8 };
        grid.Children.Add(summaryBox);Grid.SetColumn(actionsBox,1);grid.Children.Add(actionsBox);
        bool? compact=null;
        grid.SizeChanged+=(_,_)=>{
            if(grid.Bounds.Width<=0)return;
            var narrow=grid.Bounds.Width<760;
            if(compact==narrow)return; compact=narrow;
            grid.ColumnDefinitions=new(narrow?"*":"*,Auto");grid.RowDefinitions=new(narrow?"Auto,Auto":"Auto");
            Grid.SetColumn(actionsBox,narrow?0:1);Grid.SetRow(actionsBox,narrow?1:0);
        };
        polishSaveBar.Child=grid;
    }

    public void BindPolishSharedEvents(EventPreferenceEditor editor)
    {
        polishEventEditor=editor;
        editor.SetPolishSharedSave(true);
        editor.PreferencesChanged+=RefreshPolishSaveBar;
        RefreshPolishSaveBar();
    }

    private static PolishChange DescribePolishPath(string path)
    {
        var p=path.ToLowerInvariant();
        if(p.Split('.').Contains("parent_selection"))return new("种马",0,false);
        if(p.Contains("event_preferences"))
        {
            if(p.Contains("target_skills"))return new("优先学习技能",4,false);
            if(p.Contains("ignored_skills"))return new("不学习的技能",4,false);
            var name=p.Contains("manual_choices")?"事件指定":p.Contains("acupuncture")?"庸医扎针":p.Contains("mei_unlock")||p.Contains("mei_gamble")||p.Contains("mei_threshold")?"黄帽解锁":p.Contains("with_priority")||p.Contains("with_target")?"同行角色":"事件自动取舍";
            return new(name,3,true);
        }
        if(p.Split('.').Contains("arc_policy"))return new("终盘自动选技",4,false);
        if(p.Contains("terminal_skills"))return new("结束前学完技能",4,false);
        if(p.Contains("custom_races")||p.Contains("race_calendar")||p.Contains("race_plan")||p.Contains("races")||
           p.Contains("race_style")||p.Split('.').Any(key=>key is "running_style" or "race_running_styles"))
            return new("赛程与跑法",5,false);
        if(p.Contains("early_skill_allowlist")||p.Contains("mid_skill")||p.Contains("skill_learning"))return new("中途学技能",4,false);
        if(p.Contains("failure_limit"))return new("最高训练失败率",2,false);
        if(p.Contains("max_actions"))return new("最多推进回合",2,false);
        if(p.Contains("continuation"))return new("多节点条件筛选",2,false);
        if(p.Contains("restart_after_training_failure")||p.Contains("training_failure_"))return new("训练失败重开",2,false);
        if(p.Contains("screening")||p.Contains("sieve"))return new("刷切筛选",2,false);
        if(p.Contains("graduation")||p.Contains("ace_cycle"))return new("达标与毕业",2,false);
        if(p.Contains("career_batch")||p.Contains("max_careers")||p.Contains("max_attempts")||p.Contains("target_graduates"))return new("育成局数",2,false);
        if(p.Contains("manual_handoff")||p.Contains("manual_pause"))return new("人工交接",2,false);
        if(p.Contains("race_retry")||p.Contains("retry")||p.Contains("alarm"))return new("失败重赛",2,false);
        if(p.Contains("budget")||p.Contains("carrot")||p.Contains("tp_"))return new("资源预算",2,false);
        if(p.Contains("inherit"))return new("种马",0,false);
        if(p.Contains("borrow"))return new("借卡",0,false);
        if(p.Contains("support")||p.Contains("deck"))return new("协助卡组",0,false);
        if(p.Contains("character")||p.Contains("trainee"))return new("育成角色",0,false);
        if(p.Contains("after_target_credit"))return new("达标后收益折算",1,false);
        if(p.Contains("target"))
        {
            foreach(var (k,n) in new[]{("speed","速度"),("stamina","耐力"),("power","力量"),("guts","毅力"),("wisdom","智力")})
                if(p.EndsWith("."+k,StringComparison.Ordinal))return new(n+"目标",1,false);
            return new("育成目标",1,false);
        }
        if(p.Contains("revision"))return new("策略版本",1,false);
        if(p.Contains("decision_preferences")||p.Contains("weights")||p.Contains("score")||p.Contains("larc_policy"))return new("策略权重",1,false);
        if(p.Contains("ai"))return new("AI 决策",1,false);
        if(p.Contains("run_graph"))return new("育成流程",2,false);
        if(p.EndsWith(".name",StringComparison.Ordinal)||p=="name")return new("配置名称",0,false);
        return new("其他设置",1,false);
    }

    private List<PolishChange> ReadPolishChanges()
    {
        var changes=new List<PolishChange>();
        var currentDirty=initialized&&HasValidSelection()&&(v2BuiltinMode?buildId!=null&&dirtyBuilds.Contains(buildId):dirty.Contains(Key));
        void Add(string path){var change=DescribePolishPath(path);if(!changes.Contains(change))changes.Add(change);}
        void Diff(JToken? before,JToken? after,string path)
        {
            if(JToken.DeepEquals(before,after))return;
            // The event form writes a complete normalized payload into the
            // existing configuration override. Count only its actual edited
            // form fields, not newly materialized default values.
            if(polishEventEditor?.PolishOwnsDraft==true &&
                (path.Equals("event_preferences",StringComparison.Ordinal)||path.EndsWith(".event_preferences",StringComparison.Ordinal)))return;
            if(before is JObject||after is JObject)
            {
                var l=before as JObject??new(); var r=after as JObject??new();
                var keys=l.Properties().Select(x=>x.Name).Concat(r.Properties().Select(x=>x.Name)).Distinct(StringComparer.Ordinal).ToArray();
                if(keys.Length==0)Add(path);
                else foreach(var k in keys)Diff(l[k],r[k],path.Length==0?k:path+"."+k);
            }
            else if(before is JArray la && after is JArray ra && la.Count==ra.Count && la.Count>0 && la.All(x=>x is JObject)&&ra.All(x=>x is JObject))
                for(var i=0;i<la.Count;i++)Diff(la[i],ra[i],path+"."+i);
            else Add(path);
        }
        if(currentDirty)
        {
            if(v2BuiltinMode)
            {
                Diff(SavedVisualDocument(),ResolveCurrentDocument(),"");
                if(buildId!=null&&buildNames.TryGetValue(buildId,out var n)&&!string.Equals(n.Trim(),((string?)SavedBuild()?["name"]??"").Trim(),StringComparison.Ordinal))Add("name");
            }
            else
            {
                Diff(SavedVisualDocument(),ResolveCurrentDocument(),"");
                if(profileNames.TryGetValue(Key,out var n)&&!string.Equals(n.Trim(),((string?)Profile()?["name"]??"").Trim(),StringComparison.Ordinal))Add("name");
            }
            // A TextBox can be edited without LostFocus/commit. Sample its
            // read-only pending fields so the badge and summary update immediately.
            foreach(var read in polishPendingReaders.Values.ToArray())
                foreach(var path in read())Add(path);
            if(changes.Count==0&&polishEventEditor?.HasPolishUnsavedChanges!=true)changes.Add(new("未提交输入",0,false));
        }
        if(polishEventEditor?.HasPolishUnsavedChanges==true)
        {
            var fields=polishEventEditor.PolishDirtyFields;
            foreach(var field in fields)Add("event_preferences."+field);
            if(fields.Count==0)Add("event_preferences");
        }
        return changes;
    }

    // One diff for the whole strip. Keep page identity independent of localized labels.
    internal int[] PolishConfigCounts()
    {
        var counts=new int[6];
        foreach(var change in ReadPolishChanges())counts[change.Section]++;
        return counts;
    }

    public int PolishChangesInSection(int section)=>ReadPolishChanges().Count(x=>x.Section==section);

    public (int Events,int Skills,int Races) PolishChangesInRacesEventsSubTabs()
    {
        var counts=PolishConfigCounts();
        return (counts[3],counts[4],counts[5]);
    }

    private void RefreshPolishSaveBar()
    {
        var changes=ReadPolishChanges();
        var has=changes.Count>0;
        polishDirtyDot.IsVisible=has;
        polishSaveBar.IsVisible=has;
        var configCount=changes.Count(x=>!x.Shared);
        var sharedCount=changes.Count-configCount;
        var displayName=SelectedConfigurationLabel;
        polishSaveDescription.Text=configCount==0?$"共享事件设置有 {sharedCount} 处未保存修改"
            :$"{displayName} 有 {changes.Count} 处未保存修改"+(sharedCount>0?$"（含共享事件设置 {sharedCount} 处）":"");
        polishSaveFields.Text=string.Join("、",changes.Select(x=>x.Shared?"共享·"+x.Label:x.Label));
        ToolTip.SetTip(polishSaveDescription,polishSaveDescription.Text);
        ToolTip.SetTip(polishSaveFields,polishSaveFields.Text);
        if(polishSaveAs!=null)polishSaveAs.IsEnabled=!PolishBusy&&configCount>0;
        save.IsEnabled=!PolishBusy&&has;
        discardChanges.IsVisible=has;discardChanges.IsEnabled=!PolishBusy;
        PolishDirtyChanged?.Invoke();
    }

    public async Task SaveFromPolishBarAsync()
    {
        if(PolishBusy||!HasPolishUnsavedChanges)return;
        if(polishEventEditor?.HasPolishUnsavedChanges==true)
        {
            // Keep the original explicit event-save behavior: validation, global
            // portable fallback and existing profile SaveAsync callback.
            await polishEventEditor.SaveFromPolishBarAsync();
        }
        else await SaveAsync();
        RefreshPolishSaveBar();
    }

    private async Task OpenPolishSaveAsAsync()
    {
        if(PolishBusy||TopLevel.GetTopLevel(SelectorBar) is not Window owner)return;
        var prompt=new Window {Title="另存为新配置",Width=460,SizeToContent=SizeToContent.Height,MinHeight=180,CanResize=false,WindowStartupLocation=WindowStartupLocation.CenterOwner};
        PacerPolishTheme.Install(prompt);
        PacerPolishTheme.Bind(prompt,TemplatedControl.BackgroundProperty,PacerPolishTheme.Bg);
        PacerPolishTheme.Bind(prompt,TemplatedControl.ForegroundProperty,PacerPolishTheme.Text);
        var name=new TextBox {Name="PolishSaveAsName",Watermark="留空自动生成副本名",Text=saveAsName.Text};
        var purify=new CheckBox {Content=saveAsPurify.Content,IsChecked=saveAsPurify.IsChecked};
        var note=PacerPolishTheme.TextBlock("使用当前编辑内容建立独立配置，原配置保持不变。",13,PacerPolishTheme.Sub);note.TextWrapping=TextWrapping.Wrap;
        var accept=new Button {Content="另存为"};PacerPolishTheme.Primary(accept);
        var cancel=new Button {Content="取消"};PacerPolishTheme.Secondary(cancel);
        accept.Click+=(_,_)=>prompt.Close(true);cancel.Click+=(_,_)=>prompt.Close(false);
        prompt.Content=new StackPanel {Spacing=10,Margin=new Thickness(20),Children={note,name,purify,new StackPanel {Orientation=Orientation.Horizontal,HorizontalAlignment=HorizontalAlignment.Right,Spacing=8,Children={cancel,accept}}}};
        if(await prompt.ShowDialog<bool>(owner))
        {
            saveAsName.Text=name.Text;saveAsPurify.IsChecked=purify.IsChecked;saveAsPurifyTouched=true;
            await SaveAsAsync();RefreshPolishSaveBar();
        }
    }

    public void DiscardPolishChanges()
    {
        if(PolishBusy)return;
        DiscardDraft();
        polishEventEditor?.ReloadFromBoundProfile();
        RefreshPolishSaveBar();
    }

    private void DiscardAllPolishChanges()
    {
        if(PolishBusy)return;
        buildDrafts.Clear();buildNames.Clear();dirtyBuilds.Clear();purityUndoBuilds.Clear();
        polishTransientDirtySelections.Clear();
        drafts.Clear();profileNames.Clear();dirty.Clear();purityUndo.Clear();
        library=(JObject)savedLibrary.DeepClone();
        LoadSelection();
        polishEventEditor?.ReloadFromBoundProfile();
        RefreshPolishSaveBar();
    }

    private async Task<string?> PromptPolishChanges(Window owner,bool closing)
    {
        var prompt=new Window {Title=closing?"关闭前保存修改":"切换前保存修改",Width=490,SizeToContent=SizeToContent.Height,MinHeight=180,CanResize=false,WindowStartupLocation=WindowStartupLocation.CenterOwner};
        PacerPolishTheme.Install(prompt);
        PacerPolishTheme.Bind(prompt,TemplatedControl.BackgroundProperty,PacerPolishTheme.Bg);
        PacerPolishTheme.Bind(prompt,TemplatedControl.ForegroundProperty,PacerPolishTheme.Text);
        var title=PacerPolishTheme.TextBlock(closing?"还有未保存修改":"当前配置尚未保存",18);title.FontWeight=FontWeight.SemiBold;
        var info=PacerPolishTheme.TextBlock(HasPolishUnsavedChanges?polishSaveDescription.Text+"："+polishSaveFields.Text:"其他配置还有未保存草稿。",15);info.TextWrapping=TextWrapping.Wrap;
        var details=PacerPolishTheme.TextBlock(closing?"放弃修改会还原尚未保存的草稿；不会影响已保存配置。":"可先保存当前修改、放弃它们，或取消切换以继续编辑。",13,PacerPolishTheme.Sub);details.TextWrapping=TextWrapping.Wrap;
        var saveBtn=new Button { Content="保存" ,IsEnabled=HasPolishUnsavedChanges};PacerPolishTheme.Primary(saveBtn);
        var discardBtn=new Button {Content="放弃修改"};PacerPolishTheme.Secondary(discardBtn);
        var cancelBtn=new Button {Content="取消"};PacerPolishTheme.Secondary(cancelBtn);
        saveBtn.Click+=(_,_)=>prompt.Close("save");discardBtn.Click+=(_,_)=>prompt.Close("discard");cancelBtn.Click+=(_,_)=>prompt.Close("cancel");
        prompt.Content=new StackPanel {Margin=new Thickness(20),Spacing=12,Children={title,info,details,new StackPanel{Orientation=Orientation.Horizontal,HorizontalAlignment=HorizontalAlignment.Right,Spacing=8,Children={cancelBtn,discardBtn,saveBtn}}}};
        return await prompt.ShowDialog<string?>(owner);
    }

    private async Task<bool> ConfirmSelectionChangeAsync()
    {
        if(polishSwitching||PolishBusy)return false;
        polishSwitching=true;
        try
        {
            // Revert the picker pending value while awaiting an explicit choice.
            RefreshPickers();
            if(HasPolishUnsavedChanges)
            {
                var owner=polishProfileManager??TopLevel.GetTopLevel(SelectorBar) as Window;
                if(owner==null)return false;
                modes.IsEnabled=profiles.IsEnabled=false;
                var answer=await PromptPolishChanges(owner,false);
                if(answer=="save") {await SaveFromPolishBarAsync();if(HasPolishUnsavedChanges)return false;}
                else if(answer=="discard")DiscardPolishChanges();
                else return false;
            }
            if(!CommitOrdinary())return false;
            CaptureEditor();return true;
        }
        catch(Exception ex){status.Text=ex.Message;return false;}
        finally {polishSwitching=false;modes.IsEnabled=profiles.IsEnabled=!busy;}
    }

    public async Task<bool> ConfirmPolishCloseAsync(Window owner)
    {
        if(PolishBusy)return false;
        if(!HasAnyPolishUnsavedChanges)return true;
        var answer=await PromptPolishChanges(owner,true);
        if(answer=="discard") {DiscardAllPolishChanges();return !HasAnyPolishUnsavedChanges;}
        if(answer!="save")return false;
        try
        {
            await SaveFromPolishBarAsync();
            if(!HasAnyPolishUnsavedChanges)return true;
            status.Text="还有其他未保存草稿，请切换到相应配置保存，或明确放弃修改。";
        }
        catch(Exception ex){status.Text=ex.Message;}
        return false;
    }
}
