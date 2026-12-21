using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Controls.Templates;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Avalonia.Platform.Storage;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>Modal configuration lifecycle manager: switch, delete, rename, clone (purify optional), or create blank pure profile.</summary>
public sealed class PacerProfileManagerWindow : Window
{
    public sealed record ProfileItemInfo(
        string Id,
        string Name,
        bool IsCurrent,
        string EquipmentSummary,
        IReadOnlyList<PurityReport> Reports);

    private readonly Func<IReadOnlyList<ProfileItemInfo>> readProfiles;
    private readonly Func<string, Task> onSwitchProfile;
    private readonly Func<string, Task> onDeleteProfile;
    private readonly Func<string, Task> onCreateBlank;
    private readonly Func<string, Task> onRenameCurrent;
    private readonly Func<string, bool, Task> onSaveAsCopy;
    private readonly Func<BuildPresetEntry, string, bool, Task>? onCreateFromPreset;
    private readonly Func<IReadOnlyList<BuildPresetEntry>>? readBuildPresets;
    private readonly Func<string, Task<string>>? onImportConfigPath;
    private readonly Func<string, Task<string>>? onExportConfigPath;
    private readonly Func<string>? readSuggestedExportName;
    private IReadOnlyList<BuildPresetEntry> buildPresets;

    private readonly StackPanel listPanel = new() { Name = "ProfileManagerList", Spacing = 8 };
    private readonly TextBox blankNameBox = new() { Name = "ProfileManagerBlankName", Watermark = "例如：中距离三速" };
    private readonly TextBox renameBox = new() { Name = "ProfileManagerRename", Watermark = "输入当前方案新名称" };
    private readonly TextBox copyNameBox = new() { Name = "ProfileManagerCopyName", Watermark = "留空自动生成副本名" };
    private readonly ContentControl presetCardHost = new()
    {
        Name = "ProfileManagerPresetHost",
        HorizontalContentAlignment = HorizontalAlignment.Stretch,
        IsVisible = false
    };
    private ComboBox? presetPicker;
    private TextBlock? presetSummaryText;
    private TextBox? presetNameBox;
    private CheckBox? presetPreserveDeckCheck;
    private Button? createPresetBtn;
    private readonly Button? importConfigBtn;
    private readonly Button? exportConfigBtn;
    private readonly CheckBox copyPurifyCheck = new()
    {
        Name = "ProfileManagerCopyPurify",
        Content = "另存时恢复默认权重和评分",
        IsChecked = false
    };
    private readonly TextBlock statusText = new()
    {
        Name = "ProfileManagerStatus",
        FontSize = 12,
        TextWrapping = TextWrapping.Wrap,
        Text = "每份方案独立保存，复制和导入时不沿用重抽、补给授权。"
    };
    private readonly Button createBlankBtn;
    private readonly Button renameBtn;
    private readonly Button saveAsBtn;
    private readonly Button closeBtn;
    private bool busy;

