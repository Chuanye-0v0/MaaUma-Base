using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper.ValueType;
using MFAAvalonia.ViewModels.UsersControls.Settings;
using Newtonsoft.Json.Linq;
using System;
using System.Collections.Generic;
using System.Linq;

namespace MFAAvalonia.Helper;

public partial class TaskOptionGenerator
{
    #region 特殊任务选项面板

    /// <summary>
    /// 获取特殊任务当前的 custom_action_param JObject
    /// </summary>
    private static JObject GetActionParam(DragItemViewModel dragItem)
    {
        var entry = dragItem.InterfaceItem?.Entry;
        if (string.IsNullOrEmpty(entry) || dragItem.InterfaceItem?.PipelineOverride == null)
            return new JObject();

        if (dragItem.InterfaceItem.PipelineOverride.TryGetValue(entry, out var node) && node is JObject obj)
        {
            var paramToken = obj["custom_action_param"];
            if (paramToken is JObject paramObj)
                return paramObj;
            // 兼容旧版序列化为字符串的情况
            if (paramToken is JValue { Type: JTokenType.String } strVal)
            {
                try { return JObject.Parse((string)strVal!); }
                catch { return new JObject(); }
            }
        }
        return AddTaskDialogViewModel.GetDefaultActionParam(entry);
    }

    /// <summary>
    /// 更新特殊任务的 custom_action_param
    /// </summary>
    private void UpdateActionParam(DragItemViewModel dragItem, JObject param)
    {
        var entry = dragItem.InterfaceItem?.Entry;
        if (string.IsNullOrEmpty(entry) || dragItem.InterfaceItem?.PipelineOverride == null) return;

        if (dragItem.InterfaceItem.PipelineOverride.TryGetValue(entry, out var node) && node is JObject obj)
        {
            obj["custom_action_param"] = param;
        }
        saveConfigurationAction();
    }

    /// <summary>
    /// 根据 Entry 分发到对应的特殊任务选项面板生成方法
    /// </summary>
    private void GenerateSpecialTaskPanelContent(StackPanel panel, DragItemViewModel dragItem)
    {
        var entry = dragItem.InterfaceItem?.Entry;
        if (string.IsNullOrEmpty(entry)) return;

        switch (entry)
        {
            case "CountdownAction":
                AddCountdownOptions(panel, dragItem);
                break;
            case "TimedWaitAction":
                AddTimedWaitOptions(panel, dragItem);
                break;
            case "SystemNotificationAction":
                AddSystemNotificationOptions(panel, dragItem);
                break;
            case "CustomProgramAction":
                AddCustomProgramOptions(panel, dragItem);
                break;
            case "KillProcessAction":
                AddKillProcessOptions(panel, dragItem);
                break;
            case "ComputerOperationAction":
                AddComputerOperationOptions(panel, dragItem);
                break;
            case "WebhookAction":
                AddWebhookOptions(panel, dragItem);
                break;
            case "SwitchInstanceAction":
                AddSwitchInstanceOptions(panel, dragItem);
                break;
        }
    }

    /// <summary>
    /// 倒计时 - seconds (NumericUpDown)
    /// </summary>
    private void AddCountdownOptions(StackPanel panel, DragItemViewModel dragItem)
    {
        var param = GetActionParam(dragItem);
        var grid = CreateSpecialTaskGrid(isFirstRow: true);

        var label = CreateLabelPanel(LangKeys.SpecialTask_CountdownSeconds, null, null, useI18n: true);
        Grid.SetColumn(label, 0);
        grid.Children.Add(label);

        var numericUpDown = new NumericUpDown
        {
            Value = (int?)param["seconds"] ?? 60,
            Minimum = 1,
            Maximum = 86400,
            Increment = 1,
            MinWidth = 120,
            Margin = new Thickness(0, 2, 0, 2),
            VerticalAlignment = VerticalAlignment.Center,
            HorizontalAlignment = HorizontalAlignment.Stretch,
            Classes = { "TaskOptionLikeCombo" },
        };
        BindIdleEnabled(numericUpDown);
        numericUpDown.ValueChanged += (_, _) =>
        {
            param["seconds"] = Convert.ToInt32(numericUpDown.Value);
            UpdateActionParam(dragItem, param);
        };

        Grid.SetColumn(numericUpDown, 1);
        AddResponsiveBehavior(grid, label, numericUpDown);
        grid.Children.Add(numericUpDown);
        panel.Children.Add(grid);
    }

