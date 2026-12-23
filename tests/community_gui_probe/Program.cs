using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.LogicalTree;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

static void Check(bool pass, string what)
{
    if (!pass) throw new InvalidOperationException("FAILED " + what);
    Console.WriteLine("PASS " + what);
}
static T ControlByName<T>(Control root, string name) where T : Control =>
    root.GetLogicalDescendants().OfType<T>().Single(e => e.Name == name);

static void Reject(Action conversion, string what)
{
    try { conversion(); }
    catch (InvalidOperationException) { Check(true, what); return; }
    throw new InvalidOperationException("Unexpected success: " + what);
}

static void CheckOpenCatalog(string[] modes)
{
    var choices = StrategyPackCatalog.Choices;
    Check(choices.Length == 4 + 19 && choices.All(x => !x.FromExternalPack)
          && StrategyPackCatalog.LoadedPackSummary.Length == 0, "19 built-in revisions and four original choices");
    Check(choices[StrategyPackCatalog.FactoryStrategyIndex - 1].Revision == "2.3"
          && choices.All(x => x.Aliases.All(a => StrategyPackCatalog.Find(a)?.Revision == x.Revision)),
          "factory selection and unambiguous aliases");

    var blank = UmaWorkflowLibraryModel.CreateBlankBuild("strategy probe", null);
    var doc = UmaWorkflowLibraryModel.CompileV2(blank, "direct_career");
    var editor = new UmaWorkflowRunConfigurationEditor(doc, value => doc = value, section:"strategy_targets");
    var picker = editor.GetLogicalDescendants().OfType<ComboBox>()
        .Single(x => x.Name?.EndsWith("StrategyRevision", StringComparison.Ordinal) == true);
    foreach (var (choice, i) in choices.Select((item, index) => (item, index)))
    {
        picker.SelectedIndex = i + 1;
        if ((string?)doc.SelectToken("policies.default.career_options.larc_policy.revision") != choice.Revision)
            throw new InvalidOperationException("Strategy selection mismatch: " + choice.Revision);
    }
    Check(picker.ItemCount == choices.Length + 1, "all strategy selections write their exact revision");

    var weights = StrategyPackCatalog.WeightPresets;
    var ladders = StrategyPackCatalog.SkillLadderPresets;
    var screenings = StrategyPackCatalog.ScreeningPresets;
    Check(weights.Length == 6 && weights.All(x => x.PackId == "larc_open"
          && StrategyPackCatalog.Find(x.RecommendedRevision) != null
          && JObject.Parse(x.ProfileJson)["preferences"] is JObject), "six built-in weight profiles");
    Check(ladders.Count == 10 && ladders.All(x => x.PackId == "larc_open"
          && JObject.Parse(x.PolicyJson)["ladder"] != null), "ten built-in skill ladders");
    Check(screenings.Count == 5 && screenings.All(x => x.PackId == "larc_open"
          && JObject.Parse(x.ConfigJson)["enabled"] != null), "five built-in screening templates");
    Check(ControlByName<ComboBox>(new UmaDecisionPreferences(), "PacerPackWeightPresetPicker").ItemCount == weights.Length
          && ControlByName<ComboBox>(new UmaArcSkillPolicyEditor(), "ArcLadderPackPreset").ItemCount == ladders.Count
          && new UmaContinuationOptions().GetLogicalDescendants().OfType<ComboBox>()
              .Any(c => c.Items.Cast<object>().Take(screenings.Count).SequenceEqual(screenings.Select(s => s.Name))),
          "weight, skill and screening pickers expose shipped presets");

    var templates = StrategyPackCatalog.BuildPresets;
    Check(templates.Count == 11 && templates.All(t => t.PackId == "larc_open"
          && StrategyPackCatalog.Find(t.RecommendedRevision) != null), "eleven templates reference available strategies");
    foreach (var template in templates)
    {
        var original = JObject.Parse(template.BuildJson);
        var created = UmaWorkflowLibraryModel.CreateBuildFromTemplate(original, template.Name);
        var keepDeck = UmaWorkflowLibraryModel.CreateBuildFromTemplate(original, template.Name, 7);
        Check((string?)original["id"] == "tpl_" + template.Id && (string?)created["id"] != (string?)original["id"]
              && (int?)original.SelectToken("recipe.setup.support_deck") == 0
              && (int?)keepDeck.SelectToken("recipe.setup.support_deck") == 7
              && modes.All(mode => {
                  var policy = UmaWorkflowLibraryModel.CompileV2(created, mode).SelectToken("policies.default")!;
                  var cut = mode is "cut_preserve" or "cut_then_career";
                  var options = policy[cut ? "cut_options" : "career_options"]!;
                  return (int?)options[cut ? "cut" : "setup"]?["support_deck"] == 0
                      && (string?)options["larc_policy"]?["revision"] == template.RecommendedRevision;
              }), "create and compile template for each public purpose, inherit or preserve deck: " + template.Id);
    }
}

