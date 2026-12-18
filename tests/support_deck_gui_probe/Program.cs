// In-memory profiles and local art only. No game, account access or IPC.
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Headless;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using Avalonia.VisualTree;
using Avalonia.Styling;
using Avalonia.Threading;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

static void Check(bool ok, string label)
{
    if (!ok) throw new InvalidOperationException(label);
    Console.WriteLine("PASS " + label);
}

AppBuilder.Configure<Application>().UseSkia()
    .UseHeadless(new AvaloniaHeadlessPlatformOptions { UseHeadlessDrawing=false }).SetupWithoutStarting();
Application.Current!.Styles.Add(new Avalonia.Themes.Fluent.FluentTheme());
var labels=new[]{
    "SSR · 速度 · 鸣声雷动 · 血脉初现", "SSR · 速度 · 神鹰 · 志向远大，展翅高飞",
    "SSR · 毅力 · 黄金城 · 暖月", "SSR · 毅力 · 喜嘉奇迹 · To you",
    "SSR · 友人 · 佐岳鸣 · 黎明将至", "SSR · 智力 · 目白麦昆 · 打飞出去吧——？！",
    "SSR · 力量 · 第一红宝 · 啊，华丽一族"
};
int[] ids=[30178,30161,30153,30130,30160,30172,30114];
var source=args.FirstOrDefault(a=>!a.StartsWith("--",StringComparison.Ordinal));
var choices=UmaSupportDeckInputEditor.FromChoices(
    source!=null ? UmaSupportPicker.Load(source) :
    labels.Select((s,i)=>new UmaSupportChoice(ids[i],s,"","",s)));
var profile=new JObject
{
    ["schema_version"]=UmaSupportDeckInputEditor.ProfileSchema,
    ["source"]=new JObject { ["kind"]="user_declared" },
    ["other"]=true,
    ["cards"]=new JArray(ids.Take(5).Select((id,i)=>new JObject{
        ["slot"]=i,["card_id"]=id.ToString(),["type"]=choices.Single(c=>c.CardId==id.ToString()).Type,
        ["level"]=i==3?null:50,["limit_breaks"]=i==3?null:4,["preserve"]="old"
    }))
};
JToken? saved=null;
int dirty=0;
var editor=new UmaSupportDeckInputEditor(profile,value=>saved=value,choices);
editor.PendingChanged+=()=>dirty++;
editor.HeaderSlot.Content=new Button{Content="卡组 7"};
var window=new Window { Width=1050,Height=650,Content=new StackPanel { Children={editor} } };
window.Show();
T Control<T>(string key) where T:Control => editor.GetLogicalDescendants().OfType<T>()
    .Single(c=>c.Name=="SupportDeck"+key);
