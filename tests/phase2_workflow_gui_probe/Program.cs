// Synthetic controls and in-memory RPC only. No desktop app, runtime or account.
using System.Reflection;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.LogicalTree;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;
using Model = MFAAvalonia.Helper.UmaWorkflowLibraryModel;

const string Dual = "cut_then_career", Ace = "ace_career_cycle", Legacy = "ss_sieve_cycle";
static void Check(bool ok, string id)
{
    if (!ok) throw new InvalidOperationException(id);
    Console.WriteLine("PASS " + id);
}
static JObject Policy(string revision) => new() { ["variant"] = "baseline", ["revision"] = revision };
static JObject Options(JObject doc, string phase = "career") => (JObject)doc["policies"]!["default"]![phase + "_options"]!;
static JObject Clone(JObject value) => JObject.Parse(value.ToString());
static JObject Settings(JObject library) => (JObject)library["builds"]![0]!["mode_settings"]!;
static JObject NewLibrary(string mode)
{
    var build = Model.CreateBlankBuild("synthetic", new JObject { ["career"] = Policy("2.1") });
    build["recipe"]!["setup"]!["character_id"] = "101001";
    if (mode == Dual)
        build["mode_settings"]![Dual]!["grow_overrides"] = new JObject { ["larc_policy"] = Policy("2.2") };
    if (mode == Ace)
        build["mode_settings"]![Ace]!["ace_cycle"]!["ss_sieve"] = new JObject { ["year1_min"] = 9 };
    return new JObject { ["schema_version"] = Model.SchemaV2, ["revision"] = 0, ["builds"] = new JArray(build),
        ["selected_build_id"] = build["id"]!.DeepClone(), ["selected_mode_id"] = mode };
}

