// Local sample settings only. No device, account or IPC.
using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using Avalonia.Threading;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

static void Check(bool ok, string title)
{
    if (!ok) throw new InvalidOperationException(title);
    Console.WriteLine("PASS " + title);
}

AppBuilder.Configure<Application>().UseSkia()
    .UseHeadless(new AvaloniaHeadlessPlatformOptions { UseHeadlessDrawing = false }).SetupWithoutStarting();
Application.Current!.Styles.Add(new Avalonia.Themes.Fluent.FluentTheme());
var editor = new UmaContinuationOptions { Margin = new Thickness(14) };
editor.SetMode(false);
editor.Load(null);
var window = new Window { Content = new ScrollViewer { Content = editor }, Width = 750, Height = 600 };
window.Show();
T Field<T>(string name) where T : Control => editor.GetLogicalDescendants().OfType<T>().Single(c => c.Name == name);
void Click(string name) => Field<Button>(name).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
string Details(string name) => ((Grid)Field<Expander>(name).Header!).Children.OfType<TextBlock>().Last().Text!;
ComboBox Mode(Expander checkpoint) => checkpoint.GetLogicalDescendants().OfType<ComboBox>()
    .Single(c => c.Items.Count == 2 && c.Items[0]?.ToString() is "未达标时暂停" or "检查条件");
void Render(string name)
{
    Dispatcher.UIThread.RunJobs();
    window.UpdateLayout();
    if (!args.Contains("--render")) return;
    using var first = window.CaptureRenderedFrame();
    Thread.Sleep(320);
    Dispatcher.UIThread.RunJobs();
    using var frame = window.CaptureRenderedFrame() ?? throw new InvalidOperationException("Missing frame");
    frame.Save(Path.Combine(AppContext.BaseDirectory, name + ".png"));
}
var enabled = Field<CheckBox>("PacerContinuationEnabled");
var notify = Field<CheckBox>("PacerContinuationNotify");
var help = Field<TextBlock>("PacerContinuationExplanation");
var settings = Field<StackPanel>("PacerContinuationSettings");
var templates = Field<Expander>("PacerContinuationTemplates");
Render("disabled");
Check(!settings.IsVisible && !notify.IsVisible && editor.Summary == "未启用", "Disabled only shows the master switch");
enabled.IsChecked = true;
Render("empty");
Check(settings.IsVisible && !templates.IsVisible && editor.Summary == "仅记录", "Ordinary avoids restart templates");
Check(notify.IsVisible && notify.IsChecked == true && (string?)notify.Content == "检查点暂停时发送通知",
    "Notification option explicitly targets pauses");
Check(help.Text!.Contains("仅记录") && help.Text.Contains("继续") && help.Text.Contains("接管") && help.Text.Contains("不会自动放弃"),
    "Explains continuation and manual takeover without implying an automatic restart");
var timeline = Field<StackPanel>("PacerContinuationTimeline");
Check(!timeline.Children.Any(x => x.IsVisible), "No empty fixed points");
Click("PacerContinuationEdit");
Check(Field<Expander>("PacerCheck_junior").IsExpanded, "Edit a fixed date");
var junior = Mode(Field<Expander>("PacerCheck_junior"));
Check((string?)junior.SelectedItem == "仅记录", "A default date only records");
Check(Details("PacerCheck_classic_arc") == "不检查" && Details("PacerCheck_inheritance2").Contains("不检查")
    && Details("PacerCheck_pre_expedition").Contains("不检查"), "Inactive optional dates do not promise a record");
Render("record");
junior.SelectedIndex = 0;
Check(editor.Summary == "待添加条件" && Details("PacerCheck_junior") == editor.Summary,
    "Switching to pause requires a condition");
junior.SelectedIndex = 1;
var draft = JObject.Parse("""
    {
      "enabled":true, "notify":false,
      "junior":{"mode":"filter","on_fail":"restart","conditions":[{"kind":"stat_sum_min","minimum":1600}]},
      "classic_arc":{"mode":"filter","on_fail":"restart","max_rank":3},
      "inheritance2":{"mode":"filter","distances":{"medium":"S"},"on_fail":"restart"},
      "custom_dates":[{"id":"x1","year":2,"month":12,"half":"second","label":"期末","mode":"observe",
        "conditions":[{"kind":"stat_min","stat":"power","minimum":750}],"on_fail":"restart"}]
    }
    """);
