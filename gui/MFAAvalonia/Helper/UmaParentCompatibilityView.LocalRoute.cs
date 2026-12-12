using System;
using System.Linq;
using System.Collections.Generic;
using System.Threading.Tasks;
using Avalonia.Controls;
using Newtonsoft.Json.Linq;

using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaParentCompatibilityView
{
    private ParentLocalRouteView? localRouteEditor;
    private UmaKnowledgeToolsClient? toolboxClient;
    private bool syncingLocalRoute;
    private readonly Dictionary<int,JObject> familyRouteEvidence=new();
    private string familyEvidenceContext="";
    private int familyEvidenceRevision=-1;
    private bool FamilyEvidenceCurrent=>familyEvidenceRevision==revision&&familyEvidenceContext==FamilyEvidenceContext;
    private string FamilyEvidenceContext=>string.Join("|",AccountId??"",libraryId??"",target.SelectedId?.ToString()??"",(parentA.SelectedItem as EntryChoice)?.Id??"",(parentB.SelectedItem as EntryChoice)?.Id??"",manual.ToString(),(includeUnassigned.IsChecked==true).ToString());
    private Control BuildLocalRouteSection()
    {
        localRouteEditor=new ParentLocalRouteView(request,()=>new JObject{
            ["target_character_id"]=target.SelectedId is int id?new JValue(id):JValue.CreateNull(),
            ["account_id"]=AccountId==null?JValue.CreateNull():new JValue(AccountId),
            ["account_label"]=(account.SelectedItem as AccountChoice)?.Label??"资料参考",
            ["library_id"]=planLibraryId==null?(libraryId==null?JValue.CreateNull():new JValue(libraryId)):new JValue(planLibraryId),
            ["current_library_id"]=libraryId==null?JValue.CreateNull():new JValue(libraryId),
            ["library_account_id"]=libraryAccountId,
            ["library_revision"]=libraryRevision is int libraryVersion?new JValue(libraryVersion):JValue.CreateNull(),
            ["include_unassigned"]=includeUnassigned.IsChecked==true},
            ()=>new string?[]{(parentA.SelectedItem as EntryChoice)?.Id,(parentB.SelectedItem as EntryChoice)?.Id},
            async()=>await LoadCatalog(),externalGoals:GoalFields,sendWhiteSkillsToDeck:SendWhiteSkillsToDeckToolboxAsync);
        localRouteEditor.SetTargetEditor(target);localRouteEditor.DraftChanged+=()=>{if(!applying&&!syncingLocalRoute)SyncLegacyFromRoute();};
        return localRouteEditor;
    }
    private void SyncLegacyFromRoute(bool preserveLibrary=false)
    {
        if(localRouteEditor==null||syncingLocalRoute)return;var was=applying;syncingLocalRoute=applying=true;
        try{var route=localRouteEditor.ReadDraft();var specs=route["nodes"] as JArray??new();var a=specs.ElementAtOrDefault(0) as JObject;var b=specs.ElementAtOrDefault(3) as JObject;var aid=Text(a?["kind"])=="entry"?Text(a?["entry_id"]):null;var bid=Text(b?["kind"])=="entry"?Text(b?["entry_id"]):null;
            if(!preserveLibrary&&planLibraryId==null)planLibraryId=libraryId;var sameLibrary=planLibraryId==null||planLibraryId==libraryId;
            parentA.SelectedItem=sameLibrary?entries.FirstOrDefault(e=>e.Id==aid):null;parentB.SelectedItem=sameLibrary?entries.FirstOrDefault(e=>e.Id==bid):null;
            manual=localRouteEditor.HasManualReferences||specs.OfType<JObject>().Any(s=>Text(s["kind"]) is "planned" or "external");unresolvedParentIds=!manual&&((aid!=null&&parentA.SelectedItem==null)||(bid!=null&&parentB.SelectedItem==null))?new[]{aid,bid}:[];
            var lineage=localRouteEditor.LegacyLineage();for(var i=0;i<6;i++)nodes[i].SetId(lineage[i]??(preserveLibrary?nodes[i].SelectedId:null));
        }finally{applying=was;syncingLocalRoute=false;}
        if(!applying)Invalidate();
    }
    private void SyncLocalRouteContext()=>localRouteEditor?.SetEntries(allEntries.Select(x=>x.Row).ToArray());

    public async Task AssignParentEntryAsync(int side,string entryId,string? title=null)
    {
        if(string.IsNullOrWhiteSpace(entryId))return;
        if(!loaded)await LoadCatalog();
        if(allEntries.All(x=>x.Id!=entryId))await LoadCatalog();
        var match=allEntries.FirstOrDefault(x=>x.Id==entryId);
        if(match==null){status.Text="当前种马库中未找到这匹成品，未修改现有亲代设置。";return;}
        if(!entries.Any(x=>x.Id==entryId)&&AccountId!=null)
        {
            var prevApplying=applying;applying=true;
            try{includeUnassigned.IsChecked=true;RebuildEntries();}
            finally{applying=prevApplying;}
        }
        planLibraryId=libraryId;
        localRouteEditor?.AssignParentEntry(side,entryId);
        status.Text=$"已将「{title??match.Label}」设为{(side==0?"亲代 A":"亲代 B")}；可直接点「一键推演三档方案」或「核对」。";
    }

    private async Task SendWhiteSkillsToDeckToolboxAsync(string[] skillNames)
    {
        if(skillNames.Length==0)return;
        var ctx=new JObject
        {
            ["schema_version"]="uma.toolbox.context.v1",
            ["server"]="cn",
            ["account"]=new JObject
            {
                ["label"]=(account.SelectedItem as AccountChoice)?.Label??"配种规划白因子"
            },
            ["skill_targets"]=new JArray(skillNames.Select(name=>new JObject{["name"]=name}))
        };
        if(AccountId is string aid&&aid.Length>0)ctx["account"]!["id"]=aid;
        if(target.SelectedId is int targetId&&targetId>0)ctx["target_character_id"]=targetId;
        toolboxClient??=new();
        var contextId=await toolboxClient.ImportAsync(ctx);
        if(openEmbeddedToolbox!=null)openEmbeddedToolbox("sp",contextId);
        else await toolboxClient.OpenAsync(contextId);
        status.Text=$"已将 {skillNames.Length} 项白因子/技能送入「配卡反推 / SP 预算」。";
    }
    private string FamilyAvailability(int index,EntryChoice? entry,bool isManual)
    {
        if(isManual)return "手动参考（未确认持有）";
        if(entry==null)return "快照资料未齐";
        if(FamilyEvidenceCurrent&&familyRouteEvidence.TryGetValue(index,out var evidence)){var label=Text(evidence["status_label"]);if(label.Length>0)return label;}
        if(index%3==0)return "账号状态待核对";
        var snapshot=(entry.Row["parents"] as JArray)?.ElementAtOrDefault(index%3-1) as JObject;
        return snapshot==null||Id(snapshot["character_id"])==null?"快照资料未齐":"随亲代继承 · 真实快照（未确认单独持有）";
    }
    private Control FamilyRecordActions(int index,Control card)
    {
        if(!FamilyEvidenceCurrent||!familyRouteEvidence.TryGetValue(index,out var row)||row["record_binding"] is not JObject binding)return card;
        var panel=new Avalonia.Controls.StackPanel{Spacing=4};panel.Children.Add(card);var edit=new Button{Name="CompatActualWins_"+NodeKeys[index],Content="编辑实际胜场"};PacerPolishTheme.Secondary(edit);edit.Click+=async(_,_)=>{if(localRouteEditor!=null)await localRouteEditor.EditRecordBinding(binding,NodeLabels[index],TopLevel.GetTopLevel(edit) as Window);};panel.Children.Add(edit);return panel;
    }
    private async Task RefreshFamilyAvailability()
    {
        if(!UsesEntries||target.SelectedId is not int selectedTarget)return;var key=FamilyEvidenceContext;var version=revision;
        try{var response=await request(new JObject{["action"]="parent_planning_route_evaluate",["target_character_id"]=selectedTarget,["library_id"]=libraryId==null?JValue.CreateNull():new JValue(libraryId),["account_id"]=AccountId==null?JValue.CreateNull():new JValue(AccountId),["include_unassigned"]=includeUnassigned.IsChecked==true,["local_route"]=new JObject{["target_variant_id"]=JValue.CreateNull(),["aptitude_goals"]=new JArray(),["aptitude_goal"]=new JObject{["factor_key"]="red:泥地",["baseline_rank"]=null,["target_rank"]="G",["target_variant_id"]=null},["nodes"]=new JArray(new JObject{["kind"]="entry",["entry_id"]=((EntryChoice)parentA.SelectedItem!).Id},null,null,new JObject{["kind"]="entry",["entry_id"]=((EntryChoice)parentB.SelectedItem!).Id},null,null)}});
            if(version!=revision||key!=FamilyEvidenceContext)return;familyRouteEvidence.Clear();foreach(var row in (response["route_nodes"] as JArray??new()).OfType<JObject>())if(Id(row["index"]) is int index&&index>=0&&index<6)familyRouteEvidence[index]=(JObject)row.DeepClone();familyEvidenceContext=key;familyEvidenceRevision=version;RefreshFamily();
        }catch{familyRouteEvidence.Clear();familyEvidenceContext="";RefreshFamily();}
    }
}
