using MaaFramework.Binding;
using MaaFramework.Binding.Custom;
using System;
using System.Threading;

namespace MFAAvalonia.Extensions.MaaFW.Custom;

public partial class HeiLiuAction
{
    public int Find(IMaaContext context, int x, int y, int width, int height, string NodeName, bool spec = false)
    {
        int i = 0;
        // var selectFirst = false;
        // var find = () =>
        // {
        //     RecognitionDetail detail;
        //     var image = context.GetImage();
        //     if (spec && context.TemplateMatch("不期而遇.png", image, out detail, 0.76, 740, 171, 221, 140) && detail?.HitBox != null)
        //     {
        //         selectFirst = true;
        //     }
        //     if (spec && context.TemplateMatch("得偿所愿.png", image, out detail, 0.76, 740, 171, 221, 140) && detail?.HitBox != null)
        //     {
        //         selectFirst = true;
        //     }
        //     if (!spec && context.TemplateMatch("诡意行商.png", image, out detail, 0.8, x, y, width, height) && detail?.HitBox != null)
        //     {
        //         context.Click(detail.HitBox.X, detail.HitBox.Y);
        //         RootView.AddLogByColor("关卡: 诡意行商", "ForestGreen");
        //         i = 2;
        //         return true;
        //     }
        //     if (!spec && context.TemplateMatch("不期而遇.png", image, out detail, 0.87, x, y, width, height) && detail?.HitBox != null)
        //     {
        //         if (context.ColorMatch(31, 170, 159, 1, 117, 108, image, out detail, 0.87, detail.HitBox.X, detail.HitBox.Y, detail.HitBox.Width, detail.HitBox.Height, 16) && detail?.HitBox != null)
        //         {
        //             context.Click(detail.HitBox.X, detail.HitBox.Y);
        //             i = 0;
        //             Thread.Sleep(400);
        //             context.Click(detail.HitBox.X, detail.HitBox.Y);
        //             return true;
        //         }
        //     }
        //     if (!spec && context.TemplateMatch("得偿所愿.png", image, out detail, 0.87, x, y, width, height) && detail?.HitBox != null)
        //     {
        //         if (context.ColorMatch(70, 168, 93, 0, 86, 56, image, out detail, 0.87, detail.HitBox.X, detail.HitBox.Y, detail.HitBox.Width, detail.HitBox.Height, 16) && detail?.HitBox != null)
        //         {
        //             context.Click(detail.HitBox.X, detail.HitBox.Y);
        //             RootView.AddLogByColor("关卡: 得偿所愿", "ForestGreen");
        //             i = 3;
        //             Thread.Sleep(400);
        //             context.Click(detail.HitBox.X, detail.HitBox.Y);
        //             return true;
        //         }
        //     }
        //     if (context.TemplateMatch("作战.png", image, out detail, 0.8, x, y, width, height, order: selectFirst ? "Vertical" : "Score") && detail?.HitBox != null)
        //     {
        //         context.Click(detail.HitBox.X, detail.HitBox.Y);
        //         RootView.AddLogByColor("关卡: 作战", "MediumPurple");
        //         i = 1;
        //         Thread.Sleep(400);
        //         context.Click(detail.HitBox.X, detail.HitBox.Y);
        //         return true;
        //     }
        //     if (context.TemplateMatch("紧急作战.png", image, out detail, 0.85, x, y, width, height, order: selectFirst ? "Vertical" : "Score") && detail?.HitBox != null)
        //     {
        //         context.Click(detail.HitBox.X, detail.HitBox.Y);
        //         RootView.AddLogByColor("关卡: 紧急作战", "MediumPurple");
        //         i = 1;
        //         Thread.Sleep(400);
        //         context.Click(detail.HitBox.X, detail.HitBox.Y);
        //         return true;
        //     }
        //
        //     return false;
        // };
        // find.Until(context, 700, maxCount: 12);
        return i;
    }

