using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;

namespace UmaCutPanel;

/// <summary>Shared host for the three direct configuration pages. The event editor
/// owns the automatic hint preference and the manual choices together.</summary>
public sealed class EventSettingsTabs : UserControl
{
    private readonly TextBlock scope = new() { Name="EventSettingsScope", FontSize=13, TextWrapping=TextWrapping.Wrap };
    private readonly ContentControl body = new()
    {
        HorizontalContentAlignment=HorizontalAlignment.Stretch,
        VerticalContentAlignment=VerticalAlignment.Stretch
    };
    private readonly Control sharedSave;
    private readonly EventPreferenceEditor preferences;
    private readonly ScrollViewer events;
    private readonly ScrollViewer? skills, races;
    internal bool HasSkills => skills!=null;
    internal bool HasRaces => races!=null;

    public EventSettingsTabs(EventPreferenceEditor preferences, Control? midSkills = null)
        : this(preferences,midSkills,null) { }

    public EventSettingsTabs(EventPreferenceEditor preferences, Control? midSkills, Control? customRaces)
    {
        Name="PacerEventSettingsTabs";
        this.preferences=preferences;
        var sections=preferences.SeparateSections();
        sharedSave=sections.Actions;
        if(midSkills is Expander section && section.Content is Control editor)
        {
            section.Content=null;
            editor.Bind(IsEnabledProperty,section.GetObservable(IsEnabledProperty));
            midSkills=editor;
        }

        static Control Stack(Control first, Control second) =>
            new StackPanel { Spacing=14, Children={first,second} };
        events=Page("EventChoicesScroll",Stack(sections.Choices,sections.Automatic));
        if(midSkills!=null)skills=Page("EventMidSkillsScroll",midSkills);
        if(customRaces!=null)races=Page("EventCustomRacesScroll",customRaces);

        PacerPolishTheme.Install(this);
        PacerPolishTheme.Bind(scope,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
        var grid=new Grid { RowDefinitions=new("Auto,*,Auto"), RowSpacing=8, Margin=new Thickness(18,12,18,0) };
        grid.Children.Add(scope);
        Grid.SetRow(body,1);grid.Children.Add(body);
        Grid.SetRow(sharedSave,2);grid.Children.Add(sharedSave);
        Content=grid;
        preferences.PreferencesChanged+=UpdateFeedbackVisibility;
        ShowEvents();
    }

    private static ScrollViewer Page(string name,Control editor)=>new()
    {
        Name=name,Content=editor,
        Padding=name=="EventMidSkillsScroll"?new Thickness(0,0,14,12):new Thickness(0,0,0,12),
        HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,
        VerticalScrollBarVisibility=ScrollBarVisibility.Auto,
        HorizontalContentAlignment=HorizontalAlignment.Stretch,
        VerticalContentAlignment=VerticalAlignment.Top
    };

    private void UpdateFeedbackVisibility() =>
        sharedSave.IsVisible=body.Content==events || preferences.HasSaveFeedbackError;

    private void Show(ScrollViewer page,string hint)
    {
        if(body.Content!=page)body.Content=page;
        scope.Text=hint;
        UpdateFeedbackVisibility();
    }

    internal bool Uaf { get; set; }
    public void ShowEvents()=>Show(events,Uaf?"UAF 优先使用手动指定选项。未指定时参考体力和技能提示偏好，购技清单不受影响。":"手动指定的事件优先。技能提示仅影响事件取舍，不会购买技能。");
    public void ShowMidSkills()
    {
        if(skills!=null)Show(skills,"终局按清单学习时，空清单会跳过购买。种马方案还可在这里设置因子重抽。");
    }
    public void ShowRaces()
    {
        if(races!=null)Show(races,Uaf?"赛程、跑法和重赛闹钟保存到当前 UAF 方案。角色目标赛优先。":"赛程、跑法和重赛闹钟按当前方案保存，切换基础策略不会改动赛程。");
    }
}
