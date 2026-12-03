using Avalonia;
using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Platform.Storage;
using MFAAvalonia.Extensions;
using MFAAvalonia.Helper.ValueType;
using System;
using System.Collections.Generic;
using System.Linq;

namespace MFAAvalonia.Helper;

public partial class TaskOptionGenerator
{
    #region 特殊任务选项面板

    /// <summary>
    /// 自定义程序 - program (TextBox+拖拽+文件选择), arguments (TextBox), wait_for_exit (ToggleSwitch)
    /// </summary>
    private void AddCustomProgramOptions(StackPanel panel, DragItemViewModel dragItem)
    {
        var param = GetActionParam(dragItem);

        // 程序路径
        var grid1 = CreateSpecialTaskGrid(isFirstRow: true);
        var label1 = CreateLabelPanel(LangKeys.SpecialTask_ProgramPath, null, null, useI18n: true);
        Grid.SetColumn(label1, 0);
        grid1.Children.Add(label1);

        var programBox = new TextBox
        {
            Text = (string?)param["program"] ?? "",
            Margin = new Thickness(0, 2, 0, 2),
            MinWidth = 120,
            VerticalAlignment = VerticalAlignment.Center,
        };
        BindIdleEnabled(programBox);

        // InnerRightContent: 文件选择按钮（参考 StartSettings 游戏路径样式）
        var browseBtn = new Button
        {
            BorderBrush = Brushes.Transparent,
            BorderThickness = new Thickness(0),
            Height = 20,
            Width = 30,
            Padding = new Thickness(-4, 0, 0, 0),
            Content = new FluentIcons.Avalonia.Fluent.FluentIcon()
            {
                Icon = FluentIcons.Common.Icon.FolderArrowLeft,
                IconSize = FluentIcons.Common.IconSize.Size16,
            },
        };
        browseBtn.Click += async (_, _) =>
        {
            var topLevel = TopLevel.GetTopLevel(panel);
            if (topLevel?.StorageProvider == null) return;
            var result = await topLevel.StorageProvider.OpenFilePickerAsync(new FilePickerOpenOptions
            {
                Title = LangKeys.SpecialTask_SelectProgram.ToLocalization(),
                AllowMultiple = false,
            });
            if (result.Count > 0)
            {
                programBox.Text = result[0].Path.LocalPath;
            }
        };
        programBox.InnerRightContent = browseBtn;

        // 支持拖拽
        DragDrop.SetAllowDrop(programBox, true);
        programBox.AddHandler(DragDrop.DropEvent, (_, e) =>
        {
#pragma warning disable CS0618
            if (e.Data.GetFiles() is { } files)
#pragma warning restore CS0618
            {
                var file = files.FirstOrDefault();
                if (file != null)
                {
                    programBox.Text = file.Path.LocalPath;
                }
            }
        });
        programBox.AddHandler(DragDrop.DragOverEvent, (_, e) =>
        {
            e.DragEffects = DragDropEffects.Copy;
        });

        programBox.TextChanged += (_, _) =>
        {
            param["program"] = programBox.Text ?? "";
            UpdateActionParam(dragItem, param);
        };

        Grid.SetColumn(programBox, 1);
        AddResponsiveBehavior(grid1, label1, programBox);
        grid1.Children.Add(programBox);
        panel.Children.Add(grid1);

        // 附加参数
        var grid2 = CreateSpecialTaskGrid();
        var label2 = CreateLabelPanel(LangKeys.SpecialTask_Arguments, null, null, useI18n: true);
        Grid.SetColumn(label2, 0);
        grid2.Children.Add(label2);

        var argsBox = new TextBox
        {
            Text = (string?)param["arguments"] ?? "",
            MinWidth = 120,
            Margin = new Thickness(0, 2, 0, 2),
            VerticalAlignment = VerticalAlignment.Center,
        };
        BindIdleEnabled(argsBox);
        argsBox.TextChanged += (_, _) =>
        {
            param["arguments"] = argsBox.Text ?? "";
            UpdateActionParam(dragItem, param);
        };
        Grid.SetColumn(argsBox, 1);
        AddResponsiveBehavior(grid2, label2, argsBox);
        grid2.Children.Add(argsBox);
        panel.Children.Add(grid2);

        // 等待退出
        var grid3 = new Grid
        {
            ColumnDefinitions =
            {
                new ColumnDefinition { Width = GridLength.Auto },
                new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) },
                new ColumnDefinition { Width = GridLength.Auto },
            },
            Margin = OptionRowMargin,
        };
        var label3 = CreateLabelPanel(LangKeys.SpecialTask_WaitForExit, null, null, useI18n: true);
        label3.Margin = new Thickness(0, 0, 5, 0);
        Grid.SetColumn(label3, 0);
        grid3.Children.Add(label3);

        var waitToggle = new ToggleSwitch
        {
            IsChecked = (bool?)param["wait_for_exit"] ?? false,
            Classes = { "Switch" },
            MaxHeight = 60,
            MaxWidth = 100,
            HorizontalAlignment = HorizontalAlignment.Right,
            VerticalAlignment = VerticalAlignment.Center,
        };
        BindIdleEnabled(waitToggle);
        waitToggle.IsCheckedChanged += (_, _) =>
        {
            param["wait_for_exit"] = waitToggle.IsChecked == true;
            UpdateActionParam(dragItem, param);
        };
        Grid.SetColumn(waitToggle, 2);
        grid3.Children.Add(waitToggle);
        panel.Children.Add(grid3);
    }

    /// <summary>
    /// 结束进程 - kill_self_process (ToggleSwitch), process_name (TextBox)
    /// </summary>
    private void AddKillProcessOptions(StackPanel panel, DragItemViewModel dragItem)
    {
        var param = GetActionParam(dragItem);
        var processName = (string?)param["process_name"] ?? string.Empty;
        var killSelfProcess = (bool?)param["kill_self_process"] ?? string.IsNullOrWhiteSpace(processName);

        var wrapper = new StackPanel();
        var grid = CreateSpecialTaskGrid(isFirstRow: true);

        var labelPanel = CreateLabelPanel(LangKeys.SpecialTask_KillSelfProcess, null, LangKeys.SpecialTask_KillSelfProcessDesc, useI18n: true);
        Grid.SetColumn(labelPanel, 0);
        grid.Children.Add(labelPanel);

        var toggleSwitch = new ToggleSwitch
        {
            IsChecked = killSelfProcess,
            Classes = { "Switch" },
            MaxHeight = 60,
            MaxWidth = 100,
            HorizontalAlignment = HorizontalAlignment.Right,
            VerticalAlignment = VerticalAlignment.Center,
        };
        BindIdleEnabled(toggleSwitch);
        Grid.SetColumn(toggleSwitch, 2);
        grid.Children.Add(toggleSwitch);
        wrapper.Children.Add(grid);

        var subOptionsContainer = new StackPanel();

        void UpdateSubOptions(bool isKillSelf)
        {
            subOptionsContainer.Children.Clear();
            if (isKillSelf)
                return;

            var processGrid = CreateSpecialTaskGrid();
            processGrid.Margin = new Thickness(0, 0, 0, 0);

            var processLabel = CreateLabelPanel(LangKeys.SpecialTask_ProcessName, null, null, useI18n: true);
            Grid.SetColumn(processLabel, 0);
            processGrid.Children.Add(processLabel);

            var textBox = new TextBox
            {
                Text = (string?)param["process_name"] ?? string.Empty,
                MinWidth = 120,
                Margin = new Thickness(0, 2, 0, 2),
                VerticalAlignment = VerticalAlignment.Center,
                Watermark = LangKeys.SpecialTask_ProcessNamePlaceholder.ToLocalization(),
            };
            BindIdleEnabled(textBox);
            textBox.TextChanged += (_, _) =>
            {
                param["process_name"] = textBox.Text ?? string.Empty;
                UpdateActionParam(dragItem, param);
            };

            Grid.SetColumn(textBox, 1);
            AddResponsiveBehavior(processGrid, processLabel, textBox);
            processGrid.Children.Add(textBox);
            subOptionsContainer.Children.Add(processGrid);
        }

        toggleSwitch.IsCheckedChanged += (_, _) =>
        {
            var isKillSelf = toggleSwitch.IsChecked == true;
            param["kill_self_process"] = isKillSelf;
            UpdateActionParam(dragItem, param);
            UpdateSubOptions(isKillSelf);
        };

        UpdateSubOptions(killSelfProcess);

        wrapper.Children.Add(CreateNestedOptionsBorder(subOptionsContainer));
        panel.Children.Add(wrapper);
    }

    /// <summary>
    /// 电脑操作 - operation (ComboBox: shutdown/restart/sleep/hibernate)
    /// </summary>
    private void AddComputerOperationOptions(StackPanel panel, DragItemViewModel dragItem)
    {
        var param = GetActionParam(dragItem);
        var grid = CreateSpecialTaskGrid(isFirstRow: true);

        var label = CreateLabelPanel(LangKeys.SpecialTask_OperationType, null, null, useI18n: true);
        Grid.SetColumn(label, 0);
        grid.Children.Add(label);

        var operations = new List<string> { "shutdown", "restart", "sleep", "hibernate" };
        var displayNames = new List<string>
        {
            LangKeys.SpecialTask_Shutdown.ToLocalization(),
            LangKeys.SpecialTask_Restart.ToLocalization(),
            LangKeys.SpecialTask_Sleep.ToLocalization(),
            LangKeys.SpecialTask_Hibernate.ToLocalization(),
        };

        var comboBox = new ComboBox
        {
            MinWidth = 120,
            Margin = new Thickness(0, 2, 0, 2),
            ItemsSource = displayNames,
            SelectedIndex = Math.Max(0, operations.IndexOf((string?)param["operation"] ?? "shutdown")),
            HorizontalAlignment = HorizontalAlignment.Stretch,
        };
        BindIdleEnabled(comboBox);
        comboBox.SelectionChanged += (_, _) =>
        {
            if (comboBox.SelectedIndex >= 0 && comboBox.SelectedIndex < operations.Count)
            {
                param["operation"] = operations[comboBox.SelectedIndex];
                UpdateActionParam(dragItem, param);
            }
        };

        Grid.SetColumn(comboBox, 1);
        AddResponsiveBehavior(grid, label, comboBox);
        grid.Children.Add(comboBox);
        panel.Children.Add(grid);
    }

    #endregion
}
