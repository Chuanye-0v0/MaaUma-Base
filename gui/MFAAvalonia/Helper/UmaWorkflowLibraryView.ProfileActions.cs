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
    private static bool BuildNameExists(JObject libObj,string name,string? exceptId=null)=>
        (libObj["builds"] as JArray??new()).OfType<JObject>().Any(b=>
            (exceptId==null||(string?)b["id"]!=exceptId)
            &&string.Equals(((string?)b["name"])?.Trim(),name,StringComparison.OrdinalIgnoreCase));
    public async Task SaveAsync()
    {
        if(busy||!initialized)return;
        if(!CommitOrdinary()){OpenConfiguration();return;}
        CaptureEditor();
        if(v2BuiltinMode) {
            if(ActiveBuild() is not JObject active||string.IsNullOrEmpty(buildId))return;
            var bid=buildId!;
            var candidate=(JObject)savedLibrary.DeepClone();
            var targetBuild=(candidate["builds"] as JArray??new()).OfType<JObject>().FirstOrDefault(x=>(string?)x["id"]==bid);
            if(targetBuild==null) {
                targetBuild=(JObject)active.DeepClone();
                ((JArray)(candidate["builds"]??=new JArray())).Add(targetBuild);
            } else {
                var idx=((JArray)candidate["builds"]!).IndexOf(targetBuild);
                ((JArray)candidate["builds"]!)[idx]=active.DeepClone();
                targetBuild=(JObject)((JArray)candidate["builds"]!)[idx];
            }
            if(buildNames.TryGetValue(bid,out var pendingBuildName)) {
                var trimmed=pendingBuildName.Trim();
                if(trimmed.Length==0){status.Text="请填写培养方案名称。";OpenConfiguration();return;}
                if(BuildNameExists(candidate,trimmed,bid)){status.Text="已有同名培养方案。";OpenConfiguration();return;}
                targetBuild["name"]=trimmed;
            }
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
                status.Text="当前培养方案已保存（五种模式共用主体配置，各模式要求按方案记忆）；其他方案的未保存修改保留在草稿中。";
                ToastRequested?.Invoke($"已保存培养方案「{targetBuild["name"] ?? SelectedConfigurationLabel}」（{SelectedModeLabel}）。",false,"ok");
            }
            finally{SetBusy(false);}
            return;
        }
        if(Mode() is not JObject m||Profile()==null)return;
        var draft=ReadSelectedDocument();
        if(!UmaWorkflowLibraryModel.SameTopology((JObject)m["document"]!,draft)) {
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
    private async Task<JObject> PersistLibrary(JObject candidate, string? backupReason = null)
    {
        var act=isV2?"save_workflow_library_v2":"save_workflow_library";
        var req=new JObject{["action"]=act,["library"]=candidate};
        if(isV2&&!string.IsNullOrWhiteSpace(backupReason))req["backup_reason"]=backupReason;
        var result=await request(req);
        return (JObject)(result["library"] as JObject??throw new InvalidOperationException("保存结果未返回配置库，请刷新确认。")).DeepClone();
    }
    public async Task SaveAsAsync()
    {
        if(busy||!initialized||!CommitOrdinary())return;
        if(v2BuiltinMode) {
            if(ActiveBuild() is not JObject origBuild)return;
            CaptureEditor();
            var curBuild=(JObject)(ActiveBuild()!).DeepClone();
            var candidate=(JObject)savedLibrary.DeepClone();
            bool BuildNameUsed(string n)=>BuildNameExists(library,n)||BuildNameExists(candidate,n);
            var bName=saveAsName.Text?.Trim()??"";
            if(bName.Length==0) {
                var stem=SelectedConfigurationLabel+" 副本";
                bName=stem;
                for(var number=2;BuildNameUsed(bName);number++)bName=stem+" "+number;
            } else if(BuildNameUsed(bName)){status.Text="已有同名培养方案，请换一个另存为名称。";return;}
            var copyBuild=UmaWorkflowLibraryModel.CopyBuild(curBuild,bName,saveAsPurify.IsChecked==true);
            var copyBid=(string)copyBuild["id"]!;
            ((JArray)(candidate["builds"]??=new JArray())).Add(copyBuild);
            candidate["selected_build_id"]=copyBid;
            candidate["selected_mode_id"]=modeId;
            SetBusy(true);
            try {
                var saved=await PersistLibrary(candidate);
                savedLibrary=(JObject)saved.DeepClone();
                library=(JObject)saved.DeepClone();
                buildId=copyBid;
                saveAsName.Text="";LoadSelection();
                status.Text=$"已另存为独立培养方案「{bName}」，原方案内容与各自草稿已保留。";
                ToastRequested?.Invoke($"已另存为独立培养方案「{bName}」。",false,"ok");
            } catch(Exception error) {
                status.Text="另存失败，当前草稿已保留。"+error.Message;
            } finally{SetBusy(false);}
            return;
        }
        if(Mode() is not JObject editingMode||Profile() is not JObject original)return;
        var draft=(JObject)ReadSelectedDocument().DeepClone();
        if(saveAsPurify.IsChecked==true)
            PacerPurity.PurifyDocument(draft,PurityLayer.DecisionPreferences|PurityLayer.L1Attribute);
        var candidateV1=(JObject)savedLibrary.DeepClone();
        var modesArr=(isV2?candidateV1["custom_modes"]:candidateV1["modes"]) as JArray??new JArray();
        var targetMode=modesArr.OfType<JObject>().FirstOrDefault(mode=>(string?)mode["id"]==modeId);
        if(targetMode?["document"] is not JObject topology||!UmaWorkflowLibraryModel.SameTopology(topology,draft)) {
            status.Text="请先保存这个模式的流程，再在该模式下另存运行配置。当前草稿已保留。";return;
        }
        bool NameUsed(string name)=>ProfileNameExists(editingMode,name)||ProfileNameExists(targetMode,name);
        var name=saveAsName.Text?.Trim()??"";
        if(name.Length==0) {
            var stem=SelectedConfigurationLabel+" 副本";
            name=stem;
            for(var number=2;NameUsed(name);number++)name=stem+" "+number;
        } else if(NameUsed(name)){status.Text="此育成模式已有同名配置，请换一个另存为名称。";return;}

        var copy=UmaWorkflowLibraryModel.CopyProfile(original,name);
        UmaWorkflowLibraryModel.Capture(targetMode,copy,draft);
        var copyId=(string)copy["id"]!;
        ((JArray)targetMode["profiles"]!).Add(copy);
        targetMode["selected_profile_id"]=copyId;
        candidateV1["selected_mode_id"]=modeId;
        SetBusy(true);
        try {
            var saved=await PersistLibrary(candidateV1);
            var savedArr=(isV2?saved["custom_modes"]:saved["modes"]) as JArray??new JArray();
            var savedMode=savedArr.OfType<JObject>().Single(mode=>(string?)mode["id"]==modeId);
            var savedCopy=(savedMode["profiles"] as JArray??new()).OfType<JObject>().Single(profile=>(string?)profile["id"]==copyId);
            savedLibrary=saved;
            ((JArray)editingMode["profiles"]!).Add(savedCopy.DeepClone());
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
                foreach(var b in Builds) {
                    var bid=(string?)b["id"]??"";
                    var bname=(string?)b["name"]??"培养方案";
                    var isCur=string.Equals(bid,buildId,StringComparison.Ordinal);
                    var doc=isCur?ReadSelectedDocument():UmaWorkflowLibraryModel.CompileV2(ActiveBuild(bid)??b,modeId!,builtinTemplates);
                    var node=(doc["run_graph"]?["nodes"] as JArray)?.OfType<JObject>().FirstOrDefault(r=>(string?)r["kind"] is "career" or "cut");
                    var pol=doc["policies"]?[(string?)node?["policy"]??"default"];
                    var isCut=(string?)node?["kind"]=="cut";
                    var opt=(isCut?pol?["cut_options"]:pol?["career_options"]) as JObject;
                    var st=(isCut?opt?["cut"]:opt?["setup"]) as JObject;
                    var eq=EquipmentText(st);
                    if(careerBatchLimits!=null&&CanRepeatCareer(doc))eq+=$" · 连续 {CareerCount(doc)} 局";
                    var reports=PacerPurity.EvaluateDocument(doc,stepId=>provenanceStore?.Read(modeId,bid,stepId));
                    list.Add(new PacerProfileManagerWindow.ProfileItemInfo(bid,bname,isCur,eq,reports));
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
                var node=(doc["run_graph"]?["nodes"] as JArray)?.OfType<JObject>().FirstOrDefault(r=>(string?)r["kind"] is "career" or "cut");
                var pol=doc["policies"]?[(string?)node?["policy"]??"default"];
                var isCut=(string?)node?["kind"]=="cut";
                var opt=(isCut?pol?["cut_options"]:pol?["career_options"]) as JObject;
                var st=(isCut?opt?["cut"]:opt?["setup"]) as JObject;
                var eq=EquipmentText(st);
                if(careerBatchLimits!=null&&CanRepeatCareer(doc))eq+=$" · 连续 {CareerCount(doc)} 局";
                var reports=PacerPurity.EvaluateDocument(doc,stepId=>provenanceStore?.Read(modeId,pid,stepId));
                list.Add(new PacerProfileManagerWindow.ProfileItemInfo(pid,pname,isCur,eq,reports));
            }
            return list;
        }
        var win=new PacerProfileManagerWindow(
            v2BuiltinMode?$"培养方案（当前：{SelectedModeLabel}）":SelectedModeLabel,
            ReadItems,
            async pid=>await SwitchProfileByIdAsync(pid),
            async pid=>await DeleteProfileByIdAsync(pid),
            async name=>{saveAsName.Text=name;await CreateBlankConfigurationAsync();},
            async newName=>await RenameCurrentProfileAsync(newName),
            async (copyName,purify)=>{saveAsName.Text=copyName;saveAsPurify.IsChecked=purify;saveAsPurifyTouched=true;await SaveAsAsync();},
            v2BuiltinMode?StrategyPackCatalog.BuildPresets:Array.Empty<BuildPresetEntry>(),
            v2BuiltinMode?CreateBuildFromPresetAsync:null,
            readBuildPresets:()=>v2BuiltinMode?StrategyPackCatalog.BuildPresets:Array.Empty<BuildPresetEntry>(),
            onImportConfigPath:v2BuiltinMode?ImportConfigFromPathAsync:null,
            onExportConfigPath:v2BuiltinMode?ExportCurrentBuildToPathAsync:null,
            readSuggestedExportName:()=>PacerConfigTransfer.SanitizeFileName(SelectedConfigurationLabel)
        );
        UmaCutPanel.PacerPolishTheme.Install(win);
        UmaCutPanel.PacerPolishTheme.Bind(win,TemplatedControl.BackgroundProperty,UmaCutPanel.PacerPolishTheme.Bg);
        UmaCutPanel.PacerPolishTheme.Bind(win,TemplatedControl.ForegroundProperty,UmaCutPanel.PacerPolishTheme.Text);
        polishProfileManager=win;
        try { await win.ShowDialog(owner); } finally { polishProfileManager=null; }
    }
    private async Task CreateBuildFromPresetAsync(BuildPresetEntry preset,string customName,bool preserveDeckSlot)
    {
        if(busy||!initialized||!v2BuiltinMode||!CommitOrdinary())return;
        var tpl=JObject.Parse(preset.BuildJson);
        var candidate=(JObject)savedLibrary.DeepClone();
        bool BuildNameUsed(string n)=>BuildNameExists(library,n)||BuildNameExists(candidate,n);
        var stem=string.IsNullOrWhiteSpace(customName)?((string?)tpl["name"]??preset.Name):customName.Trim();
        var name=stem;
        for(var idx=2;BuildNameUsed(name);idx++)name=stem+" "+idx;
        JToken? currentDeck=preserveDeckSlot?ActiveBuild()?["recipe"]?["setup"]?["support_deck"]:null;
        var created=UmaWorkflowLibraryModel.CreateBuildFromTemplate(tpl,name,currentDeck);
        var createdId=(string)created["id"]!;
        ((JArray)(candidate["builds"]??=new JArray())).Add(created);
        candidate["selected_build_id"]=createdId;
        candidate["selected_mode_id"]=modeId;
        SetBusy(true);
        try {
            var saved=await PersistLibrary(candidate,"pre-build-preset");
            savedLibrary=(JObject)saved.DeepClone();
            library=(JObject)saved.DeepClone();
            buildId=createdId;
            LoadSelection();
            status.Text=$"已从模板新建培养方案「{name}」并切换（已保留全部原方案）。";
            ToastRequested?.Invoke($"已从模板新建培养方案「{name}」。",false,"ok");
        } finally{SetBusy(false);}
    }
    public async Task<string> ExportCurrentBuildToPathAsync(string filePath)
    {
        if(busy||!initialized||!v2BuiltinMode)
            throw new InvalidOperationException("当前状态暂不支持导出配置。");
        if(!CommitOrdinary())
            throw new InvalidOperationException("请先修正当前页面中的未保存输入后再导出。");
        CaptureEditor();
        var active=ActiveBuild()??throw new InvalidOperationException("未找到当前培养方案。");
        var envelope=PacerConfigTransfer.CreateExportEnvelope(active);
        var dir=Path.GetDirectoryName(filePath);
        if(!string.IsNullOrWhiteSpace(dir))Directory.CreateDirectory(dir);
        File.WriteAllText(filePath,envelope.ToString(Newtonsoft.Json.Formatting.Indented),Encoding.UTF8);
        var displayName=(string?)envelope["name"]??SelectedConfigurationLabel;
        var msg=$"已导出配置「{displayName}」（已自动清零体力药与萝卜消耗上限）。";
        status.Text=msg;
        ToastRequested?.Invoke(msg,false,"ok");
        return msg;
    }
    public async Task<string> ImportConfigFromPathAsync(string filePath)
    {
        if(busy||!initialized||!v2BuiltinMode)
            throw new InvalidOperationException("当前状态暂不支持导入配置。");
        if(string.IsNullOrWhiteSpace(filePath)||!File.Exists(filePath))
            throw new InvalidOperationException("找不到指定的配置文件。");
        if(!CommitOrdinary())
            throw new InvalidOperationException("请先修正当前页面中的未保存输入后再导入配置。");

        var isZip=string.Equals(Path.GetExtension(filePath),".zip",StringComparison.OrdinalIgnoreCase)||LooksLikeZip(filePath);
        if(isZip)
        {
            var outcome=PacerConfigTransfer.ImportZip(filePath,ResolvePacerRoot());
            if(outcome.InstalledPacks.Count>0)
            {
                StrategyPackCatalog.RegisterPackRoot(Path.Combine(ResolvePacerRoot(),"strategy_pack"),reloadIfAdded:false);
                StrategyPackCatalog.Reload();
                try { await request(new JObject{["action"]="reload_strategy_packs"}); } catch { }
                RefreshPickers();
                LoadSelection();
                var packNames=string.Join("、",outcome.InstalledPacks.Select(p=>p.DisplayName));
                var presetTotal=outcome.InstalledPacks.Sum(p=>p.BuildPresetCount);
                var msg=presetTotal>0
                    ?$"已导入配置包「{packNames}」（含 {presetTotal} 套预设模板），可在下方选择并一键新建方案。"
                    :$"已导入配置包「{packNames}」，策略与配置目录已立即刷新。";
                status.Text=msg;
                ToastRequested?.Invoke(msg,false,"ok");
                return msg;
            }
            if(outcome.ImportedBuilds.Count>0)
                return await AppendImportedBuildsAsync(outcome.ImportedBuilds);
            throw new InvalidOperationException("压缩包内未找到有效的配置文件或配置包清单。");
        }

        var jsonText=File.ReadAllText(filePath,Encoding.UTF8);
        var builds=PacerConfigTransfer.ExtractBuildsFromJson(jsonText,Path.GetFileNameWithoutExtension(filePath));
        return await AppendImportedBuildsAsync(builds);
    }
    private static bool LooksLikeZip(string filePath)
    {
        try
        {
            using var fs=File.OpenRead(filePath);
            return fs.ReadByte()=='P'&&fs.ReadByte()=='K';
        }
        catch { return false; }
    }
    private async Task<string> AppendImportedBuildsAsync(IReadOnlyList<JObject> importedBuilds)
    {
        var candidate=(JObject)savedLibrary.DeepClone();
        var arr=(JArray)(candidate["builds"]??=new JArray());
        var existingNames=new HashSet<string>(
            Builds.Concat(arr.OfType<JObject>())
                .Select(b=>((string?)b["name"]??"").Trim())
                .Where(n=>n.Length>0),
            StringComparer.OrdinalIgnoreCase);

        var importedNames=new List<string>();
        string? lastCreatedId=null;
        foreach(var tpl in importedBuilds)
        {
            var stem=((string?)tpl["name"]??"导入的配置").Trim();
            if(stem.Length==0)stem="导入的配置";
            var name=stem;
            for(var idx=2;!existingNames.Add(name);idx++)name=stem+" "+idx;
            var created=UmaWorkflowLibraryModel.CreateBuildFromTemplate(tpl,name,null);
            lastCreatedId=(string)created["id"]!;
            arr.Add(created);
            importedNames.Add(name);
        }
        if(lastCreatedId==null)
            throw new InvalidOperationException("未导入任何有效配置。");

        candidate["selected_build_id"]=lastCreatedId;
        candidate["selected_mode_id"]=modeId;
        SetBusy(true);
        try {
            var saved=await PersistLibrary(candidate,"pre-config-import");
            savedLibrary=(JObject)saved.DeepClone();
            library=(JObject)saved.DeepClone();
            buildId=lastCreatedId;
            LoadSelection();
            var msg=importedNames.Count==1
                ?$"已导入配置「{importedNames[0]}」并切换（原方案已自动备份并保留）。"
                :$"已批量导入 {importedNames.Count} 套配置（含「{importedNames[0]}」等），原方案已自动备份并保留。";
            status.Text=msg;
            ToastRequested?.Invoke(msg,false,"ok");
            return msg;
        } finally{SetBusy(false);}
    }
    private async Task SwitchProfileByIdAsync(string targetId)
    {
        if(busy||!initialized||string.IsNullOrEmpty(targetId))return;
        if(v2BuiltinMode) {
            if(string.Equals(targetId,buildId,StringComparison.Ordinal))return;
            if(!await ConfirmSelectionChangeAsync())throw new OperationCanceledException("已取消切换，当前修改仍保留。");
            buildId=targetId;
            library["selected_build_id"]=buildId;
            LoadSelection();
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
            if(Builds.Count()<=1)throw new InvalidOperationException("至少需保留一套培养方案，无法删除最后一套。");
            if(string.Equals(targetProfileId,buildId,StringComparison.Ordinal)){await DeleteSelectedProfileAsync();return;}
            var deletedName=(string?)Build(targetProfileId)?["name"]??"培养方案";
            var candidate=(JObject)savedLibrary.DeepClone();
            if(!UmaWorkflowLibraryModel.RemoveBuild(candidate,targetProfileId,out _))
                throw new InvalidOperationException("指定培养方案无法删除。");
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
    public async Task CreateBlankConfigurationAsync()
    {
        if(busy||!initialized||!CommitOrdinary())return;
        if(v2BuiltinMode) {
            var candidate=(JObject)savedLibrary.DeepClone();
            bool BuildNameUsed(string n)=>BuildNameExists(library,n)||BuildNameExists(candidate,n);
            var stem=string.IsNullOrWhiteSpace(saveAsName.Text)?"纯净新方案":saveAsName.Text.Trim();
            var name=stem;
            for(var idx=2;BuildNameUsed(name);idx++)name=stem+" "+idx;
            var blank=UmaWorkflowLibraryModel.CreateBlankBuild(name,newPolicyDefaultsByMode);
            var blankId=(string)blank["id"]!;
            ((JArray)(candidate["builds"]??=new JArray())).Add(blank);
            candidate["selected_build_id"]=blankId;
            candidate["selected_mode_id"]=modeId;
            SetBusy(true);
            try {
                var saved=await PersistLibrary(candidate);
                savedLibrary=(JObject)saved.DeepClone();
                library=(JObject)saved.DeepClone();
                buildId=blankId;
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
        var blankV1=UmaWorkflowLibraryModel.CreateBlankProfile(targetMode,nameV1,newPolicyDefaultsByMode);
        var blankIdV1=(string)blankV1["id"]!;
        ((JArray)targetMode["profiles"]!).Add(blankV1);
        targetMode["selected_profile_id"]=blankIdV1;
        candidateV1["selected_mode_id"]=modeId;
        SetBusy(true);
        try {
            var saved=await PersistLibrary(candidateV1);
            var savedArr=(isV2?saved["custom_modes"]:saved["modes"]) as JArray??new JArray();
            var savedMode=savedArr.OfType<JObject>().Single(m=>(string?)m["id"]==modeId);
            var savedBlank=(savedMode["profiles"] as JArray??new()).OfType<JObject>().Single(p=>(string?)p["id"]==blankIdV1);
            savedLibrary=saved;
            ((JArray)editingMode["profiles"]!).Add(savedBlank.DeepClone());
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
            if(Builds.Count()<=1){status.Text="至少需保留一套培养方案，无法删除最后一套。";return;}
            if(Build() is not JObject currentBuild||string.IsNullOrEmpty(buildId))return;
            var deletedId=buildId!;
            var deletedName=SelectedConfigurationLabel;
            var candidate=(JObject)savedLibrary.DeepClone();
            if(!UmaWorkflowLibraryModel.RemoveBuild(candidate,deletedId,out var nextBid)) {
                status.Text="当前培养方案尚未保存或无法删除。";return;
            }
            candidate["selected_mode_id"]=modeId;
            SetBusy(true);
            try {
                var saved=await PersistLibrary(candidate);
                savedLibrary=(JObject)saved.DeepClone();
                UmaWorkflowLibraryModel.RemoveBuild(library,deletedId,out var nextEdBid);
                buildDrafts.Remove(deletedId);dirtyBuilds.Remove(deletedId);buildNames.Remove(deletedId);purityUndoBuilds.Remove(deletedId);
                buildId=nextEdBid??nextBid;library["selected_build_id"]=buildId;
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