    public PacerProfileManagerWindow(
        string modeName,
        Func<IReadOnlyList<ProfileItemInfo>> readProfiles,
        Func<string, Task> onSwitchProfile,
        Func<string, Task> onDeleteProfile,
        Func<string, Task> onCreateBlank,
        Func<string, Task> onRenameCurrent,
        Func<string, bool, Task> onSaveAsCopy,
        IReadOnlyList<BuildPresetEntry>? buildPresets = null,
        Func<BuildPresetEntry, string, bool, Task>? onCreateFromPreset = null,
        Func<IReadOnlyList<BuildPresetEntry>>? readBuildPresets = null,
        Func<string, Task<string>>? onImportConfigPath = null,
        Func<string, Task<string>>? onExportConfigPath = null,
        Func<string>? readSuggestedExportName = null,
        Control? createType = null, Control? copyType = null)
    {
        this.readProfiles = readProfiles;
        this.onSwitchProfile = onSwitchProfile;
        this.onDeleteProfile = onDeleteProfile;
        this.onCreateBlank = onCreateBlank;
        this.onRenameCurrent = onRenameCurrent;
        this.onSaveAsCopy = onSaveAsCopy;
        this.readBuildPresets = readBuildPresets;
        this.onImportConfigPath = onImportConfigPath;
        this.onExportConfigPath = onExportConfigPath;
        this.readSuggestedExportName = readSuggestedExportName;
        this.buildPresets = readBuildPresets?.Invoke() ?? buildPresets ?? Array.Empty<BuildPresetEntry>();
        this.onCreateFromPreset = onCreateFromPreset;

        Title = modeName;
        Width = 780;
        Height = this.buildPresets.Count > 0 ? 780 : 660;
        MinWidth = 620;
        MinHeight = 500;
        WindowStartupLocation = WindowStartupLocation.CenterOwner;

        this.Bind(TemplatedControl.BackgroundProperty, new DynamicResourceExtension("SukiStrongBackground"));
        this.Bind(TemplatedControl.ForegroundProperty, new DynamicResourceExtension("SukiText"));
        statusText.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));

        closeBtn = new Button
        {
            Name = "ProfileManagerClose",
            Content = "关闭",
            Height = 32,
            Padding = new Thickness(14, 0),
            VerticalContentAlignment = VerticalAlignment.Center
        };
        PacerPolishTheme.Secondary(closeBtn);
        closeBtn.Click += (_, _) => Close();

        var headerActions = new StackPanel
        {
            Orientation = Orientation.Horizontal,
            Spacing = 8,
            VerticalAlignment = VerticalAlignment.Center
        };
        if (this.onImportConfigPath != null)
        {
            importConfigBtn = new Button
            {
                Name = "ProfileManagerImportConfig",
                Content = "导入配置",
                Height = 32,
                Padding = new Thickness(12, 0),
                VerticalContentAlignment = VerticalAlignment.Center
            };
            PacerPolishTheme.Secondary(importConfigBtn);
            ToolTip.SetTip(importConfigBtn, "导入培养方案 JSON，或只含此类 JSON 的 ZIP。");
            importConfigBtn.Click += async (_, _) => await RunAction(async () =>
            {
                var files = await StorageProvider.OpenFilePickerAsync(new FilePickerOpenOptions
                {
                    Title = "导入配置或配置包",
                    AllowMultiple = false,
                    FileTypeFilter = new[]
                    {
                        new FilePickerFileType("配置文件与配置包") { Patterns = new[] { "*.json", "*.zip" } },
                        new FilePickerFileType("配置文件 (.json)") { Patterns = new[] { "*.json" } },
                        new FilePickerFileType("配置包 (.zip)") { Patterns = new[] { "*.zip" } }
                    }
                });
                var localPath = files.FirstOrDefault()?.TryGetLocalPath();
                if (string.IsNullOrWhiteSpace(localPath))
                {
                    statusText.Text = "已取消导入配置。";
                    return;
                }
                var msg = await this.onImportConfigPath(localPath);
                RefreshPresets();
                RefreshList();
                statusText.Text = msg;
            });
            headerActions.Children.Add(importConfigBtn);
        }
        if (this.onExportConfigPath != null && !StrategyPackCatalog.IsSessionLaunch)
        {
            exportConfigBtn = new Button
            {
                Name = "ProfileManagerExportConfig",
                Content = "导出当前方案",
                Height = 32,
                Padding = new Thickness(12, 0),
                VerticalContentAlignment = VerticalAlignment.Center
            };
            PacerPolishTheme.Secondary(exportConfigBtn);
            ToolTip.SetTip(exportConfigBtn, "将当前培养方案导出为 .json 配置文件（自动清零体力药与萝卜消耗上限）");
            exportConfigBtn.Click += async (_, _) => await RunAction(async () =>
            {
                var suggested = PacerConfigTransfer.SanitizeFileName(this.readSuggestedExportName?.Invoke() ?? "培养方案");
                var file = await StorageProvider.SaveFilePickerAsync(new FilePickerSaveOptions
                {
                    Title = "导出当前方案",
                    SuggestedFileName = $"MaaUma-配置-{suggested}.json",
                    DefaultExtension = "json",
                    FileTypeChoices = new[]
                    {
                        new FilePickerFileType("配置文件 (.json)") { Patterns = new[] { "*.json" } }
                    }
                });
                var localPath = file?.TryGetLocalPath();
                if (string.IsNullOrWhiteSpace(localPath))
                {
                    statusText.Text = "已取消导出配置。";
                    return;
                }
                var msg = await this.onExportConfigPath(localPath);
                statusText.Text = msg;
            });
            headerActions.Children.Add(exportConfigBtn);
        }
        headerActions.Children.Add(closeBtn);

        var sub = new TextBlock
        {
            Text = "选择方案即可切换马娘、支援卡、赛程和学技设置。",
            FontSize = 12,
            TextWrapping = TextWrapping.Wrap
        };
        sub.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));

        var header = new Grid { ColumnDefinitions = new("*,Auto"), ColumnSpacing = 12 };
        header.Children.Add(new StackPanel
        {
            Spacing = 3,
            Children =
            {
                new TextBlock { Text = modeName, FontSize = 18, FontWeight = FontWeight.SemiBold },
                sub
            }
        });
        Grid.SetColumn(headerActions, 1);
        header.Children.Add(headerActions);

        var listScroll = new ScrollViewer
        {
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            MinHeight = 110,
            Content = listPanel
        };
        var listCard = new Border
        {
            CornerRadius = new CornerRadius(12),
            BorderThickness = new Thickness(1),
            Padding = new Thickness(12),
            Child = listScroll
        };
        listCard.Bind(Border.BorderBrushProperty, new DynamicResourceExtension("SukiControlBorderBrush"));

        createBlankBtn = new Button
        {
            Name = "ProfileManagerCreateBlank",
            Content = "创建并切换",
            Height = 34,
            Padding = new Thickness(14, 0),
            FontWeight = FontWeight.SemiBold,
            VerticalContentAlignment = VerticalAlignment.Center
        };
        PacerPolishTheme.Primary(createBlankBtn);
        createBlankBtn.Click += async (_, _) => await RunAction(async () =>
        {
            await this.onCreateBlank(blankNameBox.Text?.Trim() ?? "");
            blankNameBox.Text = "";
            RefreshList();
            statusText.Text = "已新建空白方案并切换为当前方案。";
        });

        var newDesc = new TextBlock
        {
            Text = "先选择方案类型，再填写名称。空白方案使用默认策略。",
            FontSize = 12,
            TextWrapping = TextWrapping.Wrap
        };
        newDesc.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));

        var leftCard = new Border
        {
            CornerRadius = new CornerRadius(12),
            BorderThickness = new Thickness(1.5),
            BorderBrush = new SolidColorBrush(Color.FromRgb(59, 130, 246)),
            Background = new SolidColorBrush(Color.FromArgb(18, 59, 130, 246)),
            Padding = new Thickness(14),
            Child = new StackPanel
            {
                Spacing = 8,
                Children =
                {
                    new TextBlock { Text = "+ 新建空白方案", FontSize = 14, FontWeight = FontWeight.SemiBold },
                    newDesc,
                    createType??new Border{IsVisible=false},
                    blankNameBox,
                    createBlankBtn
                }
            }
        };

        renameBtn = new Button
        {
            Name = "ProfileManagerRenameBtn",
            Content = "应用改名",
            Height = 32,
            Padding = new Thickness(12, 0),
            VerticalContentAlignment = VerticalAlignment.Center
        };
        renameBtn.Click += async (_, _) => await RunAction(async () =>
        {
            await this.onRenameCurrent(renameBox.Text?.Trim() ?? "");
            RefreshList();
            statusText.Text = "方案名称已更新。";
        });

        var renameRow = new Grid { ColumnDefinitions = new("*,Auto"), ColumnSpacing = 8 };
        renameRow.Children.Add(renameBox);
        Grid.SetColumn(renameBtn, 1);
        renameRow.Children.Add(renameBtn);

        saveAsBtn = new Button
        {
            Name = "ProfileManagerSaveAs",
            Content = "另存为新方案",
            Height = 32,
            Padding = new Thickness(12, 0),
            VerticalContentAlignment = VerticalAlignment.Center
        };
        saveAsBtn.Click += async (_, _) => await RunAction(async () =>
        {
            await this.onSaveAsCopy(copyNameBox.Text?.Trim() ?? "", copyPurifyCheck.IsChecked == true);
            copyNameBox.Text = "";
            RefreshList();
            statusText.Text = "已另存为独立新方案并切换。";
        });

        var copyRow = new Grid { ColumnDefinitions = new("*,Auto"), ColumnSpacing = 8 };
        copyRow.Children.Add(copyNameBox);
        Grid.SetColumn(saveAsBtn, 1);
        copyRow.Children.Add(saveAsBtn);

        var rightCard = new Border
        {
            CornerRadius = new CornerRadius(12),
            BorderThickness = new Thickness(1),
            Padding = new Thickness(14),
            Child = new StackPanel
            {
                Spacing = 8,
                Children =
                {
                    new TextBlock { Text = "重命名当前方案 / 另存副本", FontSize = 14, FontWeight = FontWeight.SemiBold },
                    renameRow,
                    copyType??new Border{IsVisible=false},
                    copyRow,
                    copyPurifyCheck
                }
            }
        };
        rightCard.Bind(Border.BorderBrushProperty, new DynamicResourceExtension("SukiControlBorderBrush"));

        var actionGrid = new Grid { ColumnDefinitions = new("*,*"), ColumnSpacing = 12 };
        actionGrid.Children.Add(leftCard);
        Grid.SetColumn(rightCard, 1);
        actionGrid.Children.Add(rightCard);

        var root = new Grid
        {
            Margin = new Thickness(22),
            RowDefinitions = new("Auto,*,Auto,Auto,Auto"),
            RowSpacing = 12
        };
        root.Children.Add(header);
        Grid.SetRow(listCard, 1);
        root.Children.Add(listCard);
        Grid.SetRow(actionGrid, 2);
        root.Children.Add(actionGrid);
        Grid.SetRow(presetCardHost, 3);
        root.Children.Add(presetCardHost);
        Grid.SetRow(statusText, 4);
        root.Children.Add(statusText);
        Content = new ScrollViewer {Content=root,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,
            VerticalScrollBarVisibility=ScrollBarVisibility.Auto};
        SizeChanged+=(_,_)=>listScroll.MaxHeight=Math.Max(128,Bounds.Height-400);

        RefreshPresets();
        RefreshList();
    }

    public void RefreshPresets()
    {
        if (this.readBuildPresets != null)
            this.buildPresets = this.readBuildPresets();

        if (this.buildPresets.Count == 0 || this.onCreateFromPreset == null)
        {
            presetPicker = null;
            presetSummaryText = null;
            presetNameBox = null;
            presetPreserveDeckCheck = null;
            createPresetBtn = null;
            presetCardHost.Content = null;
            presetCardHost.IsVisible = false;
            return;
        }

        presetPicker = new ComboBox
        {
            Name = "ProfileManagerPresetPicker",
            ItemsSource = this.buildPresets,
            SelectedIndex = 0,
            HorizontalAlignment = HorizontalAlignment.Stretch
        };
        presetSummaryText = new TextBlock
        {
            Name = "ProfileManagerPresetSummary",
            FontSize = 12,
            TextWrapping = TextWrapping.Wrap,
            Text = this.buildPresets[0].Summary
        };
        presetSummaryText.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));
        presetPicker.SelectionChanged += (_, _) =>
        {
            if (presetPicker?.SelectedItem is BuildPresetEntry entry && presetSummaryText != null)
                presetSummaryText.Text = entry.Summary;
        };
        presetNameBox = new TextBox
        {
            Name = "ProfileManagerPresetName",
            Watermark = "留空则使用模板默认名称"
        };
        presetPreserveDeckCheck = new CheckBox
        {
            Name = "ProfileManagerPresetPreserveDeck",
            Content = "保留当前方案编组槽位（不覆盖卡组号）",
            IsChecked = false
        };
        createPresetBtn = new Button
        {
            Name = "ProfileManagerCreatePreset",
            Content = "套用模板新建并切换",
            Height = 34,
            Padding = new Thickness(14, 0),
            FontWeight = FontWeight.SemiBold,
            VerticalContentAlignment = VerticalAlignment.Center
        };
        PacerPolishTheme.Secondary(createPresetBtn);
        createPresetBtn.Click += async (_, _) => await RunAction(async () =>
        {
            if (presetPicker?.SelectedItem is not BuildPresetEntry selected)
                return;
            await this.onCreateFromPreset(selected, presetNameBox?.Text?.Trim() ?? "", presetPreserveDeckCheck?.IsChecked == true);
            if (presetNameBox != null) presetNameBox.Text = "";
            RefreshList();
            statusText.Text = $"已从整套模板「{selected.Name}」新建方案并切换（原方案均保留）。";
        });

        var presetActionRow = new Grid { ColumnDefinitions = new("*,Auto"), ColumnSpacing = 8 };
        presetActionRow.Children.Add(presetNameBox);
        Grid.SetColumn(createPresetBtn, 1);
        presetActionRow.Children.Add(createPresetBtn);

        presetCardHost.Content = new Border
        {
            CornerRadius = new CornerRadius(12),
            BorderThickness = new Thickness(1.5),
            BorderBrush = new SolidColorBrush(Color.FromRgb(16, 185, 129)),
            Background = new SolidColorBrush(Color.FromArgb(16, 16, 185, 129)),
            Padding = new Thickness(14),
            Child = new StackPanel
            {
                Spacing = 8,
                Children =
                {
                    new TextBlock { Text = "从模板新建 · 沿用上方所选方案类型", FontSize = 14, FontWeight = FontWeight.SemiBold },
                    presetPicker,
                    presetSummaryText,
                    presetActionRow,
                    presetPreserveDeckCheck
                }
            }
        };
        presetCardHost.IsVisible = true;
        if (Height < 780) Height = 780;
        SetControlsEnabled(!busy);
    }

    private async Task RunAction(Func<Task> work)
    {
        if (busy) return;
        busy = true;
        SetControlsEnabled(false);
        try { await work(); }
        catch (Exception ex) { statusText.Text = ex.Message; }
        finally
        {
            busy = false;
            SetControlsEnabled(true);
            RefreshList();
        }
    }

    private void SetControlsEnabled(bool enabled)
    {
        createBlankBtn.IsEnabled = enabled;
        renameBtn.IsEnabled = enabled;
        saveAsBtn.IsEnabled = enabled;
        blankNameBox.IsEnabled = enabled;
        renameBox.IsEnabled = enabled;
        copyNameBox.IsEnabled = enabled;
        copyPurifyCheck.IsEnabled = enabled;
        if (importConfigBtn != null) importConfigBtn.IsEnabled = enabled;
        if (exportConfigBtn != null) exportConfigBtn.IsEnabled = enabled;
        if (presetPicker != null) presetPicker.IsEnabled = enabled;
        if (presetNameBox != null) presetNameBox.IsEnabled = enabled;
        if (presetPreserveDeckCheck != null) presetPreserveDeckCheck.IsEnabled = enabled;
        if (createPresetBtn != null) createPresetBtn.IsEnabled = enabled;
    }

    public void RefreshList()
    {
        var items = readProfiles();
        var current = items.FirstOrDefault(i => i.IsCurrent);
        if (current != null)
        {
            renameBox.Text = current.Name;
            copyPurifyCheck.IsChecked = current.Reports.Any(r =>
                r.State == PurityState.Stale || r.HasLayer(PurityLayer.L3Tuning) || r.HasLayer(PurityLayer.L4Workflow));
        }

        listPanel.Children.Clear();
        foreach (var item in items)
        {
            var (state, badgeText, _) = PacerPurity.SummarizeDocument(item.Reports);
            var titleRow = new StackPanel
            {
                Orientation = Orientation.Horizontal,
                Spacing = 8,
                Children =
                {
                    new TextBlock { Text = item.Name, FontSize = 14, FontWeight = FontWeight.SemiBold, VerticalAlignment = VerticalAlignment.Center }
                }
            };
            if (item.IsCurrent)
            {
                titleRow.Children.Add(new Border
                {
                    CornerRadius = new CornerRadius(4),
                    Padding = new Thickness(6, 2),
                    Background = new SolidColorBrush(Color.FromRgb(37, 99, 235)),
                    VerticalAlignment = VerticalAlignment.Center,
                    Child = new TextBlock { Text = "当前选中", FontSize = 11, FontWeight = FontWeight.SemiBold, Foreground = Brushes.White }
                });
            }
            var purityColor = state == PurityState.Stale ? "#DC2626"
                : state == PurityState.Custom ? "#D97706"
                : state == PurityState.Unknown ? "#64748B"
                : "#16A34A";
            titleRow.Children.Add(new TextBlock
            {
                Text = badgeText,
                FontSize = 12,
                FontWeight = FontWeight.SemiBold,
                Foreground = new SolidColorBrush(Color.Parse(purityColor)),
                VerticalAlignment = VerticalAlignment.Center
            });

            var subLine = new TextBlock { Text = item.EquipmentSummary, FontSize = 12, TextWrapping = TextWrapping.Wrap };
            subLine.Bind(TextBlock.ForegroundProperty, new DynamicResourceExtension("SukiLowText"));

            var left = new StackPanel { Spacing = 3, Children = { titleRow, subLine } };

            var right = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 6, VerticalAlignment = VerticalAlignment.Center };
            if (!item.IsCurrent)
            {
                var idCopy = item.Id;
                var switchBtn = new Button
                {
                    Content = "切换使用",
                    Height = 30,
                    Padding = new Thickness(10, 0),
                    IsEnabled = !busy,
                    VerticalContentAlignment = VerticalAlignment.Center
                };
                switchBtn.Click += async (_, _) => await RunAction(async () =>
                {
                    await onSwitchProfile(idCopy);
                    statusText.Text = $"已切换至方案「{item.Name}」。";
                });
                right.Children.Add(switchBtn);
            }

            var delId = item.Id;
            var delBtn = new Button
            {
                Content = "🗑 删除",
                Height = 30,
                Padding = new Thickness(10, 0),
                IsEnabled = !busy && items.Count > 1,
                VerticalContentAlignment = VerticalAlignment.Center
            };
            ToolTip.SetTip(delBtn, items.Count <= 1 ? "每个剧本至少保留一份方案" : $"删除方案「{item.Name}」");
            delBtn.Click += async (_, _) => await RunAction(async () =>
            {
                await onDeleteProfile(delId);
                statusText.Text = $"已删除方案「{item.Name}」。";
            });
            right.Children.Add(delBtn);

            var rowGrid = new Grid { ColumnDefinitions = new("*,Auto"), ColumnSpacing = 12 };
            rowGrid.Children.Add(left);
            Grid.SetColumn(right, 1);
            rowGrid.Children.Add(right);

            var card = new Border
            {
                CornerRadius = new CornerRadius(8),
                BorderThickness = new Thickness(1),
                Padding = new Thickness(12, 10),
                Background = item.IsCurrent ? new SolidColorBrush(Color.FromArgb(20, 59, 130, 246)) : Brushes.Transparent,
                Child = rowGrid
            };
            card.Bind(Border.BorderBrushProperty, new DynamicResourceExtension("SukiControlBorderBrush"));
            listPanel.Children.Add(card);
        }
    }
}