void Click(string key)=>Control<Button>(key).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
string Tile(int i)=>string.Join(" ",Control<Button>($"Slot{i}Edit").GetLogicalDescendants().OfType<TextBlock>().Select(t=>t.Text));
void Layout(string name)
{
    Dispatcher.UIThread.RunJobs();
    window.UpdateLayout();
    if(!args.Contains("--render"))return;
    using var frame=window.CaptureRenderedFrame()??throw new Exception("Missing frame");
    frame.Save(Path.Combine(AppContext.BaseDirectory,name+".png"));
}
editor.SetOwnedInventory(new Dictionary<string,(int,int)>{{ids[3].ToString(),(45,3)},{ids[0].ToString(),(32,0)}});
editor.SetBorrowedCard(30172,50,4);
Layout("wide");
Console.WriteLine($"Editor {editor.Bounds}");
Check(Control<UniformGrid>("Tiles").Columns==3 && editor.Bounds.Height<=340,"three columns fit the compact deck");
Check(Tile(3).Contains("45") && Tile(3).Contains("库存") && Tile(0).Contains("50"),"inventory fallback only on missing fields");
Check(Tile(5).Contains("目白麦昆") && Tile(5).Contains("满破"),"borrow setting supplies sixth tile");
Check(dirty==0 && editor.TryCommitPending() && saved==null && JToken.DeepEquals(profile,editor.Read()),"presentation never writes configuration");
editor.SetOwnedInventory(new Dictionary<string,(int,int)>());
editor.SetBorrowedCard(0);
Check(!Tile(3).Contains("45") && !Tile(5).Contains("目白麦昆"),"inventory and borrow refresh clear old hints");
window.RequestedThemeVariant=ThemeVariant.Dark;
window.Width=675;
Layout("medium");
Check(Control<UniformGrid>("Tiles").Columns==2,"two columns at narrow width");
var dialogField=typeof(UmaSupportDeckInputEditor).GetField("activeDialog",System.Reflection.BindingFlags.NonPublic|System.Reflection.BindingFlags.Instance)!;
Window Dialog(int i)
{
    Click("Slot"+i+"Edit");
    Layout("edit");
    var dialog=(Window?)dialogField.GetValue(editor)??throw new InvalidOperationException("Missing modal");
    dialog.Width=850;dialog.Height=650;
    LayoutDialog(dialog);
    Check(!Control<Grid>("Slot"+i+"Editor").IsVisible,"slot "+i+" opens a dialog without expanding the deck");
    return dialog;
}
void LayoutDialog(Window modal,string? key=null)
{
    Dispatcher.UIThread.RunJobs();modal.UpdateLayout();Dispatcher.UIThread.RunJobs();modal.UpdateLayout();
    using var frame=modal.CaptureRenderedFrame()??throw new Exception("No modal");
    Dispatcher.UIThread.RunJobs();
    modal.UpdateLayout();
    if(key!=null&&args.Contains("--render"))
    {
        using var settled=modal.CaptureRenderedFrame()??throw new Exception("No settled modal");
        settled.Save(Path.Combine(AppContext.BaseDirectory,key+".png"));
    }
}
T Modal<T>(Window modal,int i,string suffix) where T:Control =>
    modal.GetVisualDescendants().OfType<T>().Single(c=>c.Name=="SupportDeckSlot"+i+suffix);
