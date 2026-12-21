// Pass the source cn_uaf_end directory. Run headlessly against an isolated copy.
using System.Diagnostics;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using Avalonia.Styling;
using Avalonia.Threading;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

var output=AppContext.BaseDirectory;
var sandbox=Path.Combine(output,"uaf-probe-"+Guid.NewGuid().ToString("N"));
var dest=Path.Combine(sandbox,"pacer","backend","data","cn_uaf_end");
Directory.CreateDirectory(dest);
if(args.Length<1)throw new ArgumentException("Pass pacer/backend/data/cn_uaf_end");
var groups=new Dictionary<string,string>{{"Trainee","roster"},{"Support","supports"},{"Skill","skills"},{"Event","events"}};
foreach(var file in groups.Values)
    File.Copy(Path.Combine(args[0],file+".json"),Path.Combine(dest,file+".json"));
AppBuilder.Configure<Application>().UseSkia().UseHeadless(new AvaloniaHeadlessPlatformOptions { UseHeadlessDrawing=false }).SetupWithoutStarting();
Application.Current!.Styles.Add(new Avalonia.Themes.Fluent.FluentTheme());
Application.Current.Styles.Add(new SukiUI.SukiTheme());
AppContext.SetData("APP_CONTEXT_BASE_DIRECTORY",sandbox+Path.DirectorySeparatorChar);
var view=new UmaUafReferenceView();
var window=new Window{Width=1040,Height=785,Content=view,RequestedThemeVariant=ThemeVariant.Light};
T? Maybe<T>(string name) where T:Control=>view.GetLogicalDescendants().OfType<T>().FirstOrDefault(c=>c.Name==name);
T Find<T>(string name) where T:Control=>Maybe<T>(name)??throw new InvalidOperationException("Missing "+name);
string Count()=>Find<TextBlock>("UafCount").Text??"";
string Details()=>string.Join("|",Find<StackPanel>("UafDetails").GetLogicalDescendants().OfType<TextBlock>().Select(t=>t.Text));
void Flush()
{
    Dispatcher.UIThread.RunJobs();
    window.UpdateLayout();
    Dispatcher.UIThread.RunJobs();
}
void Wait(string description,Func<bool> done)
{
    var time=Stopwatch.StartNew();
    while(time.ElapsedMilliseconds<8000)
    {
        Flush();
        if(done()){Console.WriteLine("PASS "+description+" ("+Count()+")");return;}
        using var tick=new CancellationTokenSource(16);
        Dispatcher.UIThread.MainLoop(tick.Token);
    }
    throw new InvalidOperationException(description+" "+Count()+" "+Details());
}
void Click(string name)
{
    var button=Find<Button>(name);
    if(!button.IsEffectivelyVisible||!button.IsEffectivelyEnabled)throw new InvalidOperationException("Inactive "+name);
    button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    Flush();
}
void Search(string term,string expected)
{
    Find<TextBox>("UafSearch").Text=term;
    using var settle=new CancellationTokenSource(150);
    Dispatcher.UIThread.MainLoop(settle.Token);
    Wait("Search "+term,()=>Maybe<Button>("UafResult"+expected)!=null);
}
void Render(string name)
{
    using var frame=window.CaptureRenderedFrame();
    Flush();
    using var actual=window.CaptureRenderedFrame()??throw new InvalidOperationException("No frame");
    actual.Save(Path.Combine(output,name+".png"));
}
window.Show();
foreach(var (group,file) in groups)
{
    var data=(JArray)JObject.Parse(File.ReadAllText(Path.Combine(dest,file+".json")))["entries"]!;
    if(group!="Trainee")Click("Uaf"+group);
    Wait(group+" page cap",()=>Count().Contains(data.Count.ToString("N0")+" 条")&&Find<StackPanel>("UafResults").Children.Count==12);
    Click("UafNext");
    Wait(group+" page two",()=>Find<TextBlock>("UafPage").Text?.StartsWith("2 /")==true);
    Click("UafPrevious");
    var toggle=Find<CheckBox>("UafNew");
    toggle.IsChecked=true;
    Wait(group+" only additions",()=>Count().Contains(data.Count(r=>(bool?)r["added"]==true).ToString("N0")+" 条"));
    toggle.IsChecked=false;Flush();
    if(group=="Trainee")
    {
        Search("星光躍動","100601");
        Wait("outfit + aptitude and linked skills",()=>Details().Contains("短 E")&&Details().Contains("固有技能"));
        Render("uaf-roster");
    }
    if(group=="Support")
    {
        Search("森林宝袋","30203");
        Wait("card type, aliases and training skills",()=>Details().Contains("SSR")&&Details().Contains("训练提示"));
        Render("uaf-support");
    }
    if(group=="Skill")
    {
        Search("200011","200011");
        Wait("name, cost and related group",()=>Details().Contains("顺时针")&&Details().Contains("110 Pt")&&Details().Contains("同组技能"));
        Render("uaf-skills");
    }
}
Search("UAF","400007300");
Wait("UAF scenario search",()=>Count().Contains("67 条"));
Render("uaf-events");
Search("400007300","400007300");
Wait("event option and effect",()=>Count().EndsWith("　1 条")&&Details().Contains("テニス")&&Details().Contains("体力 +15"));
Search("小栗帽 所以","501006113");
Wait("character-only owner",()=>Details().Contains("小栗帽"));
Search("星光躍動 所以","501006113");
Search("森林宝袋 新月","830203001");
Click("UafResult830203001");
Wait("support-only alias and association",()=>Details().Contains("叢林口袋"));
Click("UafLinkSupport30203");
Wait("open exact associated support",()=>Details().Contains("#30203"));
Click("UafLinkEvent30203");
Wait("return to associated events",()=>Maybe<Button>("UafResult830203001")!=null);
Search("820021001","820021001");
Wait("card-dependent alternatives",()=>Details().Contains("按卡分别列出")&&Maybe<Button>("UafLinkSupport10022")!=null&&Maybe<Button>("UafLinkSupport20021")!=null);
Application.Current.RequestedThemeVariant=ThemeVariant.Dark;
window.RequestedThemeVariant=ThemeVariant.Dark;Flush();
using(var settle=new CancellationTokenSource(350))Dispatcher.UIThread.MainLoop(settle.Token);
Render("uaf-event-variants-dark");
window.Width=535;window.Height=670;Flush();
Search("水仙百合之梦","830206001");
Render("uaf-narrow-list");
Click("UafResult830206001");
Wait("narrow detail",()=>Find<Button>("UafBack").IsEffectivelyVisible&&Details().Contains("法國萬歲"));
Render("uaf-narrow-detail");
Click("UafBack");
Wait("back to narrow results",()=>Find<StackPanel>("UafResults").IsEffectivelyVisible);
Find<ComboBox>("UafSource").SelectedIndex=2;
Wait("traditional Chinese filter",()=>Count().Contains("3 条"));
Find<TextBox>("UafSearch").Text="没有符合结果";
Wait("empty matches",()=>Count().Contains("0 条")&&!Find<Button>("UafNext").IsEnabled);
window.Close();
