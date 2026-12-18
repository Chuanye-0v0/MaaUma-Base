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
    private enum ConfigPage { Deck, Strategy, Cycle, Events, Skills, Races }

    private static (Grid Hub, Action<int> SelectTab) BuildConfigurationHub(
        UmaPacerView runtime, EventPreferenceEditor preferences, Control midSkills, UmaWorkflowLibraryView? libView)
    {
        preferences.IsExpanded=true;
        var pages=new EventSettingsTabs(preferences,midSkills,runtime.WorkflowCustomRacesPage);
        static Control Page(Control? content,string name)=>content!=null?Settings(content,name):new Border();
        (string Name,string Label,Control Page,Control? Visibility,Action? OnActivate)[] specs=
        [
            ("PacerConfigTabDeck","马娘与卡组",Page(runtime.WorkflowDeckPage,"PacerDeckScroll"),null,null),
            ("PacerConfigTabStrategy","目标与策略",Page(runtime.WorkflowStrategyTargetsPage,"PacerStrategyTargetsScroll"),null,null),
            ("PacerConfigTabCycle","育成条件",Page(runtime.WorkflowCyclePage,"PacerCycleScroll"),null,null),
            ("PacerConfigTabEvents","事件偏好",pages,null,pages.ShowEvents),
            ("PacerConfigTabSkills","技能学习",pages,null,pages.ShowMidSkills),
            ("PacerConfigTabRaces","赛程与跑法",pages,null,pages.ShowRaces)
        ];
        var (hub,select)=BuildSubHub("PacerConfigurationHub","PacerConfigTabBar",specs,
            index=>libView?.CommitConfigPage(index)??true);
        var bar=hub.Children.OfType<GlassCard>().Single();
        var buttons=((Panel)bar.Content!).Children.OfType<Button>().ToArray();
        buttons[(int)ConfigPage.Skills].IsVisible=pages.HasSkills;
        buttons[(int)ConfigPage.Races].IsVisible=pages.HasRaces;
        var badges=new Border[buttons.Length];
        var labels=new TextBlock[buttons.Length];
        var counts=new int[buttons.Length];
        for(int i=0;i<buttons.Length;i++)
        {
            labels[i]=new TextBlock { Text=specs[i].Label, FontSize=15, VerticalAlignment=VerticalAlignment.Center };
            badges[i]=new Border { IsVisible=false, CornerRadius=new CornerRadius(8),
                Padding=new Thickness(5,1),VerticalAlignment=VerticalAlignment.Center,
                Child=PacerPolishTheme.TextBlock("",12,PacerPolishTheme.Warn) };
            PacerPolishTheme.Bind(badges[i],Border.BackgroundProperty,PacerPolishTheme.WarnSoft);
            buttons[i].Content=new StackPanel {Orientation=Orientation.Horizontal,Spacing=4,
                VerticalAlignment=VerticalAlignment.Center,Children={labels[i],badges[i]}};
        }
        void LayoutTabs()
        {
            var width=bar.Bounds.Width;
            var compact=width is >0 and <1100;
            for(int i=0;i<buttons.Length;i++)
            {
                var n=counts[i];
                buttons[i].Padding=new Thickness(compact?6:12,0);
                labels[i].FontSize=compact?14:15;
                badges[i].IsVisible=n>0;
                ((TextBlock)badges[i].Child!).Text=compact?n.ToString():$"{n} 处修改";
                ToolTip.SetTip(buttons[i],n>0?$"{specs[i].Label} · {n} 处未保存修改":null);
            }
        }
        void UpdateBadges()
        {
            if(libView!=null)counts=libView.PolishConfigCounts();
            LayoutTabs();
        }
        if(libView!=null)libView.PolishDirtyChanged+=UpdateBadges;
        hub.Loaded+=(_,_)=>UpdateBadges();
        bar.SizeChanged+=(_,_)=>LayoutTabs();
        return (hub,select);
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
        (string Name, string Label, Control Page, Control? Visibility, Action? OnActivate)[] specs,
        Func<int,bool>? canLeave=null)
    {
        var config=hubName=="PacerConfigurationHub";
        var strategyStyle = hubName=="PacerStrategyHub";
        var tabBindings=new Dictionary<Button,IDisposable[]>();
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
            if (!buttons[index].IsVisible || (current!=index && canLeave?.Invoke(current)==false)) return;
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
                if(config||strategyStyle) {
                    if(tabBindings.TryGetValue(btn,out var oldBindings))foreach(var binding in oldBindings)binding.Dispose();
                    btn.Classes.Remove("Accent");btn.ClearValue(Button.BackgroundProperty);btn.ClearValue(Button.BorderBrushProperty);btn.ClearValue(Button.ForegroundProperty);
                    if(!active)btn.Background=Brushes.Transparent;
                    var bindings=new List<IDisposable>{btn.Bind(Button.BorderBrushProperty,new DynamicResourceExtension(active?PacerPolishTheme.Accent:PacerPolishTheme.Line)),
                        btn.Bind(Button.ForegroundProperty,new DynamicResourceExtension(active?PacerPolishTheme.Text:PacerPolishTheme.Sub))};
                    if(active)bindings.Add(btn.Bind(Button.BackgroundProperty,new DynamicResourceExtension(PacerPolishTheme.AccentSoft)));
                    tabBindings[btn]=bindings.ToArray();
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
            // A dirty edit shortens the deck viewport. Keep the same column widths
            // whether the bottom borrow settings need scrolling or not.
            var viewport=new ScrollViewer{
                Name=name,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,
                VerticalScrollBarVisibility=name=="PacerDeckScroll"?ScrollBarVisibility.Visible:ScrollBarVisibility.Auto,
                HorizontalContentAlignment=HorizontalAlignment.Stretch,Content=frame};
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
