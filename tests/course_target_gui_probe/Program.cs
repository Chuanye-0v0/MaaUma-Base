using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using Avalonia.Threading;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

AppBuilder.Configure<Application>().UseSkia().UseHeadless(new AvaloniaHeadlessPlatformOptions
    { UseHeadlessDrawing=false }).SetupWithoutStarting();
Application.Current!.Styles.Add(new Avalonia.Themes.Fluent.FluentTheme());
Application.Current.Styles.Add(new SukiUI.SukiTheme {ThemeColor=SukiUI.Enums.SukiColor.Blue});
var output=Path.GetFullPath(args[0]);
AppContext.SetData("APP_CONTEXT_BASE_DIRECTORY",Path.Combine(output,"empty-profile")+Path.DirectorySeparatorChar);
var courses=JObject.Parse(File.ReadAllText(args[1]));
static void Check(bool ok,string message)
{
    if(!ok)throw new InvalidOperationException(message);
    Console.WriteLine("PASS "+message);
}
var build=UmaWorkflowLibraryModel.CreateBlankBuild("比赛条件",null);
var document=UmaWorkflowLibraryModel.CompileV2(build,"direct_career");
JObject Career()=>(JObject)document.SelectToken("policies.default.career_options")!;
JObject Target()=>(JObject)Career().SelectToken("arc_policy.final_target")!;
Career().Remove("arc_policy");
var editor=new UmaWorkflowRunConfigurationEditor(document,d=>document=d,section:"strategy_targets");
T Field<T>(string suffix) where T:Control=>editor.GetLogicalDescendants().OfType<T>().Single(c=>c.Name?.EndsWith(suffix)==true);
ComboBox Box(string suffix)=>Field<ComboBox>("Course"+suffix);
void Reset()=>Field<Button>("CourseClear").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
void Choose(string suffix,string text)
{
    var box=Box(suffix);
    var index=box.Items.OfType<string>().ToList().FindIndex(x=>x.Contains(text));
    if(index<0)throw new InvalidOperationException("missing "+suffix+" "+text);
    box.SelectedIndex=index;
}
Check(Career()["arc_policy"]==null && editor.TryCommitPending(),"opening the course panel leaves blank policy unchanged");
Check(Box("Venue").ItemCount==17 && !Box("Route").IsEnabled,"16 venues and no venue preselected");
var selected=new HashSet<int>();
for (int i=1;i<Box("Venue").ItemCount;i++)
{
    Reset();
    Box("Venue").SelectedIndex=i;
    var count=Box("Route").ItemCount;
    for(int j=1;j<count;j++)
    {
        Reset();
        Box("Venue").SelectedIndex=i;
        Box("Route").SelectedIndex=j;
        var row=Target();
        var courseId=(int)row["course_id"]!;
        var data=courses[courseId.ToString()]!;
        if((int?)row["track_id"]!=(int?)data["raceTrackId"] || (int?)row["rotation"]!=(int?)data["turn"] ||
            (int?)row["distance_m"]!=(int?)data["distance"] || (string?)row["surface"]!=((int)data["surface"]! == 1 ? "turf" : "dirt") ||
            Box("Distance").SelectedIndex!=(int)data["distanceType"]! || !selected.Add(courseId))
            throw new InvalidOperationException("bad mapping "+courseId);
    }
}
Check(selected.Count==121,"all 121 packaged routes map to their original track, surface, distance, direction and distance type");
Reset();
Check(Career()["arc_policy"]==null,"clearing after browsing restores omitted policy");
Choose("Venue","京都");
Choose("Route","1400 m · 顺时针 · 内圈");
Check((int?)Target()["course_id"]==10802 && !Box("Distance").IsEnabled,"Kyoto inner course");
Choose("Season","夏");Choose("Weather","雨");Choose("Ground","稍重");Choose("Style","跟前");Choose("Field","12");
Choose("Route","1400 m · 顺时针 · 外圈");
Check((int?)Target()["course_id"]==10803 && (int?)Target()["weather"]==3 && (int?)Target()["ground_condition"]==2 &&
    (int?)Target()["field_size"]==12 && (int?)Target()["season"]==2 && (string?)Target()["style"]=="front",
    "same-distance outer course retains all meet conditions");
