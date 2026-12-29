using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWorkflowLibraryView
{
    public (string ModeProfile, string EquipmentBatch, PurityState State, string PuritySummary, string TargetsText) ReadOverviewSummary()
    {
        if (!initialized && !string.IsNullOrWhiteSpace(lastInitError))
            return ("配置暂未就绪", "请点击顶栏「↻ 重试读取」或稍候自动恢复", PurityState.Unknown, "⚠ 配置待读取", "—");
        var doc=ResolveCurrentDocument();
        var node=doc.Obj("run_graph").Arr("nodes")?.OfType<JObject>().FirstOrDefault(row=>(string?)row["kind"] is "career" or "cut");
        var policy=doc.Obj("policies").Obj(node.Str("policy")??"default");
        var cut=(string?)node?["kind"]=="cut";
        var optObj=policy.Obj(cut?"cut_options":"career_options");
        var settings=(cut?optObj?["cut"]:optObj?["setup"]) as JObject;
        var eq=EquipmentText(settings);
        if(cut&&settings?["max_attempts"] is JValue attempts)eq+=$" · 最多 {attempts} 局";
        else if(careerBatchLimits!=null&&CanRepeatCareer(doc))eq+=$" · 连续 {CareerCount(doc)} 局";
        var reports=EvaluateCurrentPurity(doc);
        var (state,badgeText,_)=PacerPurity.SummarizeDocument(reports);
        if(IsUaf)return ($"{ScenarioName} · {SelectedModeLabel} · {SelectedConfigurationLabel}",eq,state,
            UafRunOptions.StrategyTitle(modeId==ParentPlan,optObj),UafRunOptions.GoalLine(optObj??new JObject(),modeId==ParentPlan));
        var tObj=optObj?["targets"] as JObject;
        int T(string k,int def)=>(int?)tObj?[k]??def;
        var targetsStr=$"{T("speed",1550)} / {T("stamina",1200)} / {T("power",1200)} / {T("guts",1000)} / {T("wisdom",1200)}";
        return ($"{ScenarioName} · {SelectedModeLabel} · {SelectedConfigurationLabel}", eq, state, badgeText, targetsStr);
    }
    private void UpdateSummary()
    {
        var doc=ResolveCurrentDocument();
        var node=doc.Obj("run_graph").Arr("nodes")?.OfType<JObject>()
            .FirstOrDefault(row=>(string?)row["kind"] is "career" or "cut");
        var policy=doc.Obj("policies").Obj(node.Str("policy")??"default");
        var cut=(string?)node?["kind"]=="cut";
        var optObj=policy.Obj(cut?"cut_options":"career_options");
        var settings=(cut?optObj?["cut"]:optObj?["setup"]) as JObject;
        MissingStrategy=unavailableRevisions.Count==0?null:UnavailablePolicies(doc).FirstOrDefault().Str("revision");
        copyWithStandardStrategy.IsVisible=MissingStrategy!=null;
        var reports=EvaluateCurrentPurity(doc);
        var hasUndo=v2BuiltinMode?(buildId!=null&&purityUndoBuilds.ContainsKey(buildId)):purityUndo.ContainsKey(Key);
        purityBadge.Update(reports,hasUndo);
        purityBadge.IsVisible=!IsUaf&&!compactSelector;
        uafStrategyBadge.IsVisible=IsUaf&&!compactSelector;
        if(IsUaf){
            var activeId=UafRunOptions.StrategyId(modeId==ParentPlan,optObj);
            var update=UafRunOptions.StrategyUpdateHint(modeId==ParentPlan,activeId);
            uafStrategyBadge.Text=UafRunOptions.StrategyTitle(modeId==ParentPlan,optObj)
                +(update.Length==0 || modeId==ParentPlan?"":"  ·  可试战马 N1");
            ToolTip.SetTip(uafStrategyBadge,modeId==ParentPlan?update:update.Length==0?activeId:
                activeId+Environment.NewLine+"育成配置 → 目标与策略 → 基础策略");
        }
        PurityReportsChanged?.Invoke(reports);
        multiStepBar.Children.Clear();
        var hideStepPills=v2BuiltinMode&&!HasLegacyGrowOverrides();
        if(!hideStepPills&&reports.Count>1)
        {
            multiStepBar.IsVisible=true;
            multiStepBar.Children.Add(new TextBlock{Text="步骤：",FontSize=11,VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(0,0,4,0),Opacity=0.72});
            var activeStep=ordinarySelections.TryGetValue(Key,out var sid)?sid:reports[0].StepId;
            foreach(var sr in reports)
            {
                var stepCopy=sr;
                var isCur=string.Equals(sr.StepId,activeStep,StringComparison.Ordinal);
                var stepBtn=new Button{
                    Content=$"{sr.Emoji} {sr.StepLabel}",
                    Height=24,
                    MinHeight=0,
                    Padding=new Thickness(8,0),
                    Margin=new Thickness(0,0,4,0),
                    FontSize=11,
                    VerticalContentAlignment=VerticalAlignment.Center
                };
                if(isCur)stepBtn.Classes.Add("Accent");
                stepBtn.Click+=(_,_)=>{
                    ordinarySelections[Key]=stepCopy.StepId;
                    strategySelections[Key]=stepCopy.StepId;
                    suppressDirty=true;
                    try{
                        RefreshConfigurationEditor();
                        foreach(var item in settingsPages)RefreshSettingsPage(item.Host,item.Section);
                        if(selectedPage=="strategy")OpenStrategy(commitPending:false);
                        UpdateSummary();
                    }
                    finally{suppressDirty=false;}
                };
                multiStepBar.Children.Add(stepBtn);
            }
        }
        else multiStepBar.IsVisible=false;

        if(!saveAsPurifyTouched) {
            var priorLoading=loading;loading=true;
            try{saveAsPurify.IsChecked=reports.Any(r=>r.State==PurityState.Stale||r.HasLayer(PurityLayer.L3Tuning)||r.HasLayer(PurityLayer.L4Workflow));}
            finally{loading=priorLoading;}
        }
        summary.Text=node==null?"下次开局 · 请选择运行配置"
            :v2BuiltinMode?$"{ScenarioName} · {SelectedModeLabel} · {SelectedConfigurationLabel} · "+EquipmentText(settings)
            :"下次开局 · "+EquipmentText(settings);
        if(cut&&settings?["max_attempts"] is JValue attempts)summary.Text+=$" · 最多 {attempts} 局";
        if(careerBatchLimits!=null&&CanRepeatCareer(doc))summary.Text+=$" · 连续 {CareerCount(doc)} 局";
        var larcPolicy=optObj?["larc_policy"] as JObject;
        var rev=larcPolicy?["revision"]?.Type==JTokenType.String?(string?)larcPolicy["revision"]:null;
        var firstReport=reports.FirstOrDefault();
        var purityTag=firstReport==null?"":firstReport.IsPure?"纯净":firstReport.State==PurityState.Stale?"需关注":"自定义权重";
        if(!string.IsNullOrEmpty(rev))summary.Text+=$" · 策略 {rev} ({purityTag})";
        if(optObj?["targets"] is JObject tObj&&tObj.Count>0) {
            int T(string k,int def)=>(int?)tObj[k]??def;
            summary.Text+=$" · 目标 {T("speed",1550)}/{T("stamina",1200)}/{T("power",1200)}/{T("guts",1200)}/{T("wisdom",1200)}";
        }
        if(MissingStrategy!=null)summary.Text=$"策略 {MissingStrategy} 不可用，可复制并改用 2.3。原配置保留。  "+summary.Text;
        if(modeId=="parent_career")summary.Text=ParentPlanSummary(settings,doc);
        if(IsUaf)summary.Text="UAF · "+UafRunOptions.StrategyTitle(modeId==ParentPlan,optObj)+" · 目标 "+UafRunOptions.GoalLine(optObj??new JObject(),modeId==ParentPlan);
        else if(StartBlockReason is string block)summary.Text=block;
        ShowReviewPanel(onSetupPage);
        ToolTip.SetTip(summary,summary.Text);
        var isDirty=v2BuiltinMode?(buildId!=null&&dirtyBuilds.Contains(buildId)):dirty.Contains(Key);
        save.Content="保存（Ctrl+S）";
        if(isDirty){if(!save.Classes.Contains("Accent"))save.Classes.Add("Accent");save.FontWeight=FontWeight.SemiBold;}
        else{save.Classes.Remove("Accent");save.FontWeight=FontWeight.Normal;}
        saveStateBadgeText.Text=isDirty?"● 未保存修改":"✓ 已保存";
        saveStateBadge.Background=new SolidColorBrush(isDirty?Color.Parse("#FEF3C7"):Color.Parse("#ECFDF5"));
        saveStateBadge.BorderBrush=new SolidColorBrush(isDirty?Color.Parse("#FCD34D"):Color.Parse("#A7F3D0"));
        saveStateBadgeText.Foreground=new SolidColorBrush(isDirty?Color.Parse("#92400E"):Color.Parse("#065F46"));
        saveOnConfigurationPage.Content=isDirty?"保存当前配置 · 有修改":"保存当前配置";
        discardChanges.IsVisible=isDirty;
        RefreshPolishSaveBar();
        deleteProfile.IsEnabled=!busy&&(v2BuiltinMode?ScenarioBuilds.Count()>1:((Mode()?["profiles"] as JArray)?.Count??0)>1);
    }
    internal static string EquipmentText(JObject? settings,IReadOnlyList<UmaTraineeChoice>? choices=null)
    {
        var id=(string?)settings?["character_id"];
        var name=(string?)settings?["character_name"];
        if(string.IsNullOrWhiteSpace(name))name=(string?)settings?["validation_character_name"];
        var outfit=UmaWorkflowRunConfigurationEditor.DisplayOutfit(id);
        if(string.IsNullOrWhiteSpace(name))
        {
            var choice=choices?.FirstOrDefault(row=>row.CardId==id);
            name=!string.IsNullOrWhiteSpace(outfit)&&!string.IsNullOrWhiteSpace(choice?.CharacterName)
                ? choice.CharacterName : choice?.Label;
        }
        if(!string.IsNullOrWhiteSpace(name)&&!string.IsNullOrWhiteSpace(outfit)&&!name.Contains(outfit,StringComparison.Ordinal))
            name+=$"（{outfit}）";
        if(string.IsNullOrWhiteSpace(name))name=id is null or "" or "current"?"沿用当前角色":$"角色编号 {id}";
        var deck=(string?)settings?["support_deck"];
        return name+" · "+(string.IsNullOrWhiteSpace(deck)||deck=="0"?"沿用当前卡组":$"卡组 {deck}");
    }
    internal void SetHostedMode(bool hosted) { hostedMode = hosted; showEquipmentButton.IsVisible = !hosted; if (hosted) { tabs.IsVisible = false; Children.Remove(polishSaveBar); } }
    private void ShowPage(string id,bool commitPending=true)
    {
        if(customWeightsPage){OpenStrategy(commitPending:false);return;}
        if(commitPending&&!CommitOrdinary())return;
        CaptureEditor();
        if(id=="equipment"&&(ConfigurationRequested!=null||OrdinarySettingsRequested!=null)){OpenConfiguration();return;}
        selectedPage=id;page.Content=null;strategyPanel.Children.Remove(editor);
        if(id=="equipment")page.Content=ConfigurationPage;
        else if(id=="strategy")OpenStrategy(commitPending);
        else {selectedPage="plan";page.Content=editor;editor.ShowPlan(OpenStrategyAt,()=>ShowPage("equipment"));}
    }
    public JObject ReadSelectedDocument()
    {CaptureEditor();return ResolveCurrentDocument();}
    public JObject ReadLibraryDraft()
    {
        CaptureEditor();var copy=(JObject)library.DeepClone();
        if(isV2) {
            if(copy["builds"] is JArray bs) {
                for(var i=0;i<bs.Count;i++)
                    if(bs[i] is JObject bo&&(string?)bo["id"] is string bid&&buildDrafts.TryGetValue(bid,out var db))
                        bs[i]=db.DeepClone();
            }
            foreach(var m in (copy["custom_modes"] as JArray??new()).OfType<JObject>())foreach(var p in (m["profiles"] as JArray??new()).OfType<JObject>())
                if(drafts.TryGetValue((string?)m["id"]+"/"+(string?)p["id"],out var draft))UmaWorkflowLibraryModel.Capture(m,p,draft);
            return copy;
        }
        foreach(var m in (copy["modes"] as JArray??new()).OfType<JObject>())foreach(var p in (m["profiles"] as JArray??new()).OfType<JObject>())
            if(drafts.TryGetValue((string?)m["id"]+"/"+(string?)p["id"],out var draft))UmaWorkflowLibraryModel.Capture(m,p,draft);
        return copy;
    }
    public async Task StartSelectedAsync()
    {
        if(StartBlockReason is string block)throw new InvalidOperationException(block);
        if (!CommitOrdinary())
            throw new InvalidOperationException(string.IsNullOrWhiteSpace(status.Text)
                ? "当前育成配置存在未通过校验的输入，请切到「育成配置」检查并保存后再启动。"
                : status.Text);
        if(HasPolishUnsavedChanges)
        {
            if(TopLevel.GetTopLevel(SelectorBar) is not Window window)
                throw new InvalidOperationException("请先保存或放弃当前草稿，再开始育成。");
            var choice=await PromptPolishChanges(window,false,starting:true);
            if(choice=="save")
            {
                await SaveFromPolishBarAsync();
                if(HasPolishUnsavedChanges)throw new InvalidOperationException("方案未保存，已取消启动。");
            }
            else if(choice=="discard")DiscardPolishChanges();
            else return;
        }
        var savedStart=SavedVisualDocument();
        if(v2BuiltinMode && SavedBuild()==null && !scenarioStarts.ContainsKey(ScenarioId))
            throw new InvalidOperationException("请先保存新方案，再开始育成。");
        var source=savedStart??ReadSelectedDocument();
        var document = SharedSkillUse.RefreshForStartWithDefaults(source,polishEventEditor?.ReadPortablePreferences());
        if(scenarioStarts.TryGetValue(ScenarioId,out var startScenario)){
            if(document.Str("scenario_id")!=ScenarioId || !CanPickPurpose(modeId))
                throw new InvalidOperationException("当前方案与所选剧本或用途不一致。");
            await startScenario(document);
            return;
        }
        if(unavailableRevisions.Count!=0 && UnavailablePolicies(document).FirstOrDefault().Str("revision") is string missing)
            throw new InvalidOperationException($"策略 {missing} 不可用，请切换方案或点击「复制并改用 2.3」。");
        var primary = PrimaryOptions((JObject)document.DeepClone());
        var parents = ((primary["setup"] as JObject ?? primary)["parent_selection"] as JObject);
        var account = await UmaProfileContext.VerifyParentsForStartAsync(parents, UmaParentLibraryPage.ReadParentData);
        var validation = await request(new JObject { ["action"] = "validate_workflow_start", ["document"] = document });
        if (validation["ok"]?.Type == JTokenType.Boolean && !(bool)validation["ok"]!)
        {
            var errors = (validation["errors"] as JArray)?.Select(x => x?.ToString()).Where(s => !string.IsNullOrWhiteSpace(s)).ToArray();
            var reason = errors is { Length: > 0 } ? string.Join("；", errors) : "当前配置未通过启动前校验。";
            status.Text = reason;
            throw new InvalidOperationException(reason);
        }
        SavedEventPreferences?.Invoke(ReadPrimaryEventPreferences());
        if(account!=null && account!=UmaProfileContext.ActiveId)
            throw new InvalidOperationException("资料账号已切换，请重新确认指定的种马。");
        var response = await request(new JObject { ["action"] = "start_workflow", ["document"] = document });
        started(response);
    }
    public void UpdateRuntime(JObject value)
    {
        editor.UpdateRuntime(value);
        if (!initialized && !busy && value != null && autoRetryCount < 6
            && (DateTime.UtcNow - lastInitAttemptUtc).TotalSeconds >= 5)
        {
            autoRetryCount++;
            _ = InitializeAsync();
        }
    }
    private void SetBusy(bool value)
    {
        busy=value;foreach(var action in actions)action.IsEnabled=!value;
        retryInitButton.IsEnabled=!value;
        if(initialized)retryInitButton.IsVisible=false;
        modes.IsEnabled=profiles.IsEnabled=profileName.IsEnabled=saveAsName.IsEnabled=saveAsPurify.IsEnabled=configurationEditor.IsEnabled=careerBatchCount.IsEnabled=!value;
        deleteProfile.IsEnabled=!value&&(v2BuiltinMode?ScenarioBuilds.Count()>1:((Mode()?["profiles"] as JArray)?.Count??0)>1);
        strategySteps.IsEnabled=!value&&strategySteps.ItemCount>1;
        scenarios.IsEnabled=isV2&&!value;
        RefreshPolishSaveBar();
    }
}