// Enable only the synthetic picker modes in this isolated test process.
var pack = Directory.CreateTempSubdirectory("workflow-probe-");
var manifest = Path.Combine(pack.FullName, "manifest.json");
try
{
    File.WriteAllText(manifest, """{"schema_version":"maauma.strategy_pack.v1","pack_id":"offline-probe","workflow_modes":["cut_preserve","cut_then_career","ace_career_cycle"]}""");
    Environment.SetEnvironmentVariable("MAAUMA_STRATEGY_PACK_DIR", pack.FullName);
    AppBuilder.Configure<Application>().UseHeadless(new AvaloniaHeadlessPlatformOptions()).SetupWithoutStarting();

    // Exercise the real toolbar with an in-memory library. No device commands.
    {
        const string missing = "99.99_unavailable";
        var library = NewLibrary(Dual);
        var original = (JObject)library["builds"]![0]!;
        original["recipe"]!["larc_policy"] = Policy(missing);
        original["recipe"]!["larc_policy"]!["attribute_weights"] = new JObject { ["speed"] = 1.1 };
        var initial = Clone(original);
        JObject? persisted = null;
        bool started = false;
        Task<JObject> MemoryBridge(JObject req)
        {
            switch ((string?)req["action"])
            {
                case "workflow_schema": return Task.FromResult(new JObject { ["v2_supported"]=true });
                case "workflow_library_v2": return Task.FromResult(new JObject {
                    ["library"]=Clone(library), ["unavailable_revisions"]=new JArray(missing) });
                case "decision_preferences_schema": return Task.FromResult(new JObject());
                case "save_workflow_library_v2":
                    persisted=Clone((JObject)req["library"]!);
                    return Task.FromResult(new JObject { ["library"]=Clone(persisted) });
                case "validate_workflow_start": break;
                case "start_workflow": started=true;break;
                default: throw new InvalidOperationException("Unexpected RPC "+req["action"]);
            }
            return Task.FromResult(new JObject { ["ok"]=true });
        }
        var loaded = new UmaWorkflowLibraryView(MemoryBridge, _ => { });
        await loaded.InitializeAsync();
        var migrate=loaded.SelectorBar.GetLogicalDescendants().OfType<Button>().Single(b=>b.Name=="WorkflowCopyToStandard");
        Check(migrate.IsVisible && migrate.IsEnabled && persisted==null,"missing strategy shows copy action without writing");
        try { await loaded.StartSelectedAsync(); throw new Exception("unavailable revision started"); }
        catch(InvalidOperationException e) when(e.Message.Contains(missing)) { Check(!started,"missing strategy blocks only the selected launch"); }
        migrate.RaiseEvent(new Avalonia.Interactivity.RoutedEventArgs(Button.ClickEvent));
        Check(persisted!=null && JToken.DeepEquals(initial,persisted["builds"]![0]),"standard copy keeps original intact");
        var copy = (JObject)persisted!["builds"]![1]!;
        Check((string?)copy["recipe"]!["larc_policy"]!["revision"]=="2.3"
            && (double?)copy["recipe"]!["larc_policy"]!["attribute_weights"]!["speed"]==1.1
            && JToken.DeepEquals(copy["mode_settings"],initial["mode_settings"])
            && !migrate.IsVisible && !started,"copy changes only missing version and keeps overrides");
        await loaded.StartSelectedAsync();
        Check(started,"copy can launch after explicit selection");
    }

    var old = NewLibrary(Legacy);
    Settings(old).Remove(Ace);
    Settings(old)[Legacy]!["ss_sieve"]!["year1_min"] = 12;
    Settings(old)[Legacy]!["continuation"] = new JObject { ["enabled"] = true };
    var originalSs = Settings(old)[Legacy]!.DeepClone();
    Model.MigrateLegacySsSieveIntoAce(old);
    var migrated = Clone(old);
    Model.MigrateLegacySsSieveIntoAce(old);
    Check(JToken.DeepEquals(migrated, old) && JToken.DeepEquals(Settings(old)[Legacy], originalSs)
        && JToken.DeepEquals(Settings(old)[Ace]!["continuation"], originalSs["continuation"])
        && (int?)Settings(old)[Ace]!["ace_cycle"]!["ss_sieve"]!["year1_min"] == 12,
        "genuine legacy SS migrates once and keeps its threshold");
    foreach (var sieve in new JToken[] { JValue.CreateNull(), new JObject { ["year1_min"] = 7 } })
    {
        var separate = NewLibrary(Ace);
        Settings(separate)[Ace]!["ace_cycle"]!["ss_sieve"] = sieve;
        Settings(separate)[Ace]!["continuation"] = JValue.CreateNull();
        Settings(separate)[Legacy] = originalSs.DeepClone();
        var snapshot = Clone(separate);
        Model.MigrateLegacySsSieveIntoAce(separate);
        Check(JToken.DeepEquals(snapshot, separate), "ACE and hidden SS settings remain independent");
    }

    foreach (var mode in new[] { Dual, Ace, "direct_career" })
    {
        JObject? saved = null, preflight = null, start = null;
        Task<JObject> Bridge(JObject request)
        {
            switch ((string?)request["action"])
            {
                case "save_workflow_library_v2":
                    saved = Clone((JObject)request["library"]!);
                    // Simulate Python supplying the old default slot on normalize.
                    if (Settings(saved).Property(Legacy) == null)
                        Settings(saved)[Legacy] = Model.DefaultModeSettings()[Legacy]!.DeepClone();
                    return Task.FromResult(new JObject { ["library"] = Clone(saved) });
                case "validate_workflow_start": preflight = Clone((JObject)request["document"]!); break;
                case "start_workflow": start = Clone((JObject)request["document"]!); break;
                default: throw new InvalidOperationException("Unexpected RPC " + request["action"]);
            }
            return Task.FromResult(new JObject { ["ok"] = true });
        }
        var view = new UmaWorkflowLibraryView(Bridge, _ => { });
        var source = NewLibrary(mode);
        Settings(source)[Legacy] = originalSs.DeepClone();
        view.LoadLibrary(source, new JObject());
        Check(view.SelectedModeId == mode, mode + " loaded");
        var section = mode == Ace ? "cycle" : "strategy_targets";
        var panel = (Control)typeof(UmaWorkflowLibraryView)
            .GetMethod("ConfigurationPanel", BindingFlags.Instance | BindingFlags.NonPublic)!
            .Invoke(view, new object[] { section })!;
        T Find<T>(string suffix) where T : Control =>
            panel.GetLogicalDescendants().OfType<T>().Single(x => x.Name?.EndsWith(suffix, StringComparison.Ordinal) == true);
        if (mode == Dual) Find<ComboBox>("WorkflowOrdinaryStep_strategy_targets").SelectedIndex = 1;
        if (mode == Ace) Find<CheckBox>("SsSieveEnabled").IsChecked = false;
        else Find<ComboBox>("_career_StrategyRevision").SelectedIndex = Array.IndexOf(StrategyPackCatalog.Revisions, "2.3") + 1;
        var preview = view.ReadSelectedDocument();
        await view.SaveAsync();
        var reloaded = new UmaWorkflowLibraryView(Bridge, _ => { });
        reloaded.LoadLibrary(saved ?? throw new InvalidOperationException("Save did not reach bridge"), new JObject());
        Check(JToken.DeepEquals(Settings(saved)[Legacy], originalSs), mode + " hidden threshold and continuation preserved");
        await reloaded.StartSelectedAsync();
        Check(start != null && JToken.DeepEquals(start, preflight) && JToken.DeepEquals(Options(start), Options(preview)),
            mode + " preview, save, reload, preflight and intercepted start agree");
        if (mode == Ace)
        {
            var grow = ((JArray)start!["run_graph"]!["nodes"]!).OfType<JObject>().Single(x => (string?)x["id"] == "grow");
            Check(grow["ace_cycle"]!["ss_sieve"]?.Type == JTokenType.Null, "explicit SS disable survived legacy defaults");
        }
        else
        {
            Check((string?)Options(start!)["larc_policy"]!["revision"] == "2.3", mode + " career edit persisted");
            if (mode == Dual)
                Check((string?)Options(start!, "cut")["larc_policy"]!["revision"] == "2.1", "cut strategy stayed independent");
        }
    }
}
finally
{
    File.Delete(manifest);
    pack.Delete();
}
