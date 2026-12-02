using System;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Documents;
using Avalonia.Controls.Primitives;
using Avalonia.Controls.Templates;
using Avalonia.Layout;
using Avalonia.LogicalTree;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using SukiUI.Controls;

namespace UmaCutPanel;

/// <summary>Unified configuration workbench tabs for ④ 赛程 / 技能 / 事件.</summary>
public sealed class EventSettingsTabs : UserControl
{
    private readonly TextBlock scope = new() { Name = "EventSettingsScope", FontSize = 13, TextWrapping = TextWrapping.Wrap };
    private readonly Control sharedSave;
    private readonly EventPreferenceEditor preferences;
    private readonly bool hasMidSkills;
    private readonly bool hasCustomRaces;
    private readonly TabItem eventsTab;
    private readonly TabItem? skillsTab;
    private readonly TabItem? racesTab;
    public TabControl Tabs { get; }

    public EventSettingsTabs(EventPreferenceEditor preferences, Control? midSkills = null)
        : this(preferences, midSkills, null) { }

    public EventSettingsTabs(EventPreferenceEditor preferences, Control? midSkills, Control? customRaces)
    {
        Name = "PacerEventSettingsTabs";
        this.preferences = preferences;
        this.Bind(TextElement.ForegroundProperty, new DynamicResourceExtension("SukiText"));
        var sections = preferences.SeparateSections();
        // The tab replaces the old expander shell. Keep the runtime owner's
        // enabled state without attaching the editor to two visual parents.
        var midEditor = midSkills;
        if (midSkills is Expander section && section.Content is Control editor)
        {
            section.Content = null;
            editor.Bind(IsEnabledProperty, section.GetObservable(IsEnabledProperty));
            midEditor = editor;
        }
        hasMidSkills = midEditor != null;
        hasCustomRaces = customRaces != null;
        sharedSave = sections.Actions;

        // The event workbench itself owns its two cards. Do not nest it inside
        // another framed card: that wastes the width available to the inline options.
        var choicesCard = sections.Choices;

        var pages = new System.Collections.Generic.List<TabItem>();
        if (hasMidSkills)
        {
            eventsTab = Page("事件偏好 · 全局共享", choicesCard, "EventChoicesScroll");
            pages.Add(eventsTab);
            var skillStack = new StackPanel
            {
                Spacing = 14,
                Children = { midEditor!, sections.Automatic }
            };
            skillsTab = Page("技能路线", skillStack, "EventMidSkillsScroll");
            pages.Add(skillsTab);
        }
        else
        {
            var singleStack = new StackPanel { Spacing = 14, Children = { choicesCard, sections.Automatic } };
            eventsTab = Page("事件偏好 · 全局共享", singleStack, "EventChoicesScroll");
            pages.Add(eventsTab);
        }
        if (hasCustomRaces)
        {
            racesTab = Page("自定义赛程与跑法", customRaces!, "EventCustomRacesScroll");
            pages.Add(racesTab);
        }

        Tabs = new TabControl
        {
            Name = "PacerEventSettingsSections",
            SelectedIndex = 0,
            HorizontalContentAlignment = HorizontalAlignment.Stretch,
            VerticalContentAlignment = VerticalAlignment.Stretch,
            ItemsPanel = new FuncTemplate<Panel?>(() => new WrapPanel()),
            ItemsSource = pages
        };
        var grid = new Grid { RowDefinitions = new("Auto,*,Auto"), RowSpacing = 8, Margin=new Thickness(8,4) };
        grid.Children.Add(scope);
        Grid.SetRow(Tabs, 1);
        grid.Children.Add(Tabs);
        Grid.SetRow(sharedSave, 2);
        grid.Children.Add(sharedSave);
        PacerPolishTheme.Install(this);
        Content = grid;
        // Suki's selected-content host is inset by TabControl.Padding. Use
        // the actual themed horizontal inset for the description above all
        // three tabs and for the (normally empty) feedback area below them.
        void AlignDescription() {
            scope.Margin=sharedSave.Margin=new Thickness(Tabs.Padding.Left,0,Tabs.Padding.Right,0);
        }
        AlignDescription();
        Tabs.PropertyChanged+=(_,change)=>{if(change.Property==TemplatedControl.PaddingProperty)AlignDescription();};
        scope.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));
        Tabs.SelectionChanged += (_, _) => UpdateScope();
        preferences.PreferencesChanged += UpdateFeedbackVisibility;
        UpdateScope();
    }

    private static TabItem Page(string title, Control editor, string name) => new()
    {
        Header = title,
        Content = new ScrollViewer
        {
            Name = name,
            Content = editor,
            Margin = new Thickness(0, 8, 0, 0),
            Padding = name == "EventMidSkillsScroll" ? new Thickness(0, 0, 14, 12) : new Thickness(0),
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            HorizontalContentAlignment = HorizontalAlignment.Stretch,
            VerticalContentAlignment = VerticalAlignment.Top
        }
    };

    private void UpdateScope()
    {
        var idx = Tabs.SelectedIndex;
        var isRacesTab = hasCustomRaces && idx == Tabs.ItemCount - 1;
        var isSkillsTab = hasMidSkills && idx == 1;
        UpdateFeedbackVisibility();
        scope.Text = isRacesTab
            ? "自定义赛程与跑法按当前命名配置独立保存，切换策略版本或恢复官方纯净均不会改动赛程。"
            : isSkillsTab
                ? "技能设置只对当前配置生效，用底部保存条提交。"
                : "全局共享事件设置；当前配置的独立覆盖优先。";
    }

    public void UpdateSubTabBadges(int eventsCount, int skillsCount, int racesCount)
    {
        SetTabHeader(eventsTab, "事件偏好 · 全局共享", eventsCount);
        if (skillsTab != null) SetTabHeader(skillsTab, "技能路线", skillsCount);
        if (racesTab != null) SetTabHeader(racesTab, "自定义赛程与跑法", racesCount);
    }

    private static void SetTabHeader(TabItem tab, string title, int count)
    {
        if (count <= 0)
        {
            tab.Header = title;
            return;
        }
        var row = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 6, VerticalAlignment = VerticalAlignment.Center };
        row.Children.Add(new TextBlock { Text = title, VerticalAlignment = VerticalAlignment.Center });
        var badge = new Border
        {
            CornerRadius = new CornerRadius(9),
            Padding = new Thickness(6, 1),
            VerticalAlignment = VerticalAlignment.Center,
            Child = PacerPolishTheme.TextBlock($"{count} 处修改", 11.5, PacerPolishTheme.Warn)
        };
        PacerPolishTheme.Bind(badge, Border.BackgroundProperty, PacerPolishTheme.WarnSoft);
        row.Children.Add(badge);
        tab.Header = row;
    }

    private void UpdateFeedbackVisibility()
    {
        var idx=Tabs.SelectedIndex;
        var isRacesTab=hasCustomRaces&&idx==Tabs.ItemCount-1;
        var isSkillsTab=hasMidSkills&&idx==1;
        sharedSave.IsVisible=!isRacesTab&&(!isSkillsTab||preferences.HasSaveFeedbackError);
    }

    public void ShowEvents() { if (Tabs.ItemCount > 0) Tabs.SelectedIndex = 0; }
    public void ShowMidSkills() { if (hasMidSkills && Tabs.ItemCount > 1) Tabs.SelectedIndex = 1; }
    public void ShowRaces() { if (hasCustomRaces && Tabs.ItemCount > 0) Tabs.SelectedIndex = Tabs.ItemCount - 1; }
}
