// Offline Avalonia controls with the actual scenario catalogs in an isolated output folder.
using System.Reflection;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Interactivity;
using Avalonia.LogicalTree;
using Avalonia.Media;
using Avalonia.Threading;
using Avalonia.VisualTree;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;
using UmaCutPanel;
using Editor = MFAAvalonia.Helper.UmaWorkflowRunConfigurationEditor;

const string Prefix="WorkflowConfig_default_career_";
const string Data="pacer/backend/data/cn_uaf_end/";
var output=Path.GetFullPath(args.FirstOrDefault()??".build/uaf-evolution");
var root=Path.Combine(output,"preview-"+Guid.NewGuid().ToString("N"));
var inventory=Path.Combine(root,"fake-inventory");
Directory.CreateDirectory(inventory);
foreach (var path in new[] {"interface.json","backend/runs/support-card-library/catalog.json",
    "backend/core/autonomous_training/plant_roster.json","pacer/backend/data/skills/cn_larc_end/cn_skill_planner_catalog.json",
    Data+"roster.json",Data+"supports.json",Data+"evolution.json"})
{
    var target=Path.Combine(root,path);
    Directory.CreateDirectory(Path.GetDirectoryName(target)!);
    File.Copy(path,target);
}
AppContext.SetData("APP_CONTEXT_BASE_DIRECTORY",root+Path.DirectorySeparatorChar);
AppContext.SetData("MaaUma.DeckInventoryRoot",inventory);
AppBuilder.Configure<Application>().UseSkia().UseHeadless(new AvaloniaHeadlessPlatformOptions{UseHeadlessDrawing=false})
    .SetupWithoutStarting();
Application.Current!.Styles.Add(new Avalonia.Themes.Fluent.FluentTheme());
Application.Current.Styles.Add(new SukiUI.SukiTheme{ThemeColor=SukiUI.Enums.SukiColor.Blue});

static void Check(bool ok, string message)
{
    if (!ok)throw new InvalidOperationException(message);
    Console.WriteLine("PASS "+message);
}
static T Find<T>(Control root,string name) where T:Control => root.GetLogicalDescendants().OfType<T>().Single(c=>c.Name==name);
static void Click(Button button)=>button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
static string Labels(Control root)=>string.Join(" ",root.GetLogicalDescendants().OfType<TextBlock>().Select(t=>t.Text));
static void Layout(Window window)
{
    for(int i=0;i<3;i++){Dispatcher.UIThread.RunJobs(); window.UpdateLayout();}
}
static Window Modal(object owner,string field)=>(Window)owner.GetType()
    .GetField(field,BindingFlags.NonPublic|BindingFlags.Instance)!.GetValue(owner)!;
void Capture(Window window,string name)
{
    Layout(window);
    // The card thumbnails load on Loaded, after the first layout pass.
    Avalonia.Headless.AvaloniaHeadlessPlatform.ForceRenderTimerTick(2);
    Layout(window);
    using var frame=window.CaptureRenderedFrame()??throw new Exception(name);
    frame.Save(Path.Combine(output,name+".png"));
}

var oldTrainees=UmaTraineePicker.Load(root).Where(c=>!c.Manual).ToArray();
var oldCards=UmaSupportPicker.Load(root).Where(c=>c.CardId!=0).ToArray();
var trainees=UmaTraineePicker.LoadUafPreview(root);
var cards=UmaSupportPicker.LoadUafPreview(root);
var deckCards=UmaSupportDeckInputEditor.FromChoices(cards);
Check(oldTrainees.Length==157 && oldCards.Length==413,"legacy 157 outfits / 413 cards");
Check(trainees.Count==172 && trainees.Count(c=>c.PendingCn)==15 && trainees.All(t=>t.Aptitude?.Length==10 && t.StatBonus?.Count==5),
    "UAF 172 outfits with aptitudes and growth, 15 provisional");
Check(deckCards.Count==387 && deckCards.All(c=>c.Type!=null) && deckCards.Count(c=>c.Title!.Contains("待国服核实"))==33,
    "UAF 387 typed cards, 33 provisional");
Check(trainees.Single(c=>c.CardId=="106301") is {CharacterName:"生野狄杜斯", PendingCn:true}
    && deckCards.Single(c=>c.CardId=="10104") is {Name:"都留岐凉花", Title:"待国服核实 · 制作人"},
    "simplified-Chinese candidates retain their names and pending status");
Check(!deckCards.Any(c=>!string.IsNullOrEmpty(c.ArtPath)) && trainees.All(c=>c.IconPath==""),
    "missing assets do not substitute another ID");
