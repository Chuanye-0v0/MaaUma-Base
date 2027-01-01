using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Documents;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

namespace UmaCutPanel;

/// <summary>Date-based purchasing for future careers. Legacy triggers remain explicit until cancelled.</summary>
public sealed partial class MidSkillLearningEditor : StackPanel
{
    private readonly ToggleButton enabled;
    private readonly TextBlock inlineSubtitle = Note("");
    private readonly StackPanel plans = new() { Name="MidSkillChildren", Spacing=9 };
    private readonly NumericUpDown discount = Number("MidSkillMinDiscount", 10, 0, 100);
    private readonly NumericUpDown maxCost = Number("MidSkillMaxCost", 180, 0, int.MaxValue);
    private readonly NumericUpDown spend = Number("MidSkillSpendPercent", 60, 0, 100);
    private readonly NumericUpDown maxSkills = Number("MidSkillMaxSkills", 2, 0, 48);
    private readonly NumericUpDown reserve = Number("MidSkillReservePt", 0, 0, int.MaxValue);
    private readonly EventSkillPicker skills;
    private readonly Expander manual = new() {Name="MidLegacyManual", IsVisible=false};
    private readonly SharedSkillSelector shared = new("mid", "未选命名清单")
        { IsVisible=false, Compact=true, ShowManage=false };
    private readonly CheckBox fullDiscountEnabled = new() { Name="MidSkillFullDiscountEnabled", Content="满折即学（按需检查）" };
    private readonly NumericUpDown fullDiscountMin = Number("MidSkillFullDiscountMin", 40, 0, 100);
    private readonly SharedSkillSelector fullDiscountList = new("midFullDiscount", "沿用默认清单")
        { Compact=true, ShowManage=false, ShortSummary=true };
    private readonly EventSkillPicker fullDiscountTargets;
    private readonly StackPanel fullDiscountBody = new() { Spacing=6, IsVisible=false };
    private readonly CheckBox supportUniqueEnabled = new() { Name="MidSkillSupportUniqueEnabled", Content="支援卡固有优先（智高峰 30134 / 速善信 30154）" };
    private readonly NumericUpDown supportUniqueMinDiscount = Number("MidSkillSupportUniqueMinDiscount", 10, 0, 100);
    private readonly SharedSkillSelector supportUniqueList = new("midSupportUnique", "沿用默认清单")
        { Compact=true, ShowManage=false, ShortSummary=true };
    private readonly StackPanel supportUniqueBody = new() { Spacing=6, IsVisible=false };
    private JObject? fullDiscountSelection, supportUniqueSelection;
    private readonly StackPanel dateRows = new() { Name="MidSkillDateRows", Spacing=6 };
    private readonly List<DateRow> dates = new();
    private readonly TextBlock status = Note("");
    private readonly TextBlock scope = Note("");
    private readonly Button save = new() { Name="MidSkillSave", Content="保存中途学习设置" };
    private bool loading, sharedBound, haveLegacyManual;
    private JObject loadedOptions = new();
    public event Action? Changed;
    public Func<Task>? SaveRequested {get;set;}
    public JArray SkillValues => skills.Values;
    public string Summary => ScheduleSummary();

