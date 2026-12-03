using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Input;
using Avalonia.VisualTree;
using MFAAvalonia.Views.UserControls;
using SukiUI;
using System.Linq;

namespace MFAAvalonia.Extensions;

public partial class DragDropExtensions
{
    private static int GetSourceIndex(ListBox listBox, Point position, int defaultValue)
    {
        // 获取滚动视图和相关项，只获取可见的项
        var items = listBox.GetVisualDescendants()
            .OfType<ListBoxItem>()
            .Where(item => item.IsVisible)
            .ToList();

        if (items.Count == 0) return defaultValue;

        // 执行命中测试，使用原始位置
        var hitControl = listBox.InputHitTest(position) as Visual;
        if (hitControl == null) return defaultValue;

        // 查找命中的ListBoxItem
        var hitItem = hitControl
            .GetVisualAncestors()
            .OfType<ListBoxItem>()
            .FirstOrDefault();

        // 确保命中的项是可见的
        if (hitItem != null && hitItem.IsVisible)
        {
            // 返回命中项的索引
            return listBox.IndexFromContainer(hitItem);
        }

        return defaultValue;
    }

    private static int GetTargetIndex(ListBox listBox, Point position)
    {
        // 获取滚动视图和可见项
        var scrollViewer = listBox.GetVisualDescendants()
            .OfType<ScrollViewer>()
            .FirstOrDefault();
        var items = listBox.GetVisualDescendants()
            .OfType<ListBoxItem>()
            .Where(item => item.IsVisible)
            .ToList();

        if (items.Count == 0) return -1;

        // 获取滚动偏移
        var scrollOffset = scrollViewer?.Offset ?? new Vector(0, 0);

        // 执行命中测试 - 使用原始位置
        var hitControl = listBox.InputHitTest(position) as Visual;

        // 如果命中测试没有结果，检查是否拖到了列表底部
        var lastItem = items.LastOrDefault();
        if (hitControl == null && lastItem != null)
        {
            var lastItemBottom = lastItem.Bounds.Y + lastItem.Bounds.Height;
            if (position.Y > lastItemBottom - scrollOffset.Y)
            {
                return listBox.ItemCount;
            }
            return -1;
        }

        // 查找命中的ListBoxItem，确保是可见的
        var hitItem = hitControl?
            .GetVisualAncestors()
            .OfType<ListBoxItem>()
            .FirstOrDefault(item => item.IsVisible);

        if (hitItem != null)
        {
            // 获取目标索引
            var targetIndex = listBox.IndexFromContainer(hitItem);
            var itemBounds = hitItem.Bounds;

            // 计算项目中心点，考虑滚动偏移
            double itemY = itemBounds.Y - scrollOffset.Y;
            double itemCenter = itemY + itemBounds.Height / 2;

            // 根据位置是在项目上半部分还是下半部分确定目标索引
            var result = (position.Y > itemCenter) ? targetIndex + 1 : targetIndex;
            return result;
        }

        return -1;
    }


// 修改装饰器更新逻辑
    private static void UpdateAdorner(ListBox listBox, int index, int count)
    {
        var adornerLayer = AdornerLayer.GetAdornerLayer(listBox);
        if (adornerLayer == null) return;

        // 处理特殊情况：拖到列表末尾
        var end = index == count;
        var displayIndex = end ? index - 1 : index;

        // 确保索引有效
        if (displayIndex < 0 || displayIndex >= listBox.ItemCount) return;

        // 获取容器和位置
        var container = listBox.ContainerFromIndex(displayIndex);
        if (container == null) return;

        // 获取容器相对于adornerLayer的实际位置
        var absolutePos = GetAbsolutePosition(container, adornerLayer);

        // 如果是拖到末尾，调整位置到容器底部
        if (end && container != null)
            absolutePos += new Point(0, container.Bounds.Height);

        // 使用当前可见容器的实际位置与宽度，避免与ListBox左边距偏差
        var containerWidth = container.Bounds.Width > 0 ? container.Bounds.Width : GetListBoxEffectiveWidth(listBox);

        // 创建或更新adorner
        if (listBox.GetValue(DragAdornerProperty) is not DragAdorner adorner)
        {
            adorner = new DragAdorner(
                absolutePos.X,
                containerWidth,
                SukiTheme.GetInstance().ActiveColorTheme.PrimaryBrush
            );
            listBox.SetValue(DragAdornerProperty, adorner);
        }
        else
        {
            // 确保已有adorner的X位置和宽度也会更新
            adorner.UpdateXPosition(absolutePos.X);
            adorner.UpdateWidth(containerWidth);
        }

        // 确保adorner已添加到层
        if (!adornerLayer.Children.Contains(adorner))
            adornerLayer.Children.Add(adorner);

        // 更新Y位置
        adorner.UpdatePosition(absolutePos.Y, index == 0, end);
    }

// 获取ListBox的实际可见宽度
    private static double GetListBoxEffectiveWidth(ListBox listBox)
    {
        // 首先尝试获取第一个可见的ListBoxItem 的宽度
        var firstVisibleItem = listBox.GetVisualDescendants()
            .OfType<ListBoxItem>()
            .FirstOrDefault(item => item.IsVisible && item.Bounds.Width > 0);

        if (firstVisibleItem != null)
        {
            return firstVisibleItem.Bounds.Width;
        }

        // 尝试获取滚动视图的视口宽度
        var scrollViewer = listBox.GetVisualDescendants()
            .OfType<ScrollViewer>()
            .FirstOrDefault();

        if (scrollViewer != null)
        {
            // 使用视口宽度
            if (scrollViewer.Viewport.Width > 0)
            {
                return scrollViewer.Viewport.Width;
            }

            // 尝试获取内容宽度
            var content = scrollViewer.Content as Visual;
            if (content != null && content.Bounds.Width > 0)
            {
                return content.Bounds.Width;
            }
        }

        // 退回到ListBox的宽度
        return listBox.Bounds.Width > 0 ? listBox.Bounds.Width : 200; // 默认宽度200
    }

    private static Point GetAbsolutePosition(Control item, Visual relativeTo)
    {
        if (item == null) return new Point(0, 0);

        try
        {
            // 获取item相对于relativeTo(adornerLayer)的绝对位置
            // TranslatePoint会计算所有中间元素的偏移，包括侧边菜单引起的偏移
            var position = item.TranslatePoint(new Point(0, 0), relativeTo) ?? new Point(0, 0);
            return position;
        }
        catch
        {
            // 如果有任何异常，返回默认位置
            return new Point(0, 0);
        }
    }

    private static void ClearAdorner(ListBox listBox)
    {
        var adornerLayer = AdornerLayer.GetAdornerLayer(listBox);
        if (listBox.GetValue(DragAdornerProperty) is DragAdorner adorner)
        {
            adornerLayer?.Children.Remove(adorner);
        }
    }
}