Check(trainees.Single(c=>c.CardId=="103203").SearchText.Contains("愛麗速子") &&
    deckCards.Single(c=>c.CardId=="10105").SearchText.Contains("高尚駿逸"), "traditional names searchable");
Check(!oldCards.Any(c=>c.CardId==10105) && !oldTrainees.Any(c=>c.CardId=="103203"), "preview IDs not added to standard picker");

// Optionally exercise the local preview's artwork in the same isolated editor.
if (args.Length == 2)
{
    var images = args[1];
    foreach(var path in new[]{"resource/portraits", "resource/uaf-reference/portrait",
        "resource/uaf-reference/support", "backend/runs/support-card-library/art"})
    {
        var target = Directory.CreateDirectory(Path.Combine(root,path));
        foreach(var source in Directory.EnumerateFiles(Path.Combine(images,path), "*.png"))
            File.Copy(source,Path.Combine(target.FullName,Path.GetFileName(source)));
    }
    var icons = UmaTraineePicker.LoadUafPreview(root).Select(x=>x.IconPath)
        .Concat(UmaSupportPicker.LoadUafPreview(root).Where(x=>x.CardId!=0).Select(x=>x.IconPath)).ToArray();
    Check(icons.Length == 559 && icons.All(File.Exists) && icons.Distinct().Count() == 559,
        "all preview cards and outfits have separate art");
    Check(Path.GetFileName(UmaTraineePicker.LoadUafPreview(root).Single(x=>x.CardId=="103203").IconPath)=="103203.png",
        "art uses trainee ID even for a different costume ID");
}

JObject Document(string scenario,string card)
{
    var build=UmaWorkflowLibraryModel.CreateBlankBuild("probe",null);
    build["scenario_id"]=scenario;
    var doc=UmaWorkflowLibraryModel.CompileV2(build,"direct_career");
    var opt=(JObject)doc.SelectToken("policies.default.career_options")!;
    opt["setup"]=new JObject {["character_id"]=card,["character_name"]="小栗帽",["support_deck"]=3};
    return doc;
}
void Exercise(bool withInventory)
{
    var doc=Document("uaf","100601");
    var editor=new Editor(doc,value=>doc=value,section:"deck");
    var window=new Window {Width=1120,Height=870,FontFamily=new FontFamily("Microsoft YaHei UI"),
        Content=new Border {Padding=new Thickness(12),Child=editor}};
    PacerPolishTheme.Install(window);
    window.Show();
    Layout(window);
    Click(Find<Button>(editor,Prefix+"ChooseTrainee"));
    Layout(window);
    var dialog=Modal(editor,"traineeDialog");
    Layout(dialog);
    var owned=Find<CheckBox>(dialog,Prefix+"OwnedOnly");
    var results=Find<ListBox>(dialog,Prefix+"TraineeChoices");
    string[] Ids()=>results.Items.OfType<UmaTraineeChoice[]>().SelectMany(x=>x).Select(c=>c.CardId).ToArray();
    if(withInventory)
    {
        Check(owned.IsChecked==true && Ids().SequenceEqual(["100601"]),"inventory only shows listed UAF outfits");
        owned.IsChecked=false;
        Layout(dialog);
    }
    Check(Ids().Length==172 && owned.IsVisible==withInventory,"UAF picker scope");
    var search=Find<TextBox>(dialog,Prefix+"TraineeSearch");
    search.Text="愛麗速子";
    Layout(dialog);
    Check(Ids().Contains("103203"),"new outfit found by alias");
    Click(Find<Button>(dialog,Prefix+"TraineeFilter0Option2"));
    Layout(dialog);
    Check(!Ids().Contains("103203"),"new outfit grade G rejected for dirt A");
    Click(Find<Button>(dialog,Prefix+"TraineeFilter0Option1"));
    Layout(dialog);
    var choice=dialog.GetVisualDescendants().OfType<Button>().Single(c=>c.Name==Prefix+"TraineePick103203");
    Check(Labels(choice).Contains("待国服") && Labels(choice).Contains("速 +14%"),"provisional status and growth visible");
    if(!withInventory) Capture(dialog,"uaf-trainees");
    Click(choice);
    Layout(window);
    Check((string?)doc.SelectToken("policies.default.career_options.setup.character_id")=="103203"
        && Labels(editor).Contains("速度 +14%"),"stores trainee card ID, not costume ID");
    var deck=editor.GetLogicalDescendants().OfType<UmaSupportDeckInputEditor>().Single();
    var key=Prefix+"SupportProfileSlot0";
    Click(Find<Button>(editor,key+"Edit"));
    Layout(window);
    var cardsDialog=Modal(deck,"activeDialog");
    Layout(cardsDialog);
    var ownedCards=Find<CheckBox>(cardsDialog,key+"OwnedOnly");
    var count=Find<TextBlock>(cardsDialog,key+"Count");
    if(withInventory)
    {
        Check(ownedCards.IsChecked==true && count.Text=="1 张","owned support cards filtered within UAF");
        ownedCards.IsChecked=false;
        Layout(cardsDialog);
    }
    Check(count.Text=="387 张","UAF actual owned-slot catalog");
    Find<TextBox>(cardsDialog,key+"Search").Text="10105";
    Layout(cardsDialog);
    var card=cardsDialog.GetVisualDescendants().OfType<Button>().Single(c=>c.Name==key+"Choose10105");
    Check(Labels(card).Contains("待国服"),"R card has provisional title");
    if(args.Length == 2)
    {
        var image = card.GetVisualDescendants().OfType<Image>().First();
        Check(image.Source!=null && image.IsVisible,"R card image loaded by picker");
    }
    if(!withInventory) Capture(cardsDialog,"uaf-supports");
    Click(card);
    Layout(window);
    Check(editor.TryCommitPending() && (string?)doc.SelectToken("policies.default.career_options.support_profile.cards[0].card_id")=="10105",
        "support card selection persisted");
    var borrow=Find<ComboBox>(editor,Prefix+"borrow_card_id");
    Check(borrow.Items.OfType<UmaSupportChoice>().Count(x=>x.CardId>0)==387,"borrow preview matches owned catalog");
    borrow.SelectedItem=borrow.Items.OfType<UmaSupportChoice>().Single(c=>c.CardId==10106);
    Layout(window);
    Check((int?)doc.SelectToken("policies.default.career_options.setup.borrow_card_id")==10106,"borrow linked by ID");
    if(!withInventory) Capture(window,"uaf-deck");
    window.Close();
}
Exercise(false);
File.WriteAllText(Path.Combine(inventory,"accounts.json"),"""{"active_account":"demo","accounts":{"demo":{"label":"demo"}}}""");
File.WriteAllText(Path.Combine(inventory,"uma_box.json"),"""{"accounts":{"demo":{"umas":[{"uma_id":"100601","stars":4,"awakening":5}]}}}""");
File.WriteAllText(Path.Combine(inventory,"support_card_box.json"),"""{"accounts":{"demo":{"cards":[{"card_id":"10001","level":30,"limit_breaks":1}]}}}""");
Exercise(true);