    /// <summary>
    /// 切换实例 - 目标实例下拉选择（含自己，用于单实例循环）
    /// </summary>
    private void AddSwitchInstanceOptions(StackPanel panel, DragItemViewModel dragItem)
    {
        var param = GetActionParam(dragItem);
        var grid = CreateSpecialTaskGrid(isFirstRow: true);

        var label = CreateLabelPanel(LangKeys.SpecialTask_SwitchInstanceTarget, null, null, useI18n: true);
        Grid.SetColumn(label, 0);
        grid.Children.Add(label);

        var instances = MaaProcessorManager.Instance.GetAllInstanceIdsAndNames();
        var names = instances.Select(i => i.Name).ToList();

        var comboBox = new ComboBox
        {
            MinWidth = 120,
            Margin = new Thickness(0, 2, 0, 2),
            VerticalAlignment = VerticalAlignment.Center,
            HorizontalAlignment = HorizontalAlignment.Stretch,
            Classes = { "TaskOptionLikeCombo" },
            ItemsSource = names,
        };
        BindIdleEnabled(comboBox);

        var current = (string?)param["target_instance"];
        var currentIndex = string.IsNullOrWhiteSpace(current)
            ? -1
            : instances.FindIndex(i => i.Name == current || i.Id == current);
        if (currentIndex >= 0)
            comboBox.SelectedIndex = currentIndex;

        comboBox.SelectionChanged += (_, _) =>
        {
            if (comboBox.SelectedIndex < 0 || comboBox.SelectedIndex >= names.Count) return;
            param["target_instance"] = names[comboBox.SelectedIndex];
            UpdateActionParam(dragItem, param);
        };

        Grid.SetColumn(comboBox, 1);
        AddResponsiveBehavior(grid, label, comboBox);
        grid.Children.Add(comboBox);
        panel.Children.Add(grid);
    }

    /// <summary>
    /// 定时等待 - 等待到指定时间 (hour:minute)，使用 TimePicker 控件
    /// </summary>
    private void AddTimedWaitOptions(StackPanel panel, DragItemViewModel dragItem)
    {
        var param = GetActionParam(dragItem);
        var grid = CreateSpecialTaskGrid(isFirstRow: true);

        var label = CreateLabelPanel(LangKeys.SpecialTask_WaitUntilTime, null, null, useI18n: true);
        Grid.SetColumn(label, 0);
        grid.Children.Add(label);

        var hour = (int?)param["hour"] ?? 0;
        var minute = (int?)param["minute"] ?? 0;

        var timePicker = new TimePicker
        {
            ClockIdentifier = "24HourClock",
            SelectedTime = new TimeSpan(hour, minute, 0),
            MinWidth = 120,
            Margin = new Thickness(0, 2, 0, 2),
            VerticalAlignment = VerticalAlignment.Center,
            HorizontalAlignment = HorizontalAlignment.Stretch,
            Classes = { "TaskOptionLikeCombo" },
        };
        BindIdleEnabled(timePicker);

        timePicker.SelectedTimeChanged += (_, _) =>
        {
            var time = timePicker.SelectedTime ?? TimeSpan.Zero;
            param["hour"] = time.Hours;
            param["minute"] = time.Minutes;
            UpdateActionParam(dragItem, param);
        };

        Grid.SetColumn(timePicker, 1);
        AddResponsiveBehavior(grid, label, timePicker);
        grid.Children.Add(timePicker);
        panel.Children.Add(grid);
    }

    /// <summary>
    /// 系统通知 - title + message (TextBox)
    /// </summary>
    private void AddSystemNotificationOptions(StackPanel panel, DragItemViewModel dragItem)
    {
        var param = GetActionParam(dragItem);

        // 标题
        var grid1 = CreateSpecialTaskGrid(isFirstRow: true);
        var label1 = CreateLabelPanel(LangKeys.SpecialTask_NotificationTitle, null, null, useI18n: true);
        Grid.SetColumn(label1, 0);
        grid1.Children.Add(label1);

        var titleBox = new TextBox
        {
            Text = (string?)param["title"] ?? "MFAAvalonia",
            MinWidth = 120,
            Margin = new Thickness(0, 2, 0, 2),
            VerticalAlignment = VerticalAlignment.Center,
        };
        BindIdleEnabled(titleBox);
        titleBox.TextChanged += (_, _) =>
        {
            param["title"] = titleBox.Text ?? "";
            UpdateActionParam(dragItem, param);
        };
        Grid.SetColumn(titleBox, 1);
        AddResponsiveBehavior(grid1, label1, titleBox);
        grid1.Children.Add(titleBox);
        panel.Children.Add(grid1);

        // 内容
        var grid2 = CreateSpecialTaskGrid();
        var label2 = CreateLabelPanel(LangKeys.SpecialTask_NotificationContent, null, null, useI18n: true);
        Grid.SetColumn(label2, 0);
        grid2.Children.Add(label2);

        var messageBox = new TextBox
        {
            Text = (string?)param["message"] ?? "",
            MinWidth = 120,
            Margin = new Thickness(0, 2, 0, 2),
            VerticalAlignment = VerticalAlignment.Center,
            AcceptsReturn = true,
            TextWrapping = TextWrapping.Wrap,
            MaxHeight = 100,
        };
        BindIdleEnabled(messageBox);
        messageBox.TextChanged += (_, _) =>
        {
            param["message"] = messageBox.Text ?? "";
            UpdateActionParam(dragItem, param);
        };
        Grid.SetColumn(messageBox, 1);
        AddResponsiveBehavior(grid2, label2, messageBox);
        grid2.Children.Add(messageBox);
        panel.Children.Add(grid2);
    }

