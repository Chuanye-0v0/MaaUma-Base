using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Documents;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Avalonia.Platform.Storage;
using Avalonia.Threading;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>Local draft and read-only backend assessment; ownership is never inferred by this view.</summary>
public sealed partial class ParentLocalRouteView : StackPanel
{
    private static readonly string[] Keys=["parent_a","gp_a1","gp_a2","parent_b","gp_b1","gp_b2"];
    private static readonly string[] Titles=["亲代 A","祖辈 A1","祖辈 A2","亲代 B","祖辈 B1","祖辈 B2"];
    private sealed record Choice(string Id,string Label,JObject? Row=null){public override string ToString()=>Label;}
    private readonly Func<JObject,Task<JObject>> request;
    private readonly Func<JObject> context;
    private readonly Func<string?[]> familyParents;
    private readonly Func<Task> recordsSaved;
    private readonly Func<JObject>? externalGoals;
    private readonly bool memberMode;
    private readonly TextBlock scope=Note("本地资料参考；请先在上方选择规划账号与育成目标。"),status=Note("先选择成品或待培养角色，再核对路线。"),aptitude=Note("适性缺星尚未核对。"),ready=Note("");
    private readonly ParentPlanningAiPanel aiPanel;
    private readonly ParentExternalRoutePanel externalPanel;
    private readonly AutoPairPanel autoPairPanel;
    private JObject[] characters=[],entries=[],aptitudeProfiles=[];
    private JObject? cachedDraft;private bool loading,busy,catalogLoaded;private int generation;private string priorContext="",catalogueLibraryId="";
    private bool ForeignLibrary=>Str(context()["library_id"]) is string selected&&selected.Length>0&&(Str(context()["current_library_id"]) is string current&&current.Length>0?selected!=current:catalogueLibraryId.Length>0&&selected!=catalogueLibraryId);
    public bool HasManualReferences=>slots.Any(s=>s.IsManualReference);
    public event Action? DraftChanged;
    public ParentLocalRouteView(Func<JObject,Task<JObject>> request,Func<JObject> context,Func<string?[]> familyParents,
        Func<Task> recordsSaved,bool memberMode=false,Func<JObject>? externalGoals=null,Func<string[],Task>? sendWhiteSkillsToDeck=null)
    {
        this.request=request;this.context=context;this.familyParents=familyParents;this.recordsSaved=recordsSaved;this.memberMode=memberMode;
        this.externalGoals=externalGoals;
        redFactorChoices=GridSpecs.Select(x=>new Choice(x.FactorKey,x.Label)).ToArray();
        Name="ParentLocalRoute";Spacing=8;Margin=new Thickness(0,4,0,0);
        PacerPolishTheme.Install(this);
        PacerPolishTheme.Bind(this,TextElement.ForegroundProperty,PacerPolishTheme.Text);
        PacerPolishTheme.Bind(this,BackgroundProperty,PacerPolishTheme.Bg);
        scope.IsVisible=!memberMode;
        var title=Heading("本地系谱路线");
        title.FontSize=16;
        var editTarget=new Button{Content="设置育成目标与十格适性"};
        CompactSecondary(editTarget);
        editTarget.Click+=(_,_)=>ShowTargetEditor();

        var steps=new StackPanel{Spacing=4,Children={
            scope,
            Note(memberMode ? "1  确认成员衣装，设置开局适性。局中追 S 在下方选择。"
                            : "1  选择育成角色和衣装，设置开局适性。局中追 S 在下方选择。"),
            Note("2  选择亲代与祖辈。待培养节点可设 1~3★ 目标与第 4/5 层红星预算；成品沿用祖辈快照。"),
            Note("3  核对缺星、胜场和相性，再保存路线。")
        }};
        var help=new Expander{Header="? 三步说明",IsExpanded=false,Padding=new Thickness(6,2),
            HorizontalAlignment=HorizontalAlignment.Stretch,Content=steps};
        var import=new Button{Name="LocalRouteImportFamily",Content="从已载入家系带入成品",IsVisible=!memberMode};
        CompactSecondary(import);
        import.Click+=(_,_)=>{ImportFamily();DraftChanged?.Invoke();};
        var actions=new WrapPanel{Children={title,editTarget,import}};
        title.Margin=new Thickness(0,5,12,4);
        editTarget.Margin=new Thickness(0,0,6,4);
        import.Margin=new Thickness(0,0,6,4);
        var guide=new StackPanel{Spacing=4,Children={actions,help}};
        if(memberMode)workspace.MaxWidth=1480;
        Children.Add(PacerPolishTheme.Card(guide,10));
        Children.Add(BuildChaseSBar());

        cells=GridSpecs.Select(spec=>new AptitudeCell(this,spec)).ToArray();
        BuildTenGridUi();
        targetInspector.Children.Add(targetCharacterEditor);
        targetInspector.Children.Add(Field("育成目标衣装（用于自动基准参考）",targetVariant));
        targetInspector.Children.Add(PacerPolishTheme.Card(tenGridSection,10));
        targetInspector.Children.Add(Note("十格适性表来自本地先天适性参考（开局最高只可改到 A；若要追 S，请点上方『局中追 S 目标』）。"));
        editorPool.Children.Add(targetInspector);

        slots=Enumerable.Range(0,6).Select(i=>new Slot(this,i)).ToArray();
        foreach(var slot in slots)editorPool.Children.Add(slot.EditorView);graph=new PedigreeGraph(targetCard,slots.Cast<Control>().ToArray());graph.AncestorSlotClicked+=ShowNode;workspace.Children.Add(graph);
        var inspectorBody=new StackPanel{Spacing=10};var close=new Button{Name="PedigreeCloseInspector",Content="收起节点编辑"};PacerPolishTheme.Secondary(close);inspectorTitle.FontSize=PacerPolishTheme.SectionSize;inspectorTitle.FontWeight=FontWeight.SemiBold;PacerPolishTheme.Bind(inspectorTitle,TextBlock.ForegroundProperty,PacerPolishTheme.Text);close.Click+=(_,_)=>HideInspector();inspectorBody.Children.Add(inspectorTitle);inspectorBody.Children.Add(close);inspectorBody.Children.Add(inspectorContent);inspector.Child=inspectorBody;PacerPolishTheme.Bind(inspector,Border.BorderBrushProperty,PacerPolishTheme.Line);PacerPolishTheme.Bind(inspector,Border.BackgroundProperty,PacerPolishTheme.Panel);workspace.Children.Add(inspector);Children.Add(workspace);Children.Add(editorPool);
        aiPanel=new ParentPlanningAiPanel(request,AiContext,ApplyDraft);
        externalPanel=new ParentExternalRoutePanel(request,ExternalContext,
            (draft,review)=>{ApplyDraft(draft);Render(review);},
            index=>index%3==0||!slots[index/3*3].IsFinished,
            OnExternalPoolChanged);
        autoPairPanel=new AutoPairPanel(request,ExternalContext,
            (draft,review)=>{ApplyDraft(draft);Render(review);},
            OnAutoPairPoolMutated,DescribeLockedSlots,sendWhiteSkillsToDeck);
        PacerPolishTheme.Primary(evaluate);
        var review=new StackPanel{Spacing=8,Children={Heading("路线与缺星核对"),evaluate,status,aptitude,ready}};
        PacerPolishTheme.Bind(aptitude,TextBlock.ForegroundProperty,PacerPolishTheme.Text);
        PacerPolishTheme.Bind(ready,TextBlock.ForegroundProperty,PacerPolishTheme.Text);ready.FontWeight=FontWeight.SemiBold;
        Children.Add(PacerPolishTheme.Card(review,12));
        Children.Add(autoPairPanel);
        Children.Add(externalPanel);
        var resultDetails=new Expander{Name="LocalRouteResultDetails",Header="详细复核与培养顺序",Content=results,IsExpanded=false};
        PacerPolishTheme.Bind(resultDetails,Expander.BackgroundProperty,PacerPolishTheme.Panel);
        Children.Add(resultDetails);
        aiPanel.IsVisible=!memberMode;Children.Add(aiPanel);
        targetCard.Click+=(_,_)=>ShowTargetEditor();
        evaluate.Click+=async(_,_)=>await Evaluate();
        targetVariant.SelectionChanged+=(_,_)=>{if(loading)return;RefreshTenGridBaselines(clearExceeded:true);Changed();};
        lockNonGoals.Click+=(_,_)=>LockNonGoalAptitudes();
        clearGoals.Click+=(_,_)=>ClearAllGoals();
        SizeChanged+=(_,_)=>LayoutInspector();
        SetEntries([]);RefreshTenGridBaselines(clearExceeded:false);RefreshTargetCard();RefreshVisualCards();
    }

