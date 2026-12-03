using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Avalonia.Controls;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWorkflowLibraryView
{
    private IEnumerable<JObject> Modes => ((isV2 ? library["custom_modes"] : library["modes"]) as JArray ?? new()).OfType<JObject>();
    private JObject? Mode() => Modes.FirstOrDefault(m => (string?)m["id"] == modeId);
    private JObject? Profile() => (Mode()?["profiles"] as JArray ?? new()).OfType<JObject>().FirstOrDefault(p => (string?)p["id"] == profileId);
    private IEnumerable<JObject> Builds => (library["builds"] as JArray ?? new()).OfType<JObject>();
    private JObject? Build(string? id = null) => Builds.FirstOrDefault(b => string.Equals((string?)b["id"], id ?? buildId, StringComparison.Ordinal));
    private JObject? SavedBuild(string? id = null) => (savedLibrary["builds"] as JArray ?? new()).OfType<JObject>().FirstOrDefault(b => string.Equals((string?)b["id"], id ?? buildId, StringComparison.Ordinal));
    private JObject? ActiveBuild(string? id = null)
    {
        var target = id ?? buildId;
        if (string.IsNullOrEmpty(target)) return null;
        return buildDrafts.TryGetValue(target, out var d) ? d : Build(target);
    }
    private JObject EnsureBuildDraft(string id)
    {
        if (buildDrafts.TryGetValue(id, out var existing)) return existing;
        var src = Build(id) ?? throw new InvalidOperationException("培养方案不存在：" + id);
        var clone = (JObject)src.DeepClone();
        buildDrafts[id] = clone;
        return clone;
    }
    private bool HasValidSelection() => v2BuiltinMode ? ActiveBuild() != null : Profile() != null;
    private bool HasLegacyGrowOverrides() =>
        v2BuiltinMode && modeId == "cut_then_career"
        && (ActiveBuild().Obj("mode_settings").Obj("cut_then_career").Obj("grow_overrides"))?.Count > 0;
    private string Key => modeId + "/" + profileId;

    private JObject ResolveCurrentDocument()
    {
        if (v2BuiltinMode)
        {
            var b = ActiveBuild();
            return b != null ? UmaWorkflowLibraryModel.CompileV2(b, modeId!, builtinTemplates) : new JObject();
        }
        if (drafts.TryGetValue(Key, out var draft)) return (JObject)draft.DeepClone();
        return Mode() is JObject m && Profile() is JObject p ? UmaWorkflowLibraryModel.Resolve(m, p) : new JObject();
    }

    private void InitSelectionFromLoadedLibrary()
    {
        UmaWorkflowLibraryModel.MigrateLegacySsSieveIntoAce(library);
        isV2 = UmaWorkflowLibraryModel.IsV2(library);
        buildDrafts.Clear(); buildNames.Clear(); dirtyBuilds.Clear(); purityUndoBuilds.Clear();
        drafts.Clear(); profileNames.Clear(); dirty.Clear(); purityUndo.Clear();
        polishTransientDirtySelections.Clear();
        if (isV2)
        {
            buildId = (string?)library["selected_build_id"] ?? (string?)Builds.FirstOrDefault()?["id"];
            var savedModeId = (string?)library["selected_mode_id"];
            var canUseSaved = !string.IsNullOrWhiteSpace(savedModeId) && (
                StrategyPackCatalog.IsWorkflowModeUnlocked(savedModeId)
                || (StrategyPackCatalog.AllowCustomWorkflowModes
                    && !UmaWorkflowLibraryModel.IsBuiltinMode(savedModeId)
                    && Modes.Any(m => string.Equals((string?)m["id"], savedModeId, StringComparison.Ordinal))));
            modeId = canUseSaved ? savedModeId! : "direct_career";
            library["selected_mode_id"] = modeId;
            if (!UmaWorkflowLibraryModel.IsBuiltinMode(modeId))
                profileId = (string?)Mode()?["selected_profile_id"] ?? (string?)(Mode()?["profiles"] as JArray)?.OfType<JObject>().FirstOrDefault()?["id"];
            else
                profileId = buildId;
        }
        else
        {
            var visibleV1 = Modes.Where(m =>
            {
                var id = (string?)m["id"];
                return StrategyPackCatalog.IsWorkflowModeUnlocked(id)
                    || (StrategyPackCatalog.AllowCustomWorkflowModes && !UmaWorkflowLibraryModel.IsBuiltinMode(id));
            }).ToList();
            if (visibleV1.Count == 0) visibleV1 = Modes.ToList();
            var savedModeId = (string?)library["selected_mode_id"];
            var selectedMode = visibleV1.FirstOrDefault(m => string.Equals((string?)m["id"], savedModeId, StringComparison.Ordinal))
                ?? visibleV1.FirstOrDefault(m => string.Equals((string?)m["id"], "direct_career", StringComparison.Ordinal))
                ?? visibleV1.FirstOrDefault();
            modeId = (string?)selectedMode?["id"];
            profileId = (string?)Mode()?["selected_profile_id"] ?? (string?)(Mode()?["profiles"] as JArray)?.OfType<JObject>().FirstOrDefault()?["id"];
            buildId = null;
        }
    }

    public async Task InitializeAsync()
    {
        if(busy)return;
        lastInitAttemptUtc = DateTime.UtcNow;
        retryInitButton.IsVisible = false;
        SetBusy(true);
        try {
            var schema=await request(new JObject{["action"]="workflow_schema"});ConfigureSchema(schema);
            var useV2=(bool?)schema["v2_supported"]==true;
            var payload=new JObject{["action"]=useV2?"workflow_library_v2":"workflow_library"};
            JObject? seeded = null;
            if(seedPolicies!=null)
            {
                try { seeded = await seedPolicies(); }
                catch { seeded = null; }
            }
            if(seeded!=null)payload["initial_policies"]=seeded;
            JObject response;
            try
            {
                response=await request(payload);
            }
            catch when (seeded != null)
            {
                payload.Remove("initial_policies");
                response=await request(payload);
            }
            library=ReadLibrary(response,"模式库未读完整，原配置未覆盖。");
            if(response["builtin_templates"] is JObject btpls) builtinTemplates=(JObject)btpls.DeepClone();
            savedLibrary=(JObject)library.DeepClone();
            InitSelectionFromLoadedLibrary();
            try {
                var scoring=await request(new JObject{["action"]="decision_preferences_schema"});
                if(scoring["tuning_schema"] is JObject tuning)preferences.Configure(tuning,
                    value=>request(new JObject{["action"]="validate_decision_preferences",["profile"]=value}),
                    value=>request(new JObject{["action"]="preview_decision_preferences",["profile"]=value["profile"],["scenario"]=value["scenario"]}));
            }catch(Exception){status.Text="配置已读入；高级评分服务暂未连接。";}
            lastInitError = null;
            autoRetryCount = 0;
            retryInitButton.IsVisible = false;
            initialized=true;LoadSelection();
            if(response["warnings"] is JArray warnArr)
            {
                var warns = warnArr.Select(x => x?.ToString()).Where(s => !string.IsNullOrWhiteSpace(s)).ToArray();
                if(warns.Length > 0)
                {
                    var warnText = string.Join(" ", warns!);
                    status.Text = warnText;
                    ToastRequested?.Invoke(warnText, false, "warn");
                }
                else
                {
                    status.Text=isV2?"培养方案保管马娘、配卡与策略，切育成模式只切换对应要求与预算；旧配置文件已保留。":"模式决定流程，配置保存战马、配卡与分段策略。旧配置文件保留。";
                }
            }
            else
            {
                status.Text=isV2?"培养方案保管马娘、配卡与策略，切育成模式只切换对应要求与预算；旧配置文件已保留。":"模式决定流程，配置保存战马、配卡与分段策略。旧配置文件保留。";
            }
        }catch(Exception e){
            lastInitError = e.Message;
            status.Text="本地配置尚未就绪："+e.Message;
            summary.Text="本地配置尚未就绪："+e.Message;
            ToolTip.SetTip(summary, summary.Text);
            retryInitButton.IsVisible = true;
            foreach(var item in settingsPages) RefreshSettingsPage(item.Host, item.Section);
            SelectionChanged?.Invoke();
        }
        finally{
            SetBusy(false);
            retryInitButton.IsEnabled = !busy;
            retryInitButton.IsVisible = !initialized && !busy && !string.IsNullOrWhiteSpace(lastInitError);
        }
    }

    public void LoadLibrary(JObject value,JObject schema)
    {
        library=(JObject)value.DeepClone();
        savedLibrary=(JObject)library.DeepClone();
        ConfigureSchema(schema);
        InitSelectionFromLoadedLibrary();
        initialized=true;LoadSelection();
    }
    private void ConfigureSchema(JObject schema)
    {
        newPolicyDefaultsByMode=schema["new_larc_policy_defaults"] as JObject;
        if(schema["builtin_templates"] is JObject btpls)builtinTemplates=(JObject)btpls.DeepClone();
        careerBatchLimits=schema.Obj("career_batch").Bool("available")==true
            && schema.Obj("career_batch").Arr("max_careers") is JArray {Count:2} limits
            && (int?)limits[0] is int minimum && (int?)limits[1] is int maximum && minimum<=maximum
            ?(minimum,maximum):null;
        editor.ConfigureSchema(schema);
    }
    private void RefreshPickers()
    {
        var previous=loading;loading=true;
        try {
            if(isV2) {
                var visibleBuiltins = UmaWorkflowLibraryModel.VisibleModes().Select(m => new LibraryChoice(m.Id, m.Name));
                var modeChoices = (StrategyPackCatalog.AllowCustomWorkflowModes
                    ? visibleBuiltins.Concat(Modes.Select(m => new LibraryChoice((string)m["id"]!, (string?)m["name"] ?? "自定义流程")))
                    : visibleBuiltins).ToArray();
                modes.ItemsSource=modeChoices;
                var pickerModeId=modeId=="cut_then_career"?"cut_preserve":modeId;
                modes.SelectedItem=modeChoices.FirstOrDefault(x=>x.Id==pickerModeId) ?? modeChoices.FirstOrDefault();
                if(v2BuiltinMode) {
                    var bs=Builds.Select(b=>new LibraryChoice((string)b["id"]!,(string?)b["name"]??"方案")).ToArray();
                    profiles.ItemsSource=bs;
                    profiles.SelectedItem=bs.FirstOrDefault(x=>x.Id==buildId);
                    profileName.Text=buildId!=null&&buildNames.TryGetValue(buildId,out var pendingBuild)?pendingBuild:(string?)ActiveBuild()?["name"];
                    modeName.Text=UmaWorkflowLibraryModel.BuiltinModeName(modeId);
                } else {
                    var ps=(Mode()?["profiles"] as JArray??new()).OfType<JObject>().Select(p=>new LibraryChoice((string)p["id"]!,(string?)p["name"]??"配置")).ToArray();
                    profiles.ItemsSource=ps;
                    profiles.SelectedItem=ps.FirstOrDefault(x=>x.Id==profileId);
                    profileName.Text=profileNames.TryGetValue(Key,out var pendingName)?pendingName:(string?)Profile()?["name"];
                    modeName.Text=(string?)Mode()?["name"];
                }
            } else {
                var visibleV1 = Modes.Where(m =>
                {
                    var id = (string?)m["id"];
                    return StrategyPackCatalog.IsWorkflowModeUnlocked(id)
                        || (StrategyPackCatalog.AllowCustomWorkflowModes && !UmaWorkflowLibraryModel.IsBuiltinMode(id));
                }).ToList();
                if(visibleV1.Count==0)visibleV1=Modes.ToList();
                var ms=visibleV1.Select(m=>new LibraryChoice((string)m["id"]!,(string?)m["name"]??"模式")).ToArray();modes.ItemsSource=ms;modes.SelectedItem=ms.FirstOrDefault(x=>x.Id==modeId)??ms.FirstOrDefault();
                var ps=(Mode()?["profiles"] as JArray??new()).OfType<JObject>().Select(p=>new LibraryChoice((string)p["id"]!,(string?)p["name"]??"配置")).ToArray();profiles.ItemsSource=ps;profiles.SelectedItem=ps.FirstOrDefault(x=>x.Id==profileId);
                profileName.Text=profileNames.TryGetValue(Key,out var pendingName)?pendingName:(string?)Profile()?["name"];
                modeName.Text=(string?)Mode()?["name"];
            }
        }finally{loading=previous;}
        UpdateSummary();
    }
    private void LoadSelection()
    {
        if(v2BuiltinMode) {
            if(ActiveBuild()==null)buildId=(string?)Builds.FirstOrDefault()?["id"];
            if(ActiveBuild()==null)return;
            library["selected_build_id"]=buildId;
            library["selected_mode_id"]=modeId;
        } else {
            var m=Mode();if(m==null)return;
            if(Profile()==null)profileId=(string?)(m["profiles"] as JArray)?.OfType<JObject>().FirstOrDefault()?["id"];
            var p=Profile();if(p==null)return;m["selected_profile_id"]=profileId;
        }
        saveAsPurifyTouched=false;
        suppressDirty=true;
        var previous=loading;loading=true;
        try {
            RefreshPickers();
            var value=ResolveCurrentDocument();
            editor.LoadDocument(value);
        }
        finally{loading=previous;}
        try {
            commitOrdinary=null;
            activeSectionCommits.Clear();polishPendingReaders.Clear();
            ShowPage(selectedPage,commitPending:false);
            RefreshConfigurationEditor();
            foreach(var item in settingsPages)RefreshSettingsPage(item.Host,item.Section);
            UpdateSummary();
        }
        finally{suppressDirty=false;}
        SelectionChanged?.Invoke();
    }
    private void CaptureEditor()
    {
        if(!initialized||loading||suppressDirty||!HasValidSelection())return;
        var edited=editor.ReadDocument();
        if(v2BuiltinMode) {
            var curBuild=ActiveBuild()!;
            var baseline=UmaWorkflowLibraryModel.CompileV2(curBuild,modeId!,builtinTemplates);
            if(JToken.DeepEquals(baseline,edited))return;
            var draftBuild=EnsureBuildDraft(buildId!);
            UmaWorkflowLibraryModel.CaptureV2(draftBuild,modeId!,edited);
            return;
        }
        drafts[Key]=edited;
    }
    private bool IsActuallyDirty(string key)
    {
        if(v2BuiltinMode) {
            var targetId=buildId??"";
            var saved=SavedBuild(targetId);
            if(saved==null)return true;
            if(buildNames.TryGetValue(targetId,out var pendingBuildName)) {
                var savedName=(string?)saved["name"]??"";
                if(!string.Equals(pendingBuildName.Trim(),savedName.Trim(),StringComparison.Ordinal))
                    return true;
            }
            if(!buildDrafts.TryGetValue(targetId,out var draftBuild))return false;
            return !JToken.DeepEquals(draftBuild,saved);
        }
        if(profileNames.TryGetValue(key,out var pendingName))
        {
            var curName=(string?)Profile()?.GetValue("name")??"";
            if(!string.Equals(pendingName.Trim(),curName.Trim(),StringComparison.Ordinal))
                return true;
        }
        if(!drafts.TryGetValue(key,out var draft))return false;
        var parts=key.Split('/',2);
        var sm=((isV2?savedLibrary["custom_modes"]:savedLibrary["modes"]) as JArray??new()).OfType<JObject>().FirstOrDefault(x=>(string?)x["id"]==parts[0]);
        var sp=(sm?["profiles"] as JArray??new()).OfType<JObject>().FirstOrDefault(x=>(string?)x["id"]==(parts.Length>1?parts[1]:""));
        if(sm==null||sp==null)return true;
        var savedDoc=UmaWorkflowLibraryModel.Resolve(sm,sp);
        return !JToken.DeepEquals(draft,savedDoc);
    }
    private void MarkDirty()=>MarkDirty(fromPendingInput:false);
    private void MarkDirty(bool fromPendingInput,bool fromEventInput=false)
    {
        if(loading||suppressDirty)return;
        var selection=v2BuiltinMode?buildId:Key;
        if(string.IsNullOrEmpty(selection))return;
        var marked=v2BuiltinMode?dirtyBuilds:dirty;
        var origin=(v2BuiltinMode?"build:":"profile:")+selection;
        var pending=polishPendingReaders.Values.Any(read=>read().Count>0)
            ||polishEventEditor?.HasPolishUnsavedChanges==true;
        if(fromPendingInput||fromEventInput)
        {
            if(pending)
            {
                if(!marked.Contains(selection))polishTransientDirtySelections.Add(origin);
                marked.Add(selection);
            }
            else if(polishTransientDirtySelections.Remove(origin))
            {
                // Input was restored before commit. Only remove a marker we
                // introduced for that transient input; leave all preexisting
                // committed or unclassified draft edits alone.
                marked.Remove(selection);
            }
        }
        else
        {
            polishTransientDirtySelections.Remove(origin);
            if(IsActuallyDirty(selection))marked.Add(selection);
            else if(pending) { marked.Add(selection);polishTransientDirtySelections.Add(origin); }
            else marked.Remove(selection);
        }
        UpdateSummary();
    }
}