editor.Load(draft);
Render("ordinary");
Check(editor.Summary == "已设 4 个检查点", "Counts fixed and custom dates with actual settings");
Check(Details("PacerCheck_junior").Contains("1600"), "Displays threshold");
Check(Details("PacerCheck_classic_arc").Contains("前 3 名"), "Displays finishing position");
Check(Details("PacerCheck_inheritance2").Contains("中距离"), "Displays inherited aptitude");
var customDate = editor.GetLogicalDescendants().OfType<Expander>()
    .Single(e => e.Header is Grid g && g.Children.OfType<TextBlock>().Any(t => t.Text!.Contains("期末")));
Check(!customDate.IsExpanded && customDate.Bounds.Height < 90 && customDate.Bounds.Height > 0,
      "Stored custom date uses a collapsed expander");
Check(customDate.Header is Grid ch && ch.Children.OfType<TextBlock>().Any(t => t.Text!.Contains("750")),
      "Shows custom date threshold");
Check(timeline.Children.IndexOf(customDate) < timeline.Children.IndexOf(Field<Expander>("PacerCheck_inheritance2")),
      "Custom dates join the chronological timeline");
var before = editor.Read();
Check(!before.ToString().Contains("restart") && !(bool)before["notify"]!, "Only pause in ordinary mode");
Check((string?)junior.SelectedItem == "未达标时暂停" && Details("PacerCheck_junior").Contains("暂停"),
    "Failure action appears in the ordinary picker and summary");
Check((string?)Mode(customDate).SelectedItem == "仅记录", "Stored observation retains its mode");
notify.IsChecked = true;
var withNotify = editor.Read();
withNotify["notify"] = false;
Check(JToken.DeepEquals(before, withNotify), "Changing notifications does not affect checkpoint policies");
notify.IsChecked = false;
junior.SelectedIndex = 1;
Check((string?)editor.Read()["junior"]!["mode"] == "observe" && Details("PacerCheck_junior").Contains("仅记录")
      && !Details("PacerCheck_junior").Contains("暂停"), "Ordinary recording does not imply a pause");
junior.SelectedIndex = 0;
Check(JToken.DeepEquals(before, editor.Read()), "Toggling the mode preserves thresholds and other dates");
Field<Expander>("PacerCheck_junior").IsExpanded = true;
Render("pause");
Field<Expander>("PacerCheck_junior").IsExpanded = false;
enabled.IsChecked = false;
Render("disabled-with-data");
Check(!settings.IsVisible && editor.TryValidateForSave(out var off)
    && (bool)off!["enabled"]! == false && JToken.DeepEquals(before["custom_dates"], off["custom_dates"]),
    "Disable keeps dates and conditions");
enabled.IsChecked = true;
Check(JToken.DeepEquals(before, editor.Read()), "Re-enable preserves original values");
Click("PacerContinuationCustom");
Click("PacerContinuationAddDate");
Check(editor.ReadDraft()["custom_dates"]!.Count() == 2, "Add a custom date");
Check((string?)editor.ReadDraft()["custom_dates"]![0]!["id"] == "x1", "Date display order preserves saved IDs");
var added = editor.GetLogicalDescendants().OfType<Expander>().Last(e => e.IsExpanded);
Check((string?)Mode(added).SelectedItem == "未达标时暂停", "New custom dates use the ordinary picker");
var remove = added.GetLogicalDescendants().OfType<Button>().Single(b => (string?)b.Content == "删除此日期");
remove.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
Check(JToken.DeepEquals(before, editor.Read()), "Deleting new date leaves other entries unchanged");
editor.SetMode(true, true);
editor.Load(draft);
window.Width = 440;
Render("screening");
Check(templates.IsVisible && !templates.IsExpanded, "Templates remain optional in cycle mode");
Check((string?)junior.SelectedItem == "检查条件" && Details("PacerCheck_junior").Contains("重开"),
    "Cycle retains distinct condition and restart choices");
Check((string?)editor.Read()["custom_dates"]![0]!["on_fail"] == "restart"
      && (string?)editor.Read()["junior"]!["on_fail"] == "restart", "Cycle can still restart");
enabled.IsChecked = false;
Check(!settings.IsVisible && editor.Read()["custom_dates"]!.Count() == 1, "Cycle setup collapses without loss");
window.Close();
