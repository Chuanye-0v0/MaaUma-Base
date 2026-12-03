using MaaFramework.Binding;
using MaaFramework.Binding.Buffers;
using MaaFramework.Binding.Custom;
using MFAAvalonia.Helper;
using System;
using System.Threading;

namespace MFAAvalonia.Extensions.MaaFW.Custom;

public partial class HeiLiuAction : IMaaCustomAction
{
    private readonly Action<string, string> _addLog;

    public HeiLiuAction(Action<string, string> addLog)
    {
        _addLog = addLog;
    }

    public string Name { get; set; } = "HeiLiuAction";
    public long Money = 0;

    private void AddLogByColor(string content, string color = "")
    {
        _addLog(content, color);
    }

    public bool Run<T>(T context, in RunArgs args, in RunResults results) where T : IMaaContext
    {
        try
        {
            return Execute(context, args);
        }
        catch (OperationCanceledException)
        {
            LoggerHelper.Info("Stopping MaaCustomAction");
            return false;
        }
        catch (MaaStopException)
        {
            LoggerHelper.Info("Stopping MaaCustomAction");
            return false;
        }
        catch (MaaErrorHandleException)
        {
            LoggerHelper.Info("ErrorHandle MaaCustomAction");
            try
            {
                ErrorHandle(context, args);
                return Run(context, args, results);
            }
            catch (Exception e)
            {
                LoggerHelper.Error(e);
                return false;
            }
        }
    }

