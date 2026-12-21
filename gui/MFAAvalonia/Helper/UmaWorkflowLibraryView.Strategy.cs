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
    public void RequestPurityDrawer()=>PurityDrawerRequested?.Invoke($"{SelectedModeLabel} · {SelectedConfigurationLabel}",EvaluateCurrentPurity());
    private IReadOnlyList<PurityReport> EvaluateCurrentPurity(JObject? doc=null)
    {
        var target=doc??ResolveCurrentDocument();
        var curMode=modeId;var curProfile=v2BuiltinMode?buildId:profileId;
        return PacerPurity.EvaluateDocument(target,stepId=>provenanceStore?.Read(curMode,curProfile,stepId));
    }
    public void OpenStrategyTimelineTab()
    {
        customWeightsPage=false;tabs.IsVisible=!hostedMode;weightsTitle.IsVisible=false;weightsHelp.IsVisible=false;
        preferences.ShowBaseWeightsOnly(false);
        ShowPage("strategy",commitPending:false);
    }
    public void OpenAdvancedFlowTab()
    {
        if(!ShowAdvanced)return;
        customWeightsPage=false;tabs.IsVisible=!hostedMode;weightsTitle.IsVisible=false;weightsHelp.IsVisible=false;
        preferences.ShowBaseWeightsOnly(false);
        ShowPage("advanced",commitPending:false);
    }
    public void SetCustomWeightsPage(bool visible)
    {
        if(customWeightsPage==visible)return;
        customWeightsPage=visible;
        tabs.IsVisible=!visible&&!hostedMode;
        weightsTitle.IsVisible=visible;
        weightsHelp.IsVisible=visible;
        preferences.ShowBaseWeightsOnly(visible);
        if(initialized)ShowPage(selectedPage,commitPending:false);
    }
    private void OpenStrategyAt(string nodeId)
    {
        strategySelections[Key]=nodeId;OpenStrategy();
    }
    private void OpenStrategy() => OpenStrategy(commitPending:true);

    private void OpenStrategy(bool commitPending)
    {
        if(commitPending&&!CommitOrdinary())return;
        CaptureEditor();
        if(!customWeightsPage)selectedPage="strategy";
        page.Content=null;strategyPanel.Children.Remove(editor);advancedFlowPanel.Children.Remove(editor);
        var choices=editor.ReadPolicyChoices().OfType<JObject>().Select(item=>new LibraryChoice((string)item["node_id"]!,
            $"{(string?)item["phase"]} · {(string?)item["label"]}")).ToArray();
        var remembered=strategySelections.TryGetValue(Key,out var nodeId)?nodeId:null;
        var selectedChoice=choices.FirstOrDefault(item=>item.Id==remembered)??choices.FirstOrDefault();
        loadingStrategySteps=true;
        try{strategySteps.ItemsSource=choices;strategySteps.SelectedItem=selectedChoice;strategySteps.IsEnabled=!busy&&choices.Length>1;strategyStepField.IsVisible=choices.Length>1;}
        finally{loadingStrategySteps=false;}
        strategyPanel.Children.Add(editor);page.Content=strategyPanel;
        if(selectedChoice!=null){strategySelections[Key]=selectedChoice.Id;editor.SelectPolicy(selectedChoice.Id,showReturn:!customWeightsPage);RefreshStrategySummary();}
        else{strategySummary.Text="当前模式没有培养步骤；添加培养步骤后可以设置对应权重。";editor.ShowFlow();}
    }
    private void RefreshStrategySummary()
    {
        if(strategySteps.SelectedItem is not LibraryChoice choice)return;
        strategySummary.Text=editor.PlanStrategySummary(choice.Id);
    }
    private void HookRunEditorEvents(UmaWorkflowRunConfigurationEditor settings)
    {
        settings.RevisionSwitchedWithOverrides+=(policyKind,oldRev,_)=> {
            var curMode=modeId;var curProfile=SelectedProfileId;
            if(provenanceStore==null||string.IsNullOrEmpty(curMode)||string.IsNullOrEmpty(curProfile))return;
            var doc=ResolveCurrentDocument();
            var node=(doc.Obj("run_graph").Arr("nodes")??new()).OfType<JObject>().FirstOrDefault(n=>(string?)n["kind"]==policyKind);
            if((string?)node?["id"] is string stepId)
                provenanceStore.MarkCarriedAcrossSwitch(curMode,curProfile,stepId,oldRev);
            UpdateSummary();
        };
        settings.RevisionSwitchPurified+=policyKind=> {
            var curMode=modeId;var curProfile=SelectedProfileId;
            var doc=ResolveCurrentDocument();
            if(provenanceStore!=null&&!string.IsNullOrEmpty(curMode)&&!string.IsNullOrEmpty(curProfile)) {
                var node=(doc.Obj("run_graph").Arr("nodes")??new()).OfType<JObject>().FirstOrDefault(n=>(string?)n["kind"]==policyKind);
                if((string?)node?["id"] is string stepId)
                    provenanceStore.Clear(curMode,curProfile,stepId);
            }
            if(selectedPage=="strategy")OpenStrategy(commitPending:false);
            UpdateSummary();
            SelectionChanged?.Invoke();
        };
    }
    public void PurifyCurrentDraft(PurityLayer layers,bool recordUndo=true)
    {
        if(!initialized||!HasValidSelection())return;
        CaptureEditor();
        var doc=ResolveCurrentDocument();
        if(v2BuiltinMode&&buildId!=null&&modeId!=null) {
            if(recordUndo)purityUndoBuilds[buildId]=(JObject)EnsureBuildDraft(buildId).DeepClone();
            PacerPurity.PurifyDocument(doc,layers);
            var db=EnsureBuildDraft(buildId);
            UmaWorkflowLibraryModel.CaptureV2(db,modeId,doc);
            doc=UmaWorkflowLibraryModel.CompileV2(db,modeId,builtinTemplates);
            if(layers==PurityLayer.All||(layers&PurityLayer.DecisionPreferences)==PurityLayer.DecisionPreferences)
                provenanceStore?.Clear(modeId,buildId);
            suppressDirty=true;
            var prevV2=loading;loading=true;
            try{editor.LoadDocument(doc);}finally{loading=prevV2;}
            try {
                RefreshConfigurationEditor();
                foreach(var item in settingsPages)RefreshSettingsPage(item.Host,item.Section);
                if(selectedPage=="strategy")OpenStrategy(commitPending:false);
            }
            finally{suppressDirty=false;}
            polishTransientDirtySelections.Remove("build:"+buildId);
            if(IsActuallyDirty(buildId))dirtyBuilds.Add(buildId);else dirtyBuilds.Remove(buildId);
            UpdateSummary();
            status.Text="当前培养方案草稿已恢复官方纯净；点顶栏“保存方案”生效，保存前可随时撤销。";
            ToastRequested?.Invoke($"已将「{SelectedConfigurationLabel}」恢复为官方纯净权重（五维目标、卡组与事件配置全部保留；尚未保存）。",recordUndo,"ok");
            SelectionChanged?.Invoke();
            return;
        }
        if(recordUndo)purityUndo[Key]=(JObject)doc.DeepClone();
        PacerPurity.PurifyDocument(doc,layers);
        drafts[Key]=doc;
        if(layers==PurityLayer.All||(layers&PurityLayer.DecisionPreferences)==PurityLayer.DecisionPreferences)
            provenanceStore?.Clear(modeId,profileId);
        suppressDirty=true;
        var previous=loading;loading=true;
        try{editor.LoadDocument(doc);}finally{loading=previous;}
        try {
            RefreshConfigurationEditor();
            foreach(var item in settingsPages)RefreshSettingsPage(item.Host,item.Section);
            if(selectedPage=="strategy")OpenStrategy(commitPending:false);
        }
        finally{suppressDirty=false;}
        polishTransientDirtySelections.Remove("profile:"+Key);
        if(IsActuallyDirty(Key))dirty.Add(Key);else dirty.Remove(Key);
        UpdateSummary();
        status.Text="草稿已恢复官方纯净；点顶栏“保存配置”生效，保存前可随时撤销。";
        ToastRequested?.Invoke($"已将「{SelectedConfigurationLabel}」恢复为官方纯净权重（五维目标、卡组与事件配置全部保留；尚未保存）。",recordUndo,"ok");
        SelectionChanged?.Invoke();
    }
    public void UndoPurifyDraft()
    {
        if(!initialized)return;
        if(v2BuiltinMode&&buildId!=null&&modeId!=null) {
            if(!purityUndoBuilds.TryGetValue(buildId,out var snapBuild))return;
            purityUndoBuilds.Remove(buildId);
            buildDrafts[buildId]=snapBuild;
            var docV2=UmaWorkflowLibraryModel.CompileV2(snapBuild,modeId,builtinTemplates);
            suppressDirty=true;
            var prevV2=loading;loading=true;
            try{editor.LoadDocument(docV2);}finally{loading=prevV2;}
            try {
                RefreshConfigurationEditor();
                foreach(var item in settingsPages)RefreshSettingsPage(item.Host,item.Section);
                if(selectedPage=="strategy")OpenStrategy(commitPending:false);
            }
            finally{suppressDirty=false;}
            polishTransientDirtySelections.Remove("build:"+buildId);
            if(IsActuallyDirty(buildId))dirtyBuilds.Add(buildId);else dirtyBuilds.Remove(buildId);
            UpdateSummary();
            status.Text="已撤销纯净恢复，回到恢复前的方案草稿内容。";
            ToastRequested?.Invoke("已撤销恢复操作，还原刚才的方案草稿。",false,"info");
            SelectionChanged?.Invoke();
            return;
        }
        if(!purityUndo.TryGetValue(Key,out var snapshot))return;
        purityUndo.Remove(Key);
        drafts[Key]=snapshot;
        suppressDirty=true;
        var previous=loading;loading=true;
        try{editor.LoadDocument(snapshot);}finally{loading=previous;}
        try {
            RefreshConfigurationEditor();
            foreach(var item in settingsPages)RefreshSettingsPage(item.Host,item.Section);
            if(selectedPage=="strategy")OpenStrategy(commitPending:false);
        }
        finally{suppressDirty=false;}
        polishTransientDirtySelections.Remove("profile:"+Key);
        if(IsActuallyDirty(Key))dirty.Add(Key);else dirty.Remove(Key);
        UpdateSummary();
        status.Text="已撤销纯净恢复，回到恢复前的草稿内容。";
        ToastRequested?.Invoke("已撤销恢复操作，还原刚才的草稿状态。",false,"info");
        SelectionChanged?.Invoke();
    }
}
