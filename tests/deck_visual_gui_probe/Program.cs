// Offline only. Host supplies demo assets and, optionally, a synthetic inventory directory.
// No device, live user profile, toolbox service, parent-library request or saved workflow.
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
using UmaCutPanel;
using Editor = MFAAvalonia.Helper.UmaWorkflowRunConfigurationEditor;

const string Prefix = "WorkflowConfig_default_career_";
var folder = AppContext.BaseDirectory;
var emptyRoot = Path.Combine(folder, "empty-inventory");
var inventoryRoot = Environment.GetEnvironmentVariable("UMA_DECK_TEST_INVENTORY_ROOT");
AppContext.SetData("MaaUma.DeckInventoryRoot", inventoryRoot ?? emptyRoot);
if (File.Exists(Path.Combine(folder, "local_backend.json")))
    throw new InvalidOperationException("Run this probe in an isolated output directory.");

AppBuilder.Configure<Application>().UseSkia()
    .UseHeadless(new AvaloniaHeadlessPlatformOptions { UseHeadlessDrawing = false }).SetupWithoutStarting();
Application.Current!.Styles.Add(new Avalonia.Themes.Fluent.FluentTheme());

static void Check(bool passed, string text)
{
    if (!passed) throw new InvalidOperationException(text);
    Console.WriteLine("PASS " + text);
}

static JObject Horse(string id, string name, string outfit, string blue, int green) => new()
{
    ["character_name"] = name, ["variant_id"] = id, ["variant_name"] = outfit,
    ["factors"] = new JArray(
        new JObject { ["kind"]="blue", ["factor_key"]="blue:"+blue, ["stars"]=3 },
        new JObject { ["kind"]="red", ["factor_key"]="red:sprint", ["stars"]=2 },
        new JObject { ["kind"]="green", ["raw_name"]="固有", ["stars"]=green })
};
static JObject Setup(JObject doc) => (JObject)doc["policies"]!["default"]!["career_options"]!["setup"]!;
static JObject Options(JObject doc) => (JObject)doc["policies"]!["default"]!["career_options"]!;
static JObject Document()
{
    var left = Horse("101001","大树快车","狂野前线","speed",3);
    left["entry_id"]="sample-01"; left["source"]="own"; left["score"]=28914;
    left["parents"]=new JArray(Horse("100201","无声铃鹿","无声无瑕","speed",2),
        Horse("100401","丸善斯基","绯红方程式","speed",3));
    var right = Horse("104101","樱花进王","樱花，前进！","power",2);
    right["entry_id"]="sample-02"; right["source"]="own"; right["score"]=29218;
    right["parents"]=new JArray(Horse("101801","气槽","女帝之路","power",3),
        Horse("100601","小栗帽","星光跃动","power",3));
    var build = UmaWorkflowLibraryModel.CreateBlankBuild("示例配卡",null);
    var doc = UmaWorkflowLibraryModel.CompileV2(build,"ace_career_cycle");
    var setup=Setup(doc);
    setup["character_id"]="104602"; setup["character_name"]="醒目飞鹰"; setup["support_deck"]=7;
    setup["borrow_card_id"]=30172; setup["borrow_min_level"]=50; setup["borrow_min_break"]=4;
    setup["parent_selection"]=new JObject { ["left"]=left, ["right"]=right };
    string[] ids=["30178","30161","30153","30130","30160"];
    string[] types=["speed","speed","guts","guts","friend"];
    Options(doc)["support_profile"]=new JObject {
        ["schema_version"]=UmaSupportDeckInputEditor.ProfileSchema,
        ["source"]=new JObject { ["kind"]="user_declared" },
        ["cards"]=new JArray(ids.Select((id,index)=>{
            var card=new JObject{["slot"]=index,["card_id"]=id,["type"]=types[index]};
            if(index!=3) {card["level"]=50;card["limit_breaks"]=4;}
            return card;
        }))
    };
    return doc;
}

static T Find<T>(Control root, string suffix) where T:Control =>
    root.GetLogicalDescendants().OfType<T>().Single(x=>x.Name==Prefix+suffix);
static void Click(Control root, string suffix) =>
    Find<Button>(root,suffix).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
static string Labels(Control root) =>
    string.Join(" ",root.GetLogicalDescendants().OfType<TextBlock>().Select(x=>x.Text));