AppBuilder.Configure<Application>().UseHeadless(new AvaloniaHeadlessPlatformOptions()).SetupWithoutStarting();
var root = Directory.CreateTempSubdirectory("community-gui-").FullName;
var oldFlag = "MAAUMA_STRATEGY_PACK_DIR";
var source = "MAAUMA_SESSION_CATALOG";
var hash = "MAAUMA_SESSION_SHA256";
var env = new[] {oldFlag, source, hash}.ToDictionary(k => k, k => Environment.GetEnvironmentVariable(k));
try
{
    var selfCheck = typeof(UmaPublicRuntime).GetMethod("CheckPublicExtensions",BindingFlags.Static|BindingFlags.NonPublic)!
        .CreateDelegate<Action<IEnumerable<Type>,JObject?,JObject>>();
    var suite=JObject.Parse("""{"schema_version":"maauma.suite.v1","base_product_id":"umaa-public","edition":"community","strategy_api":1}""");
    var tasks=JObject.Parse("""{"task":[{"entry":"UmaJjc"}]}""");
    var inventory=typeof(UmaPublicRuntime).Assembly.GetTypes();
    selfCheck(inventory,suite,tasks);
    Console.WriteLine("PASS community self-test registration");
    bool Fails(IEnumerable<Type> types, JObject meta, JObject payload, string reason)
    {
        try { selfCheck(types,meta,payload); }
        catch(Exception e) when(e.Message.Contains(reason)) { return true; }
        return false;
    }
    Check(Fails(inventory.Append(typeof(UmaUnexpected)),suite,tasks,"未登记"),"reject extra GUI type");
    Check(Fails(inventory,suite,JObject.Parse("""{"task":[{"entry":"UmaBatch"}]}"""),"多账号"),"reject multi-account task");
    var bad=(JObject)suite.DeepClone(); bad["strategy_api"]=7;
    Check(Fails(inventory,bad,tasks,"未登记"),"reject unsupported strategy API");
    var legacy=JObject.Parse("""{"schema_version":"maauma.suite.v1","base_product_id":"umaa-public","component_id":"pacer","component_product_id":"uma-cut"}""");
    selfCheck(inventory,legacy,tasks);
    Console.WriteLine("PASS legacy self-test registration");
    var profileReader = typeof(UmaPublicRuntime).Assembly.GetType("UmaCutPanel.CutPackageProfile", true)!;
    var readProfile = profileReader.GetMethod("Read", BindingFlags.Public | BindingFlags.Static)!;
    bool CheckCenter(string stage,string edition){
        var manifest=new JObject {["product_id"]="uma-cut",["edition"]=edition,["embedded_edition"]=edition,
            ["distribution"]="open-source",["release_channel"]=stage,
            ["features"]=new JObject {["pacer_center"]=true,["continuation_assessment"]=true,["decision_preferences"]=true}};
        File.WriteAllText(Path.Combine(root,"product-package-manifest.json"),manifest.ToString());
        var state=readProfile.Invoke(null,new object[]{root});
        return new[]{"PacerCenter","DecisionPreferences","ContinuationAssessment"}.All(k=>
            (bool)profileReader.GetProperty(k)!.GetValue(state)!);
    }
    Check(CheckCenter("stable","community") && CheckCenter("preview","community") &&
          !CheckCenter("unknown","community") && !CheckCenter("stable","other"),
          "stable community retains Pacer and preserves older channel rules");
    File.Delete(Path.Combine(root,"product-package-manifest.json"));
    File.WriteAllText(Path.Combine(root,"public-package-manifest.json"), """{"version":"0.8.0"}""");
    File.WriteAllText(Path.Combine(root,"maauma-edition.json"),
        """{"edition":"community","version":"0.8.0","base_version":"0.8.0","release_notes":{"version":"0.8.0","community":["社区版公告内容"]}}""");
    Check(MaaUmaWindowTitle.Resolve(root)=="MaaUma v0.8.0","community title");
    var announcement=MaaUmaUpdateAnnouncement.CreateWindow(root);
    Check(ControlByName<TextBlock>(announcement,"MaaUmaAnnouncementStandardNotes").Text=="社区版公告内容","community notes");
    var betaRoot=Path.Combine(root,"beta-check");
    Directory.CreateDirectory(Path.Combine(betaRoot,"updates"));
    File.WriteAllText(Path.Combine(betaRoot,"maauma-edition.json"), """{"edition":"community"}""");
    File.WriteAllText(Path.Combine(betaRoot,"public-package-manifest.json"), """{"version":"0.8.14-beta.2"}""");
    File.WriteAllText(Path.Combine(betaRoot,"updates","maauma-suite-state.json"),
        """{"phase":"installed","base_version":"0.8.14-beta.2"}""");
    Check(MaaUmaWindowTitle.Resolve(betaRoot)=="MaaUma v0.8.14-beta.2" &&
          MaaUmaUpdateAnnouncement.RuntimeVersion(betaRoot)=="0.8.14-beta.2" &&
          MaaUmaUpdateAnnouncement.IsSuccessfulUpgrade(betaRoot),"beta title and installed announcement");
    File.WriteAllText(Path.Combine(betaRoot,"public-package-manifest.json"), """{"version":"0.8.14-beta.02"}""");
    Check(MaaUmaWindowTitle.Resolve(betaRoot)=="MaaUma" && !MaaUmaUpdateAnnouncement.IsSuccessfulUpgrade(betaRoot),
        "invalid beta suffix excluded");
    var file = Path.Combine(root, "manifest.json");
    File.WriteAllText(file, """
        {"schema_version":"maauma.strategy_pack.v1","pack_id":"probe","default_revision":"2.3.5",
         "ui_revisions":[{"revision":"2.3.5","label":"Session test"}],
         "weight_presets":[{"id":"local","name":"probe","profile":{"schema_version":"test"}}]}
        """);
    Environment.SetEnvironmentVariable(oldFlag, root);
    Environment.SetEnvironmentVariable(source, null);
    Environment.SetEnvironmentVariable(hash, null);
    StrategyPackCatalog.Reload();
    Check(!StrategyPackCatalog.HasExternalPack && StrategyPackCatalog.DefaultRevision == "2.3", "legacy path ignored");
    var modes = new[]{"direct_career","parent_career"};
    CheckOpenCatalog(modes);
    Check(UmaWorkflowLibraryModel.VisibleModes().Select(m=>m.Id).SequenceEqual(modes)
          && StrategyPackCatalog.UnlockedWorkflowModeIds.SequenceEqual(modes)
          && !StrategyPackCatalog.AllowCustomWorkflowModes, "strategy data only provides public workflows");
    Check(!UmaWorkflowLibraryModel.VisibleModes().Any(m=>m.Id=="ss_sieve_cycle")
          && UmaWorkflowLibraryModel.IsBuiltinMode("ss_sieve_cycle"), "legacy IDs are recognized only for compatibility");
    var build = UmaWorkflowLibraryModel.CreateBlankBuild("Basics",null);
    foreach(var mode in modes) Check(UmaWorkflowLibraryModel.CompileV2(build,mode).Count>0, "compile " + mode);
    var library = new JObject { ["selected_mode_id"]="ss_sieve_cycle", ["builds"]=new JArray(build) };
    UmaWorkflowLibraryModel.MigrateLegacySsSieveIntoAce(library);
    Check((string?)library["selected_mode_id"] == "ss_sieve_cycle", "saved mode id preserved");
    var archive = Path.Combine(root, "data.zip");
    var exported = PacerConfigTransfer.CreateExportEnvelope(build);
    using(var zip = ZipFile.Open(archive, ZipArchiveMode.Create))
    using(var writer = new StreamWriter(zip.CreateEntry("profiles/test.json").Open()))
        writer.Write(exported.ToString());
    var destination=Path.Combine(root,"target");
    var result = PacerConfigTransfer.ImportZip(archive,destination);
    Check(result.ImportedBuilds.Count==1 && result.InstalledPacks.Count==0 && !Directory.Exists(destination), "JSON-only ZIP read without extracting");
    using(var zip=ZipFile.Open(archive,ZipArchiveMode.Update))
        zip.CreateEntry("files/pack.py");
    Reject(()=>PacerConfigTransfer.ImportZip(archive,destination),"refuse non-data archive");
    Check(!Directory.Exists(destination),"no installs from ZIP");

    var requests=new List<string>();
    Task<JObject> Request(JObject args)
    {
        var action=(string)args["action"]!;
        requests.Add(action);
        return Task.FromResult(action switch {
            "info"=>JObject.Parse("""{"ok":true,"channel":"preview","products":["uma-cut"],"installed_modules":[],"allow_preview":false}"""),
            "prepare_update"=>JObject.Parse("""{"ok":true,"status":"current"}"""),
            "migrate_local_settings"=>new JObject {
                ["ok"]=true,["files"]=new JArray("config.json"),["imported"]=(bool)args["dry_run"]! ? 0 : 1,
                ["skipped"]=new JArray(),["restart_required"]=true
            },
            _=>throw new Exception("unknown request "+action)
        });
    }
    var view = new MaaUmaActivationView(root,Request,()=>Task.FromResult(true));
    await view.RefreshInfo();
    Check(requests.SequenceEqual(new[]{"info"}),"info only; no auto-download");
    var all=view.GetLogicalDescendants().OfType<Control>().ToArray();
    Check(!all.Any(c=> c.Name is "MaaUmaPersonalCode" or "MaaUmaActivate" or "MaaUmaTestActivation"),"clean update view");
    Check(ControlByName<ComboBox>(view,"MaaUmaChannel").SelectedIndex==1,"preview channel independent of old rights");
    await view.PrepareUpdate();
    Check(requests.SequenceEqual(new[]{"info","prepare_update"}),"base update only");
    await UpdateInstallProbe.Run(root);
    var migrate=typeof(MaaUmaActivationView).GetMethod("MigrateLocalSettings",BindingFlags.NonPublic|BindingFlags.Instance)!;
    await (Task)migrate.Invoke(view,new object?[]{true,root})!;
    var button=ControlByName<Button>(view,"MaaUmaApplyMigration");
    Check(button.IsVisible&&button.IsEnabled,"preview and confirm migration");
    await (Task)migrate.Invoke(view,new object?[]{false,null})!;
    Check(!button.IsVisible && ControlByName<TextBlock>(view,"MaaUmaMigrationPreview").Text!.Contains("重启"),"migration result");
    var notifications=new MaaUmaNotificationSettingsView(Request);
    Check(ControlByName<CheckBox>(notifications,"MaaUmaNotifyEvent_career_completed").IsVisible,"notification editing");
    var notifyCalls=new List<JObject>();
    var notifyMode="fail";
    var notifyView=new MaaUmaNotificationSettingsView(input=>{
        notifyCalls.Add((JObject)input.DeepClone());
        if((string?)input["action"]=="save" && notifyMode=="fail")
            return Task.FromResult(new JObject {["ok"]=false,["status"]="error",["message"]="本机加密组件不可用，令牌未保存。"});
        return Task.FromResult(new JObject {["ok"]=true,["status"]="configured",["mode"]="token"});
    });
    var notifyBox=ControlByName<TextBox>(notifyView,"MaaUmaNotificationToken");
    var notifyStatus=ControlByName<TextBlock>(notifyView,"MaaUmaNotificationStatus");
    await notifyView.Execute("save");
    Check(notifyCalls.Count==0 && notifyStatus.Text!.Contains("请先填写"),"empty pushplus save blocked client-side");
    notifyBox.Text="pp_probe_token";
    await notifyView.Execute("save");
    Check(notifyBox.Text=="pp_probe_token" && notifyStatus.Text=="本机加密组件不可用，令牌未保存。","failed pushplus save keeps input and shows error");
    notifyMode="ok";
    await notifyView.Execute("save");
    Check(string.IsNullOrEmpty(notifyBox.Text) && notifyStatus.Text!.Contains("已保存"),"successful pushplus save clears input");
    Environment.SetEnvironmentVariable(source, root);
    Environment.SetEnvironmentVariable(hash, new string('0',64));
    StrategyPackCatalog.Reload();
    Check(!StrategyPackCatalog.HasExternalPack && StrategyPackCatalog.Choices.Length==4
          && StrategyPackCatalog.BuildPresets.Count==0 && StrategyPackCatalog.DefaultRevision=="2.3",
          "reject mismatched session catalog and keep only baseline revisions");
    Check(MaaUmaWindowTitle.Resolve(root)=="MaaUma v0.8.0","invalid catalog keeps normal title");
    Environment.SetEnvironmentVariable(hash, Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(file))).ToLowerInvariant());
    StrategyPackCatalog.Reload();
    Check(StrategyPackCatalog.HasExternalPack&&StrategyPackCatalog.DefaultRevision=="2.3.5"
        &&StrategyPackCatalog.WeightPresets.Length==1 && StrategyPackCatalog.WeightPresets[0].PackId=="probe"
        &&StrategyPackCatalog.BuildPresets.Count==0 && StrategyPackCatalog.SkillLadderPresets.Count==0
        &&StrategyPackCatalog.ScreeningPresets.Count==0 && StrategyPackCatalog.Choices.Length==5,
        "verified session uses its own catalog without open presets");
    Check(MaaUmaWindowTitle.Resolve(root)=="MaaUma v0.8.0","strategy catalogs cannot change the application title");
    Reject(()=>PacerConfigTransfer.CreateExportEnvelope(build),"session export blocked");
    var sessionView=new MaaUmaActivationView(root,Request,()=>Task.FromResult(true));
    var count=requests.Count;
    await sessionView.PrepareUpdate();
    Check(requests.Count==count&&!ControlByName<Button>(sessionView,"MaaUmaPrepareUpdate").IsVisible, "session update blocked");
    Check(!new MaaUmaNativeStopDiagnosticsButton().IsVisible,"session diagnostic export blocked");
    Environment.SetEnvironmentVariable(source,null);
    Environment.SetEnvironmentVariable(hash,null);
    StrategyPackCatalog.Reload();
    Check(!StrategyPackCatalog.HasExternalPack && StrategyPackCatalog.BuildPresets.Count==11
          && StrategyPackCatalog.Choices.Length==23, "normal launch restores only built-in presets");
}
finally
{
    foreach(var item in env) Environment.SetEnvironmentVariable(item.Key,item.Value);
    StrategyPackCatalog.Reload();
    Directory.Delete(root,recursive:true);
}

internal sealed class UmaUnexpected { }
