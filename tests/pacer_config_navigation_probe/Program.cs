// Build against the compiled GUI (CompiledGuiDir), never the installed application.
// All settings are synthetic. No desktop host, device, profile or background service.
using System.Reflection;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using Avalonia.Threading;
using Avalonia.VisualTree;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

var root = Path.Combine(AppContext.BaseDirectory, "empty-profile");
AppContext.SetData("MaaUma.DeckInventoryRoot", root);
Environment.SetEnvironmentVariable("MAAUMA_STRATEGY_PACK_DIR", root);
AppBuilder.Configure<Application>().UseSkia()
    .UseHeadless(new AvaloniaHeadlessPlatformOptions { UseHeadlessDrawing = false }).SetupWithoutStarting();
Application.Current!.Styles.Add(new Avalonia.Themes.Fluent.FluentTheme());
Application.Current.Styles.Add(new SukiUI.SukiTheme());

var bridge = new OfflineBridge();
var runtime = new UmaPacerView(bridge, () => new UmaPacerContext("offline", false, false),
    standaloneCutProfiles: true, pacerCenter: true);
var preferences = new EventPreferenceEditor(root, bridge, _ => { }, collapseAfterSave: false);
var layoutType = typeof(UmaPacerView).Assembly.GetType("UmaCutPanel.PacerCenterLayout", true)!;
// Instantiate the actual internal layout, with inert placeholders for unrelated pages.
var layout = (Grid)Activator.CreateInstance(layoutType, new Border(), new Border(), runtime, preferences,
    new Border(), new Border(), null, null, false)!;
const BindingFlags Private = BindingFlags.Instance | BindingFlags.NonPublic;
var library = (UmaWorkflowLibraryView)typeof(UmaPacerView).GetProperty("WorkflowLibraryView", Private)!.GetValue(runtime)!;
var build = UmaWorkflowLibraryModel.CreateBlankBuild("导航测试", new JObject());
build["recipe"]!["setup"]!["character_id"] = "101001";
library.LoadLibrary(new JObject {
    ["schema_version"] = UmaWorkflowLibraryModel.SchemaV2, ["revision"] = 0, ["builds"] = new JArray(build),
    ["selected_build_id"] = build["id"]!.DeepClone(), ["selected_mode_id"] = "direct_career"
}, new JObject());
Check(library.LibraryReady, "Loaded in-memory workflow");
var window = new Window { Content = layout, Width = 1250, Height = 900 };
static void Check(bool condition, string description)
{
    if (!condition) throw new InvalidOperationException(description);
    Console.WriteLine("PASS " + description);
}
T Find<T>(string name) where T : Control =>
    layout.GetLogicalDescendants().OfType<T>().FirstOrDefault(control => control.Name == name)
    ?? throw new InvalidOperationException("Missing " + name);
void Flush()
{
    Dispatcher.UIThread.RunJobs();
    window.UpdateLayout();
    Dispatcher.UIThread.RunJobs();
}
void Click(string name)
{
    var button = Find<Button>(name);
    if (!button.IsEffectivelyEnabled || !button.IsEffectivelyVisible)
        throw new InvalidOperationException("Inactive " + name);
    button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    Flush();
}
// Enter configuration before showing the window, so the overview cannot start polling.
Find<Button>("Nav_育成配置").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
window.Show();
Flush();
runtime.SetSettingsHostVisible(false);
const string Prefix = "WorkflowConfig_default_career_";
string[] controls = [Prefix + "DeckEvents", "PacerOpenAdvancedWeights", Prefix + "ModeGuideBanner",
                     "EventSearch", "EventTargetSkills", Prefix + "RunningStyleCombo"];
string[] tabs = ["Deck", "Strategy", "Cycle", "Events", "Skills", "Races"];
string[] pages = ["PacerDeckScroll", "PacerStrategyTargetsScroll", "PacerCycleScroll", "EventChoicesScroll",
                  "EventMidSkillsScroll", "EventCustomRacesScroll"];
static string Tab(string key) => "PacerConfigTab" + key;
void OnPage(int i, string label)
{
    var page = Find<ScrollViewer>(pages[i]);
    Check(page.IsEffectivelyVisible && page.Bounds.Width > 0 && page.Bounds.Height > 0 &&
        page.GetLogicalDescendants().OfType<Control>().Any(c => c.Name == controls[i]) &&
        page.GetVisualAncestors().Any(a => a is ContentControl {Name:"PacerConfigurationHubContent"}),
        label + " -> " + pages[i]);
}