static string Tile(Control root,int slot) => Labels(Find<Button>(root,$"SupportProfileSlot{slot}Edit"));
static void Layout(Window win)
{
    Dispatcher.UIThread.RunJobs();
    win.UpdateLayout();
    Dispatcher.UIThread.RunJobs();
    win.UpdateLayout();
}

static void SetStub(Editor editor,JObject doc)
{
    var field=typeof(Editor).GetField("readParentData",System.Reflection.BindingFlags.NonPublic|System.Reflection.BindingFlags.Instance)!;
    field.SetValue(editor,(Func<JObject,Task<JObject>>)(request=>{
        var matched=Setup(doc)["parent_selection"]!.Children<JProperty>().Select(p=>(JObject)p.Value)
            .First(row=>row["entry_id"]!.ToString()==request["entry_id"]!.ToString());
        return Task.FromResult(new JObject {
            ["account_id"]=request["expected_account_id"]!.DeepClone(),
            ["entry"]=matched.DeepClone(), ["portraits"]=new JObject()
        });
    }));
}

void Exercise(bool withInventory)
{
    var doc=Document();
    var original=doc.DeepClone();
    JObject? draft=null;
    int writes=0;
    var editor=new Editor(doc,value=>{draft=value;writes++;},section:"deck");
    SetStub(editor,doc);
    var panel=new Border{Padding=new Thickness(12),Child=editor};
    var win=new Window{Width=1120,Height=1024,Content=panel,RequestedThemeVariant=ThemeVariant.Light};
    PacerPolishTheme.Install(win);
    PacerPolishTheme.Bind(panel,Border.BackgroundProperty,PacerPolishTheme.Bg);
    win.Show();
    var character=Find<Button>(editor,"character_id");
    var deck=Find<ComboBox>(editor,"support_deck");
    var borrow=Find<ComboBox>(editor,"borrow_card_id");
    var parents=Find<Border>(editor,"ParentSelection");
    var trainee=Find<Border>(editor,"TraineeCard");
    var tileGrid=Find<UniformGrid>(editor,"SupportProfileTiles");

    void Render(int width,ThemeVariant theme,string name)
    {
        win.Height=1200; // Allow the wrapped content to measure before sizing the capture.
        win.Width=width;
        win.RequestedThemeVariant=theme;
        Layout(win);
        win.Height=Math.Ceiling(editor.DesiredSize.Height)+24;
        Layout(win);
        Console.WriteLine($"{name} {win.Bounds} | trainee {trainee.Bounds} | parents {parents.Bounds}");
        Check(width>1000 ? trainee.Bounds.Right<=parents.Bounds.X+1 :
            trainee.Bounds.Bottom<=parents.Bounds.Y+1,"responsive cards fit "+name);
        Check(Find<Control>(editor,"ActualDeck").Bounds.Y>=parents.Bounds.Bottom-1 &&
            Find<Control>(editor,"ActualDeck").Bounds.Bottom<=editor.Bounds.Height+1,"deck visible "+name);
        Check(tileGrid.Columns==3 && tileGrid.Children.Count==6,"six compact slots "+name);
        if(!args.Contains("--render"))return;
        using var frame=win.CaptureRenderedFrame() ?? throw new InvalidOperationException("No rendered frame");
        // The headless compositor can deliver the old size for the first frame after resize.
        Layout(win);
        using var final=win.CaptureRenderedFrame()??throw new InvalidOperationException("No stable frame");
        final.Save(Path.Combine(folder,name+".png"));
    }

    if(withInventory)
    {
        Render(1120,ThemeVariant.Light,"deck-light");
        Render(1120,ThemeVariant.Dark,"deck-dark");
        Render(850,ThemeVariant.Light,"deck-narrow-light");
        Render(850,ThemeVariant.Dark,"deck-narrow-dark");
        win.RequestedThemeVariant=ThemeVariant.Light; win.Width=1120; Layout(win);
    }
    else Render(1120,ThemeVariant.Light,"deck-no-inventory");

    Check(trainee.GetLogicalDescendants().OfType<Image>().Any(i=>i.Source!=null),
        "visible trainee art");
    Check(parents.GetLogicalDescendants().OfType<Image>().Count(i=>i.Source!=null)==6,
        "two finished parents and four fixed ancestors");
    var totals=Labels(editor.GetLogicalDescendants().OfType<WrapPanel>().Single(x=>x.Name=="ParentCombinedFactors"));
    Check(totals.Contains("★12") && totals.Split("★9").Length==3,"two-branch totals");
    Check(tileGrid.GetLogicalDescendants().OfType<Image>().Count(i=>i.Source!=null)==6,"six visible card images");
    Check(Tile(editor,5).Contains("目白麦昆")&&Tile(editor,5).Contains("满破"),"borrow displays actual upper setting");
    Check(Labels(trainee).Contains("速度 +20%") && Labels(trainee).Contains("毅力 +10%"),"outfit growth");
    Window OpenChooser(string button="character_id")
    {
        Click(editor,button);Layout(win);
        var dialog=(Window)typeof(Editor).GetField("traineeDialog",System.Reflection.BindingFlags.Instance|
            System.Reflection.BindingFlags.NonPublic)!.GetValue(editor)!;
        Layout(dialog);
        return dialog;
    }
    static string[] Choices(Window dialog)=>Find<ListBox>(dialog,"TraineeChoices").Items.OfType<UmaTraineeChoice[]>()
        .SelectMany(row=>row).Select(c=>c.CardId).ToArray();
    static void ExitChooser(Window dialog)
    {
        dialog.RaiseEvent(new Avalonia.Input.KeyEventArgs{RoutedEvent=Avalonia.Input.InputElement.KeyDownEvent,Key=Avalonia.Input.Key.Escape});
        Dispatcher.UIThread.RunJobs();
    }
    void RenderChooser(Window dialog,string label)
    {
        if(!args.Contains("--render"))return;
        Layout(dialog);
        using var frame=dialog.CaptureRenderedFrame();
        Layout(dialog);
        using var final=dialog.CaptureRenderedFrame()??throw new InvalidOperationException("No chooser frame");
        final.Save(Path.Combine(folder,label+".png"));
    }
    var chooser=OpenChooser();
    var owned=Find<CheckBox>(chooser,"OwnedOnly");
    if(withInventory)
    {
        Check(owned.IsVisible && owned.IsChecked==true,"local inventory is the initial scope");
        Check(Choices(chooser).Length<157 && Choices(chooser).Contains("104602"),"owned filter retains owned outfit");
        owned.IsChecked=false;Layout(chooser);
        Check(Tile(editor,3).Contains("库存"),"missing level shown from inventory");
    }
    else
    {
        Check(!owned.IsVisible && !Tile(editor,3).Contains("库存") &&
            !Tile(editor,3).Contains("45"),"missing inventory still allows catalog and does not fake levels");
    }
    Check(Choices(chooser).Length==157 && Choices(chooser)[0]=="104602","all 157 outfits available with current first");
    Check(!chooser.GetLogicalDescendants().Any(c=>c is Button b&&b.Name==Prefix+"TraineeCurrent"),"no current-role shortcut in a cycle");
    if(withInventory)
    {
        RenderChooser(chooser,"trainee-all");
        Check(chooser.GetVisualDescendants().OfType<Image>().Any(i=>i.Source!=null),"chooser renders outfit portraits");
        var keyword=Find<TextBox>(chooser,"TraineeSearch");
        keyword.Text="小栗帽";Layout(chooser);
        Check(Choices(chooser).Order().SequenceEqual(new[]{"100601","100602"}),"both Oguri outfits visible");
        Click(chooser,"TraineeFilter0Option2");Layout(chooser);
        Check(Choices(chooser).Length==0,"dirt A excludes both");
        Find<ComboBox>(chooser,"TraineeFilter0Minimum").SelectedIndex=1;
        Click(chooser,"TraineeFilter1Option3");Click(chooser,"TraineeFilter2Option2");Layout(chooser);
        Check(Choices(chooser).Length==2,"dirt B middle A pace A intersects across groups");
        var comparisons=chooser.GetVisualDescendants().OfType<Button>()
            .Where(b=>b.Name?.StartsWith(Prefix+"TraineePick10060")==true).ToDictionary(b=>b.Name!,Labels);
        Check(comparisons[Prefix+"TraineePick100601"].Contains("力 +10%") &&
            comparisons[Prefix+"TraineePick100602"].Contains("耐 +15%"),"different growth visible before selection");
        RenderChooser(chooser,"trainee-oguri");
        keyword.Text="奇迹的白星";Layout(chooser);
        Check(Choices(chooser).SequenceEqual(new[]{"100602"}),"old outfit alias");
        keyword.Text="圣诞帽";Layout(chooser);
        Check(Choices(chooser).SequenceEqual(new[]{"100602"}),"short name targets correct edition");
        keyword.Text="100601";Layout(chooser);
        Check(Choices(chooser).SequenceEqual(new[]{"100601"}),"exact six-digit card id");
        Click(chooser,"TraineeFilter2Option1");Layout(chooser);
        Check(Choices(chooser).Length==0,"lead A excludes F");
        Click(chooser,"TraineeReset");Layout(chooser);
        Check(Choices(chooser).Length==157 && keyword.Text=="" && !Find<ComboBox>(chooser,"TraineeFilter0Minimum").IsEnabled,"reset clears all restrictions");
        chooser.Width=420;chooser.Height=595;chooser.RequestedThemeVariant=ThemeVariant.Dark;
        Layout(chooser);RenderChooser(chooser,"trainee-narrow-dark");
        Check(Find<ListBox>(chooser,"TraineeChoices").Items.OfType<UmaTraineeChoice[]>().First().Length==1,"narrow window reflows results");
    }
    ExitChooser(chooser);
    Layout(win);
    Check(!chooser.IsVisible && Labels(character).Contains("醒目飞鹰"),"cancelling leaves current identity unchanged");
    Check(writes==0 && !editor.ReadPolishPendingFields().Any() && editor.TryCommitPending() &&
        writes==0 && JToken.DeepEquals(original,doc),"layout and inventory reads never write");
    deck.SelectedIndex=4;
    Check((int?)Setup(draft!)["support_deck"]==4,"deck selection writes slot 4");
    borrow.SelectedItem=borrow.Items.OfType<UmaSupportChoice>().Single(c=>c.CardId==30114);
    Layout(win);
    Check((int?)Setup(draft!)["borrow_card_id"]==30114 && Tile(editor,5).Contains("第一红宝"),
        "switching borrow refreshes sixth tile");
    Click(editor,"Outfit104601"); Layout(win);
    Check((string?)Setup(draft!)["character_id"]=="104601" &&
        Labels(character).Contains("绝对☆LOVE"),"owned or unrecorded alternate outfit works");
    Check(Labels(trainee).Contains("速度 +20%") && Labels(trainee).Contains("力量 +10%"),"growth changes with outfit");
    Click(editor,"Outfit104602"); Layout(win);
    Check((string?)Setup(draft!)["character_id"]=="104602" && Labels(trainee).Contains("速度 +20%"),"restore original outfit");
    Check(JToken.DeepEquals(Options(draft!)["support_profile"],Options(doc)["support_profile"]) &&
        JToken.DeepEquals(Setup(draft!)["parent_selection"],Setup(doc)["parent_selection"]) &&
        JToken.DeepEquals(original,doc),"no inventory, borrowed-card or parent leakage into declarations");
    if(withInventory&&string.IsNullOrEmpty(inventoryRoot))
    {
        const System.Reflection.BindingFlags flags=System.Reflection.BindingFlags.Instance|System.Reflection.BindingFlags.NonPublic;
        var profileType=typeof(Editor).Assembly.GetType("MFAAvalonia.Helper.UmaPacerProfileButton")!;
        var root=Path.Combine(folder,"sample-inventory");
        int switches=0;
        JObject AccountReply(string id) => new JObject { ["active_account"]=id,
            ["accounts"]=JArray.Parse("""[{"id":"demo","label":"示例账号","parent_count":97,"uma_count":2,"support_count":1},{"id":"other","label":"备用资料","parent_count":0,"uma_count":0,"support_count":0}]""") };
        Task<JObject> Hub(JObject request)
        {
            if(request.Value<string>("action")=="accounts.switch")
            {
                var target=request.Value<string>("account_id")!;
                var file=Path.Combine(root,"accounts.json");
                var stored=JObject.Parse(File.ReadAllText(file)); stored["active_account"]=target;
                File.WriteAllText(file,stored.ToString()); switches++;
            }
            return Task.FromResult(AccountReply(JObject.Parse(File.ReadAllText(Path.Combine(root,"accounts.json"))).Value<string>("active_account")!));
        }
        var switcher=(Button)Activator.CreateInstance(profileType,flags,null,new object[]{(Func<JObject,Task<JObject>>)Hub},null)!;
        var host=new Window{Width=385,Height=136,Content=switcher};
        PacerPolishTheme.Install(host);
        host.Show();Layout(host);
        var select=profileType.GetMethod("SwitchAsync",flags)!;
        var load=profileType.GetMethod("LoadListAsync",flags)!;
        ((Task)load.Invoke(switcher,null)!).GetAwaiter().GetResult();
        Check(Labels(switcher).Contains("示例账号") && switches==0,"opening account picker does not switch");
        var beforeSwitch=writes;
        ((Task)select.Invoke(switcher,["other"])!).GetAwaiter().GetResult();
        Layout(win);
        var otherList=OpenChooser();
        Check(Labels(switcher).Contains("备用资料") && !Tile(editor,3).Contains("库存") && !Find<CheckBox>(otherList,"OwnedOnly").IsVisible && Choices(otherList).Length==157,
            "switching local profile clears stale uma and support hints");
        ExitChooser(otherList);
        ((Task)select.Invoke(switcher,["demo"])!).GetAwaiter().GetResult();
        Layout(win);
        var restoredList=OpenChooser();
        Check(switches==2 && Find<CheckBox>(restoredList,"OwnedOnly").IsVisible && Tile(editor,3).Contains("库存") && writes==beforeSwitch &&
              (int?)Setup(draft!)["support_deck"]==4,"switching back restores local inventory without touching draft");
        ExitChooser(restoredList);
        host.Close();
        var beforePopup=writes;
        var popup=OpenChooser("ChooseTrainee");
        Find<CheckBox>(popup,"OwnedOnly").IsChecked=false;
        Find<TextBox>(popup,"TraineeSearch").Text="小栗帽 100602";Layout(popup);
        var choose=popup.GetVisualDescendants().OfType<Button>().Single(x=>x.Name==Prefix+"TraineePick100602");
        choose.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));Layout(win);
        Check(!popup.IsVisible && writes==beforePopup+1 && (string?)Setup(draft!)["character_id"]=="100602"
            && (string?)Setup(draft!)["character_name"]=="小栗帽" && Labels(trainee).Contains("耐力 +15%")
            && Labels(character).Contains("奇迹的胜利之星"),"one click commits the card id and outfit growth");
        var equipment=typeof(UmaWorkflowLibraryView).GetMethod("EquipmentText",
            System.Reflection.BindingFlags.Static|System.Reflection.BindingFlags.NonPublic)!;
        string Summary()=> (string)equipment.Invoke(null,[Setup(draft!),null])!;
        Check(Summary().Contains("小栗帽（奇迹的胜利之星）"),"summary distinguishes holiday outfit");
        Check(Labels(trainee).Contains("短距离 E→A"),"changing trainee recalculates from the same twelve short stars");
        Click(editor,"Outfit100601");Layout(win);
        Check(Summary().Contains("小栗帽（星光跃动）"),"summary switches back with outfit chip");
        Check((string?)Setup(draft!)["character_id"]=="100601" && Labels(trainee).Contains("力量 +10%")
            && Labels(character).Contains("星光跃动"),"alternate chip keeps Oguri identity and changes outfit");

        var input=Find<UmaSupportDeckInputEditor>(editor,"SupportProfile");
        Click(editor,"SupportProfileSlot5Edit");
        Layout(win);
        var modal=(Window)input.GetType().GetField("activeDialog",flags)!.GetValue(input)!;
        Layout(modal);
        var search=modal.GetVisualDescendants().OfType<TextBox>().Single(x=>x.Name==Prefix+"SupportProfileSlot5Search");
        search.Text="30172";Layout(modal);
        var tile=modal.GetVisualDescendants().OfType<Button>().Single(x=>x.Name==Prefix+"SupportProfileSlot5Choose30172");
        tile.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));Layout(win);
        Check((int?)Setup(draft!)["borrow_card_id"]==30172 && Tile(editor,5).Contains("目白麦昆"),"dialog selection refreshes separate borrow setting");
        borrow.SelectedItem=borrow.Items.OfType<UmaSupportChoice>().Single(c=>c.CardId==30114);Layout(win);
        Check(editor.TryCommitPending() && (int?)Setup(draft!)["borrow_card_id"]==30114 &&
           ((JArray)Options(draft!)["support_profile"]!["cards"]!).OfType<JObject>().Single(x=>(int?)x["slot"]==5).Value<string>("card_id")=="30114",
           "separate borrow setting keeps explicit slot in sync");
    }
    win.Close();
}

