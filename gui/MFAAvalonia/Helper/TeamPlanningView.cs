using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Threading;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>A team is N members with separate drafts. No game or finished-library writes.</summary>
public sealed partial class TeamPlanningView : UserControl
{
    private sealed record Choice(string Id,string Label,JObject? Row=null){public override string ToString()=>Label;}
    private readonly Func<JObject,Task<JObject>> request;
    private readonly Action<string,string>? openEmbeddedToolbox;
    private readonly TextBox description=new(){Name="TeamPlanningDescription",AcceptsReturn=true,MinHeight=76,MaxLength=2000,TextWrapping=TextWrapping.Wrap,Watermark="例如：国服大赛，东京草地 2400 米，优先已有角色。"};
    private readonly TeamPlanningRequirementsEditor requirementsEditor=new();
    private readonly TextBlock status=TeamPlanningUi.Note("写下比赛目标，或选一个示例开始。"),clarifications=TeamPlanningUi.Note(""),contextStatus=TeamPlanningUi.Note("正在读取本地规划账号…");
    private readonly TextBox guideUrls=new(){Name="TeamGuideUrls",AcceptsReturn=true,MinHeight=56,MaxLength=6000,TextWrapping=TextWrapping.Wrap,Watermark="粘贴攻略链接，每行一个"};
    private readonly Button parse=new(){Name="TeamRequirementsParse",Content="整理 / 更新需求卡"},localResearch=new(){Name="TeamResearchLocal",Content="仅查本地参考"},networkResearch=new(){Name="TeamResearchNetwork",Content="读取链接 / 检索攻略"},propose=new(){Name="TeamAiPropose",Content="生成一套团队方案"},refresh=new(){Name="TeamContextRefresh",Content="刷新账号与本地资料"},save=new(){Name="TeamDraftSave",Content="保存团队草稿"},load=new(){Name="TeamDraftLoad",Content="载入团队草稿"};
    private readonly ComboBox account=new(){Name="TeamPlanningAccount",HorizontalAlignment=HorizontalAlignment.Stretch},savedTeams=new(){Name="TeamSavedDrafts",HorizontalAlignment=HorizontalAlignment.Stretch,PlaceholderText="选择本地团队草稿"};
    private readonly TextBox teamName=new(){Name="TeamDraftName",Watermark="团队草稿名称"};
    private readonly WrapPanel members=new(){Name="TeamMemberCards"};
    private readonly StackPanel sources=new(){Name="TeamResearchSources",Spacing=7},seedCandidates=new(){Name="TeamMemberSeedCandidates",Spacing=7};
    private readonly TextBlock teamSummary=TeamPlanningUi.Note("尚未生成团队方案。"),memberHeading=TeamPlanningUi.Title("选择成员后，在这里匹配种马",17);
    private readonly Button match=new(){Name="TeamMemberSeed",Content="为此成员匹配种马"};
    private readonly Button sendToDeckToolbox=new(){Name="TeamMemberSendToDeckToolbox",Content="→ 送入配卡与 SP 预算"};
    private readonly Border memberWorkspace=new(){Name="TeamMemberWorkspace",IsVisible=false};
    // The unchanged persistence/member partials still call the former two-tab
    // navigation API. Keep a non-visual adapter until those callers are migrated.
    private sealed class LegacyWorkspaceNavigation(TeamPlanningView owner)
    {
        public object? ItemsSource => null; // There are no tab headers to update.
        public int SelectedIndex { set { if(value==1)owner.DispatcherPost("TeamResultSection");else owner.FocusDescription(); } }
        public Vector Offset { set { if(value==default)owner.DispatcherPost("TeamResultSection"); } }
    }
    private readonly LegacyWorkspaceNavigation workspaces;
    private LegacyWorkspaceNavigation teamScroll => workspaces;
    private readonly ScrollViewer planningScroll=new(){Name="TeamPlanningScroll",HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,HorizontalContentAlignment=HorizontalAlignment.Stretch};
    private readonly Expander memberDetails=new(){Name="TeamCurrentMemberDetails",Header="当前成员 · 目标、技能、配卡与缺口",IsExpanded=false};
    private readonly Expander candidatePanel=new(){Name="TeamSeedCandidatesPanel",Header="种马候选",IsExpanded=false,IsVisible=false};
    private readonly Expander draftPanel=new(){Name="TeamDraftPersistence",Header="载入已保存的团队",IsExpanded=false};
    private readonly ParentLocalRouteView route;
    private readonly TeamPlanningInventoryEditor inventory;
    private readonly Dictionary<string,CheckBox> sourceChoices=new(StringComparer.Ordinal);
    private JObject planningState=new(),team=new(),requirements=new();
    private JObject? research,selectedMember;
    private JObject[] characters=[];
    private int generation,teamRevision;
    private bool busy,loading,loaded,suppressRoute,refreshingAccounts;
    private string researchContext="",displayedDescription="",displayedGuideUrls="";
    public TeamPlanningView(Func<JObject,Task<JObject>> request,UmaKnowledgeToolsClient? toolboxClient=null,Action<string,string>? openEmbeddedToolbox=null)
    {
        this.request=request;this.toolboxClient=toolboxClient;this.openEmbeddedToolbox=openEmbeddedToolbox;Name="TeamPlanningView";
        workspaces=new LegacyWorkspaceNavigation(this);
        PacerPolishTheme.Install(this);
        PacerPolishTheme.Bind(this,BackgroundProperty,PacerPolishTheme.Bg);
        PacerPolishTheme.Primary(propose);
        foreach(var button in new[]{parse,localResearch,networkResearch,refresh,save,load,match,sendToDeckToolbox,restoreDraft})PacerPolishTheme.Secondary(button);
        inventory=new TeamPlanningInventoryEditor(request,()=>AccountId);inventory.Changed+=()=>Invalidate("账号持有资料已变化，已有建议需要重新生成。",true);
        route=new ParentLocalRouteView(request,MemberContext,()=>[],RecordsSaved,memberMode:true);
        route.DraftChanged+=()=>{if(suppressRoute||selectedMember==null)return;StoreMemberRoute();Invalidate("成员系谱草稿已修改。",false);};
        var root=new Grid{RowDefinitions=new("Auto,Auto,*,Auto"),RowSpacing=6,Margin=new Thickness(0,8,0,0)};
        var toolbar=new StackPanel{Spacing=6};
        var title=new StackPanel{Spacing=2,VerticalAlignment=VerticalAlignment.Center,Children={
            TeamPlanningUi.Title("大赛团队规划",18),
            PacerPolishTheme.TextBlock("填比赛目标 → 可选补充攻略 → AI 生成 3 匹参考阵容 → 为每位成员单独配种马系谱",12,PacerPolishTheme.Sub)
        }};
        var bridge=BuildToolboxActions();
        var header=new Grid{ColumnDefinitions=new("*,Auto"),ColumnSpacing=8,Children={title,bridge}};
        Grid.SetColumn(bridge,1);
        toolbar.Children.Add(header);

        save.Content="保存草稿 / 方案";
        var openDraft=new Button{Name="TeamOpenSavedDrafts",Content="打开已保存的草稿"};
        PacerPolishTheme.Secondary(openDraft);
        openDraft.Click+=(_,_)=>{draftPanel.IsVisible=!draftPanel.IsVisible;draftPanel.IsExpanded=true;};
        refresh.Content="刷新本地资料";
        restoreDraft.Click+=async(_,_)=>await RestorePlanningDraft();
        var toolbarInputs=new Grid{ColumnDefinitions=new("*,*"),ColumnSpacing=5};
        toolbarInputs.ColumnDefinitions[0].MaxWidth=250;
        toolbarInputs.ColumnDefinitions[1].MaxWidth=280;
        account.MinWidth=140;
        teamName.MinWidth=130;
        toolbarInputs.Children.Add(account);
        Grid.SetColumn(teamName,1);
        toolbarInputs.Children.Add(teamName);
        var toolbarButtons=new WrapPanel{VerticalAlignment=VerticalAlignment.Center};
        foreach(var button in new[]{save,openDraft,refresh,restoreDraft})
        {
            button.FontSize=13;
            button.Padding=new Thickness(8,4);
            button.Margin=new Thickness(0,0,5,4);
            toolbarButtons.Children.Add(button);
        }
        var top=new Grid{Name="TeamFixedToolbar",ColumnDefinitions=new("*,Auto"),RowDefinitions=new("Auto"),ColumnSpacing=6,Children={toolbarInputs,toolbarButtons}};
        Grid.SetColumn(toolbarButtons,1);
        top.SizeChanged+=(_,e)=>{
            var stacked=e.NewSize.Width>0&&e.NewSize.Width<960;
            top.ColumnDefinitions=new(stacked?"*":"*,Auto");
            top.RowDefinitions=new(stacked?"Auto,Auto":"Auto");
            top.RowSpacing=stacked?5:0;
            Grid.SetColumn(toolbarButtons,stacked?0:1);
            Grid.SetRow(toolbarButtons,stacked?1:0);
        };
        toolbar.Children.Add(top);
        var persisted=new WrapPanel();savedTeams.Width=280;
        foreach(var control in new Control[]{savedTeams,load})control.Margin=new Thickness(0,0,8,5);
        load.Content="打开所选草稿";
        persisted.Children.Add(savedTeams);persisted.Children.Add(load);
        draftPanel.Content=persisted;draftPanel.IsVisible=false;toolbar.Children.Add(draftPanel);root.Children.Add(toolbar);
        var workflow=BuildPlanningWorkflow();Grid.SetRow(workflow,1);root.Children.Add(workflow);
        var workflowBody=new StackPanel{Spacing=8,Margin=new Thickness(0,0,0,12)};
        var goal=new StackPanel{Spacing=6};goal.Children.Add(TeamPlanningUi.Title("1  比赛目标",16));
        goal.Children.Add(TeamPlanningUi.Note("写下已知赛场和人数，未定条件可后补。"));
        var examples=new WrapPanel{Name="TeamGoalExamples"};
        void Example(string label,string text){var button=new Button{Content=label,Margin=new Thickness(0,0,8,4)};PacerPolishTheme.Secondary(button);button.Click+=(_,_)=>{description.Text=text;description.Focus();};examples.Children.Add(button);}
        Example("试试：有马 2500","国服，中山草地2500米，大赛3匹。跑法由AI推荐，优先已有角色和可借种马；未知条件先作参考。");
        Example("试试：LOH 三匹","国服LOH，准备3匹。赛场尚未确定，请先给参考阵容与需要补充的条件。");
        goal.Children.Add(examples);goal.Children.Add(description);
        parse.Content="手动整理描述";goal.Children.Add(new Expander{Name="TeamGoalDetails",Header="手动调整比赛条件（可选）",IsExpanded=false,
            Content=new StackPanel{Spacing=8,Children={parse,requirementsEditor,clarifications}}});workflowBody.Children.Add(PacerPolishTheme.Card(goal,12));
        var researchBody=new StackPanel{Spacing=6,Name="TeamResearchStep"};researchBody.Children.Add(TeamPlanningUi.Title("2  攻略参考（可选）",16));
        guideUrls.MinHeight=50;researchBody.Children.Add(guideUrls);
        var researchActions=new WrapPanel();foreach(var button in new[]{networkResearch,localResearch}){button.Margin=new Thickness(0,0,8,4);researchActions.Children.Add(button);}
        researchBody.Children.Add(researchActions);researchBody.Children.Add(TeamPlanningUi.Note("点击读取时联网。视频链接通常只提供标题和简介。"));
        researchBody.Children.Add(sources);workflowBody.Children.Add(PacerPolishTheme.Card(researchBody,12));
        workflowBody.Children.Add(new Expander{Name="TeamInventoryPanel",Header="补充账号角色与支援卡（可选，未录入保持未知）",Content=inventory,IsExpanded=false});
        var generate=new StackPanel{Name="TeamGenerateStep",Spacing=6};generate.Children.Add(TeamPlanningUi.Title("3  生成团队",16));
        generate.Children.Add(TeamPlanningUi.Note("点击后调用已配置的 AI 接口。默认 3 匹，可在比赛条件中改人数。"));
        propose.MinHeight=44;generate.Children.Add(propose);var inlineStatus=TeamPlanningUi.Note("");inlineStatus.Name="TeamGenerationInlineStatus";
        inlineStatus.Bind(TextBlock.TextProperty,status.GetObservable(TextBlock.TextProperty));generate.Children.Add(inlineStatus);workflowBody.Children.Add(PacerPolishTheme.Card(generate,12));
        var teamBody=new StackPanel{Spacing=8};teamBody.Children.Add(TeamPlanningUi.Title("4  成员系谱",16));teamBody.Children.Add(BuildEmptyTeam());
        teamSummary.MaxLines=2;teamSummary.TextTrimming=TextTrimming.CharacterEllipsis;memberHeading.MaxLines=2;
        teamBody.Children.Add(teamSummary);teamBody.Children.Add(members);
        var memberBody=new StackPanel{Spacing=8};var memberBar=new WrapPanel();memberHeading.MaxWidth=500;memberHeading.Margin=new Thickness(0,0,12,5);
        match.Margin=new Thickness(0,0,8,5);sendToDeckToolbox.Margin=new Thickness(0,0,0,5);
        memberBar.Children.Add(memberHeading);match.Content="为这个成员匹配种马";memberBar.Children.Add(match);memberBar.Children.Add(sendToDeckToolbox);memberBody.Children.Add(memberBar);
        memberBody.Children.Add(TeamPlanningUi.Note("点击节点可编辑已有、可借和待培养种马。每位成员单独保存系谱。"));
        candidatePanel.Content=seedCandidates;memberBody.Children.Add(candidatePanel);memberBody.Children.Add(route);memberBody.Children.Add(memberDetails);memberWorkspace.Child=memberBody;teamBody.Children.Add(memberWorkspace);
        var resultSection=PacerPolishTheme.Card(teamBody,12);resultSection.Name="TeamResultSection";
        workflowBody.Children.Add(resultSection);
        planningScroll.Content=workflowBody;
        Grid.SetRow(planningScroll,2);root.Children.Add(planningScroll);
        contextStatus.FontSize=11;contextStatus.MaxLines=2;Grid.SetRow(contextStatus,3);root.Children.Add(contextStatus);Content=root;
        members.Children.CollectionChanged+=(_,_)=>RefreshPlanningSteps();
        status.PropertyChanged+=(_,args)=>{if(args.Property==TextBlock.TextProperty)RefreshPlanningSteps();};
        RefreshPlanningSteps();
        description.TextChanged+=(_,_)=>{var value=description.Text??"";if(loading||value==displayedDescription)return;displayedDescription=value;Invalidate("描述已修改；可直接检索，会一起整理需求卡。",true);};requirementsEditor.Changed+=()=>{requirements=requirementsEditor.Read();Invalidate("需求卡已修改；可继续检索，待定项稍后补充。",true);};guideUrls.TextChanged+=(_,_)=>{var value=guideUrls.Text??"";if(loading||value==displayedGuideUrls)return;displayedGuideUrls=value;Invalidate("链接已修改，可直接读取链接；不必先填完需求卡。",true);};
        account.SelectionChanged+=async(_,_)=>{if(loading)return;StoreMemberRoute();selectedMember=null;memberWorkspace.IsVisible=false;FocusDescription();RefreshRouteEntries();Invalidate("规划账号已变化，请重新生成此账号的建议。",true);await inventory.Load();};
        parse.Click+=async(_,_)=>await ParseRequirements();localResearch.Click+=async(_,_)=>await RetrieveGuides(false);networkResearch.Click+=async(_,_)=>await RetrieveGuides(true);propose.Click+=async(_,_)=>await ProposeTeam();match.Click+=async(_,_)=>await MatchMember();sendToDeckToolbox.Click+=async(_,_)=>await SendPlanningToToolbox("sp");refresh.Click+=async(_,_)=>await LoadContext();save.Click+=async(_,_)=>await SaveTeam();load.Click+=async(_,_)=>await LoadTeam();
        Loaded+=async(_,_)=>{if(!loaded)await LoadContext();};
        account.ItemsSource=new[]{new Choice("","所有资料（参考方案，持有状态未知）")};account.SelectedIndex=0;
    }
    private string? AccountId=>(account.SelectedItem as Choice)?.Id is string id&&id.Length>0?id:null;
    private JObject BaseContext()=>new(){["account_id"]=AccountId,["library_id"]=planningState["library_id"]?.DeepClone(),["library_revision"]=planningState["library_revision"]?.DeepClone(),["inventory_revision"]=inventory.Revision,["include_unassigned"]=false};
    private JObject MemberContext(){var value=BaseContext();value["current_library_id"]=planningState["library_id"]?.DeepClone();if(team["library_id"]?.Type==JTokenType.String)value["library_id"]=team["library_id"]!.DeepClone();value["target_character_id"]=selectedMember?["character_id"]?.DeepClone();value["account_label"]=(account.SelectedItem as Choice)?.Label??"参考方案";return value;}
    private JObject Snapshot(){var value=BaseContext();value["requirements"]=requirementsEditor.Read();value["request_text"]=description.Text??"";value["guide_urls"]=new JArray(TeamPlanningUi.Tokens(guideUrls.Text));value["research_id"]=research?["research_id"]?.DeepClone();value["selected_source_ids"]=SelectedSourceIds();value["team"]=team.DeepClone();value["team_name"]=teamName.Text??"";value["selected_member_id"]=selectedMember==null?null:MemberId(selectedMember);value["current_member_route"]=selectedMember==null?null:route.ReadDraft();return value;}
    private void Invalidate(string message,bool dropResearch)
    {
        if(loading)return;generation++;seedCandidates.Children.Clear();candidatePanel.IsVisible=false;if(dropResearch)researchContext="";status.Text=message;RefreshPlanningSteps();
    }
    private void Lock(bool value){busy=value;foreach(var button in new[]{parse,localResearch,networkResearch,propose,match,refresh,save,load,restoreDraft})button.IsEnabled=!value;planningProgress.IsVisible=value;RefreshPlanningSteps();}
    private bool Current(JObject snapshot,int at)=>at==generation&&JToken.DeepEquals(snapshot,Snapshot());
    private static JObject Clone(JObject row)=>(JObject)row.DeepClone();
    public async Task LoadContext()
    {
        if(busy)return;Lock(true);var oldAccount=AccountId;var at=generation;try{
            var state=await request(new JObject{["action"]="parent_planning_state"});if(at!=generation){status.Text="账号或输入已变化，未套用刷新前的上下文。";return;}planningState=Clone(state);loading=true;try{var choices=new[]{new Choice("","所有资料（参考方案，持有状态未知）")}.Concat((state["accounts"] as JArray??new()).OfType<JObject>().Select(x=>new Choice(TeamPlanningUi.Str(x["id"]),TeamPlanningUi.Str(x["label"])))).ToArray();account.ItemsSource=choices;account.SelectedItem=choices.FirstOrDefault(x=>x.Id==oldAccount)??choices[0];}finally{loading=false;}
            contextStatus.Text="规划账号："+(account.SelectedItem as Choice)?.Label;generation++;seedCandidates.Children.Clear();researchContext="";
            await route.LoadCatalog();var catalog=await request(new JObject{["action"]="parent_planning_route_catalog"});characters=(catalog["characters"] as JArray??new()).OfType<JObject>().ToArray();RefreshRouteEntries();await inventory.Load();await ReadSavedTeams();loaded=true;status.Text="本地资料已刷新，可生成团队方案。";
        }catch(InvalidOperationException e){status.Text=e.Message;}catch{status.Text="部分本地资料暂不可用；已保留当前输入和草稿。";}finally{Lock(false);}
    }
    public async Task RefreshAccountsIfChangedAsync()
    {
        if(!loaded||busy||refreshingAccounts)return;
        refreshingAccounts=true;
        try
        {
            var oldAccount=AccountId;
            var state=await request(new JObject{["action"]="parent_planning_state"});
            var accountsChanged=!JToken.DeepEquals(state["accounts"],planningState["accounts"]);
            var entriesChanged=!JToken.DeepEquals(state["entries"],planningState["entries"]);
            var revChanged=!string.Equals(TeamPlanningUi.Str(state["library_revision"]),TeamPlanningUi.Str(planningState["library_revision"]),StringComparison.Ordinal);
            if(!accountsChanged&&!entriesChanged&&!revChanged)return;
            planningState=Clone(state);
            loading=true;
            try
            {
                var choices=new[]{new Choice("","所有资料（参考方案，持有状态未知）")}.Concat((state["accounts"] as JArray??new()).OfType<JObject>().Select(x=>new Choice(TeamPlanningUi.Str(x["id"]),TeamPlanningUi.Str(x["label"])))).ToArray();
                account.ItemsSource=choices;
                account.SelectedItem=choices.FirstOrDefault(x=>x.Id==oldAccount)??choices[0];
            }
            finally{loading=false;}
            RefreshRouteEntries();
            await inventory.Load();
            await ReadSavedTeams();
            status.Text="检测到账号或种马库资料更新，已自动同步账号与材料列表。";
        }
        catch (Exception failure)
        {
            LoggerHelper.Warning($"Could not refresh the team planning library: {failure.GetType().Name}");
        }
        finally{refreshingAccounts=false;}
    }
    private void RefreshRouteEntries()
    {
        contextStatus.Text="规划账号："+(account.SelectedItem as Choice)?.Label;
        var entries=(planningState["entries"] as JArray??new()).OfType<JObject>().Where(x=>AccountId==null||TeamPlanningUi.Str(x["owner_account_id"])==AccountId||(x["borrowable_by"] as JArray??new()).Any(v=>TeamPlanningUi.Str(v)==AccountId)).ToArray();suppressRoute=true;try{route.SetEntries(entries);}finally{suppressRoute=false;}
    }
    public async Task ParseRequirements()
    {
        if(busy)return;var snapshot=Snapshot();var at=generation;Lock(true);status.Text="正在整理比赛需求…";try{
            var command=new JObject{["action"]="team_requirements_parse",["request_text"]=(description.Text??"").Trim()};var overrides=ReadPlanningOverrides();if(overrides.Properties().Any())command["overrides"]=overrides;var response=await request(command);if(!Current(snapshot,at)){status.Text="输入或账号已变化，旧需求未套用；请重新整理。";return;}
            requirements=response["requirements"] as JObject??new();loading=true;try{requirementsEditor.LoadPreservingEdits(requirements);}finally{loading=false;}generation++;researchContext="";RenderClarifications(response);status.Text=(response["conflicts"] as JArray)?.Count>0?"需求里有几处条件需要核对；也可以先读取攻略帮助确认。":"需求卡已整理，待定项可由攻略补充；可以继续检索。";
        }catch(InvalidOperationException e){status.Text=e.Message;}catch{status.Text="需求整理未完成，输入已保留。";}finally{Lock(false);}
    }
    private void RenderClarifications(JObject response)
    {
        var lines=new List<string>();foreach(var item in (response["clarification_questions"] as JArray??new())){var question=item is JObject row?TeamPlanningUi.Str(row["question"]):TeamPlanningUi.Str(item);if(question.Length>0)lines.Add("可补充（不影响先检索）："+question);}foreach(var item in (response["conflicts"] as JArray??new()))lines.Add("条件需核对："+(item is JObject row?TeamPlanningUi.Str(row["message"]):TeamPlanningUi.Str(item)));foreach(var item in (response["assumptions"] as JArray??new()))lines.Add("按此理解："+TeamPlanningUi.Str(item));clarifications.Text=string.Join("\n",lines.Where(x=>x.Length>0));
    }
    public async Task RetrieveGuides(bool allowNetwork)
    {
        if(busy)return;var snapshot=Snapshot();var at=generation;var overrides=ReadPlanningOverrides();Lock(true);status.Text=allowNetwork?"正在整理描述并读取链接或检索攻略…":"正在整理描述并读取本地参考…";try{
            var parsed=await request(new JObject{["action"]="team_requirements_parse",["request_text"]=description.Text??"",["overrides"]=overrides.DeepClone()});
            if(!Current(snapshot,at)){status.Text="描述或需求已变化，未采用旧的整理结果；可以重新检索。";return;}
            requirements=Clone(parsed["requirements"] as JObject??new());loading=true;try{requirementsEditor.LoadPreservingEdits(requirements);requirementsEditor.ApplyDefaultTeamSize(TeamPlanningUi.Int(requirements["team_size"])??3);requirements=requirementsEditor.Read();}finally{loading=false;}
            RenderClarifications(parsed);researchContext="";generation++;snapshot=Snapshot();at=generation;
            overrides=ReadPlanningOverrides();
            var command=new JObject{["action"]="team_guides_retrieve",["requirements"]=requirementsEditor.Read(),["request_text"]=description.Text??"",["guide_urls"]=new JArray(TeamPlanningUi.Tokens(guideUrls.Text)),["allow_network"]=allowNetwork};if(overrides.Properties().Any())command["overrides"]=overrides.DeepClone();
            var response=await request(command);if(!Current(snapshot,at)){status.Text="检索期间需求或账号变化，旧结果未采用。";return;}
            if(response["requirements"] is JObject canonical){requirements=Clone(canonical);loading=true;try{requirementsEditor.LoadPreservingEdits(requirements);}finally{loading=false;}}
            research=Clone(response);RenderResearch(response);researchContext=requirementsEditor.Read().ToString();generation++;status.Text=ResearchSummary(response);
        }catch(InvalidOperationException e){status.Text=e.Message;}catch{status.Text="检索暂未完成；当前本地参考与链接已保留。";}finally{Lock(false);}
    }
    private static string ResearchSummary(JObject response)
    {
        var guides=(response["guides"] as JArray??new()).OfType<JObject>().ToArray();var facts=(response["facts"] as JArray??new()).Count;
        if(guides.Length==0)return facts>0?$"已读取 {facts} 项本地参考；本次尚未取得攻略来源。可补充链接后重试，或先做参考方案。":"本次还没找到可引用资料。可以补充攻略链接后重试，待定项不会阻止检索。";
        var pages=guides.Count(x=>TeamPlanningUi.Str(x["content_scope"])=="public_page_text");
        return pages>0?$"找到 {guides.Length} 条来源，其中 {pages} 条已取得公开页面文字；请勾选本次采用的来源，再生成团队。":$"找到 {guides.Length} 条来源资料，但尚未取得攻略正文（可能仅有摘要或视频页面信息）；可核对后选择，或补充文字攻略链接。";
    }
    private void RenderResearch(JObject response)
    {
        var selected=sourceChoices.Where(x=>x.Value.IsChecked==true).Select(x=>x.Key).ToHashSet(StringComparer.Ordinal);
        sources.Children.Clear();sourceChoices.Clear();
        var facts=(response["facts"] as JArray??new()).OfType<JObject>().ToArray();
        if(facts.Length>0){var factsBody=new StackPanel{Spacing=6};foreach(var fact in facts){factsBody.Children.Add(TeamPlanningUi.Title(TeamPlanningUi.Str(fact["title"]),13));factsBody.Children.Add(TeamPlanningUi.Note(TeamPlanningUi.Str(fact["snippet"])));}sources.Children.Add(new Expander{Header=$"本地参考 · {facts.Length} 项（展开查看）",Content=factsBody,IsExpanded=false});}
        foreach(var row in (response["guides"] as JArray??new()).OfType<JObject>()){
            var id=TeamPlanningUi.Str(row["source_id"]);var applicability=row["applicability"] as JObject;
            var title=TeamPlanningUi.Note(TeamPlanningUi.Str(row["title"]));title.FontWeight=FontWeight.SemiBold;title.MaxLines=2;title.TextTrimming=TextTrimming.CharacterEllipsis;
            var check=new CheckBox{Name="TeamSourceSelect",Content=title,IsChecked=selected.Contains(id),IsEnabled=id.Length>0,HorizontalContentAlignment=HorizontalAlignment.Stretch};
            if(id.Length>0){sourceChoices[id]=check;check.IsCheckedChanged+=(_,_)=>Invalidate("采用的资料已变化；可直接重新生成。",false);}
            var scope=TeamPlanningUi.Str(row["content_scope"]) switch{"public_page_text"=>"网页正文","video_page_metadata_only"=>"仅视频标题 / 简介","search_metadata_only"=>"仅搜索摘要",_=>"内容范围待核对"};
            var date=TeamPlanningUi.Str(row["date"]);var body=new StackPanel{Spacing=5};body.Children.Add(check);body.Children.Add(TeamPlanningUi.Note(scope+" · "+(date.Length>0?date:"日期未标注")));
            var detail=new StackPanel{Spacing=5};detail.Children.Add(TeamPlanningUi.Note("页面摘要："+TeamPlanningUi.Str(row["snippet"])));detail.Children.Add(TeamPlanningUi.Note("链接："+TeamPlanningUi.Str(row["url"])));
            var server=TeamPlanningUi.Str(row["server"]) switch{"cn"=>"国服","jp"=>"日服","tw"=>"台服",_=>"未标注"};detail.Children.Add(TeamPlanningUi.Note("来源服务器："+server+"；具体适用条件请结合资料日期核对。"));
            var reasons=TeamPlanningUi.Lines(applicability?["reasons"]);if(reasons.Length>0)detail.Children.Add(TeamPlanningUi.Note(reasons));
            body.Children.Add(new Expander{Name="TeamSourceDetails",Header="查看摘要、链接与适用范围",Content=detail,IsExpanded=false});sources.Children.Add(TeamPlanningUi.Card(body));
        }
        foreach(var error in (response["errors"] as JArray??new()))sources.Children.Add(TeamPlanningUi.Note("读取提示："+(error is JObject row?TeamPlanningUi.Str(row["message"]):TeamPlanningUi.Str(error))));
        if(sourceChoices.Count==0)sources.Children.Add(TeamPlanningUi.Note("未选攻略也可以继续；将用本地资料生成带未知条件的参考方案。"));
    }
}