    protected bool Execute(IMaaContext context, RunArgs args)
    {
        IMaaImageBuffer image = new MaaImageBuffer();
        context.GetImage(ref image);
        if ((long)image.Width * 9 != (long)image.Height * 16)
        {
            AddLogByColor(
                $"警告：当前分辨率为 {image.Width}x{image.Height}，黑流任务要求画面比例为 16:9，任务已取消。",
                "OrangeRed");
            return false;
        }

        RecognitionDetail? detail;
        bool shouldContinue = true;
        //进入
        while (shouldContinue)
        {
            context.GetImage(ref image);
            ((Func<bool>)(() =>
            {
                context.GetImage(ref image);
                if (context.TemplateMatch("Roguelike@ExitThenAbandon.png", image, out detail, 0.75, 0, 0, 130, 60) && detail?.HitBox != null)
                {
                    Leave(context, args);
                }
                if (context.TemplateMatch("放弃本次探索.png", image, out detail, 0.75, 1002, 184, 274, 250) && detail?.HitBox != null)
                {
                    Leave(context, args, true);
                }
                if (context.TemplateMatch("开始探索.png", image, out detail, 0.84, 1006, 470, 264, 250) && detail?.HitBox != null)
                {
                    context.Click(detail.HitBox.X, detail.HitBox.Y);
                    return true;
                }
                if (context.TemplateMatch("继续探索.png", image, out detail, 0.9, 1006, 470, 264, 250) && detail?.HitBox != null)
                {
                    if (!context.TemplateMatch("放弃本次探索.png", image, out var de1, 0.75, 1002, 184, 274, 250))
                    {
                        context.Click(detail.HitBox.X, detail.HitBox.Y);
                        Leave(context, args, hasBacked: true);
                    }
                }
                return false;
            })).Until(context);
            Thread.Sleep(1000);
            ((Func<bool>)(() =>
            {
                context.GetImage(ref image);
                if (context.TemplateMatch("特勤.png", image, out detail, 0.9, 142, 192, 1107, 389) && detail?.HitBox != null)
                {
                    return true;
                }
                if (context.TemplateMatch("特勤任务影像确认.png", image, out detail, 0.9, 598, 621, 79, 66) && detail?.HitBox != null)
                {
                    Thread.Sleep(100);
                    context.Click(detail.HitBox.X, detail.HitBox.Y);
                    Thread.Sleep(1000);
                    return true;
                }
                if (context.TemplateMatch("获得藏品或零件.png", image, out detail, 0.8, 592, 497, 110, 103) && detail?.HitBox != null)
                {
                    Thread.Sleep(100);
                    context.Click(detail.HitBox.X, detail.HitBox.Y);
                    Thread.Sleep(1000);
                    return true;
                }
                return false;
            })).Until(context);
            ((Func<bool>)(() =>
            {
                context.GetImage(ref image);
                if (context.TemplateMatch("特勤.png", image, out detail, 0.9, 142, 192, 1107, 389) && detail?.HitBox != null)
                {
                    context.Click(detail.HitBox.X, detail.HitBox.Y);
                    return true;
                }
                context.Swipe(885, 406, 599, 406, 200);
                context.Swipe(599, 406, 599, 806, 200);
                return false;
            })).Until(context);
            Thread.Sleep(500);
            ((Func<bool>)(() =>
            {
                context.GetImage(ref image);
                if (context.TemplateMatch("特勤.png", image, out detail, 0.9, 142, 192, 1107, 389) && detail?.HitBox != null)
                {
                    context.Click(detail.HitBox.X, detail.HitBox.Y);
                }
                if (context.TemplateMatch("确定.png", image, out detail, 0.9, 22, 569, 1251, 51) && detail?.HitBox != null)
                {
                    context.Click(detail.HitBox.X, detail.HitBox.Y);
                    return true;
                }
                return false;
            })).Until(context);

            Thread.Sleep(1000);

            int cz = 0;
            ((Func<bool>)(() =>
            {
                context.GetImage(ref image);
                if (context.TemplateMatch("稳扎稳打.png", image, out detail, 0.9, 294, 160, 330, 456) && detail?.HitBox != null)
                {
                    Thread.Sleep(200);
                    context.Click(detail.HitBox.X, detail.HitBox.Y);
                    return true;
                }
                if (cz != 1 && context.TemplateMatch("调查预付款.png", image, out detail, 0.9, 214, 205, 840, 292) && detail?.HitBox != null)
                {
                    Thread.Sleep(200);
                    cz = 1;
                    context.Click(detail.HitBox.X + 30, detail.HitBox.Y + 30);
                }
                if (cz != 1 && context.TemplateMatch("林间代步.png", image, out detail, 0.9, 214, 205, 840, 292) && detail?.HitBox != null)
                {
                    Thread.Sleep(200);
                    cz = 1;
                    context.Click(detail.HitBox.X + 30, detail.HitBox.Y + 30);
                }
                if (cz != 1 && context.TemplateMatch("退行补偿.png", image, out detail, 0.9, 214, 205, 840, 292) && detail?.HitBox != null)
                {
                    Thread.Sleep(200);
                    cz = 1;
                    context.Click(detail.HitBox.X + 30, detail.HitBox.Y + 30);
                }

                if (cz != 1 && context.TemplateMatch("空间租凭.png", image, out detail, 0.9, 214, 205, 840, 292) && detail?.HitBox != null)
                {
                    Thread.Sleep(200);
                    cz = 1;
                    context.Click(detail.HitBox.X + 30, detail.HitBox.Y + 30);
                }

                // if (cz != 1 && context.TemplateMatch("巢寄生.png", image, out detail, 0.9, 214, 205, 840, 292) && detail?.HitBox != null)
                // {
                //     Thread.Sleep(200);
                //     cz = 1;
                //     context.Click(detail.HitBox.X + 30, detail.HitBox.Y + 30);
                // }
                // if (cz != 1 && context.TemplateMatch("更多补给品.png", image, out detail, 0.9, 214, 205, 840, 292) && detail?.HitBox != null)
                // {
                //     Thread.Sleep(200);
                //     cz = 1;
                //     context.Click(detail.HitBox.X + 30, detail.HitBox.Y + 30);
                // }

                if (cz == 1 && context.TemplateMatch("确定.png", image, out detail, 0.8, 263, 564, 747, 61) && detail?.HitBox != null)
                {
                    Thread.Sleep(1200);
                    context.Click(detail.HitBox.X, detail.HitBox.Y);
                }
                if (cz == 1 && context.TemplateMatch("获得藏品或零件.png", image, out detail, 0.8, 592, 497, 110, 103) && detail?.HitBox != null)
                {
                    Thread.Sleep(500);
                    context.Click(detail.HitBox.X, detail.HitBox.Y);
                }
                return false;
            })).Until(context, sleepMilliseconds: 500);
            Thread.Sleep(1000);
            ((Func<bool>)(() =>
            {
                context.GetImage(ref image);
                if (context.TemplateMatch("稳扎稳打.png", image, out detail, 0.9, 294, 160, 330, 456) && detail?.HitBox != null)
                {
                    context.Click(detail.HitBox.X, detail.HitBox.Y);
                }

                if (context.TemplateMatch("确定.png", image, out detail, 0.9, 352, 536, 205, 113) && detail?.HitBox != null)
                {
                    context.Click(detail.HitBox.X, detail.HitBox.Y);
                    return true;
                }
                return false;
            })).Until(context);
            Thread.Sleep(400);
            for (int i = 0; i < 1; i++)
            {
                ((Func<bool>)(() =>
                {
                    context.GetImage(ref image);
                    if (context.TemplateMatch("招募.png", image, out detail, 0.9, 222, 374, 261, 256) && detail?.HitBox != null)
                    {
                        Thread.Sleep(200);
                        context.Click(detail.HitBox.X, detail.HitBox.Y);
                        return true;
                    }
                    return false;
                })).Until(context);
                Thread.Sleep(1000);
                ((Func<bool>)(() =>
                {
                    context.GetImage(ref image);
                    if (context.TemplateMatch("招募.png", image, out detail, 0.9, 222, 374, 261, 256) && detail?.HitBox != null)
                    {
                        Thread.Sleep(600);
                        context.Click(detail.HitBox.X, detail.HitBox.Y);
                    }
                    if (context.TemplateMatch("机械师.png", image, out detail, 0.85, 383, 45, 897, 599) && detail?.HitBox != null)
                    {

                        Thread.Sleep(100);
                        return true;
                    }
                    // context.Swipe(885, 406, 599, 406, 200);
                    // context.Swipe(599, 406, 599, 706, 200);
                    Thread.Sleep(500);
                    return false;
                })).Until(context);
                Thread.Sleep(500);
                ((Func<bool>)(() =>
                {
                    context.GetImage(ref image);
                    if (context.TemplateMatch("一技能.png", image, out detail, 0.9, 0, 359, 144, 141) && detail?.HitBox != null)
                    {
                        Thread.Sleep(100);
                        return true;
                    }
                    if (context.TemplateMatch("机械师.png", image, out detail, 0.85, 383, 45, 897, 599) && detail?.HitBox != null)
                    {
                        Thread.Sleep(100);
                        context.Click(detail.HitBox.X, detail.HitBox.Y);
                    }
                    return false;
                })).Until(context);
                Thread.Sleep(200);
                ((Func<bool>)(() =>
                {
                    context.GetImage(ref image);
                    if (context.TemplateMatch("确认招募.png", image, out detail, 0.9, 1036, 623, 242, 97) && detail?.HitBox != null)
                    {
                        Thread.Sleep(100);
                        return true;
                    }
                    return false;
                })).Until(context);
                Thread.Sleep(100);
                ((Func<bool>)(() =>
                {
                    context.GetImage(ref image);
                    if (context.TemplateMatch("确认招募.png", image, out detail, 0.9, 1036, 623, 242, 97) && detail?.HitBox != null)
                    {
                        Thread.Sleep(100);
                        context.Click(detail.HitBox.X, detail.HitBox.Y);
                        return true;
                    }
                    return false;
                })).Until(context);
                ((Func<bool>)(() =>
                {
                    context.GetImage(ref image);
                    if (context.TemplateMatch("Roguelike@ExitThenAbandon.png", image, out detail, 0.9, 0, 0, 78, 66) && detail?.HitBox != null)
                    {
                        Thread.Sleep(100);
                        return true;
                    }
                    context.Click(1233, 13);
                    return false;
                })).Until(context);
            }
            Thread.Sleep(200);
            for (int i = 0; i < 2; i++)
            {
                ((Func<bool>)(() =>
                {
                    context.GetImage(ref image);
                    if (context.TemplateMatch("招募.png", image, out detail, 0.9, 188, 471, 1030, 158) && detail?.HitBox != null)
                    {
                        Thread.Sleep(200);
                        context.Click(detail.HitBox.X, detail.HitBox.Y);
                        return true;
                    }
                    return false;
                })).Until(context);
                Thread.Sleep(1000);
                ((Func<bool>)(() =>
                {
                    context.GetImage(ref image);
                    if (context.TemplateMatch("招募.png", image, out detail, 0.9, 188, 471, 1030, 158) && detail?.HitBox != null)
                    {
                        Thread.Sleep(600);
                        context.Click(detail.HitBox.X, detail.HitBox.Y);
                    }
                    if (context.TemplateMatch("放弃招募.png", image, out detail, 0.9, 817, 600, 260, 120) && detail?.HitBox != null)
                    {

                        Thread.Sleep(100);
                        context.Click(detail.HitBox.X, detail.HitBox.Y);
                        return true;
                    }
                    return false;
                })).Until(context);
                Thread.Sleep(1000);
                ((Func<bool>)(() =>
                {
                    context.GetImage(ref image);
                    if (context.TemplateMatch("放弃招募.png", image, out detail, 0.9, 817, 600, 260, 120) && detail?.HitBox != null)
                    {

                        Thread.Sleep(100);
                        context.Click(detail.HitBox.X, detail.HitBox.Y);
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
            var isTrade = ReachTrader(context, image);

            if (SaveMoney(context, args) && isTrade)
            {
                throw new Exception("999源石锭!");
            }
            else
            {
                Leave(context, args);
                return true;
            }
            // int i1 = 0, res;
            // var level = () =>
            // {
            //     if (i1++ == 0)
            //     {
            //         res = Find(context, 280, 120, 220, 460, args.NodeName, true);
            //     }
            //     else
            //     {
            //         res = Find(context, 480, 90, 485, 520, args.NodeName);
            //     }
            //     switch (res)
            //     {
            //         case -1:
            //             return true;
            //         case 0:
            //             Thread.Sleep(700);
            //             var enteringEncouter = () =>
            //             {
            //                 context.GetImage(ref image);
            //                 if (context.TemplateMatch("进入不期而遇.png", image, out detail, 0.8, 973, 421, 307, 256) && detail?.HitBox != null)
            //                 {
            //                     int x = detail.HitBox.X + 100, y = detail.HitBox.Y + 50;
            //                     context.Click(x, y);
            //                     return true;
            //                 }
            //                 return false;
            //             };
            //             enteringEncouter.Until(context);
            //             MeetByChance(context, args.NodeName);
            //             break;
            //         case 1:
            //             if (++combatCount > 1)
            //             {
            //                 if (Leave(context, args))
            //                 {
            //                     return true;
            //                 }
            //             }
            //             LoggerHelper.Info("战斗次数:" + combatCount);
            //             Combat(context, args.NodeName);
            //             break;
            //         case 2:
            //             Thread.Sleep(700);
            //             var enteringTrader = () =>
            //             {
            //                 context.GetImage(ref image);
            //                 if (context.TemplateMatch("进入诡意行商.png", image, out detail, 0.8, 973, 421, 307, 256) && detail?.HitBox != null)
            //                 {
            //                     context.Click(detail.HitBox.X + 100, detail.HitBox.Y + 100);
            //                     return true;
            //                 }
            //                 return false;
            //             };
            //             enteringTrader.Until(context);
            //             if (SaveMoney(context, args))
            //             {
            //                 throw new Exception("999源石锭!");
            //             }
            //             else
            //             {
            //                 Leave(context, args);
            //                 return true;
            //             }
            //         case 3:
            //             Thread.Sleep(700);
            //             var v1 = () =>
            //             {
            //                 context.GetImage(ref image);
            //                 if (context.TemplateMatch("进入诡意行商.png", image, out detail, 0.8, 973, 421, 307, 256) && detail?.HitBox != null)
            //                 {
            //                     int x = detail.HitBox.X + 100, y = detail.HitBox.Y + 50;
            //                     context.Click(x, y);
            //                     return true;
            //                 }
            //                 return false;
            //             };
            //             v1.Until(context);
            //             GetSomething(context);
            //             break;
            //
            //     }
            //     return false;
            // };
            // level.Until(context);
        }
        return true;
    }
}
