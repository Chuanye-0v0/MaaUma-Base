using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWorkflowLibraryView
{
    public (string? StepId, string? Revision) PrimaryStepContext
    {
        get
        {
            var doc = ReadSelectedDocument();
            var node = (doc.Obj("run_graph").Arr("nodes") ?? new()).OfType<JObject>()
                .FirstOrDefault(n => (string?)n["kind"] is "career" or "cut");
            if (node == null) return (null, null);
            var stepId = (string?)node["id"];
            var policy = doc.Obj("policies").Obj((string?)node["policy"] ?? "default");
            var optKey = (string?)node["kind"] == "cut" ? "cut_options" : "career_options";
            var rev = policy.Obj(optKey).Obj("larc_policy").Val("revision");
            return (stepId, rev?.Type == JTokenType.String ? (string?)rev : null);
        }
    }
    internal static string ResolvePrimaryMode(JObject? document, string? selectedModeId = null, string? selectedModeName = null)
    {
        var graph = document?["run_graph"] as JObject;
        var nodes = (graph?["nodes"] as JArray)?.OfType<JObject>().ToArray() ?? Array.Empty<JObject>();
        var edges = (graph?["edges"] as JArray)?.OfType<JObject>().ToArray() ?? Array.Empty<JObject>();
        var templateId = (string?)document?["template_id"] ?? selectedModeId ?? "";
        if (templateId is "ss_sieve_cycle" or "ace_career_cycle"
            || nodes.Any(n => n.Property("ss_sieve") != null || n.Property("ace_cycle") != null))
            return "cut";
        if (nodes.Length > 0)
        {
            var byId = new Dictionary<string, JObject>(StringComparer.Ordinal);
            foreach (var node in nodes)
                if ((string?)node["id"] is { Length: > 0 } id && !byId.ContainsKey(id))
                    byId[id] = node;
            var currentId = (string?)graph?["entry"];
            var visited = new HashSet<string>(StringComparer.Ordinal);
            while (currentId != null && byId.TryGetValue(currentId, out var step) && visited.Add(currentId))
            {
                var kind = (string?)step["kind"];
                if (kind is "career" or "cut") return kind;
                if (kind is not ("entry" or "continue_current")) break;
                currentId = edges.FirstOrDefault(e =>
                    (string?)e["from"] == currentId && (string?)e["outcome"] == "next")?["to"]?.Value<string>();
            }
            if (nodes.Any(n => (string?)n["kind"] is "cut" or "restart")) return "cut";
            var firstExec = nodes.FirstOrDefault(n => (string?)n["kind"] is "career" or "cut");
            if ((string?)firstExec?["kind"] is ("career" or "cut") and var firstKind) return firstKind;
        }
        if (templateId is "cut_preserve" or "cut_then_career" || templateId.StartsWith("cut", StringComparison.OrdinalIgnoreCase))
            return "cut";
        if (selectedModeName?.Contains("刷切", StringComparison.Ordinal) == true)
            return "cut";
        return "career";
    }
    private static JObject PrimaryOptions(JObject document)
    {
        var node=(document.Obj("run_graph").Arr("nodes")??new()).OfType<JObject>().FirstOrDefault(n=>(string?)n["kind"] is "career" or "cut")
            ?? throw new InvalidOperationException("当前流程没有可编辑的育成步骤。");
        var policy=document.Obj("policies").Obj((string?)node["policy"]??"default")
            ?? throw new InvalidOperationException("当前步骤的策略尚未读完整。");
        var key=(string?)node["kind"]=="cut"?"cut_options":"career_options";
        if(policy[key] is not JObject)policy[key]=new JObject();var options=(JObject)policy[key]!;
        if(key=="cut_options"){if(options["cut"] is not JObject)options["cut"]=new JObject();options=(JObject)options["cut"]!;}
        return options;
    }
    public JObject PrimaryDecisionPreferences => (JObject)(PrimaryOptions(ReadSelectedDocument()).Obj("decision_preferences")?.DeepClone()??new JObject());
    public JObject PrimaryScoringProfile => preferences.ProfileFor(PrimaryDecisionPreferences);
    public void AttachProvenance(PacerUiProvenanceStore store)
    {
        provenanceStore=store;
        UpdateSummary();
    }
    public void AttachPacerRoot(string root)
    {
        if(string.IsNullOrWhiteSpace(root))return;
        pacerRoot=Path.GetFullPath(root);
        StrategyPackCatalog.RegisterPackRoot(Path.Combine(pacerRoot,"strategy_pack"),reloadIfAdded:true);
    }
    private string ResolvePacerRoot()=>
        !string.IsNullOrWhiteSpace(pacerRoot)?pacerRoot!:Path.Combine(AppContext.BaseDirectory,"pacer");
    private static JObject? SecondaryCareerOptions(JObject document)
    {
        var nodes=(document.Obj("run_graph").Arr("nodes")??new()).OfType<JObject>().ToArray();
        var primary=nodes.FirstOrDefault(n=>(string?)n["kind"] is "career" or "cut");
        if((string?)primary?["kind"]!="cut")return null;
        var careerNode=nodes.FirstOrDefault(n=>(string?)n["kind"]=="career");
        if(careerNode==null)return null;
        var policy=document.Obj("policies").Obj((string?)careerNode["policy"]??"default");
        if(policy==null)return null;
        if(policy["career_options"] is not JObject)policy["career_options"]=new JObject();
        return (JObject)policy["career_options"]!;
    }
    public bool PrimarySupportsMeiGamble
    {
        get
        {
            var doc=ReadSelectedDocument();
            if(SelectedPrimaryMode=="career")return true;
            if(SelectedPrimaryMode!="cut")return false;
            var nodes=(doc.Obj("run_graph").Arr("nodes")??new()).OfType<JObject>();
            return !nodes.Any(n=>(string?)n["kind"]=="cut"&&n.Obj("screening").Bool("enabled")==true);
        }
    }
    public JObject? ReadPrimaryEventPreferences()
    {
        var doc=ReadSelectedDocument();
        var node=(doc.Obj("run_graph").Arr("nodes")??new()).OfType<JObject>().FirstOrDefault(n=>(string?)n["kind"] is "career" or "cut");
        if(node==null)return null;
        var policy=doc.Obj("policies").Obj((string?)node["policy"]??"default");
        if((string?)node["kind"]=="cut")
            return (policy.Obj("cut_options").Obj("cut").Obj("event_preferences") ?? policy.Obj("cut_options").Obj("event_preferences"))?.DeepClone() as JObject;
        return policy.Obj("career_options").Obj("event_preferences")?.DeepClone() as JObject;
    }
    private static bool ShouldMirrorSecondary(JToken? secPrev, JToken? primPrev) =>
        secPrev==null || secPrev.Type==JTokenType.Null
        || (primPrev!=null && JToken.DeepEquals(secPrev,primPrev))
        || (secPrev is JObject secObj && secObj.Count==0);
    public void ApplyPrimaryEventPreferences(JObject? value)
    {
        if(!initialized||!HasValidSelection())return;
        var document=ReadSelectedDocument();
        var options=PrimaryOptions(document);
        var primPrev=options["event_preferences"]?.DeepClone();
        var secondary=SecondaryCareerOptions(document);
        var secPrev=secondary?["event_preferences"]?.DeepClone();
        var changed=false;
        if(value==null||value.Count==0) {
            if(options.Property("event_preferences")!=null) { options.Remove("event_preferences"); changed=true; }
        } else if(!JToken.DeepEquals(options["event_preferences"],value)) {
            options["event_preferences"]=value.DeepClone();
            changed=true;
        }
        if(secondary!=null && ShouldMirrorSecondary(secPrev,primPrev)) {
            if(value==null||value.Count==0) {
                if(secondary.Property("event_preferences")!=null) { secondary.Remove("event_preferences"); changed=true; }
            } else if(!JToken.DeepEquals(secondary["event_preferences"],value)) {
                secondary["event_preferences"]=value.DeepClone();
                changed=true;
            }
        }
        if(!changed)return;
        if(v2BuiltinMode) {
            var db=EnsureBuildDraft(buildId!);
            UmaWorkflowLibraryModel.CaptureV2(db,modeId!,document);
            document=UmaWorkflowLibraryModel.CompileV2(db,modeId!,builtinTemplates);
        } else {
            drafts[Key]=document;
        }
        var previous=loading;loading=true;
        try{editor.LoadDocument(document);}finally{loading=previous;}
        MarkDirty(fromPendingInput:false,fromEventInput:polishEventEditor?.PolishOwnsDraft==true&&polishEventEditor.PolishSaving==false);
    }
    public void ApplyPrimaryDecisionPreferences(JObject value)
    {
        if(!initialized||!HasValidSelection())return;
        var document=ReadSelectedDocument();
        var options=PrimaryOptions(document);
        var primPrev=options["decision_preferences"]?.DeepClone();
        var secondary=SecondaryCareerOptions(document);
        var secPrev=secondary?["decision_preferences"]?.DeepClone();
        options["decision_preferences"]=value.DeepClone();
        if(secondary!=null && ShouldMirrorSecondary(secPrev,primPrev))
            secondary["decision_preferences"]=value.DeepClone();
        if(v2BuiltinMode) {
            var db=EnsureBuildDraft(buildId!);
            UmaWorkflowLibraryModel.CaptureV2(db,modeId!,document);
            document=UmaWorkflowLibraryModel.CompileV2(db,modeId!,builtinTemplates);
        } else {
            drafts[Key]=document;
        }
        var previous=loading;loading=true;
        try{editor.LoadDocument(document);}finally{loading=previous;}
        MarkDirty();
    }
}