    public MidSkillLearningEditor(IReadOnlyList<EventSkillChoice> catalog, string? catalogError=null, bool inlineTimingMode=false)
    {
        Name="PacerMidSkillLearning";
        Spacing=9;
        this.Bind(TextElement.ForegroundProperty,new DynamicResourceExtension("SukiText"));
        PacerPolishTheme.Install(this);
        enabled=inlineTimingMode
            ? new ToggleSwitch { Name="MidSkillEnabled", OnContent="", OffContent="", VerticalAlignment=VerticalAlignment.Center }
            : new CheckBox { Name="MidSkillEnabled", VerticalAlignment=VerticalAlignment.Center };
        if(!inlineTimingMode) Children.Add(scope);
        var title=PacerPolishTheme.TextBlock("中途学技 · 指定日期或按条件触发");
        title.FontWeight=FontWeight.SemiBold;
        inlineSubtitle.Name="MidSkillsSummaryHeader";
        var heading=new Grid { Name="MidSkillToggleRow", ColumnDefinitions=new("*,Auto"), ColumnSpacing=12 };
        heading.Children.Add(new StackPanel { Spacing=3, Children={title,inlineSubtitle} });
        Grid.SetColumn(enabled,1);
        heading.Children.Add(enabled);
        ToolTip.SetTip(enabled,"关闭后保留学习日期和清单，跳过中途购买");
        Children.Add(heading);
        Children.Add(plans);

        skills=new EventSkillPicker("MidSkillAllowlist",catalog);
        fullDiscountTargets=new EventSkillPicker("MidSkillFullDiscountTargets",catalog);
        plans.Children.Add(LegacyTriggers());
        plans.Children.Add(DefaultListRow());
        plans.Children.Add(EventTriggersSection());
        var limits=new WrapPanel();
        limits.Children.Add(Field("最低折扣（%）",discount));
        limits.Children.Add(Field("最多学几个",maxSkills));
        limits.Children.Add(Field("单技能最高 Pt",maxCost));
        limits.Children.Add(Field("最多用当前 Pt（%）",spend));
        limits.Children.Add(Field("至少保留 Pt",reserve));
        var budget=new Expander {Name="MidSkillBudget",Content=new StackPanel
        {
            Spacing=4, Children={limits,
                Note("新计划默认每次最多学 2 个（旧计划保留原上限）；各日期可单独修改折扣、数量、单价、可用比例和保留 Pt。"),
                Note("最低折扣填 0 可按原价购买；数量、单价或可用比例填 0 时跳过。可用比例与保留 Pt 同时生效，取较小值。")}
        }};
        PacerPolishTheme.StyleContentExpander(budget,"中途学技默认限制");
        plans.Children.Add(budget);
        plans.Children.Add(dateRows);
        var addDate=new Button { Name="MidSkillAddDate", Content="＋ 添加日期", HorizontalAlignment=HorizontalAlignment.Left };
        ToolTip.SetTip(addDate,"新增一行并沿用上一行的清单、档位和限制，日期需手动选择。");
        PacerPolishTheme.Secondary(addDate);
        addDate.FontSize=PacerPolishTheme.HintSize;
        addDate.Padding=new Thickness(11,4);
        addDate.Click+=(_,_)=>AddEmptyDate();
        plans.Children.Add(addDate);

        var legacyContent=new StackPanel{Spacing=6,Children={skills}};
        if(catalogError!=null)legacyContent.Children.Add(Note(catalogError));
        manual.Content=legacyContent;
        PacerPolishTheme.StyleContentExpander(manual,"旧手填名单");
        plans.Children.Add(manual);
        Children.Add(save);
        Children.Add(status);

        enabled.IsCheckedChanged+=(_,_)=>{RefreshUiState();Notify();};
        foreach(var number in new[]{discount,maxSkills,maxCost,spend,reserve})
            number.ValueChanged+=(_,_)=>{
                if(loading)return;
                foreach(var row in dates)row.RefreshLimits();
                Notify();
            };
        skills.Changed+=Notify;
        fullDiscountTargets.Changed+=Notify;
        fullDiscountEnabled.IsCheckedChanged+=(_,_)=>Notify();
        supportUniqueEnabled.IsCheckedChanged+=(_,_)=>Notify();
        fullDiscountMin.ValueChanged+=(_,_)=>Notify();
        supportUniqueMinDiscount.ValueChanged+=(_,_)=>Notify();
        fullDiscountList.Changed+=value=>{fullDiscountSelection=value==null?null:(JObject)value.DeepClone();Notify();};
        supportUniqueList.Changed+=value=>{supportUniqueSelection=value==null?null:(JObject)value.DeepClone();Notify();};
        save.Click+=async(_,_)=>{
            if(SaveRequested==null)return;
            save.IsEnabled=false;
            try { await SaveRequested(); }
            catch(Exception error) { SetSavedMessage("保存未完成。"+error.Message); }
            finally { save.IsEnabled=true; }
        };
        SetMode(false,1);
        RefreshStatus();
    }

    private static TextBlock Note(string text)=>PacerPolishTheme.TextBlock(text,13,PacerPolishTheme.Sub);
    private static NumericUpDown Number(string name, decimal value, decimal min, decimal max)=>new() {
        Name=name, Value=value, Minimum=min, Maximum=max, Increment=1, FormatString="0.##", MinWidth=130 };
    private static Control Field(string label, Control control)=>new StackPanel { Spacing=4, Margin=new Thickness(0,0,12,6),
        Children={Note(label),control} };

