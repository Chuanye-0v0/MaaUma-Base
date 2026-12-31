using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Platform.Storage;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaArcSkillPolicyEditor
{
    private readonly ComboBox terminalModePicker = new()
    {
        Name = "ArcTerminalMode",
        ItemsSource = new[] { "仅自动收尾", "按清单学习后收尾", "手动收尾" },
        SelectedIndex = 0,
        MinWidth = 220,
    };
    private readonly WrapPanel classicBudget = new();
    private readonly SharedSkillSelector classicList = new("classic_arc","使用此方案原有的首凯名单") {IsVisible=false};
    private readonly SharedSkillSelector seniorList = new("senior_arc","使用此方案原有清单") {IsVisible=false};
    private readonly SharedSkillSelector terminalList = new("terminal","使用此方案原有清单") {IsVisible=false};
    private const string TerminalImportHelp="选择一个 JSON 文件，直接用于当前方案的终局学技。";
    private readonly Button terminalImport=ActionBtn("ArcTerminalImportAndUse","导入并选用…");
    private readonly TextBlock terminalImportHint=Note(TerminalImportHelp);
    private readonly Grid terminalImportLine=new() {ColumnDefinitions=new("Auto,*"),ColumnSpacing=8,IsVisible=false};
    private string? terminalImportedId;
    private bool useShared;
    internal void BindShared(JObject options, Action emit)
    {
        useShared=true;
        // Saved legacy ladders still round-trip, but the shared library owns editing.
        legacyListTools.IsVisible=false;
        void Bind(SharedSkillSelector field)
        {
            field.Load(options[SharedSkillUse.Field]?[field.Stage] as JObject);
            field.Changed+=value=>{
                SharedSkillUse.Set(options,field.Stage,value);
                RefreshUiState();
                emit();
            };
        }
        Bind(classicList);
        Bind(seniorList);
        Bind(terminalList);
        RefreshUiState();
    }
    private static async Task<string?> ReadTerminalJson(Window owner)
    {
        var files=await owner.StorageProvider.OpenFilePickerAsync(new FilePickerOpenOptions {
            Title="导入一份终局技能清单",AllowMultiple=false,
            FileTypeFilter=[new FilePickerFileType("JSON 清单") { Patterns=["*.json"] }]
        });
        if(files.Count==0)return null;
        if(files.Count!=1)throw new InvalidDataException("请一次选择一个 JSON 文件。");
        await using var input=await files[0].OpenReadAsync();
        using var reader=new StreamReader(input,Encoding.UTF8);
        return await reader.ReadToEndAsync();
    }

    // Save a new library row, then bind only this editor's terminal draft.
    internal async Task ImportAndUseTerminalAsync(Func<Task<string?>> read, Func<string,Task<bool>> confirm)
    {
        if(!useShared || !terminalImport.IsEnabled || TopLevel.GetTopLevel(this) is not Window owner)return;
        var previous=terminalList.Selected;
        var mode=terminalModePicker.SelectedIndex;
        var spend=terminalSpendDown.IsChecked;
        bool Current()=>TopLevel.GetTopLevel(this)==owner && terminalModePicker.SelectedIndex==mode
            && terminalSpendDown.IsChecked==spend && JToken.DeepEquals(previous,terminalList.Selected);
        terminalImport.IsEnabled=false;
        try
        {
            var text=await read();
            if(text==null || !Current())return;
            var names=SharedSkillLibraryStore.Lists().OfType<JObject>().Select(item=>(string)item["name"]!);
            if(SharedSkillLibraryStore.LoadError is string error)throw new InvalidDataException(error);
            var rows=SharedSkillLibraryExchange.Import(JObject.Parse(text),names,out var report);
            if(rows.Count!=1)throw new InvalidDataException("文件包含多份清单，请在「管理技能清单」中导入后选择。");
            var row=rows[0];
            var first=row.SelectToken("tiers[0].skills")!.Count();
            if(!row["tiers"]!.Any(t=>t["skills"]!.HasValues))
                throw new InvalidDataException("清单中没有可用的技能。");
            var scope=LearnAtFinish && spend==true ? "保留原有的剩余 Pt 补学设置。" : "不补学清单外的技能。";
            if(!await confirm(report+"\n\n将在技能库新建清单，并将当前方案改为「按清单学习后收尾」。"
                +$"先选第 1 档（{first} 项），可另选截止档。"+scope+"\n保存方案后，新开局才会使用。") || !Current())return;
            SharedSkillLibraryStore.Write(null,row);
            terminalList.Apply((string)row["id"]!,1);
            if(terminalList.SelectedId!=(string?)row["id"] || terminalList.Selected==null)
                throw new InvalidDataException("清单已保存，请重新选择。");
            if(!LearnAtFinish)
            {
                // A hidden default must not opt a previously inactive stage into extra purchases.
                terminalSpendDown.IsChecked=false;
                terminalModePicker.SelectedIndex=1;
            }
            terminalImportedId=terminalList.SelectedId;
            RefreshTerminalImportHint();
        }
        catch(OperationCanceledException) { }
        catch(Exception ex) { terminalImportHint.Text="未选用。"+ex.Message; }
        finally { terminalImport.IsEnabled=true; }
    }

    private void RefreshTerminalImportHint()
    {
        if(terminalImportedId==null)return;
        if(!LearnAtFinish || terminalList.SelectedId!=terminalImportedId || terminalList.Selected==null)
        {
            terminalImportedId=null;
            terminalImportHint.Text=TerminalImportHelp;
            return;
        }
        var through=(int)terminalList.Selected["through"]!;
        var fill=terminalSpendDown.IsChecked==true?"补学已开启":"补学已关闭（仅买截止档内）";
        terminalImportHint.Text=$"已导入并选用 · 默认截止第 {through} 档 · {fill}。请点底部「保存」后对新开局生效。";
    }
    private readonly WrapPanel seniorBudget = new();
    private readonly TextBlock classicNote = Note("");
    private readonly TextBlock seniorNote = Note("");
    private readonly TextBlock terminalNote = Note("");
    private readonly CheckBox terminalSpendDown = new() {
        Name="TerminalSpendDown", Content="用剩余 Pt 补技能", IsChecked=true
    };
    private readonly List<string> legacyClassic = new();
    private readonly TextBlock legacyNote = Note("");
    private readonly StackPanel legacyRow = new() { Spacing = 4 };
    private readonly Button mergeClassic = ActionBtn("ArcClassicMerge", "加入共用清单");
    private readonly Button clearClassic = ActionBtn("ArcClassicClear", "清除专用名单");

    public bool TerminalSkills => terminalModePicker.SelectedIndex != 2;
    internal ComboBox TerminalControl => terminalModePicker;
    private bool LearnAtFinish => terminalModePicker.SelectedIndex == 1;
    private bool AnyStageEnabled => ClassicModeKey != "skip" || SeniorModeKey != "skip" || LearnAtFinish;

    private string SkillKey(string value) => skillByKey.TryGetValue(value, out var skill) ? skill.SkillId : value;
    private IEnumerable<string> SharedEntries => tierLists.SelectMany(t => t)
        .Concat(preservedExtraTiers.SelectMany(t => (t["skills"] as JArray ?? new JArray()).Values<string>().OfType<string>()));

    private int BuyableCount(IEnumerable<string> entries) =>
        entries.Select(SkillKey).Except(avoidList.Select(SkillKey), StringComparer.Ordinal).Count();

    public string Summary
    {
        get
        {
            var count = BuyableCount(SharedEntries);
            var shared = count == 0 ? "共用清单为空或仅含禁买项，不购买" : $"共用清单 {count} 项";
            if (evolutionScenario == "uaf") return LearnAtFinish ? shared : "未启用终局学技";
            var classic = legacyClassic.Count > 0 ? $" · 首凯专用 {BuyableCount(legacyClassic)} 项" : "";
            return shared + classic + (count > 0 && !AnyStageEnabled ? " · 尚未开启赛前或终局学习" : "");
        }
    }

    private string TierNames(JArray tiers)
    {
        var names = tiers.Select(t =>
        {
            var id = t.ToString();
            var index = Array.FindIndex(preservedTierMeta, m => (string?)m["id"] == id);
            return index < 0 ? id : Buckets[index].Title;
        });
        return tiers.Count == 0 ? "无" : string.Join("、", names);
    }

    private static Grid StageRow(string title, TextBlock description, ComboBox picker)
    {
        var label = PacerPolishTheme.TextBlock(title, PacerPolishTheme.BodySize);
        label.FontWeight = FontWeight.SemiBold;
        var row = new Grid { ColumnDefinitions = new("*,Auto"), ColumnSpacing = 16 };
        row.Children.Add(new StackPanel { Spacing = 3, VerticalAlignment = VerticalAlignment.Center,
            Children = { label, description } });
        Grid.SetColumn(picker, 1);
        row.Children.Add(picker);
        return row;
    }

    private readonly StackPanel classicLegacy = new() { Spacing = 8 };
    private readonly StackPanel seniorLegacy = new() { Spacing = 8 };
    private readonly Expander legacyStages = new() {Name="ArcSavedRaceRules",HorizontalContentAlignment=HorizontalAlignment.Stretch};
    private readonly StackPanel advanced = new() { Spacing=10 };

    private void BuildStageRows()
    {
        foreach(var selector in new[]{classicList,seniorList,terminalList})
        {
            selector.Compact=true;
            selector.ShowManage=false;
        }
        // Existing race-only plans can be inspected or retired. New plans use the date editor.
        classicLegacy.Children.Add(StageRow("经典年 10 月上 · 首凯前",classicNote,classicModePicker));
        classicLegacy.Children.Add(classicList);
        classicBudget.Children.Add(Field("最多学习数", classicMaxSkills));
        classicBudget.Children.Add(Field("保留 Pt", classicReservePt));
        classicBudget.Children.Add(Field("最低折扣 %", classicMinDiscount));
        classicBudget.Children.Add(classicAllowRecovery);
        classicLegacy.Children.Add(classicBudget);
        legacyRow.Children.Add(legacyNote);
        legacyRow.Children.Add(new WrapPanel { Children = { mergeClassic, clearClassic } });
        classicLegacy.Children.Add(legacyRow);
        seniorLegacy.Children.Add(StageRow("资深年 10 月上 · 末凯前",seniorNote,seniorModePicker));
        seniorLegacy.Children.Add(seniorList);
        seniorBudget.Children.Add(Field("最多学习数", seniorMaxSkills));
        seniorBudget.Children.Add(Field("保留 Pt", seniorReservePt));
        seniorBudget.Children.Add(seniorAllowRecovery);
        seniorLegacy.Children.Add(seniorBudget);
        seniorLegacy.Children.Add(seniorScopeNote);
        legacyStages.Content=new StackPanel {Spacing=10,Children={
            PacerPolishTheme.TextBlock("同日已指定学习计划时优先使用日期清单。旧规则选择「跳过」后，保存配置即可停用。",13,PacerPolishTheme.Sub),
            classicLegacy,seniorLegacy }};
        PacerPolishTheme.StyleContentExpander(legacyStages,"旧方案赛前设置");
        Children.Add(legacyStages);
        Children.Add(StageRow("育成结束时",terminalNote,terminalModePicker));
        terminalImportHint.Name="ArcTerminalImportHint";
        terminalImportHint.VerticalAlignment=VerticalAlignment.Center;
        terminalImportHint.TextWrapping=TextWrapping.Wrap;
        Grid.SetColumn(terminalImportHint,1);
        terminalImportLine.Children.Add(terminalImport);
        terminalImportLine.Children.Add(terminalImportHint);
        terminalImport.Click+=async (_,_)=>{
            if(TopLevel.GetTopLevel(this) is Window owner)
                await ImportAndUseTerminalAsync(()=>ReadTerminalJson(owner),
                    message=>SharedSkillWorkspace.Confirm(owner,"导入并选用终局清单",message,"导入并选用"));
        };
        Children.Add(terminalImportLine);
        Children.Add(terminalList);
        Children.Add(terminalSpendDown);
        status.Name="ArcSkillListSummary";
        advanced.Children.Add(status);
        advanced.Children.Add(courseHost);
    }

    private void RefreshStages()
    {
        classicLegacy.IsVisible=evolutionScenario!="uaf" && ClassicModeKey!="skip";
        seniorLegacy.IsVisible=evolutionScenario!="uaf" && SeniorModeKey!="skip";
        legacyStages.IsVisible=classicLegacy.IsVisible||seniorLegacy.IsVisible;
        if(legacyStages.IsVisible)
        {
            var periods=new List<string>();
            if(classicLegacy.IsVisible)periods.Add("经典年 10 月上");
            if(seniorLegacy.IsVisible)periods.Add("资深年 10 月上");
            legacyStages.Header="旧方案仍启用赛前学习 · "+string.Join("、",periods);
        }
        classicBudget.IsVisible = ClassicModeKey != "skip";
        var rescue = $"速度低于 {preservedClassicSpeedThreshold} 或耐力低于 {preservedClassicStaminaThreshold} 时才救急。";
        classicList.IsVisible=useShared&&ClassicModeKey!="skip";
        seniorList.IsVisible=useShared&&SeniorModeKey!="skip";
        seniorList.LimitToFirst(SeniorModeKey=="t0_only");
        terminalList.IsVisible=useShared&&LearnAtFinish;
        terminalImportLine.IsVisible=useShared;
        RefreshTerminalImportHint();
        terminalSpendDown.IsVisible=LearnAtFinish;
        var source = classicList.SelectedId != null ? "所选清单" : legacyClassic.Count > 0 ? "首凯专用名单" : $"方案内清单（{TierNames(preservedClassicAllowedTiers)}）";
        classicNote.Text = (ClassicModeKey == "stat_rescue" ? rescue : "") + $"只看{source}。";
        legacyRow.IsVisible = legacyClassic.Count > 0 && classicList.SelectedId==null;
        legacyNote.Text = "旧版首凯专用名单仅供第一次凯旋门使用。合并或清除后，首凯改用共用清单。\n"
            + string.Join("、", legacyClassic.Select(FormatSkillEntry));
        seniorBudget.IsVisible = SeniorModeKey != "skip";
        seniorNote.Text = seniorBudget.IsVisible
            ? "按选定范围学习，购买后保留指定 Pt。"
            : "跳过赛前学习，不影响终局。";
        terminalNote.Text = terminalModePicker.SelectedIndex switch
        {
            1 => terminalSpendDown.IsChecked==true
                ? "终局先按清单购买，再用剩余 Pt 补学清单外的合适技能。保留禁买，空清单跳过。"
                : "终局只买所选清单内的技能，剩余 Pt 在结算后作废。",
            2 => "在结算前停下，由你手动学技和收尾。",
            _ => "不购买技能，直接自动结算；剩余 Pt 会作废。",
        };
        status.IsVisible=!useShared||SharedEntries.Any()||avoidList.Count>0;
        status.Text = !useShared ? Summary :
            $"原方案可买 {BuyableCount(SharedEntries)} 项、禁买 {avoidList.Count} 项。未选独立清单时沿用，禁买仍生效。可在「技能清单 → 历史清单」保存副本。";
    }

    private void ResolveClassicList(bool merge)
    {
        if (merge)
        {
            var existing = SharedEntries.Select(SkillKey).ToHashSet(StringComparer.Ordinal);
            foreach (var item in legacyClassic)
                if (existing.Add(SkillKey(item))) tierLists[0].Add(item);
            SelectBucket(0);
        }
        legacyClassic.Clear();
        Notify();
    }
}
