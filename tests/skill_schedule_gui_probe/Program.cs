using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Headless;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using Avalonia.Media;
using Avalonia.Styling;
using Avalonia.Threading;
using Avalonia.VisualTree;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

AppBuilder.Configure<Application>().UseSkia()
    .UseHeadless(new AvaloniaHeadlessPlatformOptions{UseHeadlessDrawing=false}).SetupWithoutStarting();
Application.Current!.Styles.Add(new Avalonia.Themes.Fluent.FluentTheme());
Application.Current.Styles.Add(new SukiUI.SukiTheme{ThemeColor=SukiUI.Enums.SukiColor.Blue});
var output=Path.GetFullPath(args.FirstOrDefault()??AppContext.BaseDirectory);
Directory.CreateDirectory(output);
var path=Path.Combine(output,"schedule-"+Guid.NewGuid().ToString("N"));
AppContext.SetData("APP_CONTEXT_BASE_DIRECTORY",path+Path.DirectorySeparatorChar);
var runs=Path.Combine(UmaPublicRuntime.BackendRoot,"runs");
if (!Path.GetFullPath(runs).StartsWith(path+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))
    throw new InvalidOperationException("Expected a test-local profile");
Directory.CreateDirectory(runs);
var catalog=Path.Combine(runs,"shared-skill-lists.json");
File.WriteAllText(catalog,"""
{"version":1,"lists":[
 {"id":"fast","name":"中距离 · 跟前","tiers":[{"id":"t1","label":"必学","skills":["cn:弧线大师","cn:速度之星"]},{"id":"t2","label":"优先","skills":["cn:跟前弯道○","cn:直线能手"]},{"id":"t3","label":"备选","skills":["cn:弯道恢复○"]},{"id":"t4","label":"补充","skills":["cn:跟前诀窍○"]}],"avoid":[]},
 {"id":"long","name":"长距离 · 回复","tiers":[{"id":"t1","label":"必学","skills":["cn:圆弧艺术家"]},{"id":"t2","label":"优先","skills":["cn:直线能手"]},{"id":"t3","label":"备选","skills":["cn:跟前弯道○"]},{"id":"t4","label":"补充","skills":["cn:顺时针○"]}],"avoid":[]}
]}
""");

static void Check(bool ok,string name){if(!ok)throw new Exception(name);Console.WriteLine("PASS "+name);}
static T Get<T>(Control root,string name) where T:Control=>root.GetLogicalDescendants().OfType<T>().Single(x=>x.Name==name);
static void Click(Control root,string name)=>Get<Button>(root,name).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
static void SetDate(Control editor,int index,int year,int month,int half)
{
    var key="midDate"+index;
    Get<ComboBox>(editor,key+"Year").SelectedIndex=year-1;
    Get<ComboBox>(editor,key+"Month").SelectedIndex=month-1;
    Get<ComboBox>(editor,key+"Half").SelectedIndex=half;
}
static void Flush(Window win){
    for(int i=0;i<4;i++){Dispatcher.UIThread.RunJobs();win.UpdateLayout();}
}

var window=new Window{Width=1130,Height=440,RequestedThemeVariant=ThemeVariant.Light,FontFamily=new FontFamily("Microsoft YaHei UI")};
PacerPolishTheme.Install(window);
var content=new Border {Padding=new Thickness(18),VerticalAlignment=Avalonia.Layout.VerticalAlignment.Top};
PacerPolishTheme.Bind(window,TemplatedControl.BackgroundProperty,PacerPolishTheme.Bg);
window.Content=content;
void Mount(Control control){content.Child=PacerPolishTheme.Card(control,18);}
void Capture(string name,int width)
{
    window.Width=width;window.Height=820;Flush(window);
    window.Height=Math.Clamp(Math.Ceiling(content.Bounds.Height),150,820);
    Flush(window);
    using var first=window.CaptureRenderedFrame();
    Thread.Sleep(300); // Let the Suki toggle settle before capturing its visible state.
    Flush(window);
    using var image=window.CaptureRenderedFrame()??throw new InvalidOperationException("No frame");
    image.Save(Path.Combine(output,name+".png"));
}
MidSkillLearningEditor New(JObject options)
{
    var instance=new MidSkillLearningEditor(Array.Empty<EventSkillChoice>(),inlineTimingMode:true);
    instance.SetPresetSaveAvailable(false);
    instance.Load(options,false,1);
    typeof(MidSkillLearningEditor).GetMethod("BindShared",System.Reflection.BindingFlags.Instance|System.Reflection.BindingFlags.NonPublic)!
        .Invoke(instance,new object[]{options,(Action)(()=>{})});
    return instance;
}