void ExerciseOpening()
{
    var doc=Document();
    var setup=Setup(doc);
    setup["character_id"]="100901";
    setup["character_name"]="大和赤骥";
    var branches=(JObject)setup["parent_selection"]!;
    static void Red(JToken? node,string key,int? stars)
    {
        var red=(JObject)node!["factors"]![1]!;
        red["factor_key"]="red:"+key;
        red["stars"]=stars;
    }
    var left=branches["left"]!;
    var right=branches["right"]!;
    Red(left,"泥地",3);Red(left["parents"]![0],"dirt",2);Red(left["parents"]![1],"turf",2);
    Red(right,"草地",2);Red(right["parents"]![0],"dirt",2);Red(right["parents"]![1],"泥地",2);
    var pristine=doc.DeepClone();
    int writes=0;
    JObject? draft=null;
    var editor=new Editor(doc,value=>{draft=value;writes++;},section:"deck");
    SetStub(editor,doc);
    var win=new Window{Width=1328,Height=705,Content=new Border{Padding=new Thickness(12),Child=editor}};
    PacerPolishTheme.Install(win);
    PacerPolishTheme.Bind((Border)win.Content!,Border.BackgroundProperty,PacerPolishTheme.Bg);
    win.RequestedThemeVariant=ThemeVariant.Light;
    win.Show();Layout(win);
    StackPanel Field(int i)=>editor.GetLogicalDescendants().OfType<StackPanel>().Single(x=>x.Name=="OpeningAptitude"+i);
    string Grade(int i)=>Field(i).Children.OfType<Border>().SelectMany(b=>b.GetLogicalDescendants().OfType<TextBlock>()).Single().Text!;
    string Summary()=>editor.GetLogicalDescendants().OfType<TextBlock>().SingleOrDefault(x=>x.Name=="OpeningAptitudeSummary")?.Text??"";
    void RenderOpening(string key)
    {
        if(!args.Contains("--render"))return;
        Layout(win);
        using var frame=win.CaptureRenderedFrame();
        Layout(win);
        using var final=win.CaptureRenderedFrame()??throw new Exception("No frame");
        final.Save(Path.Combine(folder,key+".png"));
    }
    Check(Grade(1)=="D↑" && Summary().Contains("泥地 G→D"),"nine dirt stars from parents and grandparents raise G to D");
    Check(Grade(0)=="A" && !Summary().Contains("草地"),"four turf stars never raise A to S");
    Check(writes==0&&JToken.DeepEquals(doc,pristine),"opening estimate never writes the scheme");
    RenderOpening("opening-dirt");
    win.RequestedThemeVariant=ThemeVariant.Dark;
    RenderOpening("opening-dirt-dark");
    Click(editor,"ClearParent_right");Layout(win);
    Check(Grade(1)=="E↑"&&Summary().Contains("G→E"),"clearing the right parent immediately leaves five stars");
    Click(editor,"ClearParent_left");Layout(win);
    Check(Grade(1)=="G"&&Summary()==""&&Setup(draft!)["parent_selection"]==null,"clearing both restores original grades");
    Check(Setup(draft!)["character_id"]!.ToString()=="100901" && JToken.DeepEquals(doc,pristine),"changing parents leaves outfit id untouched");
    win.Close();
}

var configured = inventoryRoot;
if (string.IsNullOrWhiteSpace(configured))
{
    configured=Path.Combine(folder,"sample-inventory");
    Directory.CreateDirectory(configured);
    File.WriteAllText(Path.Combine(configured,"accounts.json"),
        """{"active_account":"demo","accounts":{"demo":{"label":"示例账号"},"other":{"label":"备用资料"}}}""");
    File.WriteAllText(Path.Combine(configured,"uma_box.json"),
        """{"accounts":{"demo":{"umas":[{"uma_id":"104602","stars":4,"awakening":5},{"uma_id":"104601","stars":5,"awakening":5}]}}}""");
    File.WriteAllText(Path.Combine(configured,"support_card_box.json"),
        """{"accounts":{"demo":{"cards":[{"card_id":"30130","level":45,"limit_breaks":3}]}}}""");
}
AppContext.SetData("MaaUma.DeckInventoryRoot",configured);
Exercise(true);
AppContext.SetData("MaaUma.DeckInventoryRoot",emptyRoot);
Exercise(false);
ExerciseOpening();