    public bool Leave(IMaaContext context, RunArgs args, bool hasExited = false, bool hasBacked = false)
    {
        if (!hasBacked)
        {
            if (!hasExited)
            {
                ((Func<bool>)(() =>
                {
                    var image = context.GetImage();
                    if (context.TemplateMatch("Roguelike@ExitThenAbandon.png", image, out var detail, 0.75, 0, 0, 130, 60) && detail?.HitBox != null)
                    {
                        context.Click(detail.HitBox.X, detail.HitBox.Y);
                        return true;
                    }
                    return false;
                })).Until(context);
            }
            Thread.Sleep(400);
            ((Func<bool>)(() =>
            {
                var image = context.GetImage();
                if (context.TemplateMatch("Roguelike@ExitThenAbandon.png", image, out var detail, 0.75, 0, 0, 130, 60) && detail?.HitBox != null)
                {
                    context.Click(detail.HitBox.X, detail.HitBox.Y);
                }
                if (context.TemplateMatch("放弃本次探索.png", image, out detail, 0.75, 1002, 184, 274, 250) && detail?.HitBox != null)
                {
                    context.Click(detail.HitBox.X + 50, detail.HitBox.Y + 50);
                    return true;
                }
                return false;
            })).Until(context);
            Thread.Sleep(400);
            ((Func<bool>)(() =>
            {
                var image = context.GetImage();
                if (context.TemplateMatch("放弃本次探索.png", image, out var detail, 0.75, 1002, 184, 274, 250) && detail?.HitBox != null)
                {
                    context.Click(detail.HitBox.X + 50, detail.HitBox.Y + 50);
                }
                if (context.TemplateMatch("确认放弃.png", image, out detail, 0.9, 594, 410, 533, 168) && detail?.HitBox != null)
                {
                    Thread.Sleep(100);
                    context.Click(detail.HitBox.X + 70, detail.HitBox.Y + 20);
                    return true;
                }
                return false;
            })).Until(context);
        }
        ((Func<bool>)(() =>
        {
            var image = context.GetImage();
            if (context.TemplateMatch("开始探索.png", image, out var detail, 0.75, 1006, 470, 264, 250) && detail?.HitBox != null)
            {
                Thread.Sleep(1400);
                return true;
            }
            context.Click(631, 610);
            return false;
        })).Until(context, sleepMilliseconds: 500, maxCount: 300);
        Thread.Sleep(1400);
        ((Func<bool>)(() =>
        {
            var image = context.GetImage();
            if (context.TemplateMatch("开始探索.png", image, out var detail, 0.75, 1006, 470, 264, 250) && detail?.HitBox != null)
            {
                return true;
            }
            context.Click(631, 610);
            return false;
        })).Until(context, sleepMilliseconds: 500, maxCount: 300);
        Thread.Sleep(1400);
        ((Func<bool>)(() =>
        {
            var image = context.GetImage();
            if (context.TemplateMatch("开始探索.png", image, out var detail, 0.75, 1006, 470, 264, 250) && detail?.HitBox != null)
            {
                return true;
            }
            context.Click(631, 610);
            return false;
        })).Until(context, sleepMilliseconds: 500, maxCount: 300);
        return true;
    }

    protected virtual void ErrorHandle(IMaaContext context, RunArgs args)
    {
        ((Func<bool>)(() =>
        {
            var image = context.GetImage();
            if (context.TemplateMatch("Roguelike@ExitThenAbandon.png", image, out var detail, 0.75, 0, 0, 130, 60) && detail?.HitBox != null)
            {
                Leave(context, args);
            }
            if (context.TemplateMatch("放弃本次探索.png", image, out detail, 0.75, 1002, 184, 274, 250) && detail?.HitBox != null)
            {
                Leave(context, args, true);
            }
            if (context.TemplateMatch("开始探索.png", image, out detail, 0.84, 1006, 470, 264, 250) && detail?.HitBox != null)
            {
                return true;
            }
            return false;
        })).Until(context, outE: true);
    }
}