var raw=JObject.Parse(File.ReadAllText(Data+"evolution.json"));
var entries=raw["entries"]!.OfType<JObject>().ToArray();
var evo=new UmaArcSkillPolicyEditor();
evo.Load(null);
int targets=0;
foreach(var c in trainees)
{
    evo.SetEvolutionCharacter(c.CardId,"uaf");
    var rows=Find<StackPanel>(evo,"ArcEvolutionChoices");
    targets+=rows.GetLogicalDescendants().OfType<ComboBox>().Sum(c=>c.Items.Count-2);
    foreach(var r in entries.Where(r=>(string?)r["card_id"]==c.CardId && (bool?)r["cn_verified"]==false))
        if(!Find<TextBlock>(evo,"ArcEvolutionReference").Text!.Contains((string)r["name"]!))throw new Exception("missing "+r["skill_id"]);
}
Check(entries.Length==375 && targets==334 && entries.Count(r=>(bool?)r["cn_verified"]==false)==41,
    "375 outfit evolution entries / 334 selectable / 41 references");
var scenario=Find<Expander>(evo,"ArcScenarioEvolution");
Check(scenario.IsVisible && scenario.Header is TextBlock title && title.Text!.Contains("7 项")
    && scenario.Content is TextBlock body && raw["scenario_entries"]!.Count()==7
    && raw["scenario_entries"]!.All(r=>body.Text!.Contains((string)r["name"]!)),
    "UAF seven read-only scenario evolutions");
scenario.IsExpanded=true;
var evoWindow = new Window {Width=800,Height=530,Content=new Border {Padding=new Thickness(15),
    Child=PacerPolishTheme.Card(evo,14)},FontFamily=new FontFamily("Microsoft YaHei UI")};
PacerPolishTheme.Install(evoWindow);
evo.SetEvolutionCharacter("103203","uaf");
evoWindow.Show();
Capture(evoWindow,"uaf-evolution");
evoWindow.Close();
evo.SetEvolutionCharacter("100601","larc");
Check(!Find<Expander>(evo,"ArcScenarioEvolution").IsVisible,"L'Arc scenario remains separate");
