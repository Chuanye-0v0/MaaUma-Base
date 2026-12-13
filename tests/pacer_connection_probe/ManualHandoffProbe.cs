using System.Reflection;
using Avalonia.Controls;
using Avalonia.Threading;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

// Exercise the real overview, checkbox, Submit and StartSelectedAsync with an
// in-memory bridge. No panel window, daemon, device connection or game input.
internal sealed class ManualHandoffProbe : IUmaPacerBridge
{
    private const string Endpoint = "127.0.0.1:16416";
    private const string Batch = "cut_pacer_test";
    private const string Session = "larc_panel_1";
    private static readonly string Attempt = Path.Combine(Batch, "attempts", Session);
    private readonly List<JObject> calls = new();
    private readonly UmaPacerView view;
    private string template = "ace_career_cycle";
    private string stage = "final_arc";
    private bool busyAtRelease;
    private const BindingFlags Flags = BindingFlags.NonPublic | BindingFlags.Instance;

    internal static void Run()
    {
        var previous = Environment.GetEnvironmentVariable("MAAUMA_STRATEGY_PACK_DIR");
        var pack = Directory.CreateTempSubdirectory("handoff-");
        try
        {
            File.WriteAllText(Path.Combine(pack.FullName, "manifest.json"),
                """{"schema_version":"maauma.strategy_pack.v1","pack_id":"offline-handoff","workflow_modes":["cut_preserve","cut_then_career","ace_career_cycle"]}""");
            Environment.SetEnvironmentVariable("MAAUMA_STRATEGY_PACK_DIR", pack.FullName);
            new ManualHandoffProbe().Verify();
        }
        finally
        {
            Environment.SetEnvironmentVariable("MAAUMA_STRATEGY_PACK_DIR", previous);
            pack.Delete(recursive:true);
        }
    }

    private ManualHandoffProbe()
    {
        view = new UmaPacerView(this, () => new UmaPacerContext(Endpoint, false, true),
            standaloneCutProfiles:true, pacerCenter:true);
        view.SeparateSettingsPages();
        var build = UmaWorkflowLibraryModel.CreateBlankBuild("handoff", new JObject());
        build["recipe"]!["setup"]!["character_id"] = "101001";
        Get<UmaWorkflowLibraryView>("workflowLibrary").LoadLibrary(new JObject {
            ["schema_version"] = UmaWorkflowLibraryModel.SchemaV2, ["revision"] = 0,
            ["builds"] = new JArray(build), ["selected_build_id"] = build["id"]!.DeepClone(),
            ["selected_mode_id"] = "ace_career_cycle"
        }, new JObject());
    }

    private T Get<T>(string name) =>
        (T)typeof(UmaPacerView).GetField(name, Flags)!.GetValue(view)!;

    private JObject Snapshot(string state, string? owner = null)
    {
        bool terminal = stage == "final_arc";
        var handoff = new JObject {
            ["status"] = terminal ? "handed_off" : "waiting", ["terminal"] = terminal,
            ["stage"] = stage, ["can_resume"] = !terminal,
            ["run_session_id"] = Session, ["device"] = Endpoint
        };
        if (stage == "date") handoff["pause_id"] = "date-test";
        return new JObject {
            ["mode"] = "cut", ["run_root"] = Batch, ["endpoint"] = Endpoint,
            ["control"] = new JObject { ["state"] = state, ["tap_in_flight"] = false },
            ["device_owner"] = owner == null ? null : new JObject { ["owner"] = owner },
            ["manual_handoff"] = handoff,
            ["cut"] = new JObject { ["current_attempt_root"] = Attempt },
            ["workflow"] = new JObject {
                ["root"] = Batch, ["execution_mode"] = "cut", ["can_resume"] = true,
                ["state"] = new JObject { ["status"] = terminal ? "preserved" : "running" },
                ["document"] = new JObject { ["template_id"] = template }
            }
        };
    }

    public Task<JObject> Request(JObject request)
    {
        var action = (string?)request["action"];
        if (action is "ai_schema" or "decision_preferences_schema" or "continuation_schema")
            return Task.FromResult(new JObject { ["available"] = false });
        calls.Add((JObject)request.DeepClone());
        return Task.FromResult(action switch {
            "end_manual_handoff_task" => Snapshot("stop_requested", "pacer"),
            "snapshot" => Snapshot("stopped", busyAtRelease ? "umaa_daily" : null),
            "validate_workflow_start" => new JObject { ["ok"] = true },
            "start_workflow" => new JObject {
                ["endpoint"] = Endpoint, ["mode"] = "cut", ["run_root"] = "cut_pacer_new",
                ["control"] = new JObject { ["state"] = "running" }
            },
            _ => throw new InvalidOperationException("Unexpected action: " + action)
        });
    }

