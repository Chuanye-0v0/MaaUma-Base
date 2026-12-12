using System.Reflection;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Threading;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

// Stop at the await in Refresh, before the incoming snapshot can hide a
// transient visibility change. No window, running process or device is needed.
internal sealed class RuntimeLayoutProbe : IUmaPacerBridge
{
    private const string Endpoint = "127.0.0.1:16416";
    private TaskCompletionSource<JObject>? pending;
    public Task<JObject> Request(JObject request)
    {
        if ((string?)request["action"] is "ai_schema" or "decision_preferences_schema" or "continuation_schema")
            return Task.FromResult(new JObject { ["available"] = false });
        if ((string?)request["action"] != "snapshot" || pending != null)
            throw new InvalidOperationException("Unexpected request: " + request["action"]);
        pending = new TaskCompletionSource<JObject>();
        return pending.Task;
    }

    internal static void Run()
    {
        var pack = Directory.CreateTempSubdirectory("runtime-layout-");
        var old = Environment.GetEnvironmentVariable("MAAUMA_STRATEGY_PACK_DIR");
        try
        {
            File.WriteAllText(Path.Combine(pack.FullName, "manifest.json"),
                """{"schema_version":"maauma.strategy_pack.v1","pack_id":"offline-layout","workflow_modes":["cut_preserve","cut_then_career","ace_career_cycle"]}""");
            Environment.SetEnvironmentVariable("MAAUMA_STRATEGY_PACK_DIR", pack.FullName);
            new RuntimeLayoutProbe().Verify();
        }
        finally
        {
            Environment.SetEnvironmentVariable("MAAUMA_STRATEGY_PACK_DIR", old);
            pack.Delete(recursive:true);
        }
    }

