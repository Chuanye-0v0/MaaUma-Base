using System;
using System.Collections.Generic;
using System.Linq;
using System.Diagnostics;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaPacerView
{
    public UmaPacerView() : this(UmaPacerBridge.Instance, UmaPacerBridge.ReadContext) { }
    public UmaPacerView(IUmaPacerBridge bridge, Func<UmaPacerContext> context, IReadOnlyList<UmaTraineeChoice>? traineeChoices=null,
        string? fixedMode=null, string? pageTitle=null, IReadOnlyList<UmaSupportChoice>? supportChoices=null,
        Func<string,bool>? endpointAllowed=null, bool standaloneCutProfiles=false,bool pacerCenter=false)
    {
        if (fixedMode is not (null or "career" or "cut")) throw new ArgumentException("Unknown Pacer mode.", nameof(fixedMode));
        this.bridge = bridge;
        this.endpointAllowed=endpointAllowed ?? (endpoint => endpoint is "127.0.0.1:16384" or "127.0.0.1:16416" or "127.0.0.1:16448");
        this.context = context;
        var midSkillCatalog=EventSkillPicker.LoadCatalog(AppContext.BaseDirectory,out var midSkillCatalogError);
        midSkillLearning=new MidSkillLearningEditor(midSkillCatalog,midSkillCatalogError);
        arcSkillPolicy=new UmaArcSkillPolicyEditor();
        arcSkillSection=new Expander {Name="PacerArcCmSkillPolicy",Header="凯旋门与终局 · 手动交接优先",Content=arcSkillPolicy};
        var midSkillContent=new StackPanel {Spacing=12,Children={midSkillLearning,arcSkillSection}};
        midSkillSection=new Expander {Name="PacerMidSkillSection",Header="育成中学技能",Content=midSkillContent};
        this.fixedMode = fixedMode;
        this.pacerCenter=pacerCenter;
        this.standaloneCutProfiles=standaloneCutProfiles && (fixedMode=="cut" || pacerCenter);
        midSkillLearning.SetPresetSaveAvailable(this.standaloneCutProfiles);
        if(pacerCenter)mode.ItemsSource=new[]{"自动育成","历史模式（只读）"};
        mode.SelectedIndex = fixedMode == "cut" ? 1 : 0;
        displayedModeIndex=mode.SelectedIndex;
        mode.IsEnabled = fixedMode == null;
        cutCharacters=traineeChoices ?? UmaTraineePicker.Load(AppContext.BaseDirectory);
        UmaTraineePicker.Configure(cutCharacter,cutCharacters);
        cutCharacter.SelectedItem=cutCharacters.FirstOrDefault(choice=>choice.CardId=="101001") ?? cutCharacters.Last();
        cutBorrowChoices=supportChoices ?? UmaSupportPicker.Load(AppContext.BaseDirectory);
        UmaTraineePicker.Configure(cutBorrow,cutBorrowChoices);
        SukiUI.Extensions.ComboBoxExtensions.SetSearchWatermark(cutBorrow,"搜索借卡角色、卡名或类型");
        cutBorrow.SelectedItem=cutBorrowChoices[0];
        careerCharacters=new[] { new UmaTraineeChoice("current","","沿用游戏当前角色","↻",
            "仅接管已有育成；需要新开局时请选择具体角色和衣装。") }.Concat(cutCharacters).ToArray();
        UmaTraineePicker.Configure(careerCharacter,careerCharacters);
        careerCharacter.SelectedItem=careerCharacters[0];
        careerBorrowChoices=cutBorrowChoices.Select(choice=>choice.CardId==0
            ? choice with { Label="沿用当前局借卡", Description="接管当前育成时不更换已经借到的卡。" }
            : choice).ToArray();
        UmaTraineePicker.Configure(careerBorrow,careerBorrowChoices);
        SukiUI.Extensions.ComboBoxExtensions.SetSearchWatermark(careerBorrow,"搜索借卡角色、卡名或类型");
        careerBorrow.SelectedItem=careerBorrowChoices[0];
        var root = new Grid { RowDefinitions = new("Auto,Auto,*,Auto"), Margin = new Thickness(20) };
        var title = new StackPanel { Spacing = 4, Margin = new Thickness(0,0,0,14) };
        var heading = Label(pageTitle ?? "育成助手 · Pacer", 24);
        title.Children.Add(heading);
        title.Children.Add(subtitle);
        if(pacerCenter) {
            overviewProgress.Name="PacerOverviewRunCount";
            overviewProgress.FontWeight=FontWeight.SemiBold;
            overviewEquipment.Name="PacerOverviewCurrentEquipment";
            overviewEquipment.IsVisible=false;
            title.Children.Add(overviewProgress);
            title.Children.Add(overviewEquipment);
            var modeBar=new StackPanel {Orientation=Orientation.Horizontal,Spacing=12,Margin=new Thickness(0,8,0,0)};
            modeBar.Children.Add(Label("运行模式",13));mode.MinWidth=210;modeBar.Children.Add(mode);
            // The workflow library owns user-facing mode selection. Keep the
            // engine picker attached but hidden for old runtime readouts.
            modeBar.IsVisible=false;title.Children.Add(modeBar);
        }
        if(!pacerCenter) {
            root.Children.Add(title);
            var top = new WrapPanel { Margin = new Thickness(0,0,0,14) };
            foreach (var text in new[] { device, account, owner }) { text.Margin = new Thickness(0,0,20,6); top.Children.Add(text); }
            Grid.SetRow(top,1); root.Children.Add(top);
        }

        configuration.Children.Add(Label(pacerCenter ? "下次开始使用的配置" : this.standaloneCutProfiles ? "历史配置" : "运行配置", 18));
        if(this.standaloneCutProfiles) {
            configuration.IsEnabled=false;
            presetRow.Children.Add(presetSlots);Grid.SetColumn(savePreset,1);presetRow.Children.Add(savePreset);
            configuration.Children.Add(presetRow);
        } else {
            configuration.Children.Add(Field("模式",mode));
            configuration.Children.Add(recordLabel);
            configuration.Children.Add(records);
        }
        configuration.Children.Add(recordNote);
        configuration.Children.Add(Field("策略版本", strategy));
        configuration.Children.Add(strategyStatus);
        configuration.Children.Add(midSkillSummary); configuration.Children.Add(midSkillOpen);
        midSkillOpen.Click+=(_,_)=>MidSkillSettingsRequested?.Invoke();
        careerOptions.Children.Add(Label("目标属性", 14));
        // Give four-digit goals room under the native theme/font scale. Wrap
        // whole fields instead of squeezing five text boxes into one row.
        var targetRow = new WrapPanel { Orientation = Orientation.Horizontal };
        foreach (var pair in new[] { ("speed","速度","1550"), ("stamina","耐力","1200"), ("power","力量","1200"), ("guts","毅力","1200"), ("wisdom","智力","1200") })
        {
            var input = new TextBox { Name="PacerTarget_"+pair.Item1, Text = pair.Item3,
                MinWidth = 96, MinHeight = 40, TextAlignment = TextAlignment.Center,
                HorizontalAlignment = HorizontalAlignment.Stretch };
            targets[pair.Item1] = input;
            var column = new StackPanel { Width = 96, Spacing = 5, Margin = new Thickness(0,0,8,10) };
            column.Children.Add(Label(pair.Item2, 12)); column.Children.Add(input); targetRow.Children.Add(column);
        }
        careerOptions.Children.Add(targetRow);
        careerOptions.Children.Add(Field("最高训练失败率（%）", risk));
        var setupOptions=new StackPanel { Spacing=10 };
        setupOptions.Children.Add(Field("育成角色",careerCharacter));
        var manualCareerName=Field("角色名称",careerCharacterName); manualCareerName.IsVisible=false;
        setupOptions.Children.Add(manualCareerName);
        setupOptions.Children.Add(Field("使用卡组",careerDeck));
        setupOptions.Children.Add(Field("指定借卡",careerBorrow));
        var careerBorrowRequirements=new Grid { ColumnDefinitions=new("*,*"), ColumnSpacing=10 };
        careerBorrowRequirements.Children.Add(Field("最低等级（1～50）",careerBorrowLevel));
        var careerBreakField=Field("最低突破",careerBorrowBreak);
        Grid.SetColumn(careerBreakField,1); careerBorrowRequirements.Children.Add(careerBreakField);
        setupOptions.Children.Add(careerBorrowRequirements);
        careerSupportProfile=CreateSupportProfile(false,careerBorrowChoices);
        setupOptions.Children.Add(new Expander{Name="PacerCareerSupportProfileSection",Header="本次实际卡组（可选填写）",Content=careerSupportProfile,IsExpanded=false});
        void CareerCharacterChanged() {
            manualCareerName.IsVisible=CareerCharacter?.Manual==true;
            if(CareerCharacter is { Manual:false } selected)careerCharacterName.Text=selected.CharacterName;
            if(snapshot!=null)Render(context());
        }
        void CareerBorrowChanged()=>careerBorrowRequirements.IsEnabled=(careerBorrow.SelectedItem as UmaSupportChoice)?.CardId>0;
        careerCharacter.SelectionChanged+=(_,_)=>CareerCharacterChanged(); CareerCharacterChanged();
        careerBorrow.SelectionChanged+=(_,_)=>CareerBorrowChanged(); CareerBorrowChanged();
        careerCharacterName.TextChanged+=(_,_)=>{ if(snapshot!=null)Render(context()); };
        setupOptions.Children.Add(Label("已有育成直接继续，不中途换马、换卡或重开；无育成时按以上配置开普通局。种马沿用游戏中已配好的设置；TP 不足会停止，不购买资源。",12));
        careerOptions.Children.Insert(0,new Expander { Name="PacerCareerSetup", Header="选马、卡组与借卡", IsExpanded=true, Content=setupOptions });
        if(pacerCenter) {
            var handoffOptions=new StackPanel {Spacing=6};
            UmaCareerPauseDates.LoadLegacy(manualFirstArc,false,false);
            UmaCareerPauseDates.LoadLegacy(manualFinalArc,false,true);
            handoffOptions.Children.Add(manualFirstArc);handoffOptions.Children.Add(manualFinalArc);
            handoffOptions.Children.Add(presetDates);
            careerOptions.Children.Add(new Expander {Name="PacerManualHandoffOptions",Header="人工交接 · 到指定日期暂停",Content=handoffOptions});
        }
        var advanced = new StackPanel { Spacing = 10, Margin = new Thickness(0,10,0,0) };
        advanced.Children.Add(Field("黄帽 SSR 突破数（0～4）", mei));
        advanced.Children.Add(Field("最多推进回合（1～72）", limit));
        advanced.Children.Add(retain);
        advanced.Children.Add(Label("默认只保存必要现场与回执；勾选后额外保存五页训练，回收规则以当前组件的维护说明为准，当前动作与续跑现场保留。", 12));
        careerOptions.Children.Add(new Expander { Header = "高级设置与记录保留", Content = advanced });
        configuration.Children.Add(careerOptions);
        configuration.Children.Add(midSkillSection);
        cutOptions.Children.Add(SearchablePicker("当前角色",cutCharacterSearch,cutCharacter,cutCharacters));
        var validationName=Field("流程验证角色名称",cutName); validationName.IsVisible=false;
        cutOptions.Children.Add(validationName);
        void CharacterChanged() {
            validationName.IsVisible=CutCharacter?.Manual==true;
            if(CutCharacter is { Manual:false } selected)cutName.Text=selected.CharacterName;
            cutDiscardFound.IsEnabled=CutCharacter?.CutPreset!=true;
            if(CutCharacter?.CutPreset==true)cutDiscardFound.IsChecked=false;
            cutCharacterHint.Text=CutCharacter?.CutPreset==true ? "历史配置（只读）" : "使用通用状态检查进行流程验证。";
            if(this.standaloneCutProfiles)cutCharacterHint.Text+=" 请与游戏当前角色保持一致。";
        }
        cutCharacter.SelectionChanged += (_,_) => CharacterChanged();
        CharacterChanged();
        cutOptions.Children.Add(cutCharacterHint);
        cutOptions.Children.Add(Field("使用卡组",cutDeck));
        cutOptions.Children.Add(SearchablePicker("指定借卡",cutBorrowSearch,cutBorrow,cutBorrowChoices));
        var borrowRequirements=new Grid { ColumnDefinitions=new("*,*"), ColumnSpacing=10 };
        borrowRequirements.Children.Add(Field("最低等级（1～50）",cutBorrowLevel));
        var breakField=Field("最低突破",cutBorrowBreak); Grid.SetColumn(breakField,1); borrowRequirements.Children.Add(breakField);
        cutOptions.Children.Add(borrowRequirements);
        cutSupportProfile=CreateSupportProfile(true,cutBorrowChoices);
        cutOptions.Children.Add(new Expander{Name="PacerCutSupportProfileSection",Header="本次实际卡组（可选填写）",Content=cutSupportProfile,IsExpanded=false});
        void BorrowChanged()=>borrowRequirements.IsEnabled=(cutBorrow.SelectedItem as UmaSupportChoice)?.CardId>0;
        cutBorrow.SelectionChanged+=(_,_)=>BorrowChanged(); BorrowChanged();
        cutOptions.Children.Add(Label(this.standaloneCutProfiles ? "当前育成的配卡保持原样；后续重开按此配置选卡，找不到合格借卡时停止。" : "首局请先按这些设置配好；后续重开自动选回卡组和借卡，找不到合格借卡时停止。",12));
        cutOptions.Children.Add(Field("最多尝试局数",cutAttempts));
        var resources=new Grid { ColumnDefinitions=new("*,*"), ColumnSpacing=10 };
        resources.Children.Add(Field("TP 药最多用几瓶",cutItems));
        var carrotField=Field("萝卜最多消耗多少",cutCarrots); Grid.SetColumn(carrotField,1); resources.Children.Add(carrotField);
        cutOptions.Children.Add(resources);
        cutOptions.Children.Add(Label("优先能量饮料30；药用完后才用允许的萝卜。0 表示不使用，不充值。",12));
        cutOptions.Children.Add(cutConfirmed);
        cutOptions.Children.Add(Label(this.standaloneCutProfiles ? "当前局计入本轮第1次；初级12月下无切则重开，确认有切立即保留并停止。" : "首局由你配好；初级12月下无切则停止重开，确认有切立即保留并停止。",12));
        var cutAdvanced=new StackPanel { Spacing=9, Margin=new Thickness(0,10,0,0) };
        var cutCheckRow=Field("检查方式",cutCheckMode); cutCheckRow.IsVisible=false; cutAdvanced.Children.Add(cutCheckRow);
        var cutIntervalRow=Field("每几回合补查（0 关闭周期补查）",cutInterval); cutIntervalRow.IsVisible=false; cutAdvanced.Children.Add(cutIntervalRow);
        cutCharacterMiss.IsVisible=false; cutOptions.Children.Add(cutCharacterMiss);
        cutTrainingFailure.IsVisible=false; cutOptions.Children.Add(cutTrainingFailure);
        cutDebutRetry.IsVisible=false; cutAdvanced.Children.Add(cutDebutRetry); cutAdvanced.Children.Add(cutRetain); cutDiscardFound.IsVisible=false; cutAdvanced.Children.Add(cutDiscardFound);
        cutDiscardFound.IsCheckedChanged+=(_,_)=>ApplyModePresentation();
        if(pacerCenter) {
            var notifications=new Button {Content="前往系统设置 · 消息推送"};
            notifications.Click+=(_,_)=>MaaUmaSettingsNavigation.Open(this,"notifications");
            cutAdvanced.Children.Add(notifications);
            cutAdvanced.Children.Add(Label("消息推送在系统设置中统一管理。",12));
        } else if(this.standaloneCutProfiles) {
            cutAdvanced.Children.Add(Label("PushPlus token（可选，三组配置共用）"));
            cutAdvanced.Children.Add(cutPushToken);
            var pushActions=new WrapPanel();
            foreach(var button in new[]{pushSave,pushTest,pushClear}){button.Margin=new Thickness(0,0,8,6);pushActions.Children.Add(button);}
            cutAdvanced.Children.Add(pushActions);cutAdvanced.Children.Add(pushStatus);
            cutAdvanced.Children.Add(Label("直接填写并保存，无需令牌文件。只有点击测试按钮才会发送测试通知。",12));
            pushSave.Click+=async(_,_)=>await PushCommand("save");
            pushClear.Click+=async(_,_)=>await PushCommand("clear");
            pushTest.Click+=async(_,_)=>await PushCommand("test");
            cutPushToken.TextChanged+=(_,_)=>{
                if(!string.IsNullOrWhiteSpace(cutPushToken.Text)){pushStatus.Text="令牌尚未保存。";savePreset.Content="保存配置";}
            };
        } else cutAdvanced.Children.Add(PathField("PushPlus 令牌文件（可选）",cutTokenFile,false));
        if(!this.standaloneCutProfiles)cutAdvanced.Children.Add(PathField("复用目标和配卡资料（可选）",cutTemplate,true));
        cutOptions.Children.Add(new Expander { Header="通知与记录设置", Content=cutAdvanced });
        aiStatus.RequestAsync=request=>bridge.Request(request);
        aiSection=new Expander {Name="PacerAiSection",Header="AI 决策 · 测试版",
            Content=new StackPanel {Spacing=16,Children={aiOptions,aiStatus}},IsVisible=false};
        cutOptions.Children.Add(aiSection);
        aiOptions.RefreshStatus=()=>bridge.Request(new JObject {["action"]="ai_schema"});
        aiOptions.ConfigureConnection=async request=> {
            var response=await bridge.Request(request);
            if(response["ai_status"] is JObject status)aiStatus.Render(status);
            else await aiStatus.RefreshAsync();
            return response;
        };
        aiOptions.Changed+=()=> {
            aiStatus.SetSelectedMode((string?)aiOptions.Read()["mode"]);
            if(!applying && (IsCut||pacerCenter) && string.IsNullOrEmpty((records.SelectedItem as Choice)?.Path))
            {cutDraft=Options();if(standaloneCutProfiles)savePreset.Content="保存配置";}
        };
        decisionPreferencesSection=new Expander {Name="PacerDecisionPreferences",Header="自定义取舍 · 测试版",
            Content=decisionPreferences,IsVisible=false};
        cutOptions.Children.Add(decisionPreferencesSection);
        decisionPreferences.Changed+=()=> {
            if(!applying && (IsCut||pacerCenter) && string.IsNullOrEmpty((records.SelectedItem as Choice)?.Path))
            {cutDraft=Options();if(standaloneCutProfiles)savePreset.Content="保存配置";}
        };
        configuration.Children.Add(cutOptions);
        continuationSection = new Expander { Name="PacerContinuationSection",
            Header="续养筛选 · 测试版", Content=continuation, IsVisible=false };
        configuration.Children.Add(continuationSection);
        continuation.EnabledChanged+=()=> {
            if(!applying&&continuation.EnabledForRun)unsubmittedContinuationDrafts.Remove((Mode,presetId));
            ApplyModePresentation();
        };
        var runtime = new StackPanel { Spacing = pacerCenter ? 5 : 16 };
        var runtimeHeading=new WrapPanel {Name="PacerRuntimeHeading",Orientation=Orientation.Horizontal};
        var runtimeTitle=Label("运行现场",18);
        if(pacerCenter){OverviewTextStyle(runtimeTitle,18);runtimeTitle.FontWeight=FontWeight.SemiBold;}
        runtimeTitle.Margin=new Thickness(0,0,10,pacerCenter?0:5);
        runtimeTitle.VerticalAlignment=VerticalAlignment.Center;
        runtimeHeading.Children.Add(runtimeTitle);
        runtime.Children.Add(runtimeHeading);
        if(!pacerCenter)runtime.Children.Add(stateText);
        runtime.Children.Add(manualHandoffStatus);
        runtime.Children.Add(career);
        if(!pacerCenter)cutRuntime.Children.Add(cutProgress);
        foreach(var label in new[] {cutTiming,cutCheck,cutResources,cutNotification})cutRuntime.Children.Add(label);
        runtime.Children.Add(cutRuntime);
        ssSieveRuntime.Name="PacerSsSieveRuntime";ssSieveRuntime.IsVisible=false;runtime.Children.Add(ssSieveRuntime);
        currentStep.Name="PacerCurrentStep";action.Name="PacerRuntimeExplanation";log.Name="PacerRuntimeDetails";
        date.Name="PacerCurrentTurnProgress";
        if(pacerCenter) {
            OverviewTextStyle(career,18);OverviewTextStyle(date,13,PacerPolishTheme.Sub);OverviewTextStyle(currentStep,13,PacerPolishTheme.Sub);
            date.VerticalAlignment=currentStep.VerticalAlignment=VerticalAlignment.Center;
            date.Margin=new Thickness(0,0,8,0);
            runtimeHeading.Children.Add(date);runtimeHeading.Children.Add(currentStep);
            runtime.Children.Add(BuildOverviewProgressBars());
            // Keep the compact legacy text controls for diagnostics and older views.
            realtimeLuckSummary.IsVisible=false;
        } else {runtime.Children.Add(date);runtime.Children.Add(stats);runtime.Children.Add(currentStep);}
        var stopReasonHeader=new WrapPanel {Name="PacerStopReasonHeader",Orientation=Orientation.Horizontal};
        var stopReasonTitle=Label(pacerCenter?"决策与停机记录":"运行说明 / 停机原因",pacerCenter?18:12);
        stopReasonTitle.Margin=new Thickness(0,0,10,5);
        stopReasonTitle.VerticalAlignment=VerticalAlignment.Center;
        stopReasonHeader.Children.Add(stopReasonTitle);
        if(pacerCenter) {
            submitStopReport.Click+=async(_,_)=>await SubmitStopReportAsync();
            exportStopDiagnostics.Bind(
                ()=>MaaUmaNativeStopDiagnosticsButton.Target(snapshot,currentRecord,Mode,
                    snapshot["endpoint"] is JValue {Type:JTokenType.String} exportEndpoint ? exportEndpoint.Value<string>()??"" : ""),
                request=>bridge.Request(request));
            exportStopDiagnostics.Margin=new Thickness(0,0,8,5);
            submitStopReport.Margin=new Thickness(0,0,8,5);
            stopReasonHeader.Children.Add(exportStopDiagnostics);
            stopReasonHeader.Children.Add(submitStopReport);
        }
        if(!pacerCenter) {
            runtime.Children.Add(stopReasonHeader);
            runtime.Children.Add(action); runtime.Children.Add(lastSegmentText); runtime.Children.Add(timing);
        }
        midSkillRuntimeStatus.Name="PacerMidSkillRuntimeStatus";midSkillRuntimeStatus.IsVisible=false;
        if(!pacerCenter)runtime.Children.Add(midSkillRuntimeStatus);
        continuationStatus.Name="PacerContinuationStatus";
        continuationStatus.IsVisible=false;
        if(!pacerCenter)runtime.Children.Add(continuationStatus);
        continuationResults = new Expander { Name="PacerContinuationResults", Header="续养节点结果",
            Content=continuationDetails, IsVisible=false };
        if(!pacerCenter)runtime.Children.Add(continuationResults);
        var detailedRecords=new Expander { Header = "查看详细记录", Content = log };
        PacerPolishTheme.StyleContentExpander(detailedRecords, "查看详细记录");
        if(!pacerCenter)runtime.Children.Add(detailedRecords);
        var openRecords = new Button { Content = "查看记录位置" };
        openRecords.Click += (_,_) => {
            var selected=(records.SelectedItem as Choice)?.Path;
            var folder=string.IsNullOrEmpty(selected) ? runRoot : selected;
            if(!string.IsNullOrEmpty(folder)) {
                System.IO.Directory.CreateDirectory(folder);
                Process.Start(new ProcessStartInfo(folder) { UseShellExecute=true });
            }
        };
        if(pacerCenter) {
            // The existing report buttons and handlers are reparented, not duplicated.
            stopReasonHeader.Children.Clear();
            overviewMetricsCard=BuildOverviewMetricsCard();
            overviewRecordsCard=BuildOverviewRecordsCard(stopReasonTitle,detailedRecords,openRecords);
            runtimeCard=PacerPolishTheme.Card(runtime,12);
        } else {
            runtime.Children.Add(openRecords);
            runtimeCard=Card(runtime);
        }
        configCard = pacerCenter ? CenterCard(configuration) : Card(configuration);
        runtimeCard.Margin = new Thickness(16,0,0,0);
        body.Children.Add(configCard); Grid.SetColumn(runtimeCard,1); body.Children.Add(runtimeCard);
        var scroller = new ScrollViewer { Name="PacerPageScroller", Content = body, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled };
        Grid.SetRow(scroller,2); root.Children.Add(scroller);
        var bottom = new StackPanel { Name="PacerFooter",Margin = new Thickness(0,10,0,0),Spacing=5 };
        var buttons = footerButtons = new WrapPanel { Name="PacerFooterButtons",Orientation = Orientation.Horizontal,
            HorizontalAlignment=HorizontalAlignment.Stretch };
        if(pacerCenter){buttons.Children.Add(resumeWorkflowSnapshot);buttons.Children.Add(manualUafFinish);buttons.Children.Add(resumeRecord);buttons.Children.Add(continueFound);buttons.Children.Add(resumeManualHandoff);}
        buttons.Children.Add(start);
        if(pacerCenter)buttons.Children.Add(afterHome);
        buttons.Children.Add(pause);buttons.Children.Add(stop);
        if(pacerCenter)buttons.Children.Add(endUaf);
        afterHome.Click+=(_,_)=>ToggleHomePause();
        endUaf.Click+=async (_,_)=>await EndRunningSeries();
        resumeRecord.Click+=async(_,_)=>await ResumeSavedCareer();
        continueFound.Click+=async(_,_)=>await ContinueFoundCareer();
        resumeManualHandoff.Click+=async(_,_)=>await ResumeManualHandoff();
        resumeWorkflowSnapshot.Click+=async(_,_)=>await ResumeWorkflowSnapshot();
        manualUafFinish.Click+=async(_,_)=>await ConfirmUafFinishAsync();
        newCareerAfterHandoff.IsCheckedChanged+=(_,_)=> {
            if(applying)return;
            if(newCareerAfterHandoff.IsChecked==true&&CanChooseNewCareer(context())) {
                newCareerHandoffRun=HandoffCareerRoot;
                newCareerHandoffPoint=HandoffPoint;
                newCareerHandoffEndpoint=(string?)snapshot?["endpoint"];
                hint.Text="已选择新建下一局；点击开始后使用当前配置，原局不会恢复。";
            } else {newCareerHandoffRun=null;newCareerHandoffEndpoint=null;newCareerHandoffPoint=default;}
            Render(context());
        };
        foreach(var button in buttons.Children.OfType<Button>())
        {
            button.Margin=new Thickness(0,0,8,5);
            button.VerticalAlignment=VerticalAlignment.Top;
            button.Height=36;
            button.MinHeight=36;
            button.Padding=new Thickness(12,5);
        }
        if(pacerCenter) {
            newCareerAfterHandoff.Content=Label("旧局已手动结束，按当前配置开始新一轮");
            title.Children.Remove(subtitle);title.Children.Remove(overviewProgress);title.Children.Remove(overviewEquipment);
            title.IsVisible=false;root.Children.Add(title);
            root.Children.Add(BuildOverviewStatusCard(buttons));
            root.RowDefinitions=new("Auto,0,*,0");
            root.Margin=new Thickness(24,20,24,14);
        } else bottom.Children.Add(buttons);
        hint.MaxLines=2;
        hint.TextTrimming=TextTrimming.CharacterEllipsis;
        ToolTip.SetTip(hint,hint.Text);
        hint.PropertyChanged+=(_,change)=> {
            if(change.Property==TextBlock.TextProperty){ToolTip.SetTip(hint,hint.Text);if(pacerCenter)ToolTip.SetTip(stateText,hint.Text);}
        };
        if(!pacerCenter) {
            bottom.Children.Add(hint);
            bottom.Children.Add(Label("停止脚本会保留育成 · 切换页面后任务继续",12));
            Grid.SetRow(bottom,3); root.Children.Add(bottom);
        }
        Content = root;
        start.Click += async (_,_) => await Submit("start");
        pause.Click += async (_,_) => await Submit("pause");
        stop.Click += async (_,_) => await Submit("stop");
        savePreset.Click+=async(_,_)=>await SavePreset();
        ConnectStrategyRevisionSelector();
        presetSlots.SelectionChanged+=async(_,_)=> {
            var selectedId=presetSlots.SelectedIndex+1;
            if(!applying && !presetBusy && selectedId is >=1 and <=3 && selectedId!=presetId)
                await SwitchPreset(selectedId);
        };
        records.SelectionChanged += (_,_) => {
            if (!applying && records.SelectedItem is Choice selected)
                ApplySettings(IsCut && string.IsNullOrEmpty(selected.Path) && cutDraft!=null ? cutDraft : selected.Settings);
        };
        mode.SelectionChanged += async (_,_) => {
            if(applying)return;
            if(pacerCenter)await SwitchMode(mode.SelectedIndex);
            else {ApplyModePresentation();await Refresh();}
        };
        cutConfirmed.IsCheckedChanged += (_,_) => { if(snapshot!=null)Render(context()); };
        ApplyModePresentation();
        if(this.standaloneCutProfiles)cutConfirmed.IsVisible=false;
        // Remember the new-batch form, including edits made while the first
        // background list request is still pending. Polling is not a reset.
        foreach(var input in new Control[] {cutCharacter,cutName,cutDeck,cutBorrow,cutBorrowLevel,cutBorrowBreak,
            cutAttempts,cutItems,cutCarrots,cutCheckMode,cutInterval,cutDebutRetry,cutCharacterMiss,cutRetain,cutDiscardFound,
            cutTokenFile,cutTemplate,cutConfirmed})
            input.PropertyChanged+=(_,change)=> {
                if(!applying && IsCut && string.IsNullOrEmpty((records.SelectedItem as Choice)?.Path)
                    && change.Property.Name is "Text" or "SelectedIndex" or "SelectedItem" or "IsChecked")
                { cutDraft=Options();if(standaloneCutProfiles)savePreset.Content="保存配置"; }
            };
        if(pacerCenter)foreach(var input in new Control[]{careerCharacter,careerCharacterName,careerDeck,careerBorrow,careerBorrowLevel,
            careerBorrowBreak,risk,mei,limit,retain,manualFirstArc,manualFinalArc}.Concat(targets.Values))
            input.PropertyChanged+=(_,change)=> {
                if(!applying&&!IsCut&&change.Property.Name is "Text" or "SelectedIndex" or "SelectedItem" or "IsChecked")savePreset.Content="保存配置";
            };
        midSkillLearning.SaveRequested=async()=> {
            await SavePreset();
            midSkillLearning.SetSavedMessage(commandError==null
                ? $"{(IsCut?"历史模式（只读）":"自动育成")} · 配置{presetId}已保存，下次开始生效；续跑沿用原局配置。"
                : "保存未完成："+commandError);
        };
        midSkillLearning.Changed+=()=> {
            if(applying)return;
            midSkillSummary.Text=IsCut?midSkillLearning.Summary:midSkillLearning.Summary+" · "+arcSkillPolicy.Summary;
            cutDraft=Options(); if(standaloneCutProfiles)savePreset.Content="保存配置";
        };
        arcSkillPolicy.Changed+=()=> {
            if(applying)return;
            midSkillSummary.Text=IsCut?midSkillLearning.Summary:midSkillLearning.Summary+" · "+arcSkillPolicy.Summary;
            cutDraft=Options(); if(standaloneCutProfiles)savePreset.Content="保存配置";
        };
        SizeChanged += (_,_) => Reflow();
        Loaded += async (_,_) => { timer.Start(); if (pacerCenter) uafRefreshWakeTimer.Start(); await Refresh();
            if(standaloneCutProfiles&&!pacerCenter)try {var info=await bridge.Request(new JObject {["action"]="pushplus_settings"});if(string.IsNullOrWhiteSpace(cutPushToken.Text))pushStatus.Text=(string?)info["message"] ?? "可直接填写推送令牌。";}
                catch {pushStatus.Text="推送设置暂未读取，可以重新填写后保存。";}
        };
        Unloaded += (_,_) => {
            if(!settingsHostedSeparately) {timer.Stop();uafRefreshWakeTimer.Stop();schemaAttempts.Clear();}
        }; // Presentation only. No stop request.
        timer.Tick += RuntimeTimerTick;
        uafRefreshWakeTimer.Tick += UafRefreshWakeTimerTick;
    }
}