    private void Verify()
    {
        var choice = Get<CheckBox>("newCareerAfterHandoff");
        var start = Get<Button>("start");
        var resume = Get<Button>("resumeManualHandoff");
        void Check(bool condition, string description)
        {
            if (!condition)
                throw new InvalidOperationException($"{template} {stage} {description}: {Get<TextBlock>("hint").Text}");
        }
        void Show(JObject snapshot)
        {
            calls.Clear();
            typeof(UmaPacerView).GetMethod("AcceptWorkflowSnapshot", Flags)!.Invoke(view, [snapshot]);
        }
        void Submit()
        {
            var task = view.TriggerSidebarPrimaryRunAsync();
            if (!task.IsCompleted)
            {
                using var done = new CancellationTokenSource(TimeSpan.FromSeconds(5));
                task.GetAwaiter().OnCompleted(done.Cancel);
                Dispatcher.UIThread.MainLoop(done.Token);
            }
            Check(task.IsCompleted, "submission timed out");
            task.GetAwaiter().GetResult();
        }
        foreach (var source in new[] { "ace_career_cycle", "ss_sieve_cycle" })
        {
            template = source;
            foreach (var scenario in new[] { ("final_arc","stopped"), ("final_arc","idle"),
                                              ("first_arc","paused"), ("date","paused") })
            {
                stage = scenario.Item1;
                bool paused = scenario.Item2 == "paused";
                Show(Snapshot(scenario.Item2, paused ? "pacer" : null));
                Check(choice.IsVisible && choice.IsEnabled && choice.IsChecked != true, "choice unavailable");
                Check(!start.IsEnabled && resume.IsEnabled == paused, "unconfirmed handoff");
                Submit();
                Check(calls.Count == 0, "unchecked submission reached IPC");
                choice.IsChecked = true;
                Check(start.IsEnabled && !resume.IsEnabled, "checked state");
                Submit();
                var expected = paused
                    ? new[] { "end_manual_handoff_task", "snapshot", "validate_workflow_start", "start_workflow" }
                    : new[] { "validate_workflow_start", "start_workflow" };
                Check(calls.Select(c => (string?)c["action"]).SequenceEqual(expected),
                    "IPC order " + string.Join(",", calls.Select(c => (string?)c["action"])));
                Check(calls.All(c => (string?)c["endpoint"] == Endpoint), "wrong endpoint");
                if (paused)
                {
                    Check((string?)calls[0]["mode"] == "cut" && (string?)calls[0]["run_root"] == Attempt,
                          "stop did not target attempt");
                    Check((string?)calls[1]["mode"] == "cut" && (string?)calls[1]["run_root"] == Batch,
                          "poll did not target batch");
                }
                var launch = calls.Last();
                Check(launch["workflow_root"] == null && launch["run_root"] == null
                      && (string?)launch["document"]?["template_id"] == "ace_career_cycle", "old workflow reused");
                Check(choice.IsChecked != true, "choice leaked to next cycle");
                Console.WriteLine($"PASS {source} {stage} {scenario.Item2} explicit new cycle");
            }
            foreach (var state in new[] { "paused", "stopped" })
            {
                stage = state == "paused" ? "date" : "final_arc";
                foreach (var problem in new[] { "in_flight", "tap_unknown", "occupied", "pending", "wrong_attempt", "wrong_device" })
                {
                    var snapshot = Snapshot(state, problem == "occupied" ? "umaa_daily" : null);
                    if (problem == "in_flight") snapshot["control"]!["tap_in_flight"] = true;
                    if (problem == "tap_unknown") ((JObject)snapshot["control"]!).Remove("tap_in_flight");
                    if (problem == "pending") snapshot["daily_pending"] = true;
                    if (problem == "wrong_attempt") snapshot["cut"]!["current_attempt_root"] = "other";
                    if (problem == "wrong_device") snapshot["manual_handoff"]!["device"] = "127.0.0.1:16384";
                    Show(snapshot);
                    Check(!choice.IsEnabled && !start.IsEnabled, "unsafe start " + problem);
                    Submit();
                    Check(calls.Count == 0, "unsafe request " + problem);
                }
                Console.WriteLine($"PASS {source} {state} unsafe inputs rejected");
            }
            stage = "date";
            Show(Snapshot("paused","pacer"));
            choice.IsChecked = true;
            var next = Snapshot("paused","pacer");
            next["cut"]!["current_attempt_root"] = Path.Combine(Batch, "attempts", "larc_panel_2");
            next["manual_handoff"]!["run_session_id"] = "larc_panel_2";
            Show(next);
            Check(choice.IsChecked != true && !start.IsEnabled, "selection leaked across attempts");
            Console.WriteLine($"PASS {source} new attempt requires new explicit consent");

            Show(Snapshot("paused","pacer"));
            choice.IsChecked = true;
            var nextDate = Snapshot("paused","pacer");
            nextDate["manual_handoff"]!["pause_id"] = "date-next";
            Show(nextDate);
            Check(choice.IsChecked != true && !start.IsEnabled, "selection leaked to next date pause");
            choice.IsChecked = true;
            stage = "final_arc";
            Show(Snapshot("stopped"));
            Check(choice.IsChecked != true && !start.IsEnabled, "selection leaked to final handoff");
            Console.WriteLine($"PASS {source} date and stage changes require explicit consent");

            stage = "date";
            Show(Snapshot("paused","pacer"));
            choice.IsChecked = true;
            busyAtRelease = true;
            Submit();
            busyAtRelease = false;
            Check(calls.Count == 2 && (string?)calls[1]["action"] == "snapshot", "new owner during release");
            Check(choice.IsChecked != true && !start.IsEnabled, "failed release retained consent");
            Show(Snapshot("stopped"));
            Check(choice.IsChecked != true && !start.IsEnabled, "release failure became implicit consent");
            Console.WriteLine($"PASS {source} release interrupted by other owner");
        }
    }
}
