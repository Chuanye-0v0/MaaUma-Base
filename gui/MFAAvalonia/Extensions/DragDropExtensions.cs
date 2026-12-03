using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Input;
using Avalonia.Platform.Storage;
using AvaloniaEdit.Utils;
using MFAAvalonia.Views.UserControls;
using System;
using System.Collections;
using System.Linq;

namespace MFAAvalonia.Extensions;

public partial class DragDropExtensions
{
    // 定义附加属性：是否启用拖放功能
    public static readonly AttachedProperty<bool> EnableFileDragDropProperty =
        AvaloniaProperty.RegisterAttached<TextBox, bool>(
            "EnableDragDrop",
            typeof(DragDropExtensions),
            defaultValue: false,
            inherits: false);

    // 获取附加属性值
    public static bool GetEnableFileDragDrop(TextBox textBox) =>
        textBox.GetValue(EnableFileDragDropProperty);

    // 设置附加属性值
    public static void SetEnableFileDragDrop(TextBox textBox, bool value) =>
        textBox.SetValue(EnableFileDragDropProperty, value);

    // 当附加属性值变化时触发
    private static void OnEnableDragDropChanged(AvaloniaPropertyChangedEventArgs<bool> args)
    {
        if (args.Sender is TextBox textBox)
        {
            if (args.NewValue.Value)
            {
                DragDrop.SetAllowDrop(textBox, true);
                textBox.AddHandler(DragDrop.DragOverEvent, File_DragOver);
                textBox.AddHandler(DragDrop.DropEvent, File_Drop);
            }
            else
            {
                DragDrop.SetAllowDrop(textBox, false);
                textBox.RemoveHandler(DragDrop.DragOverEvent, File_DragOver);
                textBox.RemoveHandler(DragDrop.DropEvent, File_Drop);
            }
        }
    }

    // 拖放事件处理：拖拽经过时
    private static void File_DragOver(object sender, DragEventArgs e)
    {
        if (sender is not TextBox)
            return;
        e.DragEffects = DragDropEffects.Move;
        e.Handled = true;
    }

    // 拖放事件处理：文件拖放时
    private static void File_Drop(object sender, DragEventArgs e)
    {

        if (!e.DataTransfer.Contains(DataFormat.File))
        {
            return;
        }
        var storageItems = e.DataTransfer.TryGetFiles()?.ToList();
        if (storageItems?.Count > 0 && sender is TextBox textBox)
        {
            var firstFile = storageItems[0].TryGetLocalPath();
            textBox.Text = firstFile ?? string.Empty;
        }
    }

    public static readonly AttachedProperty<bool> EnableDragDropProperty =
        AvaloniaProperty.RegisterAttached<ListBox, bool>(
            "EnableDragDrop",
            typeof(DragDropExtensions),
            defaultValue: false);

    // 存储当前拖拽项的私有属性
    private static readonly AttachedProperty<DragAdorner?> DragAdornerProperty =
        AvaloniaProperty.RegisterAttached<ListBox, DragAdorner?>(
            "DragAdorner",
            typeof(DragDropExtensions));

    private static readonly AttachedProperty<bool> IsDraggingProperty =
        AvaloniaProperty.RegisterAttached<ListBox, bool>(
            "IsDragging",
            typeof(DragDropExtensions));

    public static readonly AttachedProperty<bool> EnableAnimationProperty =
        AvaloniaProperty.RegisterAttached<ListBox, bool>(
            "EnableAnimation",
            typeof(DragDropExtensions),
            defaultValue: false);

    public static readonly AttachedProperty<double> AnimationDurationProperty =
        AvaloniaProperty.RegisterAttached<ListBox, double>(
            "AnimationDuration",
            typeof(DragDropExtensions),
            defaultValue: 400.0);

    public static readonly AttachedProperty<int> HoldDurationMillisecondsProperty =
        AvaloniaProperty.RegisterAttached<ListBox, int>(
            "HoldDurationMilliseconds",
            typeof(DragDropExtensions),
            defaultValue: 200);

    private static readonly AttachedProperty<DateTime?> PressedTimeProperty =
        AvaloniaProperty.RegisterAttached<ListBox, DateTime?>(
            "PressedTime",
            typeof(DragDropExtensions));