var fresh=New(new JObject());
Mount(fresh);window.Show();Flush(window);
Get<ToggleButton>(fresh,"MidSkillEnabled").IsChecked=true;
Capture("empty",1040);
Check(fresh.Read()["dates"] is JArray{Count:0} && (bool?)fresh.Read()["interval_enabled"]==false &&
      fresh.Read()["before_race"]==null, "No training date invented and no legacy trigger on fresh setup");
Check(!Get<WrapPanel>(fresh,"MidSkillLegacyTriggers").IsVisible && !Get<Expander>(fresh,"MidLegacyManual").IsVisible &&
      !Get<Expander>(fresh,"MidSkillBudget").IsExpanded, "Fresh setup only shows date controls");
Click(fresh,"MidSkillAddDate");Capture("pending",1040);
Check(Get<ComboBox>(fresh,"midDate1Year").SelectedIndex==-1 &&
      Get<ComboBox>(fresh,"midDate1Month").SelectedIndex==-1 &&
      Get<ComboBox>(fresh,"midDate1Half").SelectedIndex==-1 &&
      Get<TextBlock>(fresh,"midDate1Hint").IsEffectivelyVisible &&
      fresh.ReadDraft()["dates"] is JArray{Count:0},"Incomplete rows visibly wait for user selection");
bool failed=false;try{fresh.Read();}catch(FormatException){failed=true;}
Check(failed,"Incomplete enabled row cannot be saved");
Get<ToggleButton>(fresh,"MidSkillEnabled").IsChecked=false;
Check(fresh.Read()["dates"] is JArray{Count:0},"Disabled incomplete row does not block saving");
Get<ToggleButton>(fresh,"MidSkillEnabled").IsChecked=true;
Get<ComboBox>(fresh,"SharedSkills_midDate1_List").SelectedIndex=1;
Click(fresh,"SharedSkills_midDate1_Through2");
static NumericUpDown Limit(Control parent,string key)=>Get<NumericUpDown>(parent,key);
Check((int?)fresh.ReadDraft()["max_skills"]==2 && (int?)fresh.ReadDraft()["reserve_pt"]==0
      && Limit(fresh,"midDate1max_skills").Value==2,"New dates start at two skills with no reserve");
Limit(fresh,"midDate1min_discount").Value=30;
Click(fresh,"midDate1More");
Limit(fresh,"midDate1reserve_pt").Value=280;
Click(fresh,"midDate1More");
Click(fresh,"MidSkillAddDate");
Check(Limit(fresh,"midDate2min_discount").Value==30 && Limit(fresh,"midDate2reserve_pt").Value==280 &&
      Get<ComboBox>(fresh,"SharedSkills_midDate2_List").SelectedIndex==1,
      "A new date copies the previous list, cutoff and explicit limits without choosing a day");
Limit(fresh,"midDate2max_skills").Value=3;
Limit(fresh,"midDate2min_discount").Value=20;
Click(fresh,"midDate2More");
Limit(fresh,"midDate2reserve_pt").Value=100;
Click(fresh,"midDate2More");
Check(Get<StackPanel>(fresh,"MidSkillDateRows").Children.Count==2
      && Get<ComboBox>(fresh,"midDate2Year").SelectedIndex==-1
      && Get<ComboBox>(fresh,"SharedSkills_midDate1_List").SelectedIndex==1,
      "Add another row before choosing the first date without resetting its list");
SetDate(fresh,1,1,12,0);
SetDate(fresh,2,2,7,0);
Get<ComboBox>(fresh,"SharedSkills_midDate2_List").SelectedIndex=2;
Click(fresh,"MidSkillAddDate");
SetDate(fresh,3,3,2,0);
Get<ComboBox>(fresh,"SharedSkills_midDate3_List").SelectedIndex=1;
Click(fresh,"SharedSkills_midDate3_Through3");
Click(fresh,"midDate3More");
Click(fresh,"midDate3Reset");
Click(fresh,"midDate3More");
Limit(fresh,"midDate3max_skills").Value=5;
Check(Limit(fresh,"midDate3min_discount").Value==10 && Limit(fresh,"midDate3reserve_pt").Value==0,
    "Reset restores the shared limits for the selected day");