    private void RefreshUiState()
    {
        plans.IsVisible=enabled.IsChecked==true;
        fullDiscountBody.IsVisible=fullDiscountEnabled.IsChecked==true;
        supportUniqueBody.IsVisible=supportUniqueEnabled.IsChecked==true;
        defaultRow.IsVisible=sharedBound && (shared.SelectedId!=null || legacyInterval || legacyRace || haveLegacyManual);
        manual.IsVisible=haveLegacyManual && shared.SelectedId==null;
        legacyRow.IsVisible=legacyInterval||legacyRace;
        interval.IsVisible=legacyInterval;
        beforeRace.IsVisible=legacyRace;
        var conflict=HasDuplicateDates();
        foreach(var row in dates)
        {
            row.Hint.Text=!row.Complete?"请选择年级、月份和上 / 下半月"
                : conflict && dates.Count(x=>x.Complete && row.Ordinal==x.Ordinal)>1?"日期重复，请保留一项或调整日期。":"";
            row.Hint.IsVisible=!string.IsNullOrEmpty(row.Hint.Text);
        }
    }

    internal void BindShared(JObject options,Action emit)
    {
        sharedBound=true;
        shared.IsVisible=true;
        shared.Refreshed+=RefreshStatus;
        shared.Load(options[SharedSkillUse.Field]?["mid"] as JObject);
        shared.Changed+=value=>{
            SharedSkillUse.Set(options,"mid",value);
            RefreshStatus();
            emit();
        };
    }
    private void Notify(){if(loading)return;RefreshStatus();Changed?.Invoke();}
    private void RefreshStatus()
    {
        RefreshUiState();
        inlineSubtitle.Text=Summary;
        status.IsVisible=false;
    }
    public void SetPresetSaveAvailable(bool available){save.IsVisible=available;RefreshStatus();}
    public void SetSavedMessage(string text){status.Text=text;status.IsVisible=true;}
    public void SetMode(bool cut,int slot)=>scope.Text=$"当前编辑：{(cut?"历史模式（只读）":"自动育成")} · 配置{slot}。保存后从下一局生效。";

    public void Load(JObject settings,bool cut,int slot)
    {
        loading=true;
        try
        {
            skills.SetValues(settings["early_skill_allowlist"]);
            haveLegacyManual=skills.Values.Count>0;
            var options=settings["mid_skill_learning"] as JObject;
            loadedOptions=options==null?new JObject():(JObject)options.DeepClone();
            enabled.IsChecked=(bool?)options?["enabled"]==true;
            discount.Value=(decimal?)options?["min_discount"]??10;
            maxCost.Value=(decimal?)options?["max_cost"]??180;
            spend.Value=(decimal?)options?["spend_percent"]??60;
            shared.Load(settings[SharedSkillUse.Field]?["mid"] as JObject);
            LoadLegacySchedules(options);
            LoadEventTriggers(options);
            dates.Clear();
            dateRows.Children.Clear();
            // Existing dates and old periodic plans used the executor's full batch limit.
            bool existing=options?["dates"] is JArray {Count:>0} || legacyInterval || legacyRace;
            maxSkills.Value=(decimal?)options?["max_skills"]??(existing?48:2);
            reserve.Value=(decimal?)options?["reserve_pt"]??0;
            dateSequence=0;
            foreach(var date in (options?["dates"] as JArray??new()).OfType<JObject>())AddDate(date);
            SetMode(cut,slot);
            RefreshStatus();
        }
        finally { loading=false; }
    }

    private static JToken NumberValue(NumericUpDown field,int fallback)
    {
        var value=field.Value??fallback;
        return value==decimal.Truncate(value)?new JValue((int)value):new JValue(value);
    }
    public JObject ReadDraft()
    {
        var result=(JObject)loadedOptions.DeepClone();
        WriteSchedule(result);
        result["enabled"]=enabled.IsChecked==true;
        result["min_discount"]=discount.Value??10;
        result["max_cost"]=NumberValue(maxCost,180);
        result["spend_percent"]=spend.Value??60;
        result["max_skills"]=NumberValue(maxSkills,0);
        result["reserve_pt"]=NumberValue(reserve,0);
        return result;
    }
    public JObject Read()
    {
        var value=ReadDraft();
        if(enabled.IsChecked!=true)return value;
        if(dates.Any(row=>!row.Complete))
            throw new FormatException("请选完整学习日期，或删除未填完的行。");
        if(HasDuplicateDates())throw new FormatException("同一日期只能安排一次学习，请调整重复的日期。");
        if(new[]{discount,maxCost,spend,maxSkills,reserve}.Any(field=>field.Value==null))
            throw new FormatException("请补全中途学技默认限制（数量、单价或可用比例填 0 时跳过购买）。");
        foreach(var item in dates.Select(row=>row.Data).Prepend(value))
            foreach(var field in new[]{"max_skills","reserve_pt","max_cost"})
                if(item[field]?.Type==JTokenType.Float && (decimal)item[field]!%1!=0)
                    throw new FormatException("学习数量、单技能最高 Pt 和保留 Pt 请填整数。");
        return value;
    }
}
