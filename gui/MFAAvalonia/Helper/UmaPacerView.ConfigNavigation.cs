using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.LogicalTree;
using Avalonia.Platform.Storage;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaPacerView
{
    private sealed record ModeFormValues(string?[] Text,
        (System.Collections.IEnumerable? Items,object? Selected,int Index)[] Choices,
        bool?[] Checks,decimal?[] Numbers,double[] Sliders);
    private sealed record ModeSwitchDraft(JObject Settings,ModeFormValues Values,JObject? CutDraft,object? SaveCaption);

    private IEnumerable<Control> ModeFormTree(Control root)
    {
        yield return root;
        // Date rows are dynamic and already roundtrip in the structured draft.
        // Do not mix hidden-mode row counts into the fixed raw-form snapshot.
        if(root is UmaCareerPauseDates or MidSkillLearningEditor or UmaDecisionPreferences)yield break;
        if(root is TextBox or ComboBox or ToggleButton or NumericUpDown or Slider)yield break;
        // Closed/unrealized Expanders do not expose Content as logical children.
        // Walk the declared form content, without opening sections or templates.
        IEnumerable<Control> children=root switch {
            Panel panel=>panel.Children,
            Decorator decorator when decorator.Child is Control child=>new[]{child},
            ContentControl content when content.Content is Control child=>new[]{child},
            _=>root.GetLogicalChildren().OfType<Control>()
        };
        foreach(var child in children)foreach(var nested in ModeFormTree(child))yield return nested;
    }
    private Control[] ModeFormControls()
    {
        return new Control[]{careerOptions,cutOptions,continuation,strategy,midSkillLearning}
            .SelectMany(ModeFormTree)
            .Distinct().Where(control=>control!=mode&&control!=presetSlots&&control!=records
                &&control!=cutPushToken&&control!=cutTokenFile
                &&control.Name is not ("PacerAiBaseUrl" or "PacerAiModel" or "PacerAiKey")
                &&(control is not TextBox text||text.PasswordChar==default(char))).ToArray();
    }
    private ModeFormValues CaptureModeForm()
    {
        var controls=ModeFormControls();
        return new(controls.OfType<TextBox>().Select(box=>box.Text).ToArray(),
            controls.OfType<ComboBox>().Select(box=>(box.ItemsSource,box.SelectedItem,box.SelectedIndex)).ToArray(),
            controls.OfType<ToggleButton>().Select(box=>box.IsChecked).ToArray(),
            controls.OfType<NumericUpDown>().Select(box=>box.Value).ToArray(),
            controls.OfType<Slider>().Select(box=>box.Value).ToArray());
    }
    private void RestoreModeForm(ModeFormValues values)
    {
        var controls=ModeFormControls();
        var texts=controls.OfType<TextBox>().ToArray();var choices=controls.OfType<ComboBox>().ToArray();
        var checks=controls.OfType<ToggleButton>().ToArray();var numbers=controls.OfType<NumericUpDown>().ToArray();
        var sliders=controls.OfType<Slider>().ToArray();
        if(texts.Length!=values.Text.Length||choices.Length!=values.Choices.Length||checks.Length!=values.Checks.Length
            ||numbers.Length!=values.Numbers.Length||sliders.Length!=values.Sliders.Length)
            throw new InvalidOperationException("表单结构已变化，模式草稿未被覆盖。");
        for(var i=0;i<checks.Length;i++)checks[i].IsChecked=values.Checks[i];
        for(var i=0;i<numbers.Length;i++)numbers[i].Value=values.Numbers[i];
        for(var i=0;i<sliders.Length;i++)sliders[i].Value=values.Sliders[i];
        for(var i=0;i<choices.Length;i++) {
            choices[i].ItemsSource=values.Choices[i].Items;
            if(values.Choices[i].Selected!=null)choices[i].SelectedItem=values.Choices[i].Selected;
            else choices[i].SelectedIndex=values.Choices[i].Index;
        }
        // Search inputs can rebuild picker ItemsSource. Restore selected items
        // first, so the existing search handler keeps that selected choice.
        for(var i=0;i<texts.Length;i++)texts[i].Text=values.Text[i];
    }
    private ModeSwitchDraft CaptureModeDraft()
    {
        var previous=applying;applying=true;
        var raw=CaptureModeForm();
        try {
            var value=OptionsCore();
            // Backend preset responses normalize this input to an array; the
            // draft restore path must provide that shape without validating it.
            if(!IsCut)value["arc_policy"]=arcSkillPolicy.ReadDraft();
            var policy=IsCut?(JObject)value["cut"]!:value;
            // These are provider/global notification inputs, not mode drafts.
            policy.Remove("pushplus_token_file");
            if(decisionPreferencesAvailable)policy["decision_preferences"]=decisionPreferences.Read();
            if(aiAvailable)policy["ai_options"]=aiOptions.Read();
            if(continuationAvailable) {
                policy["continuation"]=continuation.ReadDraft();
            }
            return new(value,raw,cutDraft==null?null:(JObject)cutDraft.DeepClone(),savePreset.Content);
        }
        finally {try {RestoreModeForm(raw);} finally {applying=previous;}}
    }
    private void ApplyModeDraftSettings(JObject settings)
    {
        var currentTokenFile=cutTokenFile.Text;
        try {ApplySettings(settings);}
        finally {cutTokenFile.Text=currentTokenFile;}
    }
    private void RestoreModeDraft(ModeSwitchDraft draft)
    {
        var previous=applying;var previousDraft=restoringContinuationModeDraft;applying=true;restoringContinuationModeDraft=true;
        try {
            ApplyModeDraftSettings(draft.Settings);
            RestoreModeForm(draft.Values);
            cutDraft=draft.CutDraft==null?null:(JObject)draft.CutDraft.DeepClone();
            savePreset.Content=draft.SaveCaption;
        } finally {restoringContinuationModeDraft=previousDraft;applying=previous;}
    }
    private void LoadModeSwitchPresets(JObject payload)
    {
        var target=(int?)payload["selected_id"]??1;
        presetId=target is >=1 and <=3?target:1;
        LoadPresets(payload,false);
        var selected=(payload["slots"] as JArray??new()).OfType<JObject>()
            .Single(row=>(int?)row["id"]==presetId);
        var settings=selected["settings"] as JObject??new();
        ApplyModeDraftSettings(settings);
        cutDraft=(JObject)settings.DeepClone();savePreset.Content="保存配置";
    }

    public JObject CurrentDecisionPreferences => workflowLibrary?.LibraryReady==true?workflowLibrary.PrimaryDecisionPreferences:decisionPreferences.Read();
    public JObject CurrentScoringProfile
    {
        get
        {
            if(CurrentDecisionPreferences["workflow"] is JObject)
                throw new InvalidOperationException("横向工作流暂未接入在线分享，请使用“保存工作流文件”后分享本地 JSON 文件。");
            return workflowLibrary?.LibraryReady==true?workflowLibrary.PrimaryScoringProfile:decisionPreferences.ReadProfile();
        }
    }
    public string CurrentPresetLabel=>workflowLibrary?.LibraryReady==true ? workflowLibrary.SelectedConfigurationLabel : (pacerCenter?(IsCut?"刷切":"育成"):"")+$"配置{presetId}";
    public bool CanApplySharedWeights=>standaloneCutProfiles&&decisionPreferencesAvailable&&!submitting&&!presetBusy&&!pushBusy
        &&snapshot!=null&&(string?)snapshot["control"]?["state"] is "idle" or "stopped";
    public async Task<bool> PreviewSharedWeights(Window owner,JObject profile,string title)
    {
        if(workflowLibrary?.LibraryReady==true)return await PreviewLibraryWeights(owner,profile,title);
        if(!CanApplySharedWeights)throw new InvalidOperationException("请先结束本轮，再把方案填入配置。");
        if((profile["preferences"] as JObject)?["workflow"] is JObject || (string?)profile["schema_version"]=="uma.scoring_profile.v3")
            throw new InvalidOperationException("横向工作流暂未接入在线预览，请在时间轴界面使用“读取工作流文件”。");
        var slot=presetId;var selectedMode=Mode;
        var schema=await bridge.Request(new JObject {["action"]="decision_preferences_schema"});
        if((bool?)schema["available"]!=true||schema["tuning_schema"] is not JObject tuningSchema)
            throw new InvalidOperationException("当前版本不支持自定义权重，请使用测试版。");
        var checkedValue=await bridge.Request(new JObject {["action"]="validate_decision_preferences",["profile"]=profile.DeepClone()});
        var preferences=checkedValue["preferences"] as JObject??throw new InvalidOperationException("方案兼容性校验未完成。");
        if(preferences["workflow"] is JObject)
            throw new InvalidOperationException("此方案包含横向工作流，请在时间轴界面使用“读取工作流文件”。");
        var workflowDraft=decisionPreferences.Read()["workflow"]?.DeepClone();
        if(!CanApplySharedWeights||slot!=presetId||selectedMode!=Mode)throw new InvalidOperationException("当前配置或运行状态已变化，请重新预览。");
        var editor=new UmaScoreEditor(tuningSchema,(JObject)preferences.DeepClone(),
            value=>bridge.Request(new JObject {["action"]="validate_decision_preferences",["profile"]=value}),
            (string?)(preferences["tuning"] as JObject)?["mode"]=="formula"?"formula":"detailed",preserveMode:true) {Title=$"预览群友方案：{title} → 配置{slot}"};
        var result=await editor.ShowDialog<JObject?>(owner);
        if(result==null)return false;
        if(!CanApplySharedWeights||slot!=presetId||selectedMode!=Mode)throw new InvalidOperationException("当前配置或运行状态已变化，尚未填入方案。");
        if(workflowDraft is JObject keptWorkflow){keptWorkflow["enabled"]=false;if(keptWorkflow["editor_graph"] is JObject keptGraph)keptGraph["enabled"]=false;result["workflow"]=keptWorkflow;}
        decisionPreferences.Load(result);cutDraft=Options();savePreset.Content="保存配置";
        hint.Text=$"已填入配置{slot}的高级权重，时间轴草稿已保留并关闭；请点击保存配置，新一轮生效。";
        return true;
    }
    /// <summary>Reparent the existing editors; their values and save/start handlers stay shared.</summary>
    public (Control Presets,Control Continuation,Control Weights,Control AI,Control MidSkills) SeparateSettingsPages()
    {
        if(!standaloneCutProfiles || settingsHostedSeparately)
            throw new InvalidOperationException("Settings pages are only available once for the standalone cut panel.");
        settingsHostedSeparately=true;
        configuration.Children.Remove(presetRow);
        configuration.Children.Remove(midSkillSection);
        midSkillSection.IsExpanded=true;midSkillOpen.IsVisible=true;
        cutOptions.Children.Remove(decisionPreferencesSection);
        configuration.Children.Remove(continuationSection);
        if(pacerCenter)cutOptions.Children.Remove(aiSection);
        if(pacerCenter)aiSection.IsExpanded=true;
        presetRow.IsEnabled=configuration.IsEnabled;
        decisionPreferencesSection.Header="自定义权重 · 测试版";
        continuationSection.Header="继续育成 · 测试版";
        decisionPreferencesSection.IsExpanded=continuationSection.IsExpanded=true;
        decisionPreferencesSection.HorizontalAlignment=continuationSection.HorizontalAlignment=HorizontalAlignment.Stretch;
        decisionPreferencesSection.HorizontalContentAlignment=continuationSection.HorizontalContentAlignment=HorizontalAlignment.Stretch;
        var presets=new Grid {Name="CutSharedPresetBar",ColumnDefinitions=new("Auto,*"),ColumnSpacing=12,
            MaxWidth=720,HorizontalAlignment=HorizontalAlignment.Left,Margin=new Thickness(12,0,12,6)};
        presetModeCaption.VerticalAlignment=VerticalAlignment.Center;presets.Children.Add(presetModeCaption);
        Grid.SetColumn(presetRow,1);presets.Children.Add(presetRow);
        if(pacerCenter) {
            var workflowPage=BuildWorkflowPage();
            workflowLibrary!.SetHostedMode(true);
            configuration.Children.Clear();configCard.IsVisible=false;body.Children.Remove(configCard);
            realtimeLuckCard=PacerPolishTheme.Card(BuildRealtimeLuckCard(),12);
            realtimeLuckCard.Name="PacerRealtimeLuckCard";
            realtimeLuckCard.VerticalAlignment=VerticalAlignment.Top;
            body.Children.Add(realtimeLuckCard);
            body.Children.Remove(runtimeCard);
            runtimeCard.Margin=new Thickness(0);
            body.Children.Add(runtimeCard);
            if(overviewMetricsCard!=null)body.Children.Add(overviewMetricsCard);
            if(overviewRecordsCard!=null)body.Children.Add(overviewRecordsCard);
            overviewPreflightCard=new PacerOverviewPreflightCard();
            overviewPreflightCard.OpenStrategyRequested+=()=>ConfigStrategyRequested?.Invoke();
            overviewPreflightCard.OpenEventsRequested+=()=>ConfigEventsRequested?.Invoke();
            if(overviewPreflightContent!=null)overviewPreflightContent.Content=overviewPreflightCard;
            if(overviewPreflightDisclosure!=null)overviewPreflightDisclosure.IsVisible=true;
            body.ColumnSpacing=10;body.RowSpacing=10;
            workflowLibrary.SelectionChanged+=RefreshOverviewPreflightCard;
            workflowLibrary.PurityReportsChanged+=_=>RefreshOverviewPreflightCard();
            RefreshOverviewPreflightCard();
            Reflow();
            return (workflowLibrary!.SelectorBar,new Border(),workflowPage,
                workflowLibrary.CreateConfigurationPage("ai"),workflowLibrary.CreateConfigurationPage("mid_skills"));
        }
        return (presets,continuationSection,decisionPreferencesSection,aiSection,midSkillSection);
    }

    private sealed record Choice(string Path, string Label, JObject Settings, bool CanResume=true, string? ResumeReason=null, JObject? Cut=null)
    {
        public override string ToString() => Label;
    }
    private sealed record PresetChoice(int Id,string Label,JObject Settings,bool DecisionPreferencesSaved=true)
    {
        public override string ToString()=>Label;
    }
    private Control SearchablePicker<T>(string label,TextBox query,ComboBox picker,IReadOnlyList<T> choices)
        where T:class,IUmaPortraitChoice
    {
        var controls=new StackPanel {Spacing=5};controls.Children.Add(query);controls.Children.Add(picker);
        var count=Label("",11);count.IsVisible=false;controls.Children.Add(count);
        query.PropertyChanged+=(_,change)=> {
            if(change.Property!=TextBox.TextProperty)return;
            var terms=(query.Text ?? "").Split((char[]?)null,StringSplitOptions.RemoveEmptyEntries|StringSplitOptions.TrimEntries);
            var matches=choices.Where(choice=> {
                var id=choice switch {UmaTraineeChoice trainee=>trainee.CardId,UmaSupportChoice card=>card.CardId.ToString(),_=>""};
                var text=choice.SearchText+" "+id;
                return terms.All(term=>text.Contains(term,StringComparison.OrdinalIgnoreCase));
            }).ToList();
            var selected=picker.SelectedItem as T;
            var shown=selected!=null && !matches.Contains(selected) ? new[] {selected}.Concat(matches).ToList() : matches;
            var previous=applying;applying=true;
            try {picker.ItemsSource=shown;picker.SelectedItem=selected;}
            finally {applying=previous;}
            count.IsVisible=terms.Length>0;
            count.Text=matches.Count==0 ? "没有匹配项；当前选择已保留" : $"匹配 {matches.Count} 项，展开下方列表选择";
        };
        return Field(label,controls);
    }
    private Control PathField(string label, TextBox text, bool folder)
    {
        var row=new DockPanel { LastChildFill=true };
        var browse=new Button { Content="选择", Margin=new Thickness(6,0,0,0) };
        DockPanel.SetDock(browse,Dock.Right); row.Children.Add(browse); row.Children.Add(text);
        browse.Click += async (_,_) => {
            var storage=TopLevel.GetTopLevel(this)?.StorageProvider;
            if(storage==null)return;
            if(folder) {
                var chosen=await storage.OpenFolderPickerAsync(new FolderPickerOpenOptions { Title=label, AllowMultiple=false });
                if(chosen.Count>0)text.Text=chosen[0].TryGetLocalPath();
            } else {
                var chosen=await storage.OpenFilePickerAsync(new FilePickerOpenOptions { Title=label, AllowMultiple=false });
                if(chosen.Count>0)text.Text=chosen[0].TryGetLocalPath();
            }
        };
        return Field(label,row);
    }
    private void ApplyModePresentation()
    {
        presetModeCaption.Text=pacerCenter?(IsCut?"刷切筛选 · 常用配置":"自动育成 · 常用配置"):"常用配置";
        careerOptions.IsVisible=!IsCut; cutOptions.IsVisible=IsCut; cutRuntime.IsVisible=IsCut;
        arcSkillSection.IsVisible=!IsCut;
        continuation.SetMode(IsCut);
        midSkillLearning.SetMode(IsCut,presetId);midSkillSummary.Text=IsCut?midSkillLearning.Summary:midSkillLearning.Summary+" · "+arcSkillPolicy.Summary;
        recordLabel.Text=IsCut ? "刷切批次" : "当前局记录";
        recordNote.Text=IsCut ? "新建批次从当前第一回合接管；已有中断批次可选择后续跑。" : "记录只建立本地档案；点击开始时根据现场继续育成或按配置开局。";
        if(standaloneCutProfiles)recordNote.Text=pacerCenter&&!IsCut ? "上方配置用于下一次开始；续跑原局沿用原记录，暂停后继续不更换配置。" : "切换配置会保存当前设置。开始新一轮重新计数，当前局算第1次；暂停后继续不重计。";
        subtitle.Text=IsCut ? cutDiscardFound.IsChecked==true ? "刷切耐久测试 · 有切通知后弃养继续" : "凯旋门刷切 · 12月下截止 · 有切保留停止" : "接管当前育成 / 按配置开局 · 凯旋门";
        if(workflowLibrary == null && continuationAvailable && continuation.EnabledForRun)
            subtitle.Text="自定义续养 · 初级12月下 → 继承后 → 首次远征前交接 · 有切保护不变";
        if(pacerCenter)subtitle.Text=(IsCut?"刷切筛选":"自动育成")+" · "+subtitle.Text;
    }
    private void ApplySettings(JObject value)
    {
        var previous=applying;applying=true;
        try { ApplySettingsCore(value); }
        finally { applying=previous; }
    }
    private void ApplySettingsCore(JObject value)
    {
        strategyFactoryPreferences=false;
        var policySettings=IsCut ? value["cut"] as JObject ?? value : value;
        midSkillLearning.Load(value,IsCut,presetId);arcSkillPolicy.Load(value["arc_policy"]);arcSkillSection.IsVisible=!IsCut;midSkillSummary.Text=IsCut?midSkillLearning.Summary:midSkillLearning.Summary+" · "+arcSkillPolicy.Summary;
        // Keep advanced settings; the selector changes only the next-run revision.
        loadedLarcPolicy=(value["larc_policy"] as JObject ?? policySettings["larc_policy"] as JObject)?.DeepClone() as JObject;
        LoadStrategyRevision(value);
        LoadSupportProfile(value);
        cutConfirmed.IsChecked=false;
        LoadContinuation((IsCut ? (value["cut"] as JObject ?? value) : value)["continuation"] as JObject);
        decisionPreferences.LoadForStrategy((value["cut"] as JObject ?? value)["decision_preferences"] as JObject
            ?? loadedLarcPolicy?["decision_preferences"] as JObject,StrategyPreferenceRevision);
        aiOptions.Load((value["cut"] as JObject ?? value)["ai_options"] as JObject);
        aiStatus.SetSelectedMode((string?)aiOptions.Read()["mode"]);
        continuation.SetMode(IsCut);
        if(!IsCut) {
            var handoff=value["manual_handoff"] as JObject;
            manualFirstArc.IsChecked=(bool?)handoff?["first_arc"]==true;
            manualFinalArc.IsChecked=(bool?)handoff?["final_arc"]==true;
            presetDates.Load(handoff?["dates"] as JArray);
        }
        if (value.Count == 0) { if(snapshot!=null)Render(context()); return; }
        if(IsCut) {
            cutCharacterSearch.Text="";cutBorrowSearch.Text="";
            var settings=value["cut"] as JObject ?? value;
            var id=(string?)settings["character_id"];
            cutCharacter.SelectedItem=cutCharacters.FirstOrDefault(choice=>choice.CardId==id) ?? cutCharacters.Last();
            cutName.Text=CutCharacter?.Manual==true ? (string?)settings["validation_character_name"] ?? "" : CutCharacter?.CharacterName ?? "";
            cutAttempts.Text=settings["max_attempts"]?.ToString() ?? "20";
            cutItems.Text=settings["max_tp_items"]?.ToString() ?? "0";
            cutCarrots.Text=settings["max_carrots"]?.ToString() ?? "0";
            cutCheckMode.SelectedIndex=(string?)settings["check_mode"]=="every_turn" ? 1 : 0;
            cutCharacterMiss.IsChecked=(bool?)settings["restart_after_character_cut_miss"]==true;
            cutTrainingFailure.IsChecked=(bool?)settings["restart_after_training_failure"]==true;
            cutInterval.Text=settings["fallback_interval_turns"]?.ToString() ?? "4";
            cutDebutRetry.IsChecked=(bool?)settings["debut_clock_retry"]!=false;
            cutRetain.IsChecked=(bool?)settings["retain_screenshots"]==true;
            cutDiscardFound.IsChecked=(bool?)settings["discard_found_for_validation"]==true && CutCharacter?.CutPreset!=true;
            cutTokenFile.Text=(string?)settings["pushplus_token_file"] ?? "";
            cutTemplate.Text=(string?)settings["template_root"] ?? "";
            cutDeck.SelectedIndex=Math.Clamp((int?)settings["support_deck"] ?? 0,0,10);
            var borrowId=(int?)settings["borrow_card_id"] ?? 0;
            cutBorrow.SelectedItem=cutBorrowChoices.FirstOrDefault(choice=>choice.CardId==borrowId) ?? cutBorrowChoices[0];
            cutBorrowLevel.Text=settings["borrow_min_level"]?.ToString() ?? "1";
            cutBorrowBreak.SelectedIndex=Math.Clamp((int?)settings["borrow_min_break"] ?? 0,0,4);
            if(snapshot!=null)Render(context());
            return;
        }
        foreach (var pair in targets) pair.Value.Text = value["targets"]?[pair.Key]?.ToString() ?? pair.Value.Text;
        risk.Text = value["failure_limit"]?.ToString() ?? "25";
        mei.Text = value["mei_breaks"]?.ToString() ?? "";
        limit.Text = value["max_actions"]?.ToString() ?? "72";
        retain.IsChecked = (bool?)value["retain_training"] == true;
        terminal.IsChecked = (bool?)value["terminal_skills"] != false;
        var setup=value["setup"] as JObject ?? new JObject();
        careerCharacter.SelectedItem=careerCharacters.FirstOrDefault(choice=>choice.CardId==(string?)setup["character_id"]) ?? careerCharacters[0];
        careerCharacterName.Text=CareerCharacter?.Manual==true ? (string?)setup["character_name"] ?? "" : CareerCharacter?.CharacterName ?? "";
        careerDeck.SelectedIndex=Math.Clamp((int?)setup["support_deck"] ?? 0,0,10);
        var careerBorrowId=(int?)setup["borrow_card_id"] ?? 0;
        careerBorrow.SelectedItem=careerBorrowChoices.FirstOrDefault(choice=>choice.CardId==careerBorrowId) ?? careerBorrowChoices[0];
        careerBorrowLevel.Text=setup["borrow_min_level"]?.ToString() ?? "1";
        careerBorrowBreak.SelectedIndex=Math.Clamp((int?)setup["borrow_min_break"] ?? 0,0,4);
    }
    private void LoadContinuation(JObject? value)
    {
        var key=(Mode,presetId);
        if(!restoringContinuationModeDraft&&unsubmittedContinuationDrafts.TryGetValue(key,out var draft)) {
            continuation.Load((JObject)draft.DeepClone());
            savedContinuationSettings.TryGetValue(key,out var saved);
            if(!continuation.EnabledForRun)continuation.ReadForSubmission(saved);
        } else continuation.Load(value);
    }
    private JObject Options()=>BuildOptions(forSubmission:false);
    private JObject SubmissionOptions()=>BuildOptions(forSubmission:true);
    private JObject BuildOptions(bool forSubmission)
    {
        if(forSubmission)CommitSupportProfileForSubmission();
        var value=OptionsCore();
        if(forSubmission)value["mid_skill_learning"]=midSkillLearning.Read();
        if(!IsCut)value["arc_policy"]=forSubmission?arcSkillPolicy.Read():arcSkillPolicy.ReadDraft();
        if((IsCut||pacerCenter) && decisionPreferencesAvailable)(IsCut?(JObject)value["cut"]!:value)["decision_preferences"]=decisionPreferences.Read();
        if((IsCut||pacerCenter) && aiAvailable)(IsCut?(JObject)value["cut"]!:value)["ai_options"]=aiOptions.Read();
        if(continuationAvailable) {
            var key=(Mode,presetId);
            JObject settings;
            if(forSubmission) {
                savedContinuationSettings.TryGetValue(key,out var saved);
                settings=continuation.ReadForSubmission(saved);
                if(continuation.HasUnsubmittedDraft)unsubmittedContinuationDrafts[key]=continuation.ReadDraft();
                else unsubmittedContinuationDrafts.Remove(key);
            } else {
                settings=continuation.ReadDraft();
                if(continuation.EnabledForRun)unsubmittedContinuationDrafts.Remove(key);
                else if(unsubmittedContinuationDrafts.ContainsKey(key))unsubmittedContinuationDrafts[key]=(JObject)settings.DeepClone();
            }
            if(IsCut) ((JObject)value["cut"]!)["continuation"]=settings;
            else value["continuation"]=settings;
        }
        return value;
    }
    private JObject OptionsCore()
    {
        if(IsCut)return WithLoadedLarcPolicy(new JObject { ["strategy"]="baseline",
            ["mid_skill_learning"]=midSkillLearning.ReadDraft(),["early_skill_allowlist"]=midSkillLearning.SkillValues,["cut"]=new JObject {
            ["character_id"]=CutCharacter?.CardId ?? "validation",
            ["validation_mode"]=CutCharacter?.CutPreset!=true, ["validation_character_name"]=cutName.Text,
            ["max_attempts"]=cutAttempts.Text, ["max_tp_items"]=cutItems.Text, ["max_carrots"]=cutCarrots.Text,
            ["check_mode"]=cutCheckMode.SelectedIndex==1 ? "every_turn" : "event_triggered", ["fallback_interval_turns"]=cutInterval.Text,
            ["debut_clock_retry"]=cutDebutRetry.IsChecked==true, ["retain_screenshots"]=cutRetain.IsChecked==true,
            ["restart_after_character_cut_miss"]=cutCharacterMiss.IsChecked==true,
            ["restart_after_training_failure"]=cutTrainingFailure.IsChecked==true,
            ["discard_found_for_validation"]=cutDiscardFound.IsChecked==true,
            ["support_deck"]=cutDeck.SelectedIndex, ["borrow_card_id"]=(cutBorrow.SelectedItem as UmaSupportChoice)?.CardId ?? 0,
            ["borrow_min_level"]=cutBorrowLevel.Text, ["borrow_min_break"]=cutBorrowBreak.SelectedIndex,
            ["pushplus_token_file"]=cutTokenFile.Text, ["template_root"]=cutTemplate.Text, ["setup_confirmed"]=cutConfirmed.IsChecked==true } });
        var stats = new JObject(); foreach (var pair in targets) stats[pair.Key] = pair.Value.Text ?? "";
        var options=new JObject { ["targets"]=stats, ["strategy"]="baseline", ["failure_limit"]=risk.Text,
            ["mei_breaks"]=mei.Text, ["max_actions"]=limit.Text, ["mid_skill_learning"]=midSkillLearning.ReadDraft(),
            ["retain_training"]=retain.IsChecked == true, ["terminal_skills"]=terminal.IsChecked == true,
            ["early_skill_allowlist"]=midSkillLearning.SkillValues, ["setup"]=new JObject {
                ["character_id"]=CareerCharacter?.CardId ?? "current", ["character_name"]=careerCharacterName.Text,
                ["support_deck"]=careerDeck.SelectedIndex,
                ["borrow_card_id"]=(careerBorrow.SelectedItem as UmaSupportChoice)?.CardId ?? 0,
                ["borrow_min_level"]=careerBorrowLevel.Text, ["borrow_min_break"]=careerBorrowBreak.SelectedIndex } };
        if(pacerCenter)options["manual_handoff"]=new JObject {
            ["first_arc"]=manualFirstArc.IsChecked==true,["final_arc"]=manualFinalArc.IsChecked==true,["dates"]=presetDates.Read() };
        return WithLoadedLarcPolicy(options);
    }

    private JObject WithLoadedLarcPolicy(JObject options)
    {
        // Deep clones isolate mode/slot drafts and backend requests from loaded settings.
        return WithDeclaredSupportProfile(ApplyStrategySelection(options));
    }

    private void LoadPresets(JObject payload,bool applySettings)
    {
        if(pacerCenter)currentRecord=payload["current_record"] as JObject;
        if(payload["metadata_warning"] is JValue warning && !string.IsNullOrWhiteSpace((string?)warning))
            throw new InvalidOperationException((string)warning!);
        var rows=(payload["slots"] as JArray ?? new()).OfType<JObject>()
            .Select(row=>new PresetChoice((int?)row["id"] ?? 0,(string?)row["label"] ?? "配置",
                row["settings"] as JObject ?? new(),(bool?)row["decision_preferences_saved"]!=false)).OrderBy(row=>row.Id).ToArray();
        if(rows.Length!=3 || rows.Select(row=>row.Id).Distinct().Count()!=3 || rows.Any(row=>row.Id is <1 or >3))
            throw new InvalidOperationException("配置未读完整，请确认已覆盖全部补丁文件。");
        foreach(var row in rows) {
            var policy=IsCut?(row.Settings["cut"] as JObject??row.Settings):row.Settings;
            savedContinuationSettings[(Mode,row.Id)]=policy["continuation"] is JObject saved?(JObject)saved.DeepClone():new JObject { ["schema_version"]="larc_continuation.v1",["enabled"]=false };
        }
        var selectedId=applySettings ? (int?)payload["selected_id"] ?? presetId : presetId;
        var selected=rows.SingleOrDefault(row=>row.Id==selectedId) ?? rows[0];
        var previous=applying;applying=true;
        try {
            presetSlots.ItemsSource=rows.Select(row=>row.Label).ToArray();presetSlots.SelectedIndex=selected.Id-1;presetId=selected.Id;
            if(applySettings){
                ApplySettings(selected.Settings);strategyFactoryPreferences=!selected.DecisionPreferencesSaved;
                decisionPreferences.SetStrategyContext(StrategyPreferenceRevision,factoryDefaults:strategyFactoryPreferences);
                cutDraft=Options();savePreset.Content="保存配置";
            }
        } finally {applying=previous;}
    }

    private async Task<JObject> PersistPreset()
    {
        var settings=SubmissionOptions();
        await SaveEnteredPushToken();
        return await bridge.Request(new JObject {["action"]=$"save_{PresetKind}_preset",["mode"]=Mode,["endpoint"]=context().Endpoint,
            ["slot_id"]=presetId,["settings"]=settings});
    }

    private async Task SaveEnteredPushToken()
    {
        if(pacerCenter || !standaloneCutProfiles || string.IsNullOrWhiteSpace(cutPushToken.Text))return;
        var entered=cutPushToken.Text ?? "";
        var result=await bridge.Request(new JObject {["action"]="save_pushplus_token",["token"]=entered.Trim()});
        if(cutPushToken.Text==entered){cutPushToken.Text="";pushStatus.Text=(string?)result["message"] ?? "令牌已保存并隐藏。";}
    }

    private async Task PushCommand(string command)
    {
        if(pushBusy || presetBusy || submitting)return;pushBusy=true;pushSave.IsEnabled=pushClear.IsEnabled=pushTest.IsEnabled=cutPushToken.IsEnabled=false;
        try {
            if(command=="clear") {
                var cleared=await bridge.Request(new JObject {["action"]="save_pushplus_token",["token"]=""});
                cutPushToken.Text="";pushStatus.Text=(string?)cleared["message"] ?? "推送已关闭。";
            } else {
                await SaveEnteredPushToken();
                if(command=="test") {
                    var result=await bridge.Request(new JObject {["action"]="test_pushplus_notification"});
                    pushStatus.Text=(string?)result["status"] switch {
                        "accepted"=>"推送服务已受理，请查看是否收到测试通知。",
                        "not_configured"=>"请先填写并保存 PushPlus token。",
                        "saved_token_unreadable"=>"本机无法读取已保存令牌，请重新填写。",
                        "rejected"=>"推送服务未接受请求，请核对 token 和推送账号设置。",
                        _=>"测试通知未确认发送，请检查网络后再试。"};
                }
            }
        } catch {pushStatus.Text="推送设置未完成，请稍后重试；令牌不会显示在错误信息中。";}
        finally {pushBusy=false;pushSave.IsEnabled=pushClear.IsEnabled=pushTest.IsEnabled=cutPushToken.IsEnabled=true;}
    }

    private async Task SavePreset()
    {
        if(!standaloneCutProfiles || presetBusy || submitting || pushBusy)return;
        presetBusy=true;
        try {
            if(snapshot!=null)Render(context());
            LoadPresets(await PersistPreset(),false);commandError=null;savePreset.Content="已保存";hint.Text=$"配置{presetId}已保存。"+continuation.DraftNotice;
        }
        catch(Exception error){commandError=error.Message;hint.Text=error.Message;}
        finally {
            presetBusy=false;
            // A presentation failure must not escape an async click or retain the save lock.
            try {if(snapshot!=null)Render(context());}
            catch(Exception error){commandError=error.Message;hint.Text=error.Message;}
        }
    }

    private async Task SwitchPreset(int selectedId)
    {
        if(!standaloneCutProfiles || presetBusy || submitting || pushBusy)return;
        if(Active.Contains((string?)snapshot?["control"]?["state"]??"idle")) {
            applying=true;presetSlots.SelectedIndex=presetId-1;applying=false;return;
        }
        presetBusy=true;if(snapshot!=null)Render(context());
        try {
            await PersistPreset();
            var response=await bridge.Request(new JObject {["action"]=$"select_{PresetKind}_preset",["mode"]=Mode,["endpoint"]=context().Endpoint,["slot_id"]=selectedId});
            LoadPresets(response,true);commandError=null;
        } catch(Exception error) {
            commandError=error.Message;
            applying=true;
            presetSlots.SelectedIndex=presetId-1;
            applying=false;
        } finally {presetBusy=false;if(snapshot!=null)Render(context());}
    }
    private async Task SwitchMode(int selectedIndex)
    {
        var previous=displayedModeIndex;
        applying=true;mode.SelectedIndex=previous;applying=false;
        if(selectedIndex==previous||selectedIndex is <0 or >1)return;
        if(presetBusy||submitting||pushBusy||snapshot==null||Active.Contains((string?)snapshot["control"]?["state"]??"idle")) {
            hint.Text="请先停止当前任务，再切换运行模式；暂停后继续仍沿用原局。";return;
        }
        var oldSlot=presetId;var oldSnapshot=snapshot;var oldRecord=currentRecord;
        var oldListedMode=listedMode;var oldListedEndpoint=listedEndpoint;
        var oldSlots=presetSlots.ItemsSource;var oldSelectedSlot=presetSlots.SelectedIndex;
        var sourceMode=Mode;var endpoint=context().Endpoint;
        ModeSwitchDraft leaving;
        try {leaving=CaptureModeDraft();}
        catch(Exception error){commandError=error.Message;hint.Text=error.Message;return;}
        modeSwitchDrafts[(sourceMode,oldSlot)]=leaving;
        presetBusy=true;Render(context());
        try {
            applying=true;mode.SelectedIndex=selectedIndex;applying=false;ApplyModePresentation();
            var targetMode=Mode;
            var result=await bridge.Request(new JObject {["action"]=endpointAllowed(endpoint)?"list":"configuration_snapshot",
                ["mode"]=targetMode,["endpoint"]=endpoint});
            var presets=result[$"{PresetKind}_presets"] as JObject??await bridge.Request(new JObject {
                ["action"]=$"{PresetKind}_presets",["mode"]=targetMode,["endpoint"]=endpoint});
            var nextSnapshot=result["snapshot"] as JObject??throw new InvalidOperationException("模式状态未读完整，尚未开始任务。");
            if(context().Endpoint!=endpoint)throw new InvalidOperationException("连接已变化，模式尚未切换，请重新操作。");
            if(Active.Contains((string?)nextSnapshot["control"]?["state"]??"idle"))
                throw new InvalidOperationException("后台任务尚未停止，模式未切换。");
            applying=true;
            try {
                LoadModeSwitchPresets(presets);
                if(modeSwitchDrafts.TryGetValue((targetMode,presetId),out var draft))RestoreModeDraft(draft);
                ApplyModePresentation();
            } finally {applying=false;}
            snapshot=nextSnapshot;displayedModeIndex=selectedIndex;listedMode=targetMode;listedEndpoint=endpoint;
            commandError=null;hint.Text="模式已切换；未完成表单仅保留在本次窗口，保存或开始时才校验。";
        }
        catch(Exception error) {
            applying=true;
            try {
                mode.SelectedIndex=previous;displayedModeIndex=previous;presetId=oldSlot;
                snapshot=oldSnapshot;currentRecord=oldRecord;listedMode=oldListedMode;listedEndpoint=oldListedEndpoint;
                presetSlots.ItemsSource=oldSlots;presetSlots.SelectedIndex=oldSelectedSlot;
                ApplyModePresentation();RestoreModeDraft(leaving);
            } finally {applying=false;}
            commandError=error.Message;hint.Text=error.Message;
        }
        finally {presetBusy=false;if(snapshot!=null)Render(context());}
    }
}