    private static TextBlock Note(string text)=>PacerPolishTheme.TextBlock(text,PacerPolishTheme.HintSize,PacerPolishTheme.Sub);
    private static TextBlock Heading(string text)
    {
        var label=PacerPolishTheme.TextBlock(text,PacerPolishTheme.SectionSize);
        label.FontWeight=FontWeight.SemiBold;
        return label;
    }
    private static void CompactSecondary(Button button)
    {
        PacerPolishTheme.Secondary(button);
        button.FontSize=PacerPolishTheme.HintSize;
        button.Padding=new Thickness(8,4);
    }
    private static Control Field(string title,Control body)=>new StackPanel{Spacing=4,Margin=new Thickness(0,0,0,6),Children={Note(title),body}};
    private static string Str(JToken? value)=>value?.Type is JTokenType.String or JTokenType.Integer?value.ToString():"";
    private static int? Number(JToken? value)=>value?.Type==JTokenType.Integer?(int?)value:null;
    private static bool Bool(JToken? value)=>(bool?)value==true;
    private static string GradeSymbol(string? grade)=>(grade??"").Trim() switch{"double_circle" or "◎"=>"◎","good" or "circle" or "◯" or "〇"=>"◯","triangle" or "△"=>"△",""=>"-",_=>grade!};
    private static string SurfaceCn(string? surface)=>(surface??"").Trim().ToLowerInvariant() switch{"turf"=>"草地","dirt"=>"泥地",_=>surface??""};
    private static string DistanceCn(string? dist)=>(dist??"").Trim().ToLowerInvariant() switch{"sprint" or "short"=>"短距离","mile"=>"英里","medium" or "middle"=>"中距离","long"=>"长距离",_=>dist??""};
    private static string RunningStyleCn(string? style)=>(style??"").Trim().ToLowerInvariant() switch{"leader"=>"领放(逃)","front"=>"前列(先)","middle"=>"居中(差)","back"=>"后追(追)","keep"=>"维持默认",_=>string.IsNullOrWhiteSpace(style)?"维持默认":style!};
    private static string SlotShortName(int slotIndex)=>slotIndex>=0&&slotIndex<Titles.Length?Titles[slotIndex]:$"槽位{slotIndex+1}";
    private static string RaceSummaryLabel(JObject? value)
    {
        if(value==null)return "未录";var known=Number(value["known_win_count"]);var unverified=Number(value["unverified_count"])??0;
        if((bool?)value["complete"]==true)return known is int count?$"已确认 {count} 场（完整）":"记录完整";
        if(Str(value["coverage"])=="unknown"&&known==null)return "未录 / 未确认";
        return (known is int n?$"已确认 {n} 场":"已知胜场未确认")+(unverified>0?$"，另有 {unverified} 场待核对（未确认完整）":"（清单未齐）");
    }
    private static string CharacterLabel(JObject row)=>Str(row["name"]) is string name&&name.Length>0?name:"角色 #"+Str(row["character_id"]);
    private void Changed(){if(loading)return;generation++;bindings.Clear();foreach(var slot in slots)slot.ClearEvidence();graph?.SetAffinityHeader(null,null);aptitude.Text="方案已修改，适性与胜场尚未重新核对。";ready.Text="";results.Children.Clear();cachedDraft=null;ApplyLocks();RefreshBudgetSummary();RefreshTargetCard();RefreshVisualCards();aiPanel?.ContextChanged();externalPanel?.ContextChanged();autoPairPanel?.ContextChanged();DraftChanged?.Invoke();}
    private JObject AiContext(){var ctx=context();return new JObject{["target_character_id"]=ctx["target_character_id"]?.DeepClone(),["library_id"]=ctx["library_id"]?.DeepClone(),["account_id"]=ctx["account_id"]?.DeepClone(),["include_unassigned"]=(bool?)ctx["include_unassigned"]==true,["local_route"]=ReadDraft()};}
    private JObject ExternalContext()
    {
        var snapshot=AiContext();
        if(externalGoals?.Invoke() is JObject goals)
            foreach(var key in new[]{"targets","raw_targets"})
                if(goals[key] is JArray values)snapshot[key]=values.DeepClone();
        return snapshot;
    }
    public void SetEntries(JObject[] values)
    {
        var entriesChanged=!JToken.DeepEquals(new JArray(entries),new JArray(values));entries=values;foreach(var slot in slots)slot.RefreshEntries();var next=context();scope.Text="当前规划："+Str(next["account_label"])+"；已有 / 可借状态由账号资料核对。";
        var key=next.ToString();if(key!=priorContext||entriesChanged){priorContext=key;UpdateVariants();RefreshTenGridBaselines(clearExceeded:false);Changed();}
    }
    private void UpdateVariants()
    {
        var current=(targetVariant.SelectedItem as Choice)?.Id;var id=Number(context()["target_character_id"]);var row=characters.FirstOrDefault(c=>Number(c["character_id"])==id);
        var values=new[]{new Choice("","自动参考（未指定衣装）")}.Concat((row?["outfits"] as JArray??new()).OfType<JObject>().Select(o=>new Choice(Str(o["variant_id"]),Str(o["name"])+" · "+Str(o["variant_id"]),o))).ToArray();
        var was=loading;loading=true;try{targetVariant.ItemsSource=values;targetVariant.SelectedItem=values.FirstOrDefault(v=>v.Id==current)??values[0];}finally{loading=was;}
    }
    public async Task LoadCatalog()
    {
        if(catalogLoaded)return;try{var data=await request(new JObject{["action"]="parent_planning_route_catalog"});loading=true;
            characters=(data["characters"] as JArray??new()).OfType<JObject>().ToArray();
            aptitudeProfiles=(data["aptitude_profiles"] as JArray??new()).OfType<JObject>().ToArray();
            catalogueLibraryId=Str(data["library_id"]);
            var values=(data["aptitude_factors"] as JArray??new()).OfType<JObject>().Select(x=>new Choice(Str(x["factor_key"]),Str(x["label"]),x)).ToArray();
            redFactorChoices=values.Length>0?values:GridSpecs.Select(x=>new Choice(x.FactorKey,x.Label)).ToArray();
            foreach(var slot in slots)slot.RefreshCharacters();
            UpdateVariants();RefreshTenGridBaselines(clearExceeded:false);
            catalogLoaded=true;loading=false;if(cachedDraft!=null)LoadDraft(cachedDraft);RefreshTargetCard();RefreshVisualCards();autoPairPanel?.RefreshLockLabel();
        }catch(InvalidOperationException e){status.Text=e.Message;}catch{status.Text="本地路线目录暂不可用；保留草稿，请稍后刷新。";}finally{loading=false;}
    }
    public JObject ReadDraft()
    {
        if(!catalogLoaded&&cachedDraft!=null)return (JObject)cachedDraft.DeepClone();
        var rows=new JArray();for(var i=0;i<6;i++)rows.Add(i%3!=0&&slots[i/3*3].IsFinished?JValue.CreateNull():slots[i].Read()??JValue.CreateNull());
        var vid=StrId(targetVariant);
        var goals=new JArray();
        var avoids=new JArray();
        foreach(var cell in cells)
        {
            if(cell.ReadGoal() is JObject g)goals.Add(g);
            else if(cell.ReadAvoidA() is JObject a)avoids.Add(a);
        }
        var primary=goals.OfType<JObject>().FirstOrDefault();
        var legacyGoal=primary!=null
            ?new JObject{["factor_key"]=primary["factor_key"]!.DeepClone(),["baseline_rank"]=primary["baseline_rank"]?.DeepClone()??JValue.CreateNull(),["target_rank"]=primary["target_rank"]!.DeepClone(),["target_variant_id"]=vid.DeepClone()}
            :new JObject{["factor_key"]="red:泥地",["baseline_rank"]=JValue.CreateNull(),["target_rank"]="G",["target_variant_id"]=vid.DeepClone()};
        var chaseS=new JArray(GridSpecs.Where(s=>chaseSToggles.TryGetValue(s.FactorKey,out var btn)&&btn.IsChecked==true).Select(s=>s.FactorKey));
        var budgets=new JObject();
        foreach(var gi in new[]{1,2,4,5})
        {
            if(slots[gi/3*3].IsFinished)continue;
            if(slots[gi].ReadAncestorBudget() is JObject b)budgets[Keys[gi]]=b;
        }
        var draftObj=new JObject{["target_variant_id"]=vid,["aptitude_goals"]=goals,["avoid_a_factors"]=avoids,["aptitude_goal"]=legacyGoal,["nodes"]=rows};
        if(chaseS.Count>0)draftObj["chase_s_factors"]=chaseS;
        if(budgets.HasValues)draftObj["ancestor_red_budgets"]=budgets;
        return draftObj;
    }
    private static JToken StrId(ComboBox box)=>box.SelectedItem is Choice c&&c.Id.Length>0?new JValue(c.Id):JValue.CreateNull();
    public void LoadDraft(JObject? value)
    {
        var draft=value==null
            ?new JObject{["target_variant_id"]=null,["aptitude_goals"]=new JArray(),["avoid_a_factors"]=new JArray(),["aptitude_goal"]=new JObject{["factor_key"]="red:泥地",["baseline_rank"]=null,["target_rank"]="G",["target_variant_id"]=null},["nodes"]=new JArray(Enumerable.Repeat<JToken>(JValue.CreateNull(),6))}
            :(JObject)value.DeepClone();
        cachedDraft=draft;
        loading=true;
        try
        {
            var goal=draft["aptitude_goal"] as JObject??new();
            var vid=Str(draft["target_variant_id"]);
            if(vid.Length==0)vid=Str(goal["target_variant_id"]);
            UpdateVariants();
            var variants=targetVariant.ItemsSource as IEnumerable<Choice>??[];
            if(vid.Length>0&&variants.All(v=>v.Id!=vid)){var retained=new Choice(vid,"原衣装 #"+vid+"（资料待核对）");variants=variants.Append(retained).ToArray();targetVariant.ItemsSource=variants;}
            targetVariant.SelectedItem=variants.FirstOrDefault(x=>x.Id==vid)??variants.FirstOrDefault();
            foreach(var cell in cells)cell.SyncBaseline(clearExceeded:false);

            var goalMap=new Dictionary<string,JObject>(StringComparer.Ordinal);
            if(draft["aptitude_goals"] is JArray goalArray)
            {
                foreach(var row in goalArray.OfType<JObject>())
                {
                    var fk=Str(row["factor_key"]);
                    if(fk.StartsWith("pink:",StringComparison.Ordinal))fk="red:"+fk[5..];
                    if(fk.Length>0)goalMap[fk]=row;
                }
            }
            else if(draft["aptitude_goal"] is JObject single)
            {
                var fk=Str(single["factor_key"]);
                if(fk.StartsWith("pink:",StringComparison.Ordinal))fk="red:"+fk[5..];
                if(fk.Length>0)goalMap[fk]=single;
            }
            var avoidMap=new Dictionary<string,JObject>(StringComparer.Ordinal);
            if(draft["avoid_a_factors"] is JArray avoidArray)
            {
                foreach(var row in avoidArray.OfType<JObject>())
                {
                    var fk=Str(row["factor_key"]);
                    if(fk.StartsWith("pink:",StringComparison.Ordinal))fk="red:"+fk[5..];
                    if(fk.Length>0&&!goalMap.ContainsKey(fk))avoidMap[fk]=row;
                }
            }
            foreach(var cell in cells)
            {
                if(goalMap.TryGetValue(cell.FactorKey,out var g))
                    cell.LoadGoal(Str(g["baseline_rank"]),Str(g["target_rank"]));
                else if(avoidMap.TryGetValue(cell.FactorKey,out var a))
                    cell.LoadAvoidA(Str(a["baseline_rank"]));
                else
                    cell.ClearGoal();
            }
            var chaseSet=new HashSet<string>((draft["chase_s_factors"] as JArray??new()).Select(Str).Where(s=>s.Length>0),StringComparer.Ordinal);
            foreach(var kv in chaseSToggles)
                kv.Value.IsChecked=chaseSet.Contains(kv.Key)||(kv.Key.StartsWith("red:",StringComparison.Ordinal)&&chaseSet.Contains("pink:"+kv.Key[4..]));
            var nodes=draft["nodes"] as JArray??new();
            var budgetsObj=draft["ancestor_red_budgets"] as JObject;
            for(var i=0;i<6;i++){slots[i].ReferenceCharacter=null;slots[i].Load(nodes.ElementAtOrDefault(i) as JObject);slots[i].LoadBudget(budgetsObj?[Keys[i]] as JObject);}
        }
        finally{loading=false;}
        generation++;bindings.Clear();foreach(var slot in slots)slot.ClearEvidence();graph?.SetAffinityHeader(null,null);ApplyLocks();RefreshBudgetSummary();RefreshTargetCard();RefreshVisualCards();aiPanel.ContextChanged();externalPanel.ContextChanged();autoPairPanel?.ContextChanged();autoPairPanel?.RefreshLockLabel();results.Children.Clear();aptitude.Text="已载入本地路线草稿，尚未核对。";ready.Text="";
    }
    public void ApplyDraft(JObject value){LoadDraft(value);DraftChanged?.Invoke();}
    public void AssignParentEntry(int side,string entryId)
    {
        var slotIndex=side==0?0:3;
        var draft=ReadDraft();
        var nodesArray=draft["nodes"] as JArray??new JArray(Enumerable.Repeat<JToken>(JValue.CreateNull(),6));
        while(nodesArray.Count<6)nodesArray.Add(JValue.CreateNull());
        nodesArray[slotIndex]=new JObject{["kind"]="entry",["entry_id"]=entryId};
        nodesArray[slotIndex+1]=JValue.CreateNull();
        nodesArray[slotIndex+2]=JValue.CreateNull();
        draft["nodes"]=nodesArray;
        ApplyDraft(draft);
        status.Text=$"已填入{(side==0?"亲代 A":"亲代 B")}；可直接点「一键推演三档方案」或「核对路线与缺星」。";
    }
    private static JObject CloneWithNodes(JObject currentDraft,JArray nodes)
    {
        var copy=(JObject)currentDraft.DeepClone();
        copy["nodes"]=nodes;
        return copy;
    }
    private void ImportFamily(){var ids=familyParents();LoadDraft(CloneWithNodes(ReadDraft(),new JArray(Enumerable.Range(0,6).Select(i=>i==0||i==3?ids.ElementAtOrDefault(i/3) is string id?(JToken)new JObject{["kind"]="entry",["entry_id"]=id}:JValue.CreateNull():JValue.CreateNull()))));status.Text="已带入当前两匹成品；祖辈核对时由真实记录展开，不复制手工改造系谱。";}
    public void ImportSavedFamily(string?[] parentIds,int?[] lineage,bool manualReference)
    {
        if(!manualReference){LoadDraft(CloneWithNodes(ReadDraft(),new JArray(Enumerable.Range(0,6).Select(i=>(i==0||i==3)&&parentIds.ElementAtOrDefault(i/3) is string id?(JToken)new JObject{["kind"]="entry",["entry_id"]=id}:JValue.CreateNull()))));}
        else{LoadDraft(null);for(var i=0;i<6;i++){slots[i].ReferenceCharacter=lineage.ElementAtOrDefault(i);slots[i].ClearEvidence();}status.Text="已载入原手动家系作为参考；尚未关联成品的节点不计入已确认材料。";}
    }
    public int?[] LegacyLineage()
    {
        var values=slots.Select(s=>s.CharacterId).ToArray();foreach(var side in new[]{0,3})if(slots[side].Read() is JObject spec&&Str(spec["kind"])=="entry"){var entry=ForeignLibrary?null:entries.FirstOrDefault(e=>Str(e["entry_id"])==Str(spec["entry_id"]));if(entry!=null){values[side]=Number(entry["character_id"]);var parents=entry["parents"] as JArray;values[side+1]=Number((parents?.ElementAtOrDefault(0) as JObject)?["character_id"]);values[side+2]=Number((parents?.ElementAtOrDefault(1) as JObject)?["character_id"]);}}return values;
    }
    public void RetainSavedLineageHints(int?[] hints){for(var i=0;i<6;i++)if(slots[i].CharacterId==null&&hints.ElementAtOrDefault(i) is int id){slots[i].ReferenceCharacter=id;slots[i].ClearEvidence();}}
}