    /// <summary>
    /// Webhook - url, method (GET/POST), body, content_type
    /// </summary>
    private void AddWebhookOptions(StackPanel panel, DragItemViewModel dragItem)
    {
        var param = GetActionParam(dragItem);

        // URL
        var grid1 = CreateSpecialTaskGrid(isFirstRow: true);
        var label1 = CreateLabelPanel("URL", null, null);
        Grid.SetColumn(label1, 0);
        grid1.Children.Add(label1);

        var urlBox = new TextBox
        {
            Text = (string?)param["url"] ?? "",
            MinWidth = 120,
            Margin = new Thickness(0, 2, 0, 2),
            VerticalAlignment = VerticalAlignment.Center,
            Watermark = "https://example.com/webhook",
        };
        BindIdleEnabled(urlBox);
        urlBox.TextChanged += (_, _) =>
        {
            param["url"] = urlBox.Text ?? "";
            UpdateActionParam(dragItem, param);
        };
        Grid.SetColumn(urlBox, 1);
        AddResponsiveBehavior(grid1, label1, urlBox);
        grid1.Children.Add(urlBox);
        panel.Children.Add(grid1);

        // Method
        var grid2 = CreateSpecialTaskGrid();
        var label2 = CreateLabelPanel(LangKeys.SpecialTask_RequestMethod, null, null, useI18n: true);
        Grid.SetColumn(label2, 0);
        grid2.Children.Add(label2);

        var methods = new List<string> { "GET", "POST" };
        var methodCombo = new ComboBox
        {
            MinWidth = 120,
            Margin = new Thickness(0, 2, 0, 2),
            ItemsSource = methods,
            SelectedIndex = Math.Max(0, methods.IndexOf((string?)param["method"] ?? "GET")),
            HorizontalAlignment = HorizontalAlignment.Stretch,
        };
        BindIdleEnabled(methodCombo);
        methodCombo.SelectionChanged += (_, _) =>
        {
            if (methodCombo.SelectedIndex >= 0)
            {
                param["method"] = methods[methodCombo.SelectedIndex];
                UpdateActionParam(dragItem, param);
            }
        };
        Grid.SetColumn(methodCombo, 1);
        AddResponsiveBehavior(grid2, label2, methodCombo);
        grid2.Children.Add(methodCombo);
        panel.Children.Add(grid2);

        // Body
        var grid3 = CreateSpecialTaskGrid();
        var label3 = CreateLabelPanel(LangKeys.SpecialTask_RequestBody, null, null, useI18n: true);
        Grid.SetColumn(label3, 0);
        grid3.Children.Add(label3);

        var bodyBox = new TextBox
        {
            Text = (string?)param["body"] ?? "",
            MinWidth = 120,
            Margin = new Thickness(0, 2, 0, 2),
            VerticalAlignment = VerticalAlignment.Center,
            AcceptsReturn = true,
            TextWrapping = TextWrapping.Wrap,
            MaxHeight = 100,
        };
        BindIdleEnabled(bodyBox);
        bodyBox.TextChanged += (_, _) =>
        {
            param["body"] = bodyBox.Text ?? "";
            UpdateActionParam(dragItem, param);
        };
        Grid.SetColumn(bodyBox, 1);
        AddResponsiveBehavior(grid3, label3, bodyBox);
        grid3.Children.Add(bodyBox);
        panel.Children.Add(grid3);

        // Content-Type
        var grid4 = CreateSpecialTaskGrid();
        var label4 = CreateLabelPanel("Content-Type", null, null);
        Grid.SetColumn(label4, 0);
        grid4.Children.Add(label4);

        var ctBox = new TextBox
        {
            Text = (string?)param["content_type"] ?? "application/json",
            MinWidth = 120,
            Margin = new Thickness(0, 2, 0, 2),
            VerticalAlignment = VerticalAlignment.Center,
        };
        BindIdleEnabled(ctBox);
        ctBox.TextChanged += (_, _) =>
        {
            param["content_type"] = ctBox.Text ?? "";
            UpdateActionParam(dragItem, param);
        };
        Grid.SetColumn(ctBox, 1);
        AddResponsiveBehavior(grid4, label4, ctBox);
        grid4.Children.Add(ctBox);
        panel.Children.Add(grid4);
    }

    #endregion
}