    static DragDropExtensions()
    {
        EnableFileDragDropProperty.Changed.Subscribe(OnEnableDragDropChanged);
        EnableDragDropProperty.Changed.Subscribe(args =>
        {
            if (args.Sender is ListBox listBox)
            {
                if (args.NewValue.Value)
                {
                    EnableDragDrop(listBox);
                }
                else
                {
                    DisableDragDrop(listBox);
                }
            }
        });
        LimitDragDropProperty.Changed.Subscribe(OnLimitDragDropChanged);
    }
    public static bool GetEnableAnimation(ListBox element) =>
        element.GetValue(EnableAnimationProperty);

    public static void SetEnableAnimation(ListBox element, bool value) =>
        element.SetValue(EnableAnimationProperty, value);

    public static bool GetEnableDragDrop(ListBox element) =>
        element.GetValue(EnableDragDropProperty);

    public static void SetEnableDragDrop(ListBox element, bool value) =>
        element.SetValue(EnableDragDropProperty, value);


    public static double GetAnimationDuration(ListBox element) =>
        element.GetValue(AnimationDurationProperty);

    public static void SetAnimationDuration(ListBox element, double value) =>
        element.SetValue(AnimationDurationProperty, value switch
        {
            >= 150 => value,
            _ => throw new ArgumentOutOfRangeException($"AnimationDuration must be greater than or equal to 150, but was {value}")
        });

    public static int GetHoldDurationMilliseconds(ListBox element) =>
        element.GetValue(HoldDurationMillisecondsProperty);

    public static void SetHoldDurationMilliseconds(ListBox element, int value) =>
        element.SetValue(HoldDurationMillisecondsProperty, value switch
        {
            >= 0 => value,
            _ => throw new ArgumentOutOfRangeException($"HoldDurationMilliseconds must be greater than or equal to 0, but was {value}")
        });
    private static DateTime? GetPressedTime(ListBox element) =>
        element.GetValue(PressedTimeProperty);

    private static void SetPressedTime(ListBox element, DateTime? value) =>
        element.SetValue(PressedTimeProperty, value);

    public static readonly AttachedProperty<Point?> PressedPositionProperty =
        AvaloniaProperty.RegisterAttached<ListBox, Point?>("PressedPosition", typeof(DragDropExtensions), null);

    public static readonly AttachedProperty<int> DragStartThresholdProperty =
        AvaloniaProperty.RegisterAttached<ListBox, int>("DragStartThreshold", typeof(DragDropExtensions), 10); // 默认10像素阈值

    private static Point? GetPressedPosition(ListBox element) =>
        element.GetValue(PressedPositionProperty);

    private static void SetPressedPosition(ListBox element, Point? value) =>
        element.SetValue(PressedPositionProperty, value);

    private static bool GetIsDragging(ListBox element) =>
        element.GetValue(IsDraggingProperty);

    private static void SetIsDragging(ListBox element, bool value) =>
        element.SetValue(IsDraggingProperty, value);

    public static int GetDragStartThreshold(ListBox element) =>
        element.GetValue(DragStartThresholdProperty);

    public static void SetDragStartThreshold(ListBox element, int value) =>
        element.SetValue(DragStartThresholdProperty, value switch
        {
            >= 0 => value,
            _ => throw new ArgumentOutOfRangeException($"DragStartThreshold must be non-negative, but was {value}")
        });

    private static void EnableDragDrop(ListBox listBox)
    {
        // if (listBox.Parent is not AdornerLayer adornerLayer)
        // {
        //     adornerLayer = new AdornerLayer();
        //     if (listBox.Parent is Panel panel)
        //     {
        //         panel.Children.Remove(listBox);
        //         panel.Children.Add(adornerLayer);
        //
        //     }
        //     else if (listBox.Parent is ContentControl control)
        //     {
        //         control.Content = null;
        //         control.Content = adornerLayer;
        //     }
        //     else if (listBox.Parent is Border border)
        //     {
        //         border.Child = null;
        //         border.Child = adornerLayer;
        //     }
        //
        //     AdornerLayer.SetAdornedElement(adornerLayer, listBox);
        //
        // }
        // adornerLayer.Children.Add(listBox);
        listBox.AddHandler(ListBox.PointerExitedEvent, OnPointerExited);
        listBox.AddHandler(ListBox.PointerReleasedEvent, OnPointerReleased);
        listBox.AddHandler(ListBox.PointerMovedEvent, OnPointerMoved);
        listBox.AddHandler(InputElement.PointerCaptureLostEvent, OnPointerCaptureLost);
        listBox.AddHandler(DragDrop.DragOverEvent, OnDragOver);
        listBox.AddHandler(DragDrop.DropEvent, OnDrop);
        listBox.AddHandler(DragDrop.DragLeaveEvent, OnDragLeave);
        listBox.DetachedFromVisualTree += OnDetachedFromVisualTree;
    }