OnPage(0, "Initial configuration");
void CheckBar(int width)
{
    window.Width = width;
    Flush();
    var buttons = tabs.Select(key => Find<Button>(Tab(key))).ToArray();
    var panel = Find<Control>("PacerConfigTabBar");
    var rects = buttons.Select(b => new Rect(b.TranslatePoint(default, panel)!.Value, b.Bounds.Size)).ToArray();
    Check(rects.All(r => r.Width > 0 && r.Height > 0 && r.Left >= -1 && r.Top >= -1 &&
          r.Right <= panel.Bounds.Width+1 && r.Bottom <= panel.Bounds.Height+1) &&
          rects.SelectMany((r,i) => rects.Skip(i+1).Select(s => !r.Intersects(s))).All(ok => ok),
          $"Six visible tabs without clipping or overlap at {width}");
    if (width == 1250) Check(rects.All(rect => rect.Y == rects[0].Y), "Wide bar fits one row");
}
foreach (int width in new[] {1250, 710})
{
    CheckBar(width);
    for (int i = 0; i < tabs.Length; i++)
    {
        Click(Tab(tabs[i]));
        OnPage(i, $"{width} {tabs[i]}");

        if (args.Contains("--render") && i is 1 or 3)
        {
            using var frame = window.CaptureRenderedFrame() ?? throw new InvalidOperationException("No frame");
            Flush();
            using var actual = window.CaptureRenderedFrame() ?? throw new InvalidOperationException("No settled frame");
            actual.Save(Path.Combine(AppContext.BaseDirectory, $"{(i == 1 ? "goals" : "events")}-{width}.png"));
        }
    }
}
Check(!library.HasPolishUnsavedChanges, "Browsing deck through races does not create a skill draft");
Click(Tab("Deck"));
Click(Prefix + "DeckEvents");
OnPage(3, "Deck event shortcut");
var conserve = Find<CheckBox>("EventConserveEnergy");
conserve.IsChecked = conserve.IsChecked != true;
Flush();
void CheckBadges(params int[] expected)
{
    var actual = Enumerable.Range(0,tabs.Length).Select(library.PolishChangesInSection).ToArray();
    Check(actual.SequenceEqual(expected), $"Unsaved counts {string.Join("/",actual)} (expected {string.Join("/",expected)})");
    for (int i = 0; i < tabs.Length; i++)
    {
        var button = Find<Button>(Tab(tabs[i]));
        var badge = ((Panel)button.Content!).Children.OfType<Border>().Single();
        var text = ((TextBlock)badge.Child!).Text;
        if (badge.IsVisible != (actual[i] > 0) || badge.IsVisible && text != $"{actual[i]}" && text != $"{actual[i]} 处修改")
            throw new InvalidOperationException("Wrong badge " + tabs[i] + ": " + text);
    }
}
CheckBadges(0,0,0,1,0,0);

// Use the same library request handlers as the legacy workflow editor shortcuts.
void OpenFromWorkflow(string handler, int index)
{
    typeof(UmaWorkflowLibraryView).GetMethod(handler, Private)!.Invoke(library, null);
    Flush();
    OnPage(index, handler);
}
OpenFromWorkflow("RequestSkillLearning", 4);
var targets = Find<EventSkillPicker>("EventTargetSkills");
Check(targets.AppendValue("弯道恢复○", raiseChanged:true), "Add a skill to the synthetic draft");
Flush();
CheckBadges(0,0,0,1,1,0);
OpenFromWorkflow("RequestRaceSchedule", 5);
var style = Find<ComboBox>(Prefix + "RunningStyleCombo");
style.SelectedIndex = style.SelectedIndex == 1 ? 2 : 1;
Flush();
CheckBadges(0,0,0,1,1,1);
CheckBar(1250);
CheckBar(710);
Click(Tab("Strategy"));
Click("PacerOpenAdvancedWeights");
Check(Find<Grid>("PacerStrategyHub").IsEffectivelyVisible, "Goals to advanced weights");
Click("Nav_育成配置");
Click(Tab("Events"));
Check(ReferenceEquals(Find<CheckBox>("EventConserveEnergy"), conserve), "Return to same editor");
Click("Nav_策略与权重");
Check(Find<Grid>("PacerStrategyHub").IsEffectivelyVisible, "Advanced tools sidebar remains linked");
Click("Nav_育成配置");
CheckBadges(0,0,0,1,1,1);
library.DiscardPolishChanges();
Flush();
CheckBadges(0,0,0,0,0,0);
window.Close();

sealed class OfflineBridge : IUmaPacerBridge
{
    public Task<JObject> Request(JObject request) => Task.FromResult(new JObject { ["available"] = false });
}
