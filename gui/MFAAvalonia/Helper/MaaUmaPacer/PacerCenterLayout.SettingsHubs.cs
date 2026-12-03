using System;
using System.Collections.Generic;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.LogicalTree;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using MFAAvalonia.Helper;
using SukiUI.Controls;

namespace UmaCutPanel;

internal sealed partial class PacerCenterLayout
{
    private static (Grid Hub, Action<int> SelectTab, EventSettingsTabs Events) BuildConfigurationHub(
        UmaPacerView runtime, EventPreferenceEditor preferences, Control midSkills, UmaWorkflowLibraryView? libView)
    {
        // Build unified Configuration Hub: (1) 马娘与卡组 | (2) 策略与五维目标 | (3) 连开与毕业 | (4) 赛程/技能/事件
        preferences.IsExpanded = true;
        var eventEditors = new EventSettingsTabs(preferences, midSkills, runtime.WorkflowCustomRacesPage);
        var configDeckPage = runtime.WorkflowDeckPage is { } deckPg
            ? Settings(deckPg, "PacerDeckScroll")
            : new Border();
        var configStrategyPage = runtime.WorkflowStrategyTargetsPage is { } stratPg
            ? Settings(stratPg, "PacerStrategyTargetsScroll")
            : new Border();
        var configCyclePage = runtime.WorkflowCyclePage is { } cycPg
            ? Settings(cycPg, "PacerCycleScroll")
            : new Border();
        var (configHub, selectConfigTab) = BuildSubHub(
            "PacerConfigurationHub",
            "PacerConfigTabBar",
            ("PacerConfigTabDeck", "配卡与目标", configDeckPage, null, null),
            ("PacerConfigTabStrategy", "策略与五维目标", configStrategyPage, null, null),
            ("PacerConfigTabCycle", "育成模式与条件", configCyclePage, null, null),
            ("PacerConfigTabRacesEvents", "赛程 / 技能与事件", eventEditors, null, null)
        );
        var configLabels=new[]{"配卡与目标","策略与五维目标","育成模式与条件","赛程 / 技能与事件"};
        var configTabNames=new[]{"PacerConfigTabDeck","PacerConfigTabStrategy","PacerConfigTabCycle","PacerConfigTabRacesEvents"};
        void UpdateConfigBadges()
        {
            if(libView==null)return;
            var configTabButtons=configTabNames.Select(name=>configHub.GetLogicalDescendants().OfType<Button>().FirstOrDefault(b=>b.Name==name)).ToArray();
            for(var i=0;i<configTabButtons.Length;i++)if(configTabButtons[i] is Button btn)
            {
                var count=libView.PolishChangesInSection(i);
                var row=new StackPanel {Orientation=Orientation.Horizontal,Spacing=6,VerticalAlignment=VerticalAlignment.Center};
                row.Children.Add(new TextBlock {Text=configLabels[i],FontSize=15,VerticalAlignment=VerticalAlignment.Center});
                if(count>0)
                {
                    var badge=new Border {CornerRadius=new CornerRadius(9),Padding=new Thickness(6,1),VerticalAlignment=VerticalAlignment.Center,Child=PacerPolishTheme.TextBlock($"{count} 处修改",12,PacerPolishTheme.Warn)};
                    PacerPolishTheme.Bind(badge,Border.BackgroundProperty,PacerPolishTheme.WarnSoft);row.Children.Add(badge);
                }
                btn.Content=row;
            }
            var subCounts=libView.PolishChangesInRacesEventsSubTabs();
            eventEditors.UpdateSubTabBadges(subCounts.Events,subCounts.Skills,subCounts.Races);
        }
        if(libView!=null)libView.PolishDirtyChanged+=UpdateConfigBadges;
        configHub.Loaded+=(_,_)=>UpdateConfigBadges();
        return (configHub, selectConfigTab, eventEditors);
    }
    private static (Grid Hub, Action<int> SelectTab) BuildStrategyHub(
        UmaPacerView runtime, Control weights, Control ai, Control? exchange)
    {
        // Build Advanced Settings Hub (1% 极客与炼丹): 评分权重与基础倍率 | 分年阶段策略 | 流程编排 | AI 决策 | 权重交换站
        var workflowSettings = Settings(weights);
        var aiSettings = Settings(ai);
        // Exchange already owns its two responsive cards; avoid a narrow duplicate outer card.
        Control? exchangeCard = exchange;
        var strategyTabs = new List<(string Name, string Label, Control Page, Control? Visibility, Action? OnActivate)>
        {
            ("PacerStrategyTabWeights", "评分权重与基础倍率", workflowSettings, weights, () => runtime.SetCustomWeightsPage(true)),
            ("PacerStrategyTabFlow", "分年阶段策略", workflowSettings, weights, () =>
            {
                runtime.SetCustomWeightsPage(false);
                runtime.WorkflowLibraryView?.OpenStrategyTimelineTab();
            }),
            ("PacerStrategyTabTopology", "流程编排", workflowSettings, weights, () =>
            {
                runtime.SetCustomWeightsPage(false);
                runtime.WorkflowLibraryView?.OpenAdvancedFlowTab();
            }),
            ("PacerStrategyTabAi", "AI 决策", aiSettings, ai, null),
        };
        if (exchangeCard != null)
            strategyTabs.Add(("PacerStrategyTabExchange", "⇄ 权重交换站", exchangeCard, null, null));
        return BuildSubHub(
            "PacerStrategyHub",
            "PacerStrategyTabBar",
            strategyTabs.ToArray()
        );
    }
    private static (Grid Hub, Action<int> SelectTab) BuildSubHub(
        string hubName,
        string barName,
        params (string Name, string Label, Control Page, Control? Visibility, Action? OnActivate)[] specs)
    {
        var config=hubName=="PacerConfigurationHub";
        var strategyStyle = hubName=="PacerStrategyHub";
        var strategyTabBindings=new Dictionary<Button,IDisposable[]>();
        var hub = new Grid { Name = hubName, RowDefinitions = new(config?"Auto,Auto,*":"Auto,*"), RowSpacing = 0 };
        if(config) { var title=PacerPolishTheme.TextBlock("育成配置",PacerPolishTheme.TitleSize);title.FontWeight=FontWeight.SemiBold;var hint=PacerPolishTheme.TextBlock("保存后从下一轮开局生效",PacerPolishTheme.HintSize,PacerPolishTheme.Mute);hint.VerticalAlignment=VerticalAlignment.Center;var row=new WrapPanel{Margin=new Thickness(20,16,20,0),Children={title,hint}};title.Margin=new Thickness(0,0,12,0);hub.Children.Add(row); }
        var pills = new WrapPanel { Orientation = Orientation.Horizontal };
        var barCard = new GlassCard
        {
            Name = barName,
            Margin = new Thickness(18, 10, 18, 0),
            Padding = new Thickness(8, 6),
            MaxWidth = config||strategyStyle?double.PositiveInfinity:1120,
            HorizontalAlignment = HorizontalAlignment.Stretch,
            IsAnimated = false,
            IsOpaque = true,
            CornerRadius = new CornerRadius(12),
            Content = pills
        };
        if(config)Grid.SetRow(barCard,1);hub.Children.Add(barCard);

        var bodyHost = new ContentControl
        {
            Name = hubName + "Content",
            HorizontalContentAlignment = HorizontalAlignment.Stretch,
            VerticalContentAlignment = VerticalAlignment.Stretch
        };
        Grid.SetRow(bodyHost, config?2:1);
        hub.Children.Add(bodyHost);

        var buttons = new List<Button>();
        var current = 0;

        void Activate(int index)
        {
            if (specs.Length == 0) return;
            if (index < 0 || index >= specs.Length) index = current;
            current = index;
            for (var i = 0; i < buttons.Count; i++)
            {
                var btn = buttons[i];
                var active = i == index;
                if (active)
                {
                    if (!btn.Classes.Contains("Accent")) btn.Classes.Add("Accent");
                    btn.FontWeight = FontWeight.SemiBold;
                }
                else
                {
                    btn.Classes.Remove("Accent");
                    btn.FontWeight = FontWeight.Normal;
                }
                if(config){btn.Classes.Remove("Accent");if(active)PacerPolishTheme.Bind(btn,Button.BackgroundProperty,PacerPolishTheme.AccentSoft);else btn.Background=Brushes.Transparent;PacerPolishTheme.Bind(btn,Button.BorderBrushProperty,active?PacerPolishTheme.Accent:PacerPolishTheme.Line);}
                else if(strategyStyle) {
                    if(strategyTabBindings.TryGetValue(btn,out var oldBindings))foreach(var binding in oldBindings)binding.Dispose();
                    btn.Classes.Remove("Accent");btn.ClearValue(Button.BackgroundProperty);btn.ClearValue(Button.BorderBrushProperty);btn.ClearValue(Button.ForegroundProperty);
                    if(!active)btn.Background=Brushes.Transparent;
                    var bindings=new List<IDisposable>{btn.Bind(Button.BorderBrushProperty,new DynamicResourceExtension(active?PacerPolishTheme.Accent:PacerPolishTheme.Line)),
                        btn.Bind(Button.ForegroundProperty,new DynamicResourceExtension(active?PacerPolishTheme.Text:PacerPolishTheme.Sub))};
                    if(active)bindings.Add(btn.Bind(Button.BackgroundProperty,new DynamicResourceExtension(PacerPolishTheme.AccentSoft)));
                    strategyTabBindings[btn]=bindings.ToArray();
                }
            }
            var spec = specs[index];
            spec.OnActivate?.Invoke();
            if (!ReferenceEquals(bodyHost.Content, spec.Page))
            {
                bodyHost.Content = null;
                bodyHost.Content = spec.Page;
            }
        }

        for (var i = 0; i < specs.Length; i++)
        {
            var idx = i;
            var spec = specs[i];
            var btn = new Button
            {
                Name = spec.Name,
                Content = spec.Label,
                Height = 32,
                Padding = new Thickness(14, 0),
                Margin = new Thickness(0, 0, 6, 0),
                CornerRadius = new CornerRadius(8),
                VerticalContentAlignment = VerticalAlignment.Center
            };
            if (spec.Visibility != null)
            {
                btn.Bind(IsVisibleProperty, spec.Visibility.GetObservable(IsVisibleProperty));
                spec.Visibility.PropertyChanged += (_, args) =>
                {
                    if (args.Property == IsVisibleProperty && !spec.Visibility.IsVisible && current == idx)
                    {
                        var fallback = Enumerable.Range(0, buttons.Count).FirstOrDefault(k => buttons[k].IsVisible, -1);
                        if (fallback >= 0) Activate(fallback);
                    }
                };
            }
            btn.Click += (_, _) => Activate(idx);
            buttons.Add(btn);
            pills.Children.Add(btn);
        }

        Activate(0);
        return (hub, Activate);
    }