Limit(fresh,"MidSkillSpendPercent").Value=70;
Check(Limit(fresh,"midDate3spend_percent").Value==70 && Limit(fresh,"midDate1reserve_pt").Value==280 &&
      Limit(fresh,"midDate2reserve_pt").Value==100 && Limit(fresh,"midDate2max_skills").Value==3,
    "Only inherited limits follow the defaults");
Limit(fresh,"MidSkillSpendPercent").Value=60;
Check((int?)fresh.Read().SelectToken("dates[0].skill_list.through")==2 &&
    (string?)fresh.Read().SelectToken("dates[1].skill_list.id")=="long" &&
    (int?)fresh.Read().SelectToken("dates[2].skill_list.through")==3,"Each date has its own list and cutoff");
Capture("dates",1140);
Capture("dates-wide",1370);
Check(Get<NumericUpDown>(fresh,"midDate1max_skills").TranslatePoint(default,fresh)!.Value.Y
      <Get<ComboBox>(fresh,"midDate1Year").TranslatePoint(default,fresh)!.Value.Y+12,
      "Discount and count share the desktop row");
Click(fresh,"midDate1More");
Capture("date-budget",1370);
Capture("date-budget-medium",940);
Click(fresh,"midDate1More");
Get<Expander>(fresh,"MidSkillBudget").IsExpanded=true;
Capture("defaults",1370);
Get<Expander>(fresh,"MidSkillBudget").IsExpanded=false;
File.WriteAllText(Path.Combine(output,"per-date.json"),fresh.Read().ToString());
var restored=New(new JObject{["mid_skill_learning"]=fresh.Read()});
Check((int?)restored.Read().SelectToken("dates[0].skill_list.through")==2 &&
    (int?)restored.Read().SelectToken("dates[0].reserve_pt")==280 &&
    (int?)restored.Read().SelectToken("dates[1].max_skills")==3 &&
    (int?)restored.Read().SelectToken("dates[2].max_skills")==5 &&
    restored.Read().SelectToken("dates[2].reserve_pt")==null,"Saved date overrides reload independently");
Limit(restored,"midDate2max_skills").Value=0;
Check((int?)restored.Read().SelectToken("dates[1].max_skills")==0,"Explicit zero skips the day");
Limit(restored,"midDate2max_skills").Value=2.5m;
bool invalidCount=false;
try{restored.Read();}catch(FormatException){invalidCount=true;}
Check(invalidCount,"No fractional skill counts");
var selector=Get<StackPanel>(fresh,"SharedSkills_midDate1");
var date=Get<ComboBox>(fresh,"midDate1Year");
var box=Get<Border>(fresh,"midDate1");
Check(selector.TranslatePoint(default,box)!.Value.X>date.TranslatePoint(default,box)!.Value.X+200,"Date, list and cutoff share one desktop line");
Capture("dates-narrow",490);
Check(selector.TranslatePoint(default,box)!.Value.Y>date.TranslatePoint(default,box)!.Value.Y+20,"Small screen wraps selector below date");
SetDate(fresh,2,1,12,0);
Check(Get<TextBlock>(fresh,"midDate2Hint").IsVisible,"Duplicate dates are visible before saving");
Click(fresh,"midDate2Remove");
Check(fresh.Read()["dates"] is JArray {Count:2},"Remove only the chosen date");

