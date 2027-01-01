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
        if (selectedModeName?.Contains("历史模式", StringComparison.Ordinal) == true)
            return "cut";
        return "career";
    }
    private static JObject PrimaryOptions(JObject document)
    {
        var options=PrimaryPhaseOptions(document,out var cut);
        if(!cut)return options;
        if(options["cut"] is not JObject)options["cut"]=new JObject();
        return (JObject)options["cut"]!;
    }
    private static JObject PrimaryPhaseOptions(JObject document,out bool cut)
    {
        var node=(document.Obj("run_graph").Arr("nodes")??new()).OfType<JObject>().FirstOrDefault(n=>(string?)n["kind"] is "career" or "cut")
            ?? throw new InvalidOperationException("当前流程没有可编辑的育成步骤。");
        var policy=document.Obj("policies").Obj((string?)node["policy"]??"default")
            ?? throw new InvalidOperationException("当前步骤的策略尚未读完整。");
        cut=(string?)node["kind"]=="cut";
        var key=cut?"cut_options":"career_options";
        if(policy[key] is not JObject)policy[key]=new JObject();var options=(JObject)policy[key]!;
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
    public IReadOnlyList<string> ReadActiveDeckCardIds()
    {
        if(!initialized||!HasValidSelection())return Array.Empty<string>();
        var doc=ReadSelectedDocument();
        var options=PrimaryPhaseOptions(doc,out _);
        var setup=options.Obj("setup");
        var seen=new HashSet<string>(StringComparer.Ordinal);
        var ordered=new List<string>();
        void AddId(JToken? tok)
        {
            if(tok==null||tok.Type==JTokenType.Null||ordered.Count>=6)return;
            var raw=tok.ToString().Trim();
            if(int.TryParse(raw,out var num)&&num>0&&seen.Add(num.ToString(System.Globalization.CultureInfo.InvariantCulture)))
                ordered.Add(num.ToString(System.Globalization.CultureInfo.InvariantCulture));
        }
        var cards=(options.Obj("support_profile").Arr("cards")??new()).OfType<JObject>()
            .OrderBy(c=>(int?)c["slot"]??99).ToArray();
        foreach(var c in cards.Where(c=>((int?)c["slot"]??99)<5))
            AddId(c["card_id"]);
        var borrow=setup["borrow_card_id"] ?? options["borrow_card_id"];
        if(borrow!=null && int.TryParse(borrow.ToString().Trim(),out var bid) && bid>0)
            AddId(borrow);
        else
            foreach(var c in cards.Where(c=>(int?)c["slot"]==5))
                AddId(c["card_id"]);
        return ordered;
    }
    private static bool ShouldMirrorSecondary(JToken? secPrev, JToken? primPrev) =>
        secPrev==null || secPrev.Type==JTokenType.Null
        || (primPrev!=null && JToken.DeepEquals(secPrev,primPrev))
        || (secPrev is JObject secObj && secObj.Count==0);
    internal JObject? ReadEventSkillHints()
    {
        if(!initialized||!HasValidSelection())return null;
        return PrimaryPhaseOptions(ReadSelectedDocument(),out _)[SharedSkillUse.Hints]?.DeepClone() as JObject;
    }
    internal void ApplyEventSkillHints(JObject? value) => ApplyEventField(SharedSkillUse.Hints,value);
    public void ApplyPrimaryEventPreferences(JObject? value) => ApplyEventField("event_preferences",value);

    private void ApplyEventField(string key,JObject? value)
    {
        if(!initialized||!HasValidSelection())return;
        var document=ReadSelectedDocument();
        var options=key==SharedSkillUse.Hints ? PrimaryPhaseOptions(document,out _) : PrimaryOptions(document);
        var primPrev=options[key]?.DeepClone();
        var secondary=SecondaryCareerOptions(document);
        var secPrev=secondary?[key]?.DeepClone();
        var changed=false;
        if(value==null||value.Count==0) {
            if(options.Property(key)!=null) { options.Remove(key); changed=true; }
        } else if(!JToken.DeepEquals(options[key],value)) {
            options[key]=value.DeepClone();
            changed=true;
        }
        if(secondary!=null && ShouldMirrorSecondary(secPrev,primPrev)) {
            if(value==null||value.Count==0) {
                if(secondary.Property(key)!=null) { secondary.Remove(key); changed=true; }
            } else if(!JToken.DeepEquals(secondary[key],value)) {
                secondary[key]=value.DeepClone();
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