    private static Control Settings(Control editor, string? name = null)
    {
        if(name is "PacerDeckScroll" or "PacerStrategyTargetsScroll" or "PacerCycleScroll")
        {
            var frame=new Border{Padding=new Thickness(18,12),Child=editor,HorizontalAlignment=HorizontalAlignment.Stretch,VerticalAlignment=VerticalAlignment.Top};
            var viewport=new ScrollViewer{Name=name,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,HorizontalContentAlignment=HorizontalAlignment.Stretch,Content=frame};
            viewport.SizeChanged+=(_,args)=>{if(args.NewSize.Width>0)frame.Padding=new Thickness(args.NewSize.Width<620?8:18,12);};
            return viewport;
        }
        var card = new GlassCard
        {
            Content = editor,
            Margin = new Thickness(18),
            Padding = new Thickness(24),
            MaxWidth = 1080,
            HorizontalAlignment = HorizontalAlignment.Stretch,
            VerticalAlignment = VerticalAlignment.Top,
            IsAnimated = false,
            IsOpaque = true,
            CornerRadius = new CornerRadius(14)
        };
        var scroll = new ScrollViewer
        {
            Name = name,
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            HorizontalContentAlignment = HorizontalAlignment.Stretch,
            Content = card
        };
        bool? lastNarrow = null;
        scroll.SizeChanged += (_, args) =>
        {
            if (args.NewSize.Width <= 0) return;
            var narrow = PacerLayoutGuard.NextNarrow(args.NewSize.Width, 620, lastNarrow, 24);
            if (lastNarrow == narrow) return;
            lastNarrow = narrow;
            card.Margin = new Thickness(narrow ? 8 : 18);
            card.Padding = new Thickness(narrow ? 12 : 24);
        };
        return scroll;
    }
}
