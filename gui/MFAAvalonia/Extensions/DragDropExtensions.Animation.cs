using Avalonia;
using Avalonia.Animation;
using Avalonia.Animation.Easings;
using Avalonia.Controls;
using Avalonia.Media;
using Avalonia.Styling;
using Avalonia.Threading;
using Avalonia.VisualTree;
using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;

namespace MFAAvalonia.Extensions;

public partial class DragDropExtensions
{
    async private static Task AnimateItemMovement(ListBoxItem item, double startY, double endY, double duration = 400)
    {
        if (item.RenderTransform is not TranslateTransform)
        {
            item.RenderTransform = new TranslateTransform();
        }

        var completionSource = new TaskCompletionSource<bool>();
        var animation = new Animation
        {
            Duration = TimeSpan.FromMilliseconds(duration),
            Easing = new CubicEaseOut(),
            Children =
            {
                new KeyFrame
                {
                    KeyTime = TimeSpan.Zero,
                    Setters =
                    {
                        new Setter(TranslateTransform.YProperty, startY)
                    }
                },
                new KeyFrame
                {
                    KeyTime = TimeSpan.FromMilliseconds(duration - 3),
                    Setters =
                    {
                        new Setter(TranslateTransform.YProperty, endY)
                    }
                },
                new KeyFrame
                {
                    KeyTime = TimeSpan.FromMilliseconds(duration),
                    Setters =
                    {
                        new Setter(TranslateTransform.YProperty, endY)
                    }
                }
            }
        };
        _ = animation.RunAsync(item).ContinueWith(t =>
        {
            completionSource.SetResult(true);
        });

        await completionSource.Task;
    }

    async private static Task MoveWithAnimation(ListBox listBox, IList items, int sourceIndex, int targetIndex)
    {
        listBox.UpdateLayout();
        Dispatcher.UIThread.RunJobs();

        var beforePositions = CaptureItemPositions(listBox);

        items.MoveTo(sourceIndex, targetIndex);

        listBox.UpdateLayout();
        Dispatcher.UIThread.RunJobs();

        var animations = new List<Task>();

        foreach (var entry in beforePositions)
        {
            var item = entry.Key;
            if (item == null || !item.IsVisible)
                continue;

            var newPosition = item.TranslatePoint(new Point(0, 0), listBox);
            if (newPosition == null)
                continue;

            var deltaY = entry.Value.Y - newPosition.Value.Y;
            if (Math.Abs(deltaY) < 0.5)
                continue;

            animations.Add(AnimateItemMovement(item, deltaY, 0, GetAnimationDuration(listBox)));
        }

        await Task.WhenAll(animations);

        ResetItemTransforms(beforePositions.Keys.Select(item => new ListBoxItemAndIndex(item, -1, -1)));
    }

    private class ListBoxItemAndIndex(ListBoxItem? item, int sourceIndex, int targetIndex)
    {
        public ListBoxItem? ListBoxItem => item;
        public int SourceIndex => sourceIndex;
        public int TargetIndex => targetIndex;
    }

    private static IEnumerable<ListBoxItemAndIndex> GetAffectedItems(
        ListBox listBox,
        int sourceIndex,
        int targetIndex)
    {
        listBox.UpdateLayout();
        Dispatcher.UIThread.RunJobs();

        var start = Math.Min(sourceIndex, targetIndex);
        var end = Math.Max(sourceIndex, targetIndex);

        var increment = sourceIndex < targetIndex ? -1 : +1;

        var affectedItems = new List<ListBoxItemAndIndex>();
        if (sourceIndex < targetIndex)
            targetIndex--;

        var sourceContainer = listBox.ContainerFromIndex(sourceIndex) as ListBoxItem;
        if (sourceContainer?.IsVisible == true)
        {
            affectedItems.Add(new ListBoxItemAndIndex(sourceContainer, sourceIndex, targetIndex));
        }
        foreach (var i in Enumerable.Range(start, end - start))
        {
            if (i != sourceIndex)
            {
                var container = listBox.ContainerFromIndex(i) as ListBoxItem;
                // 只添加可见的项目到动画列表
                if (container?.IsVisible == true)
                {
                    affectedItems.Add(new ListBoxItemAndIndex(container, i, i + increment));
                }
            }
        }
        return affectedItems;
    }

    private static Dictionary<ListBoxItem, Point> CaptureItemPositions(ListBox listBox)
    {
        var result = new Dictionary<ListBoxItem, Point>();

        foreach (var item in listBox.GetVisualDescendants().OfType<ListBoxItem>())
        {
            if (!item.IsVisible)
                continue;

            var position = item.TranslatePoint(new Point(0, 0), listBox);
            if (position != null)
            {
                result[item] = position.Value;
            }
        }

        return result;
    }

    private static void ResetItemTransforms(IEnumerable<ListBoxItemAndIndex> items)
    {
        foreach (var item in items)
        {
            if (item.ListBoxItem == null)
                continue;

            if (item.ListBoxItem.RenderTransform is TranslateTransform translate)
            {
                translate.Y = 0;
            }
            else
            {
                item.ListBoxItem.RenderTransform = new TranslateTransform();
            }
        }
    }
}
