using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using SukiUI.Controls;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWorkflowLibraryView
{
    private Control ConfigurationPanel(string? section)
    {
        var capturedIsV2=v2BuiltinMode;
        var capturedBuildId=buildId;
        var capturedModeId=modeId;
        var key=Key;
        var sectionKey=section??"ordinary";
        if(section is not (null or "deck" or "strategy_targets" or "uaf_tuning" or "cycle")) {
            var initial=ResolveCurrentDocument();var previous=(JObject)initial.DeepClone();
            string? singleStepId=null;
            string? singleEditedKind=null;
            if(capturedIsV2&&capturedModeId=="cut_then_career") {
                singleStepId=section is "custom_races" or "mid_skills"?"grow":"screen";
                singleEditedKind=section is "custom_races" or "mid_skills"?"career":"cut";
            }
            var settings=new UmaWorkflowRunConfigurationEditor(initial,value=> {
                if(capturedIsV2&&capturedBuildId!=null&&capturedModeId!=null) {
                    var draftBuild=EnsureBuildDraft(capturedBuildId);
                    var latestV2=UmaWorkflowLibraryModel.CompileV2(draftBuild,capturedModeId,builtinTemplates);
                    PatchOrdinaryOptions(latestV2,previous,value);
                    previous=(JObject)value.DeepClone();
                    UmaWorkflowLibraryModel.CaptureV2(draftBuild,capturedModeId,latestV2,singleEditedKind);
                    var recompiled=UmaWorkflowLibraryModel.CompileV2(draftBuild,capturedModeId,builtinTemplates);
                    if(capturedBuildId==buildId&&capturedModeId==modeId){editor.LoadDocument(recompiled);MarkDirty();}
                    return;
                }
                var latest=key==Key?ReadSelectedDocument():drafts.TryGetValue(key,out var stored)?(JObject)stored.DeepClone():(JObject)initial.DeepClone();
                PatchOrdinaryOptions(latest,previous,value);previous=(JObject)value.DeepClone();
                drafts[key]=latest;
                if(key==Key){editor.LoadDocument(latest);MarkDirty();}
            },request,section,singleStepId,visualBaseline:SavedVisualDocument());
            settings.SkillLearningRequested+=RequestSkillLearning;
            settings.RaceScheduleRequested+=RequestRaceSchedule;
            settings.PendingChanged+=()=>{if((capturedIsV2?capturedBuildId==buildId&&capturedModeId==modeId:key==Key))MarkDirty(fromPendingInput:true);};
            HookRunEditorEvents(settings);
            activeSectionCommits[sectionKey]=()=>settings.TryCommitPending();
            polishPendingReaders[sectionKey]=()=>settings.ReadPolishPendingFields();
            return settings;
        }
        var current=ResolveCurrentDocument();
        var nodes=(current.Obj("run_graph").Arr("nodes")??new()).OfType<JObject>()
            .Where(n=>(string?)n["kind"] is "career" or "cut")
            .GroupBy(n=>((string?)n["policy"]??"default")+"/"+(string?)n["kind"]).Select(g=>g.First()).ToArray();
        if(nodes.Length==0)return Note("此模式没有培养步骤；可在高级工具 → 流程编排中查看。");
        var unifySteps=capturedIsV2&&!HasLegacyGrowOverrides();
        if(unifySteps&&nodes.Length>1)
            nodes=new[]{nodes.FirstOrDefault(n=>(string?)n["kind"]=="cut")??nodes[0]};
        var choices=nodes.Select(n=>new LibraryChoice((string)n["id"]!,
            ((string?)n["kind"]=="cut"?"前期培养":"养完阶段")+" · "+((string?)n["label"]??(string)n["id"]!))).ToArray();
        var remembered=ordinarySelections.TryGetValue(key,out var rememberedId)?rememberedId:null;
        var selected=choices.FirstOrDefault(c=>c.Id==remembered)??choices[0];
        var picker=new ComboBox{Name="WorkflowOrdinaryStep_"+sectionKey,ItemsSource=choices,SelectedItem=selected,MinWidth=280,Height=34};
        var host=new ContentControl{HorizontalContentAlignment=HorizontalAlignment.Stretch};
        var body=new StackPanel{Spacing=10};if(!unifySteps&&choices.Length>1)body.Children.Add(Field("当前编辑步骤",picker));body.Children.Add(host);
        var cached=new Dictionary<string,UmaWorkflowRunConfigurationEditor>();
        void Open(LibraryChoice choice) {
            ordinarySelections[key]=choice.Id;
            if(!cached.TryGetValue(choice.Id,out var settings)) {
                var snapshot=ResolveCurrentDocument();var node=nodes.Single(n=>(string?)n["id"]==choice.Id);
                var policyId=(string?)node["policy"]??"default";var kind=(string)node["kind"]!;
                var optionKey=kind=="cut"?"cut_options":"career_options";
                var previous=snapshot.Obj("policies").Obj(policyId).Obj(optionKey) is JObject priorOptions?(JObject)priorOptions.DeepClone():new JObject();
                JObject? FindStep(JObject value)=>value.Obj("run_graph").Arr("nodes")?.OfType<JObject>()
                    .FirstOrDefault(n=>(string?)n["id"]==choice.Id);
                var previousSieve=FindStep(snapshot)?["ss_sieve"]?.DeepClone() as JObject;
                var previousAce=FindStep(snapshot)?["ace_cycle"]?.DeepClone() as JObject;
                var previousScreening=FindStep(snapshot)?["screening"]?.DeepClone() as JObject;
                var hasPreviousCheckAt=FindStep(snapshot)?.Property("check_at")!=null;
                var previousCheckAt=FindStep(snapshot)?["check_at"]?.DeepClone();
                var previousCycleBudget=snapshot.Obj("policies").Obj(policyId).Obj("cut_options").Val("cut")?.DeepClone() as JObject??new JObject();
                var downstreamCareer=kind=="cut"?snapshot.Obj("run_graph").Arr("nodes")?.OfType<JObject>().FirstOrDefault(n=>(string?)n["kind"]=="career"):null;
                var careerPid=(string?)downstreamCareer?["policy"]??"default";
                var previousHandoff=downstreamCareer!=null?snapshot.Obj("policies").Obj(careerPid).Obj("career_options").Obj("manual_handoff")?.DeepClone() as JObject:null;
                var hasPreviousPauseDates=downstreamCareer!=null&&snapshot.Obj("policies").Obj(careerPid).Obj("career_options")?.Property("manual_pause_dates")!=null;
                var previousPauseDates=downstreamCareer!=null?snapshot.Obj("policies").Obj(careerPid).Obj("career_options").Val("manual_pause_dates")?.DeepClone():null;
                settings=new UmaWorkflowRunConfigurationEditor(snapshot,value=> {
                    var nextToken=value.Obj("policies").Obj(policyId)?[optionKey];var next=nextToken as JObject??new JObject();
                    var latest=capturedIsV2&&capturedBuildId!=null&&capturedModeId!=null
                        ?UmaWorkflowLibraryModel.CompileV2(EnsureBuildDraft(capturedBuildId),capturedModeId,builtinTemplates)
                        :key==Key?ReadSelectedDocument():drafts.TryGetValue(key,out var storedDraft)?(JObject)storedDraft.DeepClone():(JObject)snapshot.DeepClone();
                    var policies=OrdinaryObject(latest,"policies");
                    var policy=OrdinaryObject(policies,policyId);
                    var target=policy[optionKey] as JObject??new JObject();PatchOrdinaryOptions(target,previous,next);
                    if(target.Count==0&&nextToken is not JObject){if(nextToken==null)policy.Remove(optionKey);else policy[optionKey]=nextToken.DeepClone();}
                    else if(!ReferenceEquals(policy[optionKey],target))policy[optionKey]=target;
                    if(downstreamCareer!=null) {
                        var nextHandoff=value.Obj("policies").Obj(careerPid).Obj("career_options").Obj("manual_handoff");
                        if(!JToken.DeepEquals(previousHandoff,nextHandoff)) {
                            var targetCareerOpts=OrdinaryObject(OrdinaryObject(policies,careerPid),"career_options");
                            if(nextHandoff==null)targetCareerOpts.Remove("manual_handoff");
                            else targetCareerOpts["manual_handoff"]=nextHandoff.DeepClone();
                            previousHandoff=nextHandoff?.DeepClone() as JObject;
                        }
                        var nextPauseProp=value.Obj("policies").Obj(careerPid).Obj("career_options")?.Property("manual_pause_dates");
                        if(hasPreviousPauseDates!=(nextPauseProp!=null)||!JToken.DeepEquals(previousPauseDates,nextPauseProp?.Value)) {
                            var targetCareerOpts=OrdinaryObject(OrdinaryObject(policies,careerPid),"career_options");
                            if(nextPauseProp==null)targetCareerOpts.Remove("manual_pause_dates");
                            else targetCareerOpts["manual_pause_dates"]=nextPauseProp.Value.DeepClone();
                            hasPreviousPauseDates=nextPauseProp!=null;
                            previousPauseDates=nextPauseProp?.Value.DeepClone();
                        }
                    }
                    var nextStepNode=FindStep(value);
                    var nextScreening=nextStepNode?["screening"] as JObject;
                    if((previousScreening!=null||nextScreening!=null)&&!JToken.DeepEquals(previousScreening,nextScreening)&&FindStep(latest) is JObject targetScreenNode) {
                        if(nextScreening==null)targetScreenNode.Remove("screening");
                        else if(previousScreening!=null&&targetScreenNode["screening"] is JObject targetScreening)
                            PatchOrdinaryOptions(targetScreening,previousScreening,nextScreening);
                        else targetScreenNode["screening"]=nextScreening.DeepClone();
                        previousScreening=nextScreening?.DeepClone() as JObject;
                    }
                    var nextCheckProp=nextStepNode?.Property("check_at");
                    if((hasPreviousCheckAt!=(nextCheckProp!=null)||!JToken.DeepEquals(previousCheckAt,nextCheckProp?.Value))&&FindStep(latest) is JObject targetCheckNode) {
                        if(nextCheckProp==null)targetCheckNode.Remove("check_at");
                        else targetCheckNode["check_at"]=nextCheckProp.Value.DeepClone();
                        hasPreviousCheckAt=nextCheckProp!=null;
                        previousCheckAt=nextCheckProp?.Value.DeepClone();
                    }
                    var hasCycleBudget=false;
                    if(previousSieve!=null&&FindStep(value)?["ss_sieve"] is JObject nextSieve
                        && FindStep(latest)?["ss_sieve"] is JObject targetSieve) {
                        PatchOrdinaryOptions(targetSieve,previousSieve,nextSieve);
                        previousSieve=(JObject)nextSieve.DeepClone();
                        hasCycleBudget=true;
                    }
                    if(previousAce!=null&&FindStep(value)?["ace_cycle"] is JObject nextAce
                        && FindStep(latest)?["ace_cycle"] is JObject targetAce) {
                        PatchOrdinaryOptions(targetAce,previousAce,nextAce);
                        previousAce=(JObject)nextAce.DeepClone();
                        hasCycleBudget=true;
                    }
                    if(hasCycleBudget) {
                        var nextBudget=value.Obj("policies").Obj(policyId).Obj("cut_options").Obj("cut")??new JObject();
                        if(!JToken.DeepEquals(previousCycleBudget,nextBudget))
                            PatchOrdinaryOptions(OrdinaryObject(OrdinaryObject(policy,"cut_options"),"cut"),previousCycleBudget,nextBudget);
                        previousCycleBudget=(JObject)nextBudget.DeepClone();
                    }
                    previous=(JObject)next.DeepClone();
                    if(capturedIsV2&&capturedBuildId!=null&&capturedModeId!=null) {
                        var draftBuild=EnsureBuildDraft(capturedBuildId);
                        UmaWorkflowLibraryModel.CaptureV2(draftBuild,capturedModeId,latest,kind);
                        var recompiled=UmaWorkflowLibraryModel.CompileV2(draftBuild,capturedModeId,builtinTemplates);
                        if(capturedBuildId==buildId&&capturedModeId==modeId){editor.LoadDocument(recompiled);MarkDirty();}
                    } else {
                        drafts[key]=latest;
                        if(key==Key){editor.LoadDocument(latest);MarkDirty();}
                    }
                },request,section,choice.Id,newPolicyDefaultsByMode?[kind] as JObject,
                onOpenPurityDrawer:RequestPurityDrawer,
                onPurifyCurrent:()=>PurifyCurrentDraft(PurityLayer.All,recordUndo:true),
                readPurity:()=>EvaluateCurrentPurity(),
                extraCycleControl:section=="cycle"?careerBatchSection:null,
                postCutContinueCareer:capturedModeId=="cut_then_career",visualBaseline:SavedVisualDocument());
                settings.SkillLearningRequested+=RequestSkillLearning;
                settings.RaceScheduleRequested+=RequestRaceSchedule;
                settings.AdvancedWeightsRequested+=()=>{
                    if(!CommitOrdinary())return;
                    CaptureEditor();
                    strategySelections[Key]=choice.Id;
                    if(customWeightsPage)OpenStrategy(commitPending:false);
                    if(CustomWeightsRequested!=null)CustomWeightsRequested.Invoke();
                    else OpenStrategy(commitPending:false);
                };
                settings.DeckEventsRequested+=()=>{
                    if(!CommitOrdinary())return;
                    CaptureEditor();
                    DeckEventsRequested?.Invoke();
                };
                settings.CutPostActionChanged+=continueCareer=> {
                    if(!capturedIsV2||capturedBuildId==null)return;
                    var fromMode=modeId;
                    var toMode=continueCareer?"cut_then_career":"cut_preserve";
                    if(string.Equals(fromMode,toMode,StringComparison.Ordinal))return;
                    CommitOrdinary();
                    CaptureEditor();
                    var draftBuild=EnsureBuildDraft(capturedBuildId);
                    if(fromMode is "cut_preserve" or "cut_then_career")
                        UmaWorkflowLibraryModel.SyncCutSettingsBetweenModes(draftBuild,fromMode,toMode);
                    draftBuild["purpose_id"]=toMode;
                    if(fromMode!=null)draftBuild.Obj("mode_settings")?.Remove(fromMode);
                    modeId=toMode;
                    library["selected_mode_id"]=toMode;
                    LoadSelection();
                    MarkDirty();
                };
                HookRunEditorEvents(settings);
                settings.PendingChanged+=()=>{if((capturedIsV2?capturedBuildId==buildId&&capturedModeId==modeId:key==Key))MarkDirty(fromPendingInput:true);};cached.Add(choice.Id,settings);
            }
            host.Content=settings;
        }
        picker.SelectionChanged+=(_,_)=>{if(picker.SelectedItem is LibraryChoice choice)Open(choice);};
        Open(selected);
        bool CommitThisSection() {
            foreach(var pair in cached)if(!pair.Value.TryCommitPending()) {
                picker.SelectedItem=choices.Single(c=>c.Id==pair.Key);host.Content=pair.Value;return false;
            }
            return true;
        }
        if(section==null)commitOrdinary=CommitThisSection;
        activeSectionCommits[sectionKey]=CommitThisSection;
        polishPendingReaders[sectionKey]=()=>cached.Values.SelectMany(x=>x.ReadPolishPendingFields()).Distinct(StringComparer.Ordinal).ToArray();
        return body;
    }
    private void RequestSkillLearning()
    {
        if(!CommitOrdinary())return;
        CaptureEditor();SkillLearningRequested?.Invoke();
    }
    private void RequestRaceSchedule()
    {
        if(!CommitOrdinary())return;
        CaptureEditor();RaceScheduleRequested?.Invoke();
    }
    private static void PatchOrdinaryOptions(JObject target,JObject previous,JObject next)
    {
        foreach(var property in previous.Properties().Where(p=>next.Property(p.Name)==null).ToArray())
        {
            if(property.Name=="arc_policy" && target[property.Name] is JObject live && property.Value is JObject old){
                // Reverting a course edit must leave any rules added by the skills page.
                foreach(var prior in old.Properties())
                    if(JToken.DeepEquals(live[prior.Name],prior.Value))live.Remove(prior.Name);
                if(live.HasValues)continue;
            }
            target.Remove(property.Name);
        }
        foreach(var property in next.Properties()) {
            var before=previous[property.Name];if(JToken.DeepEquals(before,property.Value))continue;
            if(property.Name=="arc_policy" && property.Value is JObject policy && target[property.Name] is JObject latest)
                PatchOrdinaryOptions(latest,before as JObject??new JObject(),policy);
            else if(property.Name!="factor_plan" && before is JObject prior&&property.Value is JObject value&&target[property.Name] is JObject original)PatchOrdinaryOptions(original,prior,value);
            else target[property.Name]=property.Value.DeepClone();
        }
        if((bool?)target["terminal_skills"]==false && target["factor_plan"] is JObject inactive)
            FactorPlanPicker.ClearSpend(inactive);
    }
    private static JObject OrdinaryObject(JObject parent,string key)
    {
        if(parent[key] is JObject value)return value;
        var created=new JObject();parent[key]=created;return created;
    }
    // A configuration host rebuilds its controls on reattach. Flush pending
    // inputs of the outgoing tab to the existing draft, never to disk.
    internal bool CommitConfigPage(int index)
    {
        var section=index switch
        {
            0=>"deck",1=>"strategy_targets",2=>"cycle",4=>"mid_skills",5=>"custom_races",_=>null
        };
        if(section==null || !activeSectionCommits.TryGetValue(section,out var commit)
            || !polishPendingReaders.TryGetValue(section,out var read) || read().Count==0)return true;
        try { return commit(); }
        catch(Exception error) { ToastRequested?.Invoke(error.Message,false,"warn");return false; }
    }
    private bool CommitOrdinary()
    {
        if(committingOrdinary)return true;
        committingOrdinary=true;
        try {
            if(careerBatchSection.IsVisible&&careerBatchField.IsVisible) {
                if(!TryReadCareerBatchCount(out var count)) {
                    var limits=careerBatchLimits!.Value;
                    status.Text=$"连续育成局数请填 {limits.Minimum}～{limits.Maximum} 的整数。";
                    return false;
                }
                ApplyCareerBatchCount(count);
            }
            if(commitOrdinary!=null&&!commitOrdinary())return false;
            foreach(var commit in activeSectionCommits.Values.ToArray())
                if(!commit())return false;
            return true;
        }
        catch(Exception error){status.Text=error.Message;ToastRequested?.Invoke(error.Message,false,"warn");return false;}
        finally{committingOrdinary=false;}
    }

    private static bool CanRepeatCareer(JObject document)
    {
        if(document["run_graph"] is not JObject graph||graph["nodes"] is not JArray {Count:3} nodes
            ||graph["edges"] is not JArray {Count:2} edges)return false;
        if((string?)document["template_id"] is "ss_sieve_cycle" or "ace_career_cycle"
            ||nodes.OfType<JObject>().Any(node=>node.Property("ss_sieve")!=null||node.Property("ace_cycle")!=null))return false;
        string? Id(string kind)=>(string?)nodes.OfType<JObject>().FirstOrDefault(row=>(string?)row["kind"]==kind)?["id"];
        var entry=Id("entry");var career=Id("career");var finish=Id("finish");
        bool HasEdge(string from,string to,string outcome)=>edges.OfType<JObject>().Any(edge=>
            (string?)edge["from"]==from&&(string?)edge["to"]==to&&(string?)edge["outcome"]==outcome);
        return entry!=null&&career!=null&&finish!=null&&(string?)graph["entry"]==entry
            &&HasEdge(entry,career,"next")&&HasEdge(career,finish,"completed");
    }
    private static int CareerCount(JObject document)=>(int?)document.Obj("career_batch").Val("max_careers")??1;
    private bool TryReadCareerBatchCount(out int count)
    {
        count=1;
        if(careerBatchLimits is not { } limits||careerBatchCount.Value is not decimal value
            ||value!=decimal.Truncate(value)||value<limits.Minimum||value>limits.Maximum)return false;
        count=(int)value;return true;
    }
    private void ApplyCareerBatchCount(int count)
    {
        var draft=ReadSelectedDocument();
        if(CareerCount(draft)==count)return;
        OrdinaryObject(draft,"career_batch")["max_careers"]=count;
        if(v2BuiltinMode&&buildId!=null&&modeId!=null) {
            var db=EnsureBuildDraft(buildId);
            UmaWorkflowLibraryModel.CaptureV2(db,modeId,draft);
            editor.LoadDocument(UmaWorkflowLibraryModel.CompileV2(db,modeId,builtinTemplates));
            MarkDirty();
            return;
        }
        drafts[Key]=draft;editor.LoadDocument(draft);MarkDirty();
    }
    public Control CreateConfigurationPage(string section)
    {
        var host=new ContentControl{HorizontalContentAlignment=HorizontalAlignment.Stretch};
        settingsPages.Add((host,section));
        host.Loaded += async (_, _) =>
        {
            RefreshSettingsPage(host, section);
            if (!initialized && !busy && (DateTime.UtcNow - lastInitAttemptUtc).TotalSeconds >= 3)
                await InitializeAsync();
        };
        return host;
    }
    // The overview links to the single ordinary editor on the configuration page.
    public Control CreateOverviewSettings()
    {
        if(overviewSettings!=null)return overviewSettings;
        overviewSettings=new ContentControl{Name="WorkflowOverviewCommonSettings",HorizontalContentAlignment=HorizontalAlignment.Stretch};
        RefreshOverviewSettings();return overviewSettings;
    }
    public void RefreshOverviewSettings()
    {
        if(overviewSettings==null||overviewSettings.Content!=null)return;
        overviewSettings.Content=new StackPanel{Spacing=6,Children={
            Note("角色、配卡、育成局数和人工交接集中在育成配置。"),
            ActionButton("WorkflowOpenConfigurationFromOverview","打开育成配置",OpenConfiguration)}};
    }
    private void RefreshConfigurationEditor()
    {
        if(!initialized||!HasValidSelection())return;
        commitOrdinary=null;
        RefreshCareerBatch(ResolveCurrentDocument());
        // The hosted center has its own pages. Never instantiate the hidden
        // all-in-one editor and register a second set of pending writers.
        if(hostedMode && !ConfigurationPage.IsLoaded){
            configurationEditor.Content=null;
            activeSectionCommits.Remove("ordinary");
            polishPendingReaders.Remove("ordinary");
            return;
        }
        configurationEditor.Content=ConfigurationPanel(null);
    }
    private void RefreshCareerBatch(JObject draft)
    {
        var previous=loading;loading=true;
        try {
            var supported=CanRepeatCareer(draft);
            careerBatchSection.IsVisible=careerBatchLimits!=null&&(supported||CareerCount(draft)>1);
            careerBatchField.IsVisible=supported;
            resetCareerBatch.IsVisible=!supported;
            careerBatchHint.Text=supported?"包含当前局。连续育成请在「马娘与卡组」指定马娘。"
                :"当前流程只支持单局。恢复单局后可以继续保存流程。";
            ToolTip.SetTip(careerBatchField,careerBatchHint.Text+" 此模式下后续各局沿用当前勾选配置的基本设置。");
            ToolTip.SetTip(resetCareerBatch,careerBatchHint.Text);
            if(careerBatchSection.IsVisible&&supported&&careerBatchLimits is { } limits) {
                careerBatchCount.Minimum=limits.Minimum;careerBatchCount.Maximum=limits.Maximum;
                careerBatchCount.Value=CareerCount(draft);
            }
        }finally{loading=previous;}
    }
    private void OpenConfiguration()
    {
        if(ConfigurationRequested!=null)ConfigurationRequested.Invoke();
        else if(OrdinarySettingsRequested!=null)OrdinarySettingsRequested.Invoke();
        else ShowPage("equipment");
    }
    public void ShowOrdinarySettings() => OpenConfiguration();
    private void RefreshSettingsPage(ContentControl host,string section)
    {
        // A detached tab will read the latest document on Loaded. Do not parse
        // its catalogs, create controls or commit values from the previous plan.
        if(hostedMode&&!host.IsLoaded){
            activeSectionCommits.Remove(section);
            polishPendingReaders.Remove(section);
            host.Content=null;
            return;
        }
        if(!initialized)
        {
            if (!busy && !string.IsNullOrWhiteSpace(lastInitError))
            {
                var retryBtn = new Button
                {
                    Name = "WorkflowRetryInitialize_" + section,
                    Content = "↻ 重新读取配置",
                    HorizontalAlignment = HorizontalAlignment.Left
                };
                retryBtn.Click += async (_, _) => { autoRetryCount = 0; await InitializeAsync(); };
                host.Content = new StackPanel
                {
                    Spacing = 8,
                    Children = { Note("当前运行配置尚未读取完成：" + lastInitError), retryBtn }
                };
                return;
            }
            host.Content=Note("正在读取当前运行配置…");
            return;
        }
        var prevSuppress=suppressDirty;suppressDirty=true;
        try {
            if(section=="uaf_tuning") {
                if(!IsUaf || !HasValidSelection()) {
                    activeSectionCommits.Remove(section);
                    polishPendingReaders.Remove(section);
                    host.Content=Note("请先选择 UAF 方案。");
                    return;
                }
                var planName=PacerPolishTheme.TextBlock(SelectedConfigurationLabel,18);
                planName.FontWeight=FontWeight.SemiBold;
                planName.Name="UafTuningPlanName";
                planName.TextWrapping=TextWrapping.Wrap;
                host.Content=new StackPanel{Spacing=8,Children={planName,ConfigurationPanel(section)}};
                return;
            }
            if(section is "deck" or "strategy_targets" or "cycle" or "custom_races" or "mid_skills") {
                host.Content=ConfigurationPanel(section);
                return;
            }
            var body=new StackPanel{Spacing=12};body.Children.Add(Note((v2BuiltinMode?"当前培养方案：":"当前配置：")+SelectedConfigurationLabel+"；修改后由上方保存，新一轮生效。"));
            body.Children.Add(ConfigurationPanel(section));host.Content=body;
        }
        finally{suppressDirty=prevSuppress;}
    }
}