Choose("Venue","新潟");Choose("Route","1000 m");
Check((int?)Target()["rotation"]==4,"straight race does not become a clockwise course");
Choose("Venue","圣安妮塔");Choose("Route","#11612");
Check((int?)Target()["course_id"]==11612,"identical course labels remain individually selectable");
Choose("Venue","札幌");Choose("Route","1500 m");
Check((string?)Target()["distance_type"]=="mile","Sapporo 1500 is mile");
Choose("Venue","阪神");Choose("Route","1400 m");
Check((int?)Target()["course_id"]==10902 && (int?)Target()["season"]==2 && Career().SelectToken("arc_policy.enabled")==null,
    "venue changes preserve user conditions without enabling purchases");
var snapshot=(JObject)Target().DeepClone();
File.WriteAllText(Path.Combine(output,"selected.json"),Career()["arc_policy"]!.ToString());
UmaWorkflowLibraryModel.CaptureV2(build,"direct_career",document);
document=UmaWorkflowLibraryModel.CompileV2(build,"direct_career");
Check(JToken.DeepEquals(snapshot,Target()),"V2 capture and reload retain the exact course");
var finish=new UmaWorkflowRunConfigurationEditor(document,d=>document=d,section:"mid_skills");
Check(!finish.GetLogicalDescendants().OfType<ComboBox>().Any(c=>c.Name?.EndsWith("CourseVenue")==true),
    "one target editor per normal workflow");
finish.GetLogicalDescendants().OfType<ComboBox>().Single(c=>c.Name?.EndsWith("terminal_skills")==true).SelectedIndex=2;
Check(finish.TryCommitPending() && JToken.DeepEquals(snapshot,Target()),"editing finish does not rewrite the course");

var scroll=new ScrollViewer{Content=editor};
var window=new Window {Content=new Border{Margin=new Thickness(16),Child=scroll},Width=1150,Height=1070};
PacerPolishTheme.Install(window);
PacerPolishTheme.Bind(window,Window.BackgroundProperty,PacerPolishTheme.Bg);
void Render(string name)
{
    for(int i=0;i<3;i++){Dispatcher.UIThread.RunJobs();window.UpdateLayout();}
    Field<Control>("TargetCourse").BringIntoView();
    using var first=window.CaptureRenderedFrame();
    Dispatcher.UIThread.RunJobs();
    using var frame=window.CaptureRenderedFrame()!;
    frame.Save(Path.Combine(output,name+".png"));
}
window.Show();
Render("target");
window.Width=690;
Render("compact");
window.Close();

var legacy=JObject.Parse("""
{"enabled":true,"mode":"tiered_ladder","preset_id":"kawasaki_2100_dirt_loh",
"final_target":{"season":2,"weather":4,"ground_condition":3,"style":"front"},"ladder":{"tiers":[{"id":"T0","skills":["弧线大师"]}]}}
""");
Career()["arc_policy"]=legacy.DeepClone();
editor=new UmaWorkflowRunConfigurationEditor(document,d=>document=d,section:"strategy_targets");
Check(Box("Venue").SelectedItem?.ToString()=="川崎" && Box("Season").SelectedIndex==2 && Box("Field").SelectedIndex==2 &&
    JToken.DeepEquals(Career()["arc_policy"],legacy),"legacy preset shown without modifying original policy");
Choose("Season","不限");Choose("Ground","不限");
Check(Target()["season"]==null && Target()["ground_condition"]==null && (int?)Target()["weather"]==4 &&
    (int?)Target()["course_id"]==11303 && (string?)Career().SelectToken("arc_policy.preset_id")==null,
    "a cleared condition is not refilled by the old preset");
Reset();
Check(!Target().HasValues && (bool?)Career().SelectToken("arc_policy.enabled")==true &&
    JToken.DeepEquals(Career().SelectToken("arc_policy.ladder"),legacy["ladder"]),"clear all keeps the user's skill authorization");