    private void Verify()
    {
        var context = new UmaPacerContext(Endpoint, false, false);
        var view = new UmaPacerView(this, () => context, standaloneCutProfiles:true, pacerCenter:true);
        view.SeparateSettingsPages();
        const BindingFlags flags = BindingFlags.NonPublic | BindingFlags.Instance;
        FieldInfo Field(string key) => typeof(UmaPacerView).GetField(key, flags)!;
        T Get<T>(string key) => (T)Field(key).GetValue(view)!;
        var library = Get<UmaWorkflowLibraryView>("workflowLibrary");
        var details = Get<StackPanel>("cutRuntime");
        var cycle = Get<TextBlock>("ssSieveRuntime");
        var resume = Get<Button>("resumeWorkflowSnapshot");
        void Check(bool ok, string description)
        {
            if (!ok) throw new InvalidOperationException(description);
        }
        void Select(string id)
        {
            var build = UmaWorkflowLibraryModel.CreateBlankBuild("layout", new JObject());
            build["recipe"]!["setup"]!["character_id"] = "101001";
            library.LoadLibrary(new JObject {
                ["schema_version"] = UmaWorkflowLibraryModel.SchemaV2, ["revision"] = 0,
                ["builds"] = new JArray(build), ["selected_build_id"] = build["id"]!.DeepClone(),
                ["selected_mode_id"] = id
            }, new JObject());
            Check(library.LibraryReady && library.SelectedModeId == id, "load " + id);
            Field("listedEndpoint").SetValue(view, Endpoint);
            Field("listedMode").SetValue(view, id == "direct_career" ? "career" : "cut");
        }
        JObject Snap(string? counter, string mode, string state)
        {
            var workflow = new JObject { ["root"] = "synthetic", ["state"] = new JObject { ["status"]="running" },
                ["execution_mode"] = mode, ["can_resume"] = true };
            if (counter != null) workflow[counter] = new JObject { ["unqualified"] = 1 };
            return new JObject { ["endpoint"] = Endpoint, ["mode"] = mode, ["workflow"] = workflow,
                ["record"] = new JObject(), ["control"] = new JObject { ["state"] = state } };
        }
        void Finish(Task request, JObject? response)
        {
            var gate = pending ?? throw new InvalidOperationException("snapshot was not requested");
            pending = null;
            if (response == null) gate.SetException(new IOException("synthetic timeout"));
            else gate.SetResult(response);
            Dispatcher.UIThread.RunJobs();
            Check(request.IsCompletedSuccessfully, "refresh completion");
        }
        double Height(int width)
        {
            var card = Get<Border>("runtimeCard");
            // This detached card has no window layout pass between IPC events.
            // Re-measure the parent stack so a cached height cannot hide a jump.
            card.Child!.InvalidateMeasure();
            card.InvalidateMeasure();
            card.Measure(new Size(width, double.PositiveInfinity));
            return card.DesiredSize.Height;
        }

        // Attach only the status row to a headless root, so the full page's
        // Loaded handler cannot start a separate polling timer.
        var actions = Get<WrapPanel>("footerButtons");
        var statusRow = (Grid)actions.Parent!;
        ((Panel)statusRow.Parent!).Children.Remove(statusRow);
        var window = new Window { Content = statusRow, Width = 1312, Height = 220 };
        window.Show();
        void CheckActions(bool canResume)
        {
            foreach (var width in new[] { 1312, 910, 578, 416, 1312 })
            {
                window.Width = width;
                Dispatcher.UIThread.RunJobs();
                window.UpdateLayout();
                var visible = actions.Children.OfType<Button>().Where(x => x.IsVisible).ToArray();
                var expected = new[] { resume, Get<Button>("start"), Get<Button>("pause"), Get<Button>("stop") };
                Check(visible.SequenceEqual(expected.Skip(canResume ? 0 : 1)), "action order");
                Check(visible.All(x => x.Bounds.Height == 40 && x.Bounds.Y == visible[0].Bounds.Y
                    && x.Bounds.Width > 0 && x.Bounds.Right <= actions.Bounds.Width), $"button row at {width}");
                Check(visible.Zip(visible.Skip(1)).All(pair =>
                    pair.Second.Bounds.X - pair.First.Bounds.Right == 8), $"button gaps at {width}");
                Check(actions.Bounds.Right <= statusRow.Bounds.Width && actions.Bounds.Left >= 0,
                    $"actions exceed status row at {width}");
            }
            Console.WriteLine($"PASS { (canResume ? 4 : 3) } actions in one row across width changes");
        }

        Select("ace_career_cycle");
        foreach (var counter in new[] { "ace_cycle_counts", "ss_sieve_counts" })
        {
            Finish(view.Refresh(), Snap(counter, "cut", "idle"));
            Check(!details.IsVisible && cycle.IsVisible && resume.IsVisible && resume.IsEnabled, "initial cycle state");
            CheckActions(true);
            int changes = 0;
            void Changed(object? sender, AvaloniaPropertyChangedEventArgs e)
            {
                if (e.Property == Visual.IsVisibleProperty) changes++;
            }
            details.PropertyChanged += Changed;
            foreach (var width in new[] { 440, 870 })
            {
                var height = Height(width);
                Check(height > 0, "card has a measured height");
                for (int i = 0; i < 12; i++)
                {
                    var request = view.Refresh();
                    Check(!request.IsCompleted && pending != null, "paused on IPC");
                    var during = Height(width);
                    Check(!details.IsVisible && cycle.IsVisible && resume.IsVisible && height == during,
                        $"{counter}: extra rows while awaiting snapshot, height {height} -> {during}");
                    Finish(request, i == 4 ? null : Snap(counter, "cut", "idle"));
                    Check(!details.IsVisible && height == Height(width), "changed after response");
                }
                Console.WriteLine($"PASS {counter} width={width} height={height} for 12 refreshes");
            }
            Finish(view.Refresh(), Snap(counter, "cut", "running"));
            CheckActions(false);
            Finish(view.Refresh(), Snap(counter, "cut", "paused"));
            Finish(view.Refresh(), Snap(counter, "cut", "idle"));
            Check(changes == 0 && resume.IsVisible && resume.IsEnabled, "cycle visibility flickered");
            details.PropertyChanged -= Changed;
            Console.WriteLine($"PASS {counter}: 24 delayed polls, no visibility or height changes");
        }
        Select("cut_preserve");
        Finish(view.Refresh(), Snap(null, "cut", "running"));
        Check(details.IsVisible && !cycle.IsVisible && details.Children.Count == 4, "ordinary cut keeps its four rows");
        Finish(view.Refresh(), Snap(null, "cut", "idle"));
        Select("direct_career");
        Finish(view.Refresh(), Snap(null, "career", "idle"));
        Check(!details.IsVisible && !cycle.IsVisible, "ordinary career has no cut rows");
        window.Close();
        Console.WriteLine("PASS ordinary cut and career transitions");
    }
}