    private static void DisableDragDrop(ListBox listBox)
    {
        listBox.RemoveHandler(ListBox.PointerExitedEvent, OnPointerExited);
        listBox.RemoveHandler(ListBox.PointerReleasedEvent, OnPointerReleased);
        listBox.RemoveHandler(ListBox.PointerMovedEvent, OnPointerMoved);
        listBox.RemoveHandler(InputElement.PointerCaptureLostEvent, OnPointerCaptureLost);
        listBox.RemoveHandler(DragDrop.DragOverEvent, OnDragOver);
        listBox.RemoveHandler(DragDrop.DropEvent, OnDrop);
        listBox.RemoveHandler(DragDrop.DragLeaveEvent, OnDragLeave);
        listBox.DetachedFromVisualTree -= OnDetachedFromVisualTree;
    }
    public static readonly AttachedProperty<bool> LimitDragDropProperty =
        AvaloniaProperty.RegisterAttached<Control, bool>(
            "LimitDragDrop",
            typeof(DragDropExtensions),
            defaultValue: false);
    public static void SetLimitDragDrop(Control element, bool value) =>
        element.SetValue(LimitDragDropProperty, value);
    public static bool GetLimitDragDrop(Control element) => element.GetValue(LimitDragDropProperty);
    private static void OnLimitDragDropChanged(AvaloniaPropertyChangedEventArgs<bool> args)
    {
        if (args.Sender is Control textBox)
        {
            if (args.NewValue.Value)
            {
                textBox.AddHandler(InputElement.PointerExitedEvent, OnPointerExited);
                textBox.AddHandler(InputElement.PointerReleasedEvent, OnPointerReleased);
            }
            else
            {
                textBox.RemoveHandler(InputElement.PointerExitedEvent, OnPointerExited);
                textBox.RemoveHandler(InputElement.PointerReleasedEvent, OnPointerReleased);
            }
        }
    }

    private static void OnPointerExited(object? sender, PointerEventArgs e)
    {
        if (sender is ListBox listBox)
        {
            ClearDragState(listBox);
        }
        else if (sender is Control { Parent: ListBox lb })
        {
            ClearDragState(lb);
        }
    }

    private static void OnPointerReleased(object? sender, PointerEventArgs e)
    {
        if (sender is ListBox listBox)
        {
            ClearDragState(listBox);
        }
        else if (sender is Control { Parent: ListBox lb })
        {
            ClearDragState(lb);
        }
    }

    private static void OnPointerCaptureLost(object? sender, PointerCaptureLostEventArgs e)
    {
        if (sender is ListBox listBox)
        {
            ClearDragState(listBox);
            ClearAdorner(listBox);
        }
        else if (sender is Control { Parent: ListBox lb })
        {
            ClearDragState(lb);
            ClearAdorner(lb);
        }
    }

    private static void OnDetachedFromVisualTree(object? sender, VisualTreeAttachmentEventArgs e)
    {
        if (sender is ListBox listBox)
        {
            ClearDragState(listBox);
            ClearAdorner(listBox);
        }
    }

    private static void ClearDragState(ListBox listBox)
    {
        SetPressedPosition(listBox, null);
    }

