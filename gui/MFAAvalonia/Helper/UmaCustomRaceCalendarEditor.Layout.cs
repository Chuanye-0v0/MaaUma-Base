using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Rectangle = Avalonia.Controls.Shapes.Rectangle;
using Shape = Avalonia.Controls.Shapes.Shape;
using Avalonia.Collections;
using Avalonia.Input;
using Avalonia.Input.Platform;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaCustomRaceCalendarEditor
{
    public UmaCustomRaceCalendarEditor(JObject options, string kind, string prefix, Action onChanged, bool uaf=false)
    {
        this.options = options;
        this.kind = kind;
        this.prefix = prefix;
        this.onChanged = onChanged;
        Name = prefix + "CustomRaceCalendarEditor";
        Spacing = 10;
        PacerPolishTheme.Install(this);
        PacerPolishTheme.Bind(this, Avalonia.Controls.Documents.TextElement.ForegroundProperty, PacerPolishTheme.Text);

        this.uaf=uaf;
        fixedGoals=uaf?UafFixedGoals(options.SelectToken("setup.character_id")?.ToString()):LarcFixedGoals;
        catalog=uaf?UafCatalog(fixedGoals):LoadCatalog(AppContext.BaseDirectory);
        byId = catalog.ToDictionary(r => r.RaceId, StringComparer.Ordinal);
        byOrdinal = catalog
            .GroupBy(r => r.LarcOrdinal)
            .ToDictionary(
                g => g.Key,
                g => g.OrderBy(r => GradeRank(r.Grade))
                      .ThenByDescending(r => r.FanRequirement)
                      .ThenBy(r => r.NameZhCn, StringComparer.Ordinal)
                      .ToArray());
        navigableOrdinals = Enumerable.Range(12, uaf?60:55)
            .Where(o => fixedGoals.ContainsKey(o) || (byOrdinal.TryGetValue(o, out var list) && list.Any(r => r.LarcSelectable)))
            .ToArray();
        presets = LoadPresets(AppContext.BaseDirectory);
        if (uaf)
        {
            var goalRows = new JArray();
            var cid = options.SelectToken("setup.character_id")?.ToString();
            if (!string.IsNullOrEmpty(cid))
            {
                var found = UmaUafPreviewCatalog.Entries(AppContext.BaseDirectory, "goals.json")
                    .FirstOrDefault(d => d["card_id"]?.ToString() == cid)?["goals"] as JArray;
                if (found != null) goalRows = found;
            }
            var p23 = UafRunOptions.Preset213RaceIds(AppContext.BaseDirectory, "parent_23g1_standard_213", goalRows)
                .OrderBy(kv => kv.Key).Select(kv => kv.Value).ToArray();
            var p22 = UafRunOptions.Preset213RaceIds(AppContext.BaseDirectory, "parent_22g1_camp_or_treasure_213", goalRows)
                .OrderBy(kv => kv.Key).Select(kv => kv.Value).ToArray();
            var uafPresets = new List<UmaRaceSchedulePreset>();
            if (p23.Length > 0)
                uafPresets.Add(new UmaRaceSchedulePreset("uaf_213_23g1", "2+1+3 通用 23G1 种马赛程", "R3", "高级秋季 T68 留空断连战；锁高级宝冢时自动去重 T35。", "草/泥中长种马", p23));
            if (p22.Length > 0)
                uafPresets.Add(new UmaRaceSchedulePreset("uaf_213_22g1", "2+1+3 夏合宿/宝藏赛 22G1", "R3", "腾出 T36 夏合宿首日泥地德比，冲 UE 或置换专属赛。", "通用冲 UE 种马", p22));
            var pair = catalog.Where(r=>r.Grade=="Pre-OP" && r.Surface=="dirt" && r.DistanceM==1600
                    && r.YearIndex==1 && r.LarcSelectable)
                .OrderBy(r=>r.LarcOrdinal).Select(r=>r.RaceId).ToArray();
            if (pair.Length==2)
                uafPresets.Add(new UmaRaceSchedulePreset("uaf_junior_dirt_mile", "初级泥地两场 · 东京英里", "Pre-OP",
                    "补入初级年 10 月上半和 11 月下半两场东京泥地 1600 米，保留已排赛事。需各自赢下才计入两胜。",
                    "醒目飞鹰等泥地英里适性角色", pair));
            if (uafPresets.Count > 0)
                presets = uafPresets.Concat(presets).ToArray();
        }
        specialTargets = LoadSpecialTargets(AppContext.BaseDirectory);

        LoadStateFromOptions();
        PickInitialActiveLocation();

        // 1. Compact Top Running-Style Bar (Default Style + Scenario Key Races on 1 compact strip)
        var styleCard = new Border
        {
            BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(10),
            Padding = new Thickness(12, 7),
            Name = prefix + "RaceStyleSettingsRow",
        };
        PacerPolishTheme.Bind(styleCard, Border.BackgroundProperty, PacerPolishTheme.Panel);
        PacerPolishTheme.Bind(styleCard, Border.BorderBrushProperty, PacerPolishTheme.Line);
        var styleWrap = new WrapPanel { VerticalAlignment = VerticalAlignment.Center };

        var defaultBlock = new StackPanel
        {
            Orientation = Orientation.Horizontal,
            Spacing = 6,
            Margin = new Thickness(0, 1, 12, 1),
            VerticalAlignment = VerticalAlignment.Center,
        };
        defaultBlock.Children.Add(PacerPolishTheme.TextBlock("默认跑法", PacerPolishTheme.HintSize));

        var currentStyle = NormalizeRunningStyle((string?)options["running_style"]) ?? "keep";
        var initialStyleIdx = Math.Max(0, Array.FindIndex(RunningStyles, s => s.Id == currentStyle));
        styleCombo = new ComboBox
        {
            Name = prefix + "RunningStyleCombo",
            ItemsSource = RunningStyles.Select(s => s.Label).ToArray(),
            SelectedIndex = initialStyleIdx,
            MinWidth = 148,
            Height = 32,
            MinHeight = 0,
            Padding = new Thickness(8, 3),
            FontSize = 13,
            VerticalAlignment = VerticalAlignment.Center,
        };
        styleCombo.SelectionChanged += (_, _) =>
        {
            if (suppressEvents || styleCombo.SelectedIndex < 0 || styleCombo.SelectedIndex >= RunningStyles.Length)
                return;
            var picked = RunningStyles[styleCombo.SelectedIndex].Id;
            if (picked == "keep" && options["running_style"] == null)
                return;
            options["running_style"] = picked;
            SetStatus("默认比赛跑法已设为「" + RunningStyles[styleCombo.SelectedIndex].Label + "」，请保存配置。");
            this.onChanged();
        };
        defaultBlock.Children.Add(styleCombo);
        styleWrap.Children.Add(defaultBlock);

        var visibleSpecials = kind == "cut"
            ? specialTargets.Where(t => t.Id == "scenario.debut").ToArray()
            : specialTargets;
        if (!uaf && visibleSpecials.Length > 0)
        {
            var specialsWrap = new WrapPanel { VerticalAlignment = VerticalAlignment.Center };
            var specialTitle = PacerPolishTheme.TextBlock(kind == "cut" ? "特定比赛" : "关键战跑法", PacerPolishTheme.HintSize, PacerPolishTheme.Sub);
            specialTitle.Margin = new Thickness(0, 1, 9, 1);
            specialsWrap.Children.Add(specialTitle);
            foreach (var sp in visibleSpecials)
            {
                var curOverride = raceRunningStyles.TryGetValue(sp.Id, out var ov) ? ov : "inherit";
                var idx = Math.Max(0, Array.FindIndex(PerRaceRunningStyles, p => p.Id == curOverride));
                var spCombo = new ComboBox
                {
                    Name = prefix + "SpecialStyle_" + SanitizeId(sp.Id),
                    Tag = sp.Id,
                    ItemsSource = PerRaceRunningStyles.Select(ShortStyleChoiceLabel).ToArray(),
                    SelectedIndex = idx,
                    MinWidth = 76,
                    Height = 32,
                    MinHeight = 0,
                    Padding = new Thickness(6, 3),
                    FontSize = 12,
                    VerticalAlignment = VerticalAlignment.Center,
                };
                var capturedTarget = sp;
                spCombo.SelectionChanged += (_, _) =>
                {
                    if (suppressEvents || spCombo.SelectedIndex < 0 || spCombo.SelectedIndex >= PerRaceRunningStyles.Length)
                        return;
                    var pickedId = PerRaceRunningStyles[spCombo.SelectedIndex].Id;
                    SetPerRaceRunningStyle(capturedTarget.Id, pickedId, capturedTarget.ShortZh);
                };
                specialCombos[sp.Id] = spCombo;
                var spItem = new StackPanel
                {
                    Orientation = Orientation.Horizontal,
                    Spacing = 4,
                    Margin = new Thickness(0, 1, 8, 1),
                    VerticalAlignment = VerticalAlignment.Center,
                    Children =
                    {
                        PacerPolishTheme.TextBlock(sp.ShortZh, 12, PacerPolishTheme.Sub),
                        spCombo,
                    },
                };
                ToolTip.SetTip(spItem, sp.LabelZh + "：" + sp.HintZh);
                specialsWrap.Children.Add(spItem);
            }
            styleWrap.Children.Add(specialsWrap);
        }

        if (uaf)
            styleWrap.Children.Add(PacerPolishTheme.TextBlock("目标赛和加赛可单独设置。选“保持游戏当前”时，本场不切换跑法。",
                PacerPolishTheme.HintSize, PacerPolishTheme.Sub));
        styleCard.Child = styleWrap;
        if(uaf)
        {
            var falcon=options.SelectToken("setup.character_id")?.ToString() is "104601" or "104602";
            Children.Add(new TextBlock{Text=falcon
                ? "醒目飞鹰的第二项目标需要两胜。可套用「初级泥地两场」，或在初级年 10 月至 12 月选择 Pre-OP。"
                : "个人目标按游戏实际安排执行。初级年泥地加赛可在级别中筛选 Pre-OP。",
                TextWrapping=TextWrapping.Wrap});
        }

        statusNote = Note("");
        statusNote.Name = prefix + "RaceEditorStatus";
        statusNote.FontSize = 11.5;
        statusNote.Opacity = 0.86;
        statusNote.IsVisible = false;

        if (kind != "career")
        {
            Children.Add(styleCard);
            Children.Add(Note("提示：自定义重赏加赛与内置攻略赛程请在「自动育成」步骤中配置。"));
            Children.Add(statusNote);
            return;
        }

        // 2. Preset selection first; the existing clipboard action lives with plan operations below.
        Button? pastePresetBtn = null;
        if (presets.Length > 0)
        {
            var presetRow = new Grid { ColumnDefinitions = new ColumnDefinitions("Auto,*,Auto,Auto"), ColumnSpacing = 9 };
            presetRow.Children.Add(PacerPolishTheme.TextBlock("攻略赛程", PacerPolishTheme.HintSize, PacerPolishTheme.Sub));
            presetCombo = new ComboBox
            {
                Name = prefix + "PresetScheduleCombo",
                ItemsSource = presets.Select(p => $"[{p.TagZh}] {p.TitleZh}").ToArray(),
                SelectedIndex = 1 < presets.Length ? 1 : 0,
                Height = 36,
                MinHeight = 0,
                Padding = new Thickness(9, 4),
                FontSize = 14,
                HorizontalAlignment = HorizontalAlignment.Stretch,
            };
            Grid.SetColumn(presetCombo, 1);
            presetRow.Children.Add(presetCombo);

            var presetInfo = new Button
            {
                Name = prefix + "PresetScheduleInfo", Content = "ⓘ",
                Background = Brushes.Transparent, BorderThickness = new Thickness(0),
                Width = 34, MinWidth = 0, Height = 36, MinHeight = 0,
                Padding = new Thickness(0), FontSize = 18,
                HorizontalContentAlignment = HorizontalAlignment.Center,
                VerticalContentAlignment = VerticalAlignment.Center,
            };
            PacerPolishTheme.Bind(presetInfo, Button.ForegroundProperty, PacerPolishTheme.Sub);
            Grid.SetColumn(presetInfo, 2);
            presetRow.Children.Add(presetInfo);

            var applyPresetBtn = new Button
            {
                Name = prefix + "ApplyPresetScheduleBtn", Content = "套用此赛程",
            };
            PacerPolishTheme.Primary(applyPresetBtn);
            Grid.SetColumn(applyPresetBtn, 3);
            presetRow.Children.Add(applyPresetBtn);

            pastePresetBtn = new Button
            {
                Name = prefix + "PasteSchedulePresetBtn", Content = "粘贴种马赛程预设",
            };
            PacerPolishTheme.Secondary(pastePresetBtn);
            pastePresetBtn.FontSize = 12;
            pastePresetBtn.Padding = new Thickness(8, 5);
            ToolTip.SetTip(pastePresetBtn, uaf ? "导入种马规划器中的加赛场次。跑法沿用游戏内设置。" : "从种马规划器点击“复制 Pacer 参赛预设”后，点击此处直接导入参赛场次与默认跑法");

            void RefreshPresetDesc()
            {
                if (presetCombo.SelectedIndex < 0 || presetCombo.SelectedIndex >= presets.Length) return;
                var p = presets[presetCombo.SelectedIndex];
                ToolTip.SetTip(presetInfo, $"适用：{p.RecommendedAptitudeZh}\n{p.DescriptionZh}");
            }
            RefreshPresetDesc();
            presetCombo.SelectionChanged += (_, _) => RefreshPresetDesc();
            applyPresetBtn.Click += (_, _) =>
            {
                if (presetCombo.SelectedIndex < 0 || presetCombo.SelectedIndex >= presets.Length) return;
                ApplySchedulePreset(presets[presetCombo.SelectedIndex]);
            };
            pastePresetBtn.Click += async (_, _) => await PasteSchedulePresetAsync();
            Children.Add(PacerPolishTheme.Card(presetRow, 12));
        }
        Children.Add(styleCard);

        // 3. Responsive 2-Pane Split View: Left 参赛计划 (4x6 Grid) | Right 参赛设定 + 我的参赛计划 + 全局搜赛
        var splitGrid = new Grid
        {
            Name = prefix + "CalendarSplitGrid",
            ColumnDefinitions = new ColumnDefinitions("1.14*,1*"),
            ColumnSpacing = 12,
            RowSpacing = 12,
        };

        // --- LEFT PANE: 参赛计划 Card ---
        var leftCard = new Border
        {
            BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(12),
            Padding = new Thickness(4, 3),
            VerticalAlignment = VerticalAlignment.Top,
        };
        PacerPolishTheme.Bind(leftCard, Border.BackgroundProperty, PacerPolishTheme.Panel);
        PacerPolishTheme.Bind(leftCard, Border.BorderBrushProperty, PacerPolishTheme.Line);
        var leftRoot = new Grid { RowDefinitions = new RowDefinitions("Auto,Auto,Auto,Auto") };

        // Left Header Bar (Green Banner)
        var leftHeader = new Border
        {
            CornerRadius = new CornerRadius(9, 9, 0, 0),
            Padding = new Thickness(11, 8),
        };
        var leftHeaderGrid = new Grid { ColumnDefinitions = new ColumnDefinitions("*,Auto") };
        var leftTitle = PacerPolishTheme.TextBlock("参赛计划", PacerPolishTheme.SectionSize);
        leftTitle.FontWeight = FontWeight.SemiBold;
        leftHeaderGrid.Children.Add(leftTitle);
        selectedCountBadge = new TextBlock
        {
            Name = prefix + "SelectedCountBadge",
            FontSize = 13,
            FontWeight = FontWeight.SemiBold,
            VerticalAlignment = VerticalAlignment.Center,
        };
        PacerPolishTheme.Bind(selectedCountBadge, TextBlock.ForegroundProperty, PacerPolishTheme.Ok);
        Grid.SetColumn(selectedCountBadge, 1);
        leftHeaderGrid.Children.Add(selectedCountBadge);
        leftHeader.Child = leftHeaderGrid;
        leftRoot.Children.Add(leftHeader);

        // 3-Year Segmented Tab Bar
        var tabsTrack = new Border
        {
            Name = prefix + "CalYearTabs",
            BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(8),
            Padding = new Thickness(3),
            Margin = new Thickness(8, 1, 8, 5),
        };
        PacerPolishTheme.Bind(tabsTrack, Border.BackgroundProperty, PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(tabsTrack, Border.BorderBrushProperty, PacerPolishTheme.Line);
        var tabsGrid = new UniformGrid { Columns = 3, Rows = 1 };
        for (var y = 1; y <= 3; y++)
        {
            var capturedYear = y;
            var btn = new Button
            {
                Name = prefix + "CalYearTab" + y,
                Content = YearTabName(y),
                Height = 30,
                MinHeight = 0,
                Padding = new Thickness(6, 0),
                CornerRadius = new CornerRadius(6),
                BorderThickness = new Thickness(1),
                FontSize = 13,
                HorizontalAlignment = HorizontalAlignment.Stretch,
                HorizontalContentAlignment = HorizontalAlignment.Center,
                VerticalContentAlignment = VerticalAlignment.Center,
            };
            btn.Click += (_, _) =>
            {
                activeYear = capturedYear;
                EnsureActiveOrdinalMatchesYear();
                RefreshAll();
            };
            yearTabButtons[y - 1] = btn;
            tabsGrid.Children.Add(btn);
        }
        tabsTrack.Child = tabsGrid;
        Grid.SetRow(tabsTrack, 1);
        leftRoot.Children.Add(tabsTrack);

        // 4x6 Half-Month Calendar Grid
        calGrid = new UniformGrid
        {
            Name = prefix + "CalGrid",
            Columns = 4,
            Rows = 6,
            Margin = new Thickness(7, 1, 7, 2),
        };
        Grid.SetRow(calGrid, 2);
        leftRoot.Children.Add(calGrid);

        // Legend belongs below the calendar, with the existing whole-plan actions underneath.
        var footer = new StackPanel { Spacing = 5, Margin = new Thickness(10, 4, 10, 7) };
        var legend = new WrapPanel { Name = prefix + "CalLegend", VerticalAlignment = VerticalAlignment.Center };
        legend.Children.Add(LegendItem("目标赛", GoalTagBg));
        legend.Children.Add(LegendItem("已排加赛", G1BannerBrush));
        if(!uaf)legend.Children.Add(LegendItem("远征", null));
        legend.Children.Add(LegendItem("可加赛", null, dashed: true));
        footer.Children.Add(legend);

        var leftFooter = new Grid
        {
            ColumnDefinitions = new ColumnDefinitions("*,Auto"),
            ColumnSpacing = 6,
        };
        clearAllButton = new Button
        {
            Name = prefix + "ClearAllRaces",
            Content = "清空加赛",
        };
        PacerPolishTheme.Secondary(clearAllButton);
        clearAllButton.FontSize = 12; clearAllButton.Padding = new Thickness(8, 5);
        ToolTip.SetTip(clearAllButton, "清空所有年份的自定义加赛；剧本目标赛不变。");
        clearAllButton.Click += (_, _) =>
        {
            if (selectedRaceIds.Count == 0) return;
            foreach (var oldId in selectedRaceIds.ToArray())
                raceRunningStyles.Remove(oldId);
            selectedRaceIds.Clear();
            WriteStateToOptions();
            SetStatus("已清空全部自定义加赛，请保存配置。");
            RefreshAll();
            this.onChanged();
        };
        streakBadge = PacerPolishTheme.TextBlock("", 12, PacerPolishTheme.Sub);
        streakBadge.TextWrapping = TextWrapping.Wrap;
        leftFooter.Children.Add(streakBadge);
        var buttons = new WrapPanel { HorizontalAlignment = HorizontalAlignment.Right };
        if (pastePresetBtn != null) buttons.Children.Add(pastePresetBtn);
        buttons.Children.Add(clearAllButton);
        Grid.SetColumn(buttons, 1);
        leftFooter.Children.Add(buttons);
        footer.Children.Add(leftFooter);
        Grid.SetRow(footer, 3);
        leftRoot.Children.Add(footer);
        leftCard.Child = leftRoot;
        splitGrid.Children.Add(leftCard);

        // --- RIGHT PANE: 参赛设定 Card ---
        var rightCard = new Border
        {
            BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(12),
            VerticalAlignment = VerticalAlignment.Top,
        };
        PacerPolishTheme.Bind(rightCard, Border.BackgroundProperty, PacerPolishTheme.Panel);
        PacerPolishTheme.Bind(rightCard, Border.BorderBrushProperty, PacerPolishTheme.Line);
        var rightRoot = new Grid { RowDefinitions = new RowDefinitions("Auto,*") };

        // Right Header Tabs
        var rightHeader = new Border
        {
            BorderThickness = new Thickness(0, 0, 0, 1),
            CornerRadius = new CornerRadius(9, 9, 0, 0),
            Padding = new Thickness(8, 6),
        };
        PacerPolishTheme.Bind(rightHeader, Border.BackgroundProperty, PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(rightHeader, Border.BorderBrushProperty, PacerPolishTheme.Line);
        var rightTabRow = new UniformGrid { Columns = 3, Rows = 1 };
        rightTabTurnBtn = RightModeTabButton(prefix + "RightTabTurn", "参赛设定", 0);
        rightTabSelectedBtn = RightModeTabButton(prefix + "RightTabSelected", "自选加赛 (0)", 1);
        rightTabSearchBtn = RightModeTabButton(prefix + "RightTabSearch", "全局搜赛", 2);
        rightTabRow.Children.Add(rightTabTurnBtn);
        rightTabRow.Children.Add(rightTabSelectedBtn);
        rightTabRow.Children.Add(rightTabSearchBtn);
        rightHeader.Child = rightTabRow;
        rightRoot.Children.Add(rightHeader);

        rightBodyHost = new ContentControl
        {
            Padding = new Thickness(10, 8, 10, 10),
            HorizontalContentAlignment = HorizontalAlignment.Stretch,
            VerticalContentAlignment = VerticalAlignment.Stretch,
        };
        Grid.SetRow(rightBodyHost, 1);
        rightRoot.Children.Add(rightBodyHost);
        rightCard.Child = rightRoot;

        // Build View 1: 参赛设定
        turnViewPanel = new StackPanel { Spacing = 8 };
        var turnNavGrid = new Grid
        {
            ColumnDefinitions = new ColumnDefinitions("Auto,Auto,*,Auto,Auto"),
            ColumnSpacing = 6,
            VerticalAlignment = VerticalAlignment.Center,
        };
        prevYearTurnBtn = NavButton(prefix + "PrevYearTurnBtn", "«", "跳至上一年份");
        prevTurnBtn = NavButton(prefix + "PrevTurnBtn", "‹", "上一回合");
        nextTurnBtn = NavButton(prefix + "NextTurnBtn", "›", "下一回合");
        nextYearTurnBtn = NavButton(prefix + "NextYearTurnBtn", "»", "跳至下一年份");

        prevYearTurnBtn.Click += (_, _) => StepYear(-1);
        prevTurnBtn.Click += (_, _) => StepTurn(-1);
        nextTurnBtn.Click += (_, _) => StepTurn(1);
        nextYearTurnBtn.Click += (_, _) => StepYear(1);

        var titleStack = new StackPanel
        {
            Spacing = 1,
            HorizontalAlignment = HorizontalAlignment.Center,
            VerticalAlignment = VerticalAlignment.Center,
        };
        activeTurnTitle = new TextBlock
        {
            Name = prefix + "ActiveTurnTitle",
            FontSize = 17,
            FontWeight = FontWeight.SemiBold,
            HorizontalAlignment = HorizontalAlignment.Center,
            TextWrapping = TextWrapping.Wrap,
        };
        PacerPolishTheme.Bind(activeTurnTitle, TextBlock.ForegroundProperty, PacerPolishTheme.Text);
        activeTurnSubText = new TextBlock
        {
            FontSize = 12,
            TextWrapping = TextWrapping.Wrap,
            HorizontalAlignment = HorizontalAlignment.Center,
        };
        PacerPolishTheme.Bind(activeTurnSubText, TextBlock.ForegroundProperty, PacerPolishTheme.Sub);
        titleStack.Children.Add(activeTurnTitle);
        titleStack.Children.Add(activeTurnSubText);

        turnNavGrid.Children.Add(prevYearTurnBtn);
        Grid.SetColumn(prevTurnBtn, 1);
        turnNavGrid.Children.Add(prevTurnBtn);
        Grid.SetColumn(titleStack, 2);
        turnNavGrid.Children.Add(titleStack);
        Grid.SetColumn(nextTurnBtn, 3);
        turnNavGrid.Children.Add(nextTurnBtn);
        Grid.SetColumn(nextYearTurnBtn, 4);
        turnNavGrid.Children.Add(nextYearTurnBtn);
        turnViewPanel.Children.Add(turnNavGrid);

        showTurnConflictsCheck = new CheckBox
        {
            Name = prefix + "ShowTurnConflictsCheck",
            Content = "显示本回合不可选冲突赛事",
            IsChecked = false,
            FontSize = 11.5,
            Opacity = 0.85,
            IsVisible = false,
        };
        showTurnConflictsCheck.IsCheckedChanged += (_, _) => { if (!suppressEvents && rightMode == 0) RefreshTurnView(); };
        turnViewPanel.Children.Add(showTurnConflictsCheck);

        activeTurnListPanel = new StackPanel { Name = prefix + "ActiveTurnListPanel", Spacing = 5 };
        var turnScroll = new ScrollViewer
        {
            Content = activeTurnListPanel,
            MaxHeight = 290,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
        };
        turnViewPanel.Children.Add(turnScroll);

        // Build View 2: 我的参赛计划
        myPlanViewPanel = new StackPanel { Spacing = 8 };
        myPlanListPanel = new StackPanel { Name = prefix + "MyPlanListPanel", Spacing = 5 };
        var myPlanScroll = new ScrollViewer
        {
            Content = myPlanListPanel,
            MaxHeight = 335,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
        };
        myPlanViewPanel.Children.Add(myPlanScroll);

        // Build View 3: 全局搜赛
        searchViewPanel = new StackPanel { Spacing = 6 };
        var searchRow = new Grid { ColumnDefinitions = new ColumnDefinitions("*,Auto"), ColumnSpacing = 6 };
        searchBox = new TextBox
        {
            Name = prefix + "RaceSearchBox",
            Watermark = "搜索赛事简称或马场（如：金鯱、有马、安田、东京）...",
            Height = 30,
            MinHeight = 0,
            FontSize = 12,
            VerticalContentAlignment = VerticalAlignment.Center,
        };
        searchRow.Children.Add(searchBox);
        var resetFiltersButton = new Button
        {
            Name = prefix + "ResetFiltersButton",
            Content = "重置",
            Height = 30,
            MinHeight = 0,
            Padding = new Thickness(10, 2),
            FontSize = 11.5,
        };
        Grid.SetColumn(resetFiltersButton, 1);
        searchRow.Children.Add(resetFiltersButton);
        searchViewPanel.Children.Add(searchRow);

        var filterWrap = new WrapPanel { Margin = new Thickness(0) };
        yearFilter = FilterCombo(prefix + "YearFilter", new[] { "全部年份", "初级", "经典级", "高级" }, 92);
        gradeFilter = FilterCombo(prefix + "GradeFilter", uaf
            ? new[] { "全部级别", "G1", "G2", "G3", "Pre-OP" }
            : new[] { "全部级别", "G1", "G2", "G3" }, 103);
        surfaceFilter = FilterCombo(prefix + "SurfaceFilter", new[] { "全部场地", "草地", "泥地" }, 88);
        distanceFilter = FilterCombo(prefix + "DistanceFilter", new[] { "全部距离", "短距离", "英里", "中距离", "长距离" }, 96);
        showConflictsCheck = new CheckBox
        {
            Name = prefix + "ShowConflictsCheck",
            Content = "含剧本冲突赛事",
            IsChecked = false,
            FontSize = 11.5,
            Margin = new Thickness(2, 0, 0, 4),
            VerticalAlignment = VerticalAlignment.Center,
        };
        filterWrap.Children.Add(yearFilter);
        filterWrap.Children.Add(gradeFilter);
        filterWrap.Children.Add(surfaceFilter);
        filterWrap.Children.Add(distanceFilter);
        filterWrap.Children.Add(showConflictsCheck);
        searchViewPanel.Children.Add(filterWrap);

        searchBox.TextChanged += (_, _) => { if (!suppressEvents && rightMode == 2) RefreshRaceList(); };
        yearFilter.SelectionChanged += (_, _) => { if (!suppressEvents && rightMode == 2) RefreshRaceList(); };
        gradeFilter.SelectionChanged += (_, _) => { if (!suppressEvents && rightMode == 2) RefreshRaceList(); };
        surfaceFilter.SelectionChanged += (_, _) => { if (!suppressEvents && rightMode == 2) RefreshRaceList(); };
        distanceFilter.SelectionChanged += (_, _) => { if (!suppressEvents && rightMode == 2) RefreshRaceList(); };
        showConflictsCheck.IsCheckedChanged += (_, _) => { if (!suppressEvents && rightMode == 2) RefreshRaceList(); };
        resetFiltersButton.Click += (_, _) =>
        {
            suppressEvents = true;
            searchBox.Text = "";
            yearFilter.SelectedIndex = 0;
            gradeFilter.SelectedIndex = 0;
            surfaceFilter.SelectedIndex = 0;
            distanceFilter.SelectedIndex = 0;
            showConflictsCheck.IsChecked = false;
            suppressEvents = false;
            if (rightMode == 2) RefreshRaceList();
        };

        filterSummaryText = Note("");
        filterSummaryText.Name = prefix + "FilterResultSummary";
        filterSummaryText.FontSize = 11.5;
        filterSummaryText.Opacity = 0.8;
        searchViewPanel.Children.Add(filterSummaryText);

        raceListPanel = new StackPanel { Name = prefix + "RaceListPanel", Spacing = 5 };
        var listScroll = new ScrollViewer
        {
            Name = prefix + "RaceListScroll",
            Content = raceListPanel,
            MaxHeight = 220,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
        };
        searchViewPanel.Children.Add(listScroll);

        Grid.SetColumn(rightCard, 1);
        splitGrid.Children.Add(rightCard);

        // Responsive collapse for narrow panes
        bool? stacked = null;
        splitGrid.SizeChanged += (_, args) =>
        {
            if (args.NewSize.Width <= 0) return;
            var wantStacked = PacerLayoutGuard.NextNarrow(args.NewSize.Width, 760, stacked, 24);
            if (wantStacked == stacked) return;
            stacked = wantStacked;
            if (wantStacked)
            {
                splitGrid.ColumnDefinitions = new ColumnDefinitions("*");
                splitGrid.RowDefinitions = new RowDefinitions("Auto,Auto");
                Grid.SetColumn(leftCard, 0);
                Grid.SetRow(leftCard, 0);
                Grid.SetColumn(rightCard, 0);
                Grid.SetRow(rightCard, 1);
            }
            else
            {
                splitGrid.ColumnDefinitions = new ColumnDefinitions("1.14*,1*");
                splitGrid.RowDefinitions = new RowDefinitions("Auto");
                Grid.SetColumn(leftCard, 0);
                Grid.SetRow(leftCard, 0);
                Grid.SetColumn(rightCard, 1);
                Grid.SetRow(rightCard, 0);
            }
        };

        Children.Add(splitGrid);
        ToolTip.SetTip(splitGrid, uaf?"同一回合最多排一场加赛。个人目标优先，请注意体力和连战。":"同一回合最多排一场加赛，未解锁或粉丝不足会自动返回继续训练。");
        Children.Add(statusNote);

        RefreshAll();
    }

    private Button RightModeTabButton(string name, string label, int targetMode)
    {
        var btn = new Button
        {
            Name = name,
            Content = label,
            Height = 28,
            MinHeight = 0,
            Padding = new Thickness(6, 0),
            Margin = new Thickness(2, 0),
            CornerRadius = new CornerRadius(6),
            BorderThickness = new Thickness(1),
            FontSize = 12,
            HorizontalAlignment = HorizontalAlignment.Stretch,
            HorizontalContentAlignment = HorizontalAlignment.Center,
            VerticalContentAlignment = VerticalAlignment.Center,
        };
        btn.Click += (_, _) =>
        {
            rightMode = targetMode;
            RefreshCalendar();
            RefreshRightPane();
        };
        return btn;
    }

    private static Button NavButton(string name, string symbol, string tip)
    {
        var btn = new Button
        {
            Name = name,
            Content = symbol,
            Width = 28,
            Height = 28,
            MinWidth = 0,
            MinHeight = 0,
            Padding = new Thickness(0),
            CornerRadius = new CornerRadius(14),
            FontSize = 13,
            FontWeight = FontWeight.Bold,
            HorizontalContentAlignment = HorizontalAlignment.Center,
            VerticalContentAlignment = VerticalAlignment.Center,
        };
        ToolTip.SetTip(btn, tip);
        return btn;
    }

    private static ComboBox FilterCombo(string name, string[] items, double width) => new()
    {
        Name = name,
        ItemsSource = items,
        SelectedIndex = 0,
        MinWidth = width,
        Height = 28,
        MinHeight = 0,
        FontSize = 11.5,
        Margin = new Thickness(0, 0, 6, 4),
    };

    private static TextBlock Note(string text) => new()
    {
        Text = text,
        TextWrapping = TextWrapping.Wrap,
        FontSize = 12,
    };
}