var build=UmaWorkflowLibraryModel.CreateBlankBuild("schedule",null);
var doc=UmaWorkflowLibraryModel.CompileV2(build,"direct_career");
JObject Options()=>(JObject)doc.SelectToken("policies.default.career_options")!;
var settings=JObject.Parse("""
{"enabled":true,"mode":"allowlist_v1",
 "dates":[{"year_index":2,"month":6,"half":"second","min_discount":21.5,"max_cost":320,"spend_percent":95}],
 "min_discount":10,"max_cost":180,"spend_percent":60}
""");
Options()["mid_skill_learning"]=settings.DeepClone();
Options()["early_skill_allowlist"]=new JArray();
var view=new UmaWorkflowRunConfigurationEditor(doc,v=>doc=v,section:"mid_skills");
var editor=view.GetLogicalDescendants().OfType<MidSkillLearningEditor>().Single();
Check(view.TryCommitPending()&&JToken.DeepEquals(Options()["mid_skill_learning"],settings),"Unrelated save preserves older records");
Check((bool?)editor.Read()["interval_enabled"]==false,"Date-only legacy record does not inherit an interval");
Get<ComboBox>(editor,"SharedSkills_midDate1_List").SelectedIndex=1;
Click(editor,"SharedSkills_midDate1_Through2");
Check(view.TryCommitPending()&&(int?)Options().SelectToken("mid_skill_learning.dates[0].skill_list.through")==2,
    "Workflow sends date data to the underlying recipe");
Check((int?)Options().SelectToken("mid_skill_learning.dates[0].max_cost")==320
    &&(decimal?)Options().SelectToken("mid_skill_learning.dates[0].min_discount")==21.5m,"Date budget round trip");
Check(Limit(editor,"midDate1max_skills").Value==48,"Legacy dates retain the original limit");
Limit(editor,"midDate1max_skills").Value=4;
Limit(editor,"midDate1reserve_pt").Value=180;
Check(view.TryCommitPending() && (int?)Options().SelectToken("mid_skill_learning.dates[0].reserve_pt")==180,
    "Workflow accepts the reserve and count");
Click(editor,"midDate1More");Click(editor,"midDate1Reset");
Check(view.TryCommitPending() && Options().SelectToken("mid_skill_learning.dates[0]") is JObject reset &&
    new[]{"max_skills","reserve_pt","min_discount","spend_percent","max_cost"}.All(k=>reset[k]==null)
    && reset["skill_list"]!=null && Options()["arc_policy"]==null,
    "Reset deletes stale date overrides without changing the list or the terminal policy");
var old=(JObject)Options().DeepClone();
old["mid_skill_learning"]!["interval_enabled"]=true;old["mid_skill_learning"]!["interval_turns"]=9;
old["mid_skill_learning"]!["before_race"]=new JObject{["enabled"]=true,["skill_list"]=SharedSkillLibraryStore.Snapshot("long",1)};
old["early_skill_allowlist"]=new JArray("cn:弧线大师");
var legacy=New(old);
Mount(legacy);
Capture("legacy",1110);
Check(Get<CheckBox>(legacy,"MidSkillIntervalEnabled").IsEffectivelyVisible &&
    Get<CheckBox>(legacy,"MidSkillBeforeRace").IsEffectivelyVisible &&
    Get<Expander>(legacy,"MidLegacyManual").IsVisible && !Get<Expander>(legacy,"MidLegacyManual").IsExpanded,
    "Effective legacy rules are visible, old typed list is folded");
Check((int?)legacy.Read()["interval_turns"]==9 && (string?)legacy.Read().SelectToken("before_race.skill_list.id")=="long",
    "Existing interval value and race list survive");
Get<CheckBox>(legacy,"MidSkillIntervalEnabled").IsChecked=false;
Get<CheckBox>(legacy,"MidSkillBeforeRace").IsChecked=false;
Check((bool?)legacy.Read()["interval_enabled"]==false && (bool?)legacy.Read().SelectToken("before_race.enabled")==false &&
    legacy.Read()["dates"] is JArray{Count:1},"Cancelling legacy rules leaves dates untouched");
old["mid_skill_learning"]!["enabled"]=false;
var inactive=New(old);
Get<ToggleButton>(inactive,"MidSkillEnabled").IsChecked=true;
Check((bool?)inactive.Read()["interval_enabled"]==false && (bool?)inactive.Read().SelectToken("before_race.enabled")==false &&
    !Get<WrapPanel>(inactive,"MidSkillLegacyTriggers").IsVisible,"Disabled presets do not activate hidden triggers");
var legacyOnly=New(JObject.Parse("""{"mid_skill_learning":{"enabled":true,"interval_turns":8},"early_skill_allowlist":["cn:直线能手"]}"""));
Check((bool?)legacyOnly.Read()["interval_enabled"]==true,"Old interval-only setup survives omitted interval_enabled");
window.Close();