void ModalClick(Window modal,int i,string suffix)
{
    var button=Modal<Button>(modal,i,suffix);
    if(!button.IsEnabled)throw new Exception("disabled "+suffix);
    button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    Dispatcher.UIThread.RunJobs();
}
int selected=-1, selectedTimes=0;
editor.BorrowCardChosen+=n=>{selected=n;selectedTimes++;};
var modal=Dialog(5);
LayoutDialog(modal,"picker");
Check(modal.ActualThemeVariant==ThemeVariant.Dark,"dialog follows dark theme");
modal.Width=420;
LayoutDialog(modal,"narrow");
Check(Modal<ListBox>(modal,5,"Choices").Items.OfType<UmaSupportDeckCardChoice[]>().First().Length==2,"two columns at 420");
if(source!=null)Check(Modal<ListBox>(modal,5,"Choices").GetVisualDescendants().OfType<Image>().Any(i=>i.Source!=null),"narrow dialog decodes visible art");
modal.Width=850;
modal.RequestedThemeVariant=ThemeVariant.Light;
LayoutDialog(modal,"picker-light");
Check(Modal<ListBox>(modal,5,"Choices").GetVisualDescendants().OfType<Button>().Count()<=30,"only visible candidate rows realized");
Modal<TextBox>(modal,5,"Search").Text="第一红宝 力量";
LayoutDialog(modal,"first-ruby");
Check(Modal<Button>(modal,5,"Choose30114").IsEnabled,"multi-token search finds card");
ModalClick(modal,5,"Choose30114");Layout("chosen");
Check(Tile(5).Contains("第一红宝") && saved==null && dirty>0 && selected==30114,"one click selects and reports loan");
editor.SetBorrowedCard(30172,50,4);
Check(Tile(5).Contains("不一致"),"different declared friend is visible");
editor.SyncBorrowedSelection(30172);
Check(Tile(5).Contains("目白麦昆") && !Tile(5).Contains("不一致") && selectedTimes==1,"upper loan sync does not loop");
modal=Dialog(5);
ModalClick(modal,5,"Clear");
Layout("clear");
Check(Tile(5).Contains("目白麦昆")&&selected==0,"clear leaves existing display hint until upper selection resets");
editor.SetBorrowedCard(0);
var priorDirty=dirty;
editor.SyncBorrowedSelection(30161);
Check(dirty==priorDirty,"sync without a declared friend is a no-op");
modal=Dialog(1);
ModalClick(modal,1,"Filter3");
LayoutDialog(modal);
var powerRows=Modal<ListBox>(modal,1,"Choices").Items.OfType<UmaSupportDeckCardChoice[]>().SelectMany(x=>x).ToList();
Check(powerRows.Any(c=>c.CardId=="30114") && powerRows.All(c=>c.Type=="power"),"type filter");
ModalClick(modal,1,"Cancel");
Layout("cancel");
Check(dirty==priorDirty && Tile(1).Contains("神鹰"),"cancel does not mutate the draft");
modal=Dialog(1);
Modal<ComboBox>(modal,1,"Rarity").SelectedIndex=2;
LayoutDialog(modal);
Check(Modal<ListBox>(modal,1,"Choices").Items.OfType<UmaSupportDeckCardChoice[]>().SelectMany(x=>x).All(x=>x.Rarity=="SR"),"exact SR filter");
modal.RaiseEvent(new Avalonia.Input.KeyEventArgs{RoutedEvent=Avalonia.Input.InputElement.KeyDownEvent,Key=Avalonia.Input.Key.Escape});
Layout("escape");
Check(!modal.IsVisible && dirty==priorDirty,"Escape preserves draft");
editor.SetOwnedInventory(new Dictionary<string,(int,int)>{{"30114",(30,0)},{"30161",(50,4)}});
window.RequestedThemeVariant=ThemeVariant.Light;
modal=Dialog(1);
LayoutDialog(modal,"owned");
Check(Modal<CheckBox>(modal,1,"OwnedOnly").IsChecked==true&&Modal<TextBlock>(modal,1,"Count").Text=="2 张","own inventory filter");
Modal<CheckBox>(modal,1,"OwnedOnly").IsChecked=false;
Modal<TextBox>(modal,1,"Search").Text="30114";
LayoutDialog(modal);
ModalClick(modal,1,"Choose30114");Layout("ruby");
Check(Tile(1).Contains("第一红宝")&&editor.DraftCardTypes().Contains("power"),"tile and type summary update");
modal=Dialog(1);
ModalClick(modal,1,"Advanced");
LayoutDialog(modal,"manual");
var level=Modal<TextBox>(modal,1,"ManualLevel");
level.Text="54";
ModalClick(modal,1,"ApplyManual");
Check(modal.IsVisible && saved==null,"invalid level stays editable");
level.Text="41";
ModalClick(modal,1,"ApplyManual");
Layout("applied");
Check(Tile(1).Contains("41"),"manual level");
Control<CheckBox>("ApplyOwned").IsChecked=true;
Check(editor.TryCommitPending() && (bool?)saved?["apply_owned_cards"]==true &&
    (int?)saved?["cards"]?[1]?["level"]==41 && (bool?)saved?["other"]==true &&
    (string?)saved?["cards"]?[0]?["preserve"]=="old" && saved?["cards"]?.Count()==5,
    "commit maintains unknown keys and excludes borrowed hint");
editor.Load(null);
editor.SetBorrowedCard(0);
Check(!Tile(0).Contains("Lv.") && !Tile(0).Contains("◆"),"empty slots have no simulated data");
window.Width=435;
Layout("empty");
Check(Control<UniformGrid>("Tiles").Columns==1,"one column on compact screens");
var legacy=(JObject)profile.DeepClone();
legacy["source"]!["kind"]="observed";
editor.Load(legacy);
Check(!Control<Button>("Slot0Edit").IsEnabled && Control<Button>("UseReference").IsVisible,"observations remain read-only");
Click("UseReference");
Check(Control<Button>("Slot0Edit").IsEnabled && JToken.DeepEquals(saved?["reference_snapshot"],legacy),"reference copy preserves prior observations");
foreach(int slot in new[]{0,2,3,4})
{
    modal=Dialog(slot);
    ModalClick(modal,slot,"Cancel");
    Layout("closed");
}
window.Close();
