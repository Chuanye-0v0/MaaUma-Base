using System;
using System.Linq;
using System.Collections.Generic;
using System.Threading.Tasks;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWorkflowLibraryView
{
    private bool BuildNameExists(JObject libObj,string name,string? exceptId=null,string? scenario=null,string? purpose=null)=>
        (libObj["builds"] as JArray??new()).OfType<JObject>().Any(b=>
            ScenarioOf(b)==(scenario??ScenarioId) && PurposeOf(b)==(purpose??modeId) && (exceptId==null||(string?)b["id"]!=exceptId)
            &&string.Equals(((string?)b["name"])?.Trim(),name,StringComparison.OrdinalIgnoreCase));
    public async Task SaveAsync()
    {
        if(busy||!initialized)return;
        if(!CommitOrdinary())return;
        CaptureEditor();
        if(v2BuiltinMode) {
            if(ActiveBuild() is not JObject active||string.IsNullOrEmpty(buildId))return;
            var bid=buildId!;
            var candidate=(JObject)savedLibrary.DeepClone();
            var builds=candidate.RequireArr("builds");
            var existing=builds.OfType<JObject>().FirstOrDefault(x=>(string?)x["id"]==bid);
            var targetBuild=(JObject)active.DeepClone();
            SharedSkillUse.RefreshSavedReferences(targetBuild);
            if(existing==null)builds.Add(targetBuild);
            else existing.Replace(targetBuild);
            if(buildNames.TryGetValue(bid,out var pendingBuildName)) {
                var trimmed=pendingBuildName.Trim();
                if(trimmed.Length==0){status.Text="请填写培养方案名称。";OpenConfiguration();return;}
                if(BuildNameExists(candidate,trimmed,bid)){status.Text="已有同名培养方案。";OpenConfiguration();return;}
                targetBuild["name"]=trimmed;
            }
            targetBuild["purpose_id"]=modeId;
            targetBuild["scenario_id"]=ScenarioId;
            candidate["selected_build_id"]=bid;
            candidate["selected_mode_id"]=modeId;
            SetBusy(true);
            try {
                var saved=await PersistLibrary(candidate);
                savedLibrary=(JObject)saved.DeepClone();
                library=(JObject)saved.DeepClone();
                buildDrafts.Remove(bid);dirtyBuilds.Remove(bid);polishTransientDirtySelections.Remove("build:"+bid);buildNames.Remove(bid);purityUndoBuilds.Remove(bid);
                var prevSuppress=suppressDirty;suppressDirty=true;
                var prevLoading=loading;loading=true;
                try {
                    RefreshPickers();
                    editor.LoadDocument(ResolveCurrentDocument());
                    commitOrdinary=null;
                    activeSectionCommits.Clear();polishPendingReaders.Clear();
                    RefreshConfigurationEditor();
                    foreach(var item in settingsPages)RefreshSettingsPage(item.Host,item.Section);
                    UpdateSummary();
                }
                finally{loading=prevLoading;suppressDirty=prevSuppress;}
                SavedEventPreferences?.Invoke(ReadPrimaryEventPreferences());
                status.Text=HasAnyPolishUnsavedChanges?"当前方案已保存，其他草稿仍保留。":"当前方案已保存。";
                ToastRequested?.Invoke($"已保存培养方案「{targetBuild["name"] ?? SelectedConfigurationLabel}」（{SelectedModeLabel}）。",false,"ok");
            }
            finally{SetBusy(false);}
            return;
        }
        if(Mode() is not JObject m||Profile()==null)return;
        var draft=ReadSelectedDocument();
        if(m.Obj("document") is not JObject document || !UmaWorkflowLibraryModel.SameTopology(document,draft)) {
            status.Text="流程结构有修改。请到高级流程编辑应用到当前模式或另存为新模式。当前配置草稿已保留。";return;
        }
        var candidateV1=(JObject)library.DeepClone();
        var modesArr=(isV2?candidateV1["custom_modes"]:candidateV1["modes"]) as JArray??new JArray();
        var targetMode=modesArr.OfType<JObject>().Single(x=>(string?)x["id"]==modeId);
        var targetProfile=(targetMode["profiles"] as JArray)!.OfType<JObject>().Single(x=>(string?)x["id"]==profileId);
        var key=Key;
        if(profileNames.TryGetValue(key,out var pendingName)) {
            var name=pendingName.Trim();
            if(name.Length==0){status.Text="请填写当前配置名称。";OpenConfiguration();return;}
            if(ProfileNameExists(targetMode,name,profileId)){status.Text="此育成模式已有同名配置。";OpenConfiguration();return;}
            targetProfile["name"]=name;
        }
        SharedSkillUse.RefreshSavedReferences(draft);
        UmaWorkflowLibraryModel.Capture(targetMode,targetProfile,draft);SetBusy(true);
        try {
            library=await PersistLibrary(candidateV1);
            savedLibrary=(JObject)library.DeepClone();
            dirty.Remove(key);polishTransientDirtySelections.Remove("profile:"+key);profileNames.Remove(key);purityUndo.Remove(key);RefreshPickers();
            SavedEventPreferences?.Invoke(ReadPrimaryEventPreferences());
            status.Text="当前配置已保存；其他配置的未保存编辑仍保留在各自草稿中。";
            ToastRequested?.Invoke($"已保存运行配置「{targetProfile["name"] ?? SelectedConfigurationLabel}」。",false,"ok");
        }
        finally{SetBusy(false);}
    }
    private static bool ProfileNameExists(JObject mode,string name,string? exceptId=null)=>
        (mode["profiles"] as JArray??new()).OfType<JObject>().Any(profile=>
            (exceptId==null||(string?)profile["id"]!=exceptId)
            &&string.Equals(((string?)profile["name"])?.Trim(),name,StringComparison.OrdinalIgnoreCase));
    private static JObject ReadLibrary(JObject response, string error)
    {
        if(response.Obj("library") is not JObject payload)throw new InvalidOperationException(error);
        var result=(JObject)payload.DeepClone();
        if(UmaWorkflowLibraryModel.IsV2(result)) {
            if(result.Val("builds")==null)result["builds"]=new JArray();
            else if(result["builds"] is not JArray)throw new InvalidOperationException(error);
        }
        return result;
    }

    private async Task<JObject> PersistLibrary(JObject candidate, string? backupReason = null)
    {
        var act=isV2?"save_workflow_library_v2":"save_workflow_library";
        var req=new JObject{["action"]=act,["library"]=candidate};
        if(isV2&&!string.IsNullOrWhiteSpace(backupReason))req["backup_reason"]=backupReason;
        var result=await request(req);
        return ReadLibrary(result,"保存结果未返回配置库，请刷新确认。");
    }
    // Use the loaded registry's missing revisions. The picker deliberately
    // hides some supported legacy aliases, so its choices are not a registry.
    private IEnumerable<JObject> UnavailablePolicies(JObject source) =>
        source.Descendants().OfType<JProperty>()
            .Where(p=>p.Name=="larc_policy" && !p.Ancestors().OfType<JProperty>().Any(a=>a.Name=="legacy_slots"))
            .Select(p=>p.Value).OfType<JObject>()
            .Where(p=>p["revision"]?.Type==JTokenType.String && unavailableRevisions.Contains((string)p["revision"]!));

    private void UseStandardForMissing(JObject copy)
    {
        foreach(var policy in UnavailablePolicies(copy).ToArray())
            policy["revision"]=StrategyPackCatalog.BaselineDefaultRevision;
    }

    // Only acknowledge changes actually present in the saved copy. Switching
    // purpose or clearing a budget may intentionally omit part of the draft.
    private static bool ChangesCopied(JToken? old,JToken? draft,JToken? saved)
    {
        if(JToken.DeepEquals(old,draft)||JToken.DeepEquals(draft,saved))return true;
        if(draft is not JObject next)return false;
        var baseline=old as JObject;
        var result=saved as JObject;
        var keys=next.Properties().Select(p=>p.Name)
            .Concat(baseline?.Properties().Select(p=>p.Name)??Array.Empty<string>()).Distinct();
        return keys.All(k=>ChangesCopied(baseline?[k],next[k],result?[k]));
    }

    private bool AcknowledgeCopy(JObject source,JObject saved)
    {
        var id=source.Str("id");
        if(id==null||!dirtyBuilds.Contains(id))return true;
        var original=SavedBuild(id);
        if(original==null)return false;
        var purpose=PurposeOf(original);
        if(!ChangesCopied(original["recipe"],source["recipe"],saved["recipe"]) ||
           !ChangesCopied(original.Obj("mode_settings")?[purpose],
                source.Obj("mode_settings")?[PurposeOf(source)],saved.Obj("mode_settings")?[PurposeOf(saved)]))
            return false;
        buildDrafts.Remove(id);dirtyBuilds.Remove(id);buildNames.Remove(id);
        purityUndoBuilds.Remove(id);polishTransientDirtySelections.Remove("build:"+id);
        return true;
    }

    public Task SaveAsAsync()=>SaveAsCoreAsync(false);

    private async Task SaveAsCoreAsync(bool migrate,string? purpose=null)
    {
        if(busy||!initialized||!CommitOrdinary())return;
        if(migrate && !UnavailablePolicies(ReadSelectedDocument()).Any())return;
        if(v2BuiltinMode) {
            if(ActiveBuild() is not JObject origBuild)return;
            CaptureEditor();
            var curBuild=(JObject)(ActiveBuild()!).DeepClone();
            var type=purpose??modeId??Regular;
            var candidate=(JObject)savedLibrary.DeepClone();
            bool BuildNameUsed(string n)=>BuildNameExists(library,n,purpose:type)||BuildNameExists(candidate,n,purpose:type);
            var bName=migrate?"":saveAsName.Text?.Trim()??"";
            if(bName.Length==0) {
                var stem=SelectedConfigurationLabel+(migrate?" · 2.3 副本":" 副本");
                bName=stem;
                for(var number=2;BuildNameUsed(bName);number++)bName=stem+" "+number;
            } else if(BuildNameUsed(bName)){status.Text="已有同名培养方案，请换一个另存为名称。";return;}
            var copyBuild=UmaWorkflowLibraryModel.CopyBuild(curBuild,bName,!migrate && saveAsPurify.IsChecked==true);
            UmaWorkflowLibraryModel.SetPlanType(copyBuild,ScenarioId,type);
            if(migrate)UseStandardForMissing(copyBuild);
            var copyBid=(string)copyBuild["id"]!;
            candidate.RequireArr("builds").Add(copyBuild);
            candidate["selected_build_id"]=copyBid;
            candidate["selected_mode_id"]=type;
            SetBusy(true);
            try {
                var saved=await PersistLibrary(candidate);
                var actualCopy=saved.RequireArr("builds").OfType<JObject>().Single(b=>b.Str("id")==copyBid);
                var transferred=AcknowledgeCopy(curBuild,actualCopy);
                savedLibrary=(JObject)saved.DeepClone();
                library=(JObject)saved.DeepClone();
                profileId=buildId=copyBid;
                modeId=type;needsPurpose=false;
                saveAsName.Text="";LoadSelection();
                status.Text=transferred?$"已另存为「{bName}」，原方案不变。"
                    :$"已另存为「{bName}」。未复制的设置仍在「{curBuild["name"]}」草稿中。";
                ToastRequested?.Invoke(status.Text,false,transferred?"ok":"warn");
            } catch(Exception error) {
                status.Text="另存失败，当前草稿已保留。"+error.Message;
            } finally{SetBusy(false);}
            return;
        }
        if(Mode() is not JObject editingMode||Profile() is not JObject original)return;
        var draft=(JObject)ReadSelectedDocument().DeepClone();
        if(migrate)UseStandardForMissing(draft);
        else if(saveAsPurify.IsChecked==true)
            PacerPurity.PurifyDocument(draft,PurityLayer.DecisionPreferences|PurityLayer.L1Attribute);
        var candidateV1=(JObject)savedLibrary.DeepClone();
        var modesArr=(isV2?candidateV1["custom_modes"]:candidateV1["modes"]) as JArray??new JArray();
        var targetMode=modesArr.OfType<JObject>().FirstOrDefault(mode=>(string?)mode["id"]==modeId);
        if(targetMode?["document"] is not JObject topology||!UmaWorkflowLibraryModel.SameTopology(topology,draft)) {
            status.Text="请先保存这个模式的流程，再在该模式下另存运行配置。当前草稿已保留。";return;
        }
        if(targetMode.Arr("profiles") is not JArray targetProfiles || editingMode.Arr("profiles") is not JArray editingProfiles) {
            status.Text="运行配置列表未读完整，请刷新后重试。";return;
        }
        bool NameUsed(string name)=>ProfileNameExists(editingMode,name)||ProfileNameExists(targetMode,name);
        var name=migrate?"":saveAsName.Text?.Trim()??"";
        if(name.Length==0) {
            var stem=SelectedConfigurationLabel+(migrate?" · 2.3 副本":" 副本");
            name=stem;
            for(var number=2;NameUsed(name);number++)name=stem+" "+number;
        } else if(NameUsed(name)){status.Text="此育成模式已有同名配置，请换一个另存为名称。";return;}

        var copy=UmaWorkflowLibraryModel.CopyProfile(original,name);
        UmaWorkflowLibraryModel.Capture(targetMode,copy,draft);
        var copyId=(string)copy["id"]!;
        targetProfiles.Add(copy);
        targetMode["selected_profile_id"]=copyId;
        candidateV1["selected_mode_id"]=modeId;
        SetBusy(true);
        try {
            var saved=await PersistLibrary(candidateV1);
            var savedArr=(isV2?saved["custom_modes"]:saved["modes"]) as JArray??new JArray();
            var savedMode=savedArr.OfType<JObject>().Single(mode=>(string?)mode["id"]==modeId);
            var savedCopy=(savedMode["profiles"] as JArray??new()).OfType<JObject>().Single(profile=>(string?)profile["id"]==copyId);
            savedLibrary=saved;
            editingProfiles.Add(savedCopy.DeepClone());
            profileId=copyId;library["selected_mode_id"]=modeId;
            saveAsName.Text="";LoadSelection();
            status.Text=$"已另存为「{name}」，原配置的保存值和各自草稿已保留。";
            ToastRequested?.Invoke($"已另存为独立运行配置「{name}」。",false,"ok");
        } catch(Exception error) {
            status.Text="另存失败，当前草稿已保留。"+error.Message;
        } finally{SetBusy(false);}
    }
    private void CopyMode()
    {
        if(!CommitOrdinary())return;
        var draft=ReadSelectedDocument();
        if(!CanSaveBatchTopology(draft))return;
        if(v2BuiltinMode) {
            var desiredName=modeName.Text?.Trim();
            var baseName=!string.IsNullOrWhiteSpace(desiredName)&&desiredName!=SelectedModeLabel?desiredName:SelectedModeLabel+" 自定义副本";
            var stubMode=new JObject{["id"]=modeId,["name"]=SelectedModeLabel,["document"]=draft.DeepClone()};
            var stubProf=new JObject{["id"]="custom_1",["name"]=SelectedConfigurationLabel};
            var copy=UmaWorkflowLibraryModel.CopyMode(stubMode,stubProf,draft,baseName);
            var customArr=(library["custom_modes"] as JArray)??(JArray)(library["custom_modes"]=new JArray());
            customArr.Add(copy);
            modeId=(string)copy["id"]!;profileId=(string)copy["selected_profile_id"]!;
            library["selected_mode_id"]=modeId;
            LoadSelection();MarkDirty();
            status.Text="已创建自定义流程模式草稿。可在高级流程编辑中命名，再点顶部“保存”写入。";
            return;
        }
        if(Mode() is not JObject m||Profile() is not JObject p)return;
        var desired=modeName.Text?.Trim();
        var copyV1=UmaWorkflowLibraryModel.CopyMode(m,p,draft,!string.IsNullOrWhiteSpace(desired)&&desired!=(string?)m["name"]?desired:((string?)m["name"]??"工作流")+" 副本");
        var list=((isV2?library["custom_modes"]:library["modes"]) as JArray)??(JArray)(library[isV2?"custom_modes":"modes"]=new JArray());
        list.Add(copyV1);modeId=(string)copyV1["id"]!;profileId=(string)copyV1["selected_profile_id"]!;library["selected_mode_id"]=modeId;LoadSelection();MarkDirty();
        status.Text="已创建新模式草稿。可在高级流程编辑中命名，再点顶部“保存配置”写入。";
    }
    private void SaveMode()
    {
        if(v2BuiltinMode) {
            status.Text="内置育成模式流程结构固定；若修改了流程图，请点「另存为新模式」保存为自定义流程。";
            return;
        }
        if(!CommitOrdinary()||Mode() is not JObject m)return;CaptureEditor();
        var draft=ReadSelectedDocument();
        if(!CanSaveBatchTopology(draft))return;
        if(careerBatchLimits!=null&&!CanRepeatCareer(draft)&&(m["profiles"] as JArray??new()).OfType<JObject>()
            .Any(profile=>(string?)profile["id"]!=profileId&&CareerCount(UmaWorkflowLibraryModel.Resolve(m,profile))>1)) {
            status.Text="此模式的其他配置仍设置了连续育成。请先将它们恢复为单局，或另存为新模式。";return;
        }
        var rebased=UmaWorkflowLibraryModel.RebaseMode(m,draft,drafts);
        drafts.Clear();foreach(var pair in rebased)drafts[pair.Key]=pair.Value;
        editor.LoadDocument(drafts.TryGetValue(Key,out var current)?current:UmaWorkflowLibraryModel.Resolve(m,Profile()!));
        MarkDirty();SelectionChanged?.Invoke();status.Text="本模式流程已应用到草稿，尚未保存。其他配置参数保留；最后请点底部保存条写入。";
    }
    public void DiscardDraft()
    {
        if(!initialized||!HasValidSelection())return;
        if(v2BuiltinMode&&buildId!=null) {
            buildDrafts.Remove(buildId);dirtyBuilds.Remove(buildId);polishTransientDirtySelections.Remove("build:"+buildId);buildNames.Remove(buildId);purityUndoBuilds.Remove(buildId);
            LoadSelection();
            status.Text="已放弃当前培养方案的未保存修改，恢复到上次保存版本。";
            ToastRequested?.Invoke("已放弃未保存修改，还原到上次保存的培养方案。",false,"info");
            return;
        }
        drafts.Remove(Key);dirty.Remove(Key);polishTransientDirtySelections.Remove("profile:"+Key);profileNames.Remove(Key);purityUndo.Remove(Key);
        LoadSelection();
        status.Text="已放弃当前配置的未保存修改，恢复到上次保存版本。";
        ToastRequested?.Invoke("已放弃未保存修改，还原到上次保存的配置。",false,"info");
    }
}
