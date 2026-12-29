using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWorkflowLibraryView
{
    public async Task OpenProfileManagerModalAsync()
    {
        if(!initialized||(!v2BuiltinMode&&Mode()==null))return;
        if(Avalonia.Controls.TopLevel.GetTopLevel(SelectorBar) is not Window owner)
        {
            OpenConfiguration();
            return;
        }
        IReadOnlyList<PacerProfileManagerWindow.ProfileItemInfo> ReadItems()
        {
            var list=new List<PacerProfileManagerWindow.ProfileItemInfo>();
            if(v2BuiltinMode) {
                foreach(var b in ScenarioBuilds) {
                    var bid=(string?)b["id"]??"";
                    var bname=(string?)b["name"]??"培养方案";
                    var purpose=PurposeOf(b);
                    var isCur=string.Equals(bid,buildId,StringComparison.Ordinal);
                    var doc=isCur?ReadSelectedDocument():UmaWorkflowLibraryModel.CompileV2(ActiveBuild(bid)??b,purpose,builtinTemplates);
                    var node=doc.Obj("run_graph").Arr("nodes")?.OfType<JObject>().FirstOrDefault(r=>(string?)r["kind"] is "career" or "cut");
                    var pol=doc.Obj("policies").Obj(node.Str("policy")??"default");
                    var isCut=(string?)node?["kind"]=="cut";
                    var opt=pol.Obj(isCut?"cut_options":"career_options");
                    var st=(isCut?opt?["cut"]:opt?["setup"]) as JObject;
                    var eq=EquipmentText(st);
                    if(careerBatchLimits!=null&&CanRepeatCareer(doc))eq+=$" · 连续 {CareerCount(doc)} 局";
                    var reports=PacerPurity.EvaluateDocument(doc,stepId=>provenanceStore?.Read(purpose,bid,stepId));
                    list.Add(new PacerProfileManagerWindow.ProfileItemInfo(bid,bname,isCur,$"〔{TypeLabel(purpose)}〕 {eq}",reports));
                }
                return list;
            }
            var m=Mode();if(m==null)return Array.Empty<PacerProfileManagerWindow.ProfileItemInfo>();
            foreach(var p in (m["profiles"] as JArray??new()).OfType<JObject>())
            {
                var pid=(string?)p["id"]??"";
                var pname=(string?)p["name"]??"配置";
                var key=modeId+"/"+pid;
                var isCur=string.Equals(pid,profileId,StringComparison.Ordinal);
                var doc=isCur?ReadSelectedDocument():drafts.TryGetValue(key,out var d)?d:UmaWorkflowLibraryModel.Resolve(m,p);
                var node=doc.Obj("run_graph").Arr("nodes")?.OfType<JObject>().FirstOrDefault(r=>(string?)r["kind"] is "career" or "cut");
                var pol=doc.Obj("policies").Obj(node.Str("policy")??"default");
                var isCut=(string?)node?["kind"]=="cut";
                var opt=pol.Obj(isCut?"cut_options":"career_options");
                var st=(isCut?opt?["cut"]:opt?["setup"]) as JObject;
                var eq=EquipmentText(st);
                if(careerBatchLimits!=null&&CanRepeatCareer(doc))eq+=$" · 连续 {CareerCount(doc)} 局";
                var reports=PacerPurity.EvaluateDocument(doc,stepId=>provenanceStore?.Read(modeId,pid,stepId));
                list.Add(new PacerProfileManagerWindow.ProfileItemInfo(pid,pname,isCur,eq,reports));
            }
            return list;
        }
        var createType=TypePicker("ProfileManagerCreateType");
        var copyType=TypePicker("ProfileManagerCopyType");
        var win=new PacerProfileManagerWindow(
            v2BuiltinMode?$"{ScenarioName} · 管理方案":SelectedModeLabel,
            ReadItems,
            async pid=>await SwitchProfileByIdAsync(pid),
            async pid=>await DeleteProfileByIdAsync(pid),
            async name=>{saveAsName.Text=name;await CreateBlankCoreAsync(PickedType(createType));},
            async newName=>await RenameCurrentProfileAsync(newName),
            async (copyName,purify)=>{saveAsName.Text=copyName;saveAsPurify.IsChecked=purify;saveAsPurifyTouched=true;await SaveAsCoreAsync(false,PickedType(copyType));},
            v2BuiltinMode&&!IsUaf?StrategyPackCatalog.BuildPresets:Array.Empty<BuildPresetEntry>(),
            v2BuiltinMode&&!IsUaf?(preset,n,deck)=>CreateBuildFromPresetAsync(preset,n,deck,PickedType(createType)):null,
            readBuildPresets:()=>v2BuiltinMode&&!IsUaf?StrategyPackCatalog.BuildPresets:Array.Empty<BuildPresetEntry>(),
            onImportConfigPath:v2BuiltinMode?ImportConfigFromPathAsync:null,
            onExportConfigPath:v2BuiltinMode?ExportCurrentBuildToPathAsync:null,
            readSuggestedExportName:()=>PacerConfigTransfer.SanitizeFileName(SelectedConfigurationLabel),
            createType:createType,copyType:copyType
        );
        UmaCutPanel.PacerPolishTheme.Install(win);
        UmaCutPanel.PacerPolishTheme.Bind(win,TemplatedControl.BackgroundProperty,UmaCutPanel.PacerPolishTheme.Bg);
        UmaCutPanel.PacerPolishTheme.Bind(win,TemplatedControl.ForegroundProperty,UmaCutPanel.PacerPolishTheme.Text);
        polishProfileManager=win;
        try { await win.ShowDialog(owner); } finally { polishProfileManager=null; }
    }
    private async Task CreateBuildFromPresetAsync(BuildPresetEntry preset,string customName,bool preserveDeckSlot,string type)
    {
        if(busy||!initialized||!v2BuiltinMode||!CommitOrdinary())return;
        if(HasPolishUnsavedChanges&&!await ConfirmSelectionChangeAsync())throw new OperationCanceledException("已取消切换，保留原草稿。");
        var tpl=JObject.Parse(preset.BuildJson);
        var candidate=(JObject)savedLibrary.DeepClone();
        bool BuildNameUsed(string n)=>BuildNameExists(library,n,purpose:type)||BuildNameExists(candidate,n,purpose:type);
        var stem=string.IsNullOrWhiteSpace(customName)?((string?)tpl["name"]??preset.Name):customName.Trim();
        var name=stem;
        for(var idx=2;BuildNameUsed(name);idx++)name=stem+" "+idx;
        JToken? currentDeck=preserveDeckSlot?ActiveBuild().Obj("recipe").Obj("setup").Val("support_deck"):null;
        var created=UmaWorkflowLibraryModel.CreateBuildFromTemplate(tpl,name,currentDeck);
        UmaWorkflowLibraryModel.SetPlanType(created,ScenarioId,type);
        var createdId=(string)created["id"]!;
        candidate.RequireArr("builds").Add(created);
        candidate["selected_build_id"]=createdId;
        candidate["selected_mode_id"]=type;
        SetBusy(true);
        try {
            var saved=await PersistLibrary(candidate,"pre-build-preset");
            savedLibrary=(JObject)saved.DeepClone();
            library=(JObject)saved.DeepClone();
            profileId=buildId=createdId;modeId=type;needsPurpose=false;
            LoadSelection();
            status.Text=$"已从模板新建培养方案「{name}」并切换（已保留全部原方案）。";
            ToastRequested?.Invoke($"已从模板新建培养方案「{name}」。",false,"ok");
        } finally{SetBusy(false);}
    }

    private async Task SwitchProfileByIdAsync(string targetId)
    {
        if(busy||!initialized||string.IsNullOrEmpty(targetId))return;
        if(v2BuiltinMode) {
            if(!needsPurpose && string.Equals(targetId,buildId,StringComparison.Ordinal))return;
            if(!await ConfirmSelectionChangeAsync())throw new OperationCanceledException("已取消切换，当前修改仍保留。");
            ChoosePlan(targetId);
            return;
        }
        if(string.Equals(targetId,profileId,StringComparison.Ordinal))return;
        if(!await ConfirmSelectionChangeAsync())throw new OperationCanceledException("已取消切换，当前修改仍保留。");
        profileId=targetId;
        if(Mode() is JObject m)m["selected_profile_id"]=profileId;
        LoadSelection();
    }
    private async Task RenameCurrentProfileAsync(string newName)
    {
        var trimmed=newName.Trim();
        if(trimmed.Length==0)throw new InvalidOperationException("名称不能为空。");
        if(v2BuiltinMode) {
            if(Build() is not JObject currentBuild||string.IsNullOrEmpty(buildId))return;
            if(BuildNameExists(library,trimmed,buildId))throw new InvalidOperationException("已有同名培养方案。");
            var candidate=(JObject)savedLibrary.DeepClone();
            var target=(candidate["builds"] as JArray??new()).OfType<JObject>().FirstOrDefault(b=>(string?)b["id"]==buildId);
            if(target==null)throw new InvalidOperationException("尚未保存的新培养方案请先点“保存方案”。");
            target["name"]=trimmed;
            SetBusy(true);
            try {
                var saved=await PersistLibrary(candidate);
                savedLibrary=saved;
                currentBuild["name"]=trimmed;
                if(buildDrafts.TryGetValue(buildId,out var db))db["name"]=trimmed;
                buildNames.Remove(buildId);
                RefreshPickers();
                ToastRequested?.Invoke($"已将当前培养方案重命名为「{trimmed}」。",false,"ok");
            } finally{SetBusy(false);}
            return;
        }
        if(Mode() is not JObject editingMode||Profile() is not JObject currentProfile)return;
        if(ProfileNameExists(editingMode,trimmed,profileId))throw new InvalidOperationException("当前模式下已有同名配置。");
        var candidateV1=(JObject)savedLibrary.DeepClone();
        var modesArr=(isV2?candidateV1["custom_modes"]:candidateV1["modes"]) as JArray??new JArray();
        var targetMode=modesArr.OfType<JObject>().FirstOrDefault(m=>(string?)m["id"]==modeId);
        var targetProfile=(targetMode?["profiles"] as JArray??new()).OfType<JObject>().FirstOrDefault(p=>(string?)p["id"]==profileId);
        if(targetProfile==null)throw new InvalidOperationException("尚未保存的新配置请先点“保存配置”。");
        targetProfile["name"]=trimmed;
        SetBusy(true);
        try {
            var saved=await PersistLibrary(candidateV1);
            savedLibrary=saved;
            currentProfile["name"]=trimmed;
            profileNames.Remove(Key);
            RefreshPickers();
            ToastRequested?.Invoke($"已将当前配置重命名为「{trimmed}」。",false,"ok");
        }
        finally{SetBusy(false);}
    }
    private async Task DeleteProfileByIdAsync(string targetProfileId)
    {
        if(busy||!initialized)return;
        if(v2BuiltinMode) {
            if(ScenarioBuilds.Count()<=1)throw new InvalidOperationException("至少需保留一套培养方案，无法删除最后一套。");
            if(string.Equals(targetProfileId,buildId,StringComparison.Ordinal)){await DeleteSelectedProfileAsync();return;}
            var deletedName=(string?)Build(targetProfileId)?["name"]??"培养方案";
            var candidate=(JObject)savedLibrary.DeepClone();
            if(!UmaWorkflowLibraryModel.RemoveBuild(candidate,targetProfileId,out _))
                throw new InvalidOperationException("指定培养方案无法删除。");
            candidate["selected_build_id"]=buildId;
            candidate["selected_mode_id"]=modeId;
            SetBusy(true);
            try {
                var saved=await PersistLibrary(candidate);
                savedLibrary=saved;
                UmaWorkflowLibraryModel.RemoveBuild(library,targetProfileId,out _);
                buildDrafts.Remove(targetProfileId);dirtyBuilds.Remove(targetProfileId);buildNames.Remove(targetProfileId);purityUndoBuilds.Remove(targetProfileId);
                UpdateSummary();
                ToastRequested?.Invoke($"已删除培养方案「{deletedName}」。",false,"info");
            } finally{SetBusy(false);}
            return;
        }
        if(Mode() is not JObject editingMode)return;
        if((editingMode["profiles"] as JArray)?.Count<=1)
            throw new InvalidOperationException("每个育成模式至少需保留一个运行配置，无法删除最后一个配置。");
        if(string.Equals(targetProfileId,profileId,StringComparison.Ordinal))
        {
            await DeleteSelectedProfileAsync();
            return;
        }
        var targetLocal=(editingMode["profiles"] as JArray)?.OfType<JObject>().FirstOrDefault(p=>(string?)p["id"]==targetProfileId);
        var deletedNameV1=(string?)targetLocal?["name"]??"配置";
        var candidateV1=(JObject)savedLibrary.DeepClone();
        var modesArr=(isV2?candidateV1["custom_modes"]:candidateV1["modes"]) as JArray??new JArray();
        var targetMode=modesArr.OfType<JObject>().FirstOrDefault(m=>(string?)m["id"]==modeId);
        if(targetMode==null||!UmaWorkflowLibraryModel.RemoveProfile(targetMode,targetProfileId,out _))
            throw new InvalidOperationException("指定配置无法删除。");
        candidateV1["selected_mode_id"]=modeId;
        SetBusy(true);
        try {
            var saved=await PersistLibrary(candidateV1);
            savedLibrary=saved;
            UmaWorkflowLibraryModel.RemoveProfile(editingMode,targetProfileId,out _);
            var deletedKey=modeId+"/"+targetProfileId;
            drafts.Remove(deletedKey);dirty.Remove(deletedKey);profileNames.Remove(deletedKey);purityUndo.Remove(deletedKey);
            provenanceStore?.Clear(modeId,targetProfileId);
            UpdateSummary();
            ToastRequested?.Invoke($"已删除配置「{deletedNameV1}」。",false,"info");
        }
        finally{SetBusy(false);}
    }
    public Task CreateBlankConfigurationAsync()=>CreateBlankCoreAsync(modeId??Regular);
    private async Task CreateBlankCoreAsync(string type)
    {
        if(busy||!initialized||!CommitOrdinary())return;
        if(HasPolishUnsavedChanges&&!await ConfirmSelectionChangeAsync())throw new OperationCanceledException("已取消切换，保留原草稿。");
        if(v2BuiltinMode) {
            var candidate=(JObject)savedLibrary.DeepClone();
            bool BuildNameUsed(string n)=>BuildNameExists(library,n,purpose:type)||BuildNameExists(candidate,n,purpose:type);
            var stem=string.IsNullOrWhiteSpace(saveAsName.Text)?"纯净新方案":saveAsName.Text.Trim();
            var name=stem;
            for(var idx=2;BuildNameUsed(name);idx++)name=stem+" "+idx;
            var blank=UmaWorkflowLibraryModel.CreateBlankBuild(name,IsUaf?null:newPolicyDefaultsByMode);
            UmaWorkflowLibraryModel.SetPlanType(blank,ScenarioId,type,newPlan:true);
            // Only newly created parent plans adopt the shared automatic-finish budget.
            if(type==ParentPlan && blank["recipe"] is JObject recipe)recipe["terminal_skills"]??=true;
            var blankId=(string)blank["id"]!;
            candidate.RequireArr("builds").Add(blank);
            candidate["selected_build_id"]=blankId;
            candidate["selected_mode_id"]=type;
            SetBusy(true);
            try {
                var saved=await PersistLibrary(candidate);
                savedLibrary=(JObject)saved.DeepClone();
                library=(JObject)saved.DeepClone();
                profileId=buildId=blankId;modeId=type;needsPurpose=false;
                saveAsName.Text="";LoadSelection();
                status.Text=$"已新建空白纯净培养方案「{name}」并切换。";
                ToastRequested?.Invoke($"已新建空白纯净培养方案「{name}」。",false,"ok");
            } catch(Exception error) {
                status.Text="新建空白方案失败："+error.Message;
            } finally{SetBusy(false);}
            return;
        }
        if(Mode() is not JObject editingMode)return;
        var candidateV1=(JObject)savedLibrary.DeepClone();
        var modesArr=(isV2?candidateV1["custom_modes"]:candidateV1["modes"]) as JArray??new JArray();
        var targetMode=modesArr.OfType<JObject>().FirstOrDefault(m=>(string?)m["id"]==modeId);
        if(targetMode==null)return;
        bool NameUsed(string n)=>ProfileNameExists(editingMode,n)||ProfileNameExists(targetMode,n);
        var stemV1=string.IsNullOrWhiteSpace(saveAsName.Text)?"纯净新配置":saveAsName.Text.Trim();
        var nameV1=stemV1;
        for(var idx=2;NameUsed(nameV1);idx++)nameV1=stemV1+" "+idx;
        if(targetMode.Arr("profiles") is not JArray targetProfiles || editingMode.Arr("profiles") is not JArray editingProfiles) {
            status.Text="运行配置列表未读完整，请刷新后重试。";return;
        }
        var blankV1=UmaWorkflowLibraryModel.CreateBlankProfile(targetMode,nameV1,newPolicyDefaultsByMode);
        var blankIdV1=(string)blankV1["id"]!;
        targetProfiles.Add(blankV1);
        targetMode["selected_profile_id"]=blankIdV1;
        candidateV1["selected_mode_id"]=modeId;
        SetBusy(true);
        try {
            var saved=await PersistLibrary(candidateV1);
            var savedArr=(isV2?saved["custom_modes"]:saved["modes"]) as JArray??new JArray();
            var savedMode=savedArr.OfType<JObject>().Single(m=>(string?)m["id"]==modeId);
            var savedBlank=(savedMode["profiles"] as JArray??new()).OfType<JObject>().Single(p=>(string?)p["id"]==blankIdV1);
            savedLibrary=saved;
            editingProfiles.Add(savedBlank.DeepClone());
            profileId=blankIdV1;library["selected_mode_id"]=modeId;
            saveAsName.Text="";LoadSelection();
            status.Text=$"已新建空白纯净配置「{nameV1}」并切换。";
            ToastRequested?.Invoke($"已新建空白纯净配置「{nameV1}」。",false,"ok");
        } catch(Exception error) {
            status.Text="新建空白配置失败："+error.Message;
        } finally{SetBusy(false);}
    }
    public async Task DeleteSelectedProfileAsync()
    {
        if(busy||!initialized)return;
        if(v2BuiltinMode) {
            if(ScenarioBuilds.Count()<=1){status.Text="至少需保留一套培养方案，无法删除最后一套。";return;}
            if(Build() is not JObject currentBuild||string.IsNullOrEmpty(buildId))return;
            var deletedId=buildId!;
            var deletedName=SelectedConfigurationLabel;
            var candidate=(JObject)savedLibrary.DeepClone();
            if(!UmaWorkflowLibraryModel.RemoveBuild(candidate,deletedId,out var nextBid)) {
                status.Text="当前培养方案尚未保存或无法删除。";return;
            }
            nextBid=(string?)ScenarioBuilds.FirstOrDefault(x=>(string?)x["id"]!=deletedId&&SavedBuild(x.Str("id"))!=null)?["id"]??nextBid;
            candidate["selected_build_id"]=nextBid;
            candidate["selected_mode_id"]=PurposeOf(Build(nextBid));
            SetBusy(true);
            try {
                var saved=await PersistLibrary(candidate);
                savedLibrary=(JObject)saved.DeepClone();
                UmaWorkflowLibraryModel.RemoveBuild(library,deletedId,out var nextEdBid);
                buildDrafts.Remove(deletedId);dirtyBuilds.Remove(deletedId);buildNames.Remove(deletedId);purityUndoBuilds.Remove(deletedId);
                profileId=buildId=nextBid??nextEdBid;library["selected_build_id"]=buildId;
                LoadSelection();
                status.Text=$"已删除培养方案「{deletedName}」。";
            } catch(Exception error) {
                status.Text="删除培养方案失败："+error.Message;
            } finally{SetBusy(false);}
            return;
        }
        if(Mode() is not JObject editingMode||Profile() is not JObject currentProfile)return;
        if((editingMode["profiles"] as JArray)?.Count<=1) {
            status.Text="每个育成模式至少需保留一个运行配置，无法删除最后一个配置。";return;
        }
        var deletedIdV1=(string)currentProfile["id"]!;
        var deletedNameV1=SelectedConfigurationLabel;
        var candidateV1=(JObject)savedLibrary.DeepClone();
        var modesArr=(isV2?candidateV1["custom_modes"]:candidateV1["modes"]) as JArray??new JArray();
        var targetMode=modesArr.OfType<JObject>().FirstOrDefault(m=>(string?)m["id"]==modeId);
        if(targetMode==null||!UmaWorkflowLibraryModel.RemoveProfile(targetMode,deletedIdV1,out var nextId)) {
            status.Text="当前配置尚未保存或无法删除。";return;
        }
        candidateV1["selected_mode_id"]=modeId;
        SetBusy(true);
        try {
            var saved=await PersistLibrary(candidateV1);
            savedLibrary=saved;
            UmaWorkflowLibraryModel.RemoveProfile(editingMode,deletedIdV1,out var nextEditingId);
            var deletedKey=modeId+"/"+deletedIdV1;
            drafts.Remove(deletedKey);dirty.Remove(deletedKey);profileNames.Remove(deletedKey);purityUndo.Remove(deletedKey);
            provenanceStore?.Clear(modeId,deletedIdV1);
            profileId=nextEditingId??nextId;library["selected_mode_id"]=modeId;
            LoadSelection();
            status.Text=$"已删除配置「{deletedNameV1}」。";
        } catch(Exception error) {
            status.Text="删除配置失败："+error.Message;
        } finally{SetBusy(false);}
    }
}