    private static async void OnPointerMoved(object? sender, PointerEventArgs e)
    {
        if (sender is not ListBox listBox ||
            GetIsDragging(listBox) ||
            !e.GetCurrentPoint(listBox).Properties.IsLeftButtonPressed)
            return;

        var pressedPosition = GetPressedPosition(listBox);
        var currentPosition = e.GetPosition(listBox);
        if (pressedPosition == null)
        {
            SetPressedPosition(listBox, currentPosition);
            pressedPosition = GetPressedPosition(listBox);
        }

        var deltaX = currentPosition.X - pressedPosition.Value.X;
        var deltaY = currentPosition.Y - pressedPosition.Value.Y;
        var distanceSquared = deltaX * deltaX + deltaY * deltaY;
        var threshold = GetDragStartThreshold(listBox);
        if (distanceSquared < threshold * threshold)
        {
            return;
        }
        // 获取鼠标点击位置的项目索引
        var position = e.GetPosition(listBox);
        var sourceItem = GetSourceIndex(listBox, position, -1);
        if (sourceItem == -1) return;

        // 检查是否是资源预设配置项，如果是则不允许拖拽
        if (listBox.ItemsSource is IList items && sourceItem >= 0 && sourceItem < items.Count)
        {
            if (items[sourceItem] is Helper.ValueType.DragItemViewModel dragItem && dragItem.IsResourceOptionItem)
                return;
        }

        // 设置选中项并开始拖拽
        var data = new DataTransfer();
        var item = new DataTransferItem();
        listBox.SelectedIndex = Math.Clamp(sourceItem, 0, listBox.Items.Count - 1);
        item.SetText(sourceItem.ToString());
        data.Add(item);

        // Win32 拖放会运行嵌套消息循环，必须在调用前阻止 PointerMoved 重入。
        SetIsDragging(listBox, true);
        ClearDragState(listBox);
        e.Handled = true;

        try
        {
            await DragDrop.DoDragDropAsync(e, data, DragDropEffects.Move);
        }
        finally
        {
            SetIsDragging(listBox, false);
            ClearDragState(listBox);
            ClearAdorner(listBox);
        }
    }

    private static void OnDragOver(object? sender, DragEventArgs e)
    {
        if (sender is not ListBox listBox || listBox.ItemsSource is not IList items || !e.DataTransfer.TryGetText(out string sourceIndexStr) || !int.TryParse(sourceIndexStr, out int sourceIndex))
            return;
        var position = e.GetPosition(listBox);
        var targetIndex = GetTargetIndex(listBox, position);

        if (targetIndex == -1 || sourceIndex == -1) return;

        // 检查拖放操作是否有效
        if (!IsValidDragDropOperation(items, sourceIndex, targetIndex))
        {
            e.DragEffects = DragDropEffects.None;
            e.Handled = true;
            ClearAdorner(listBox);
            return;
        }

        UpdateAdorner(listBox, targetIndex, items.Count);

        e.DragEffects = DragDropEffects.Move;
        e.Handled = true;
    }

    private static void OnDrop(object? sender, DragEventArgs e)
    {
        if (sender is not ListBox listBox || listBox.ItemsSource is not IList items || !e.DataTransfer.TryGetText(out string sourceIndexStr) || !int.TryParse(sourceIndexStr, out int sourceIndex))
            return;
        var position = e.GetPosition(listBox);
        var targetIndex = GetTargetIndex(listBox, position);

        // 检查是否涉及资源预设配置项
        if (!IsValidDragDropOperation(items, sourceIndex, targetIndex))
        {
            ClearAdorner(listBox);
            return;
        }

        if (sourceIndex >= 0 && targetIndex >= 0 && sourceIndex != targetIndex)
        {
            if (GetEnableAnimation(listBox))
            {
                _ = MoveWithAnimation(listBox, items, sourceIndex, targetIndex);
            }
            else
            {
                items.MoveTo(sourceIndex, targetIndex);
            }
        }
        ClearAdorner(listBox);
    }

    /// <summary>
    /// 检查拖放操作是否有效（资源预设配置项不能被移动，也不能移动到资源预设配置项的位置）
    /// </summary>
    private static bool IsValidDragDropOperation(IList items, int sourceIndex, int targetIndex)
    {
        if (sourceIndex < 0 || targetIndex < 0 || sourceIndex >= items.Count)
            return false;

        // 检查源项是否是资源预设配置项
        if (items[sourceIndex] is Helper.ValueType.DragItemViewModel sourceItem && sourceItem.IsResourceOptionItem)
            return false;

        // 检查第一个项是否是资源预设配置项，如果是，则不允许移动到第一个位置
        if (targetIndex == 0 && items.Count > 0 && items[0] is Helper.ValueType.DragItemViewModel firstItem && firstItem.IsResourceOptionItem)
            return false;

        return true;
    }

    private static void OnDragLeave(object? sender, DragEventArgs e)
    {
        if (sender is ListBox listBox)
        {
            ClearAdorner(listBox);
        }
    }

}
