using MaaFramework.Binding;
using MaaFramework.Binding.Buffers;
using MaaFramework.Binding.Custom;
using MFAAvalonia.Helper;
using System;
using System.Threading;

namespace MFAAvalonia.Extensions.MaaFW.Custom;

public partial class HeiLiuAction
{
    private bool ReachTrader(IMaaContext context, IMaaImageBuffer image)
    {
        RecognitionDetail? detail;
        Thread.Sleep(1000);
        ((Func<bool>)(() =>
        {
            context.GetImage(ref image);
            if (context.TemplateMatch("沉沦于树海.png", image, out detail, 0.9, 1030, 223, 250, 352) && detail?.HitBox != null)
            {
                context.Click(detail.HitBox.X, detail.HitBox.Y);
                return true;
            }
            return false;
        })).Until(context);
        Thread.Sleep(5000);
        // ((Func<bool>)(() =>
        // {
        //     context.GetImage(ref image);
        //     if (context.TemplateMatch("通宝确认.png", image, out detail, 0.9, 1018, 459, 187, 162) && detail?.HitBox != null)
        //     {
        //         Thread.Sleep(800);
        //         context.Click(detail.HitBox.X, detail.HitBox.Y);
        //         return true;
        //     }
        //     context.Click(631, 610);
        //     return false;
        // })).Until(context, maxCount: 50, errorAction: () => context.Click(1103, 528));
        ((Func<bool>)(() =>
        {
            context.GetImage(ref image);
            if (context.TemplateMatch("rougelikeInfo.png", image, out detail, 0.9, 73, 0, 105, 98) && detail?.HitBox != null)
            {
                Thread.Sleep(100);
                return true;
            }
            return false;
        })).Until(context);
        Thread.Sleep(200);
        ((Func<bool>)(() =>
        {
            context.GetImage(ref image);
            if (context.TemplateMatch("行动力.png", image, out detail, 0.9, 1149, 71, 118, 116) && detail?.HitBox != null)
            {
                Thread.Sleep(100);
                context.Click(detail.HitBox.X, detail.HitBox.Y);
                return true;
            }
            return false;
        })).Until(context);
        Thread.Sleep(500);
        ((Func<bool>)(() =>
        {
            context.GetImage(ref image);
            if (context.TemplateMatch("结构性原理1.png", image, out detail, 0.9, 845, 155, 435, 565) && detail?.HitBox != null)
            {
                Thread.Sleep(100);
                context.Click(detail.HitBox.X, detail.HitBox.Y);
                return true;
            }
            return false;
        })).Until(context);
        Thread.Sleep(1000);
        context.Click(845, 155);
        Thread.Sleep(200);
        context.Click(845, 155);
        // Thread.Sleep(200);
        // ((Func<bool>)(() =>
        // {
        //     context.GetImage(ref image);
        //     if (context.TemplateMatch("零件箱.png", image, out detail, 0.9, 646, 614, 196, 106) && detail?.HitBox != null)
        //     {
        //         Thread.Sleep(100);
        //         context.Click(detail.HitBox.X, detail.HitBox.Y);
        //         return true;
        //     }
        //     return false;
        // })).Until(context);
        // Thread.Sleep(1000);
        // ((Func<bool>)(() =>
        // {
        //     context.GetImage(ref image);
        //     if (context.TemplateMatch("结构性原理.png", image, out detail, 0.9, 324, 94, 918, 547) && detail?.HitBox != null)
        //     {
        //         Thread.Sleep(100);
        //         context.Click(detail.HitBox.X, detail.HitBox.Y);
        //         return true;
        //     }
        //     return false;
        // })).Until(context);
        // Thread.Sleep(1000);
        // ((Func<bool>)(() =>
        // {
        //     context.GetImage(ref image);
        //     if (context.TemplateMatch("装载零件.png", image, out detail, 0.9, 558, 417, 397, 171) && detail?.HitBox != null)
        //     {
        //         Thread.Sleep(100);
        //         context.Click(detail.HitBox.X, detail.HitBox.Y);
        //         return true;
        //     }
        //     return false;
        // })).Until(context);
        // Thread.Sleep(1000);
        // ((Func<bool>)(() =>
        // {
        //     context.GetImage(ref image);
        //     if (context.TemplateMatch("离开原件.png", image, out detail, 0.9, 5, 3, 87, 63) && detail?.HitBox != null)
        //     {
        //         Thread.Sleep(100);
        //         context.Click(detail.HitBox.X, detail.HitBox.Y);
        //         return true;
        //     }
        //     return false;
        // })).Until(context);
        var isTrade = false;
        for (int i = 0; i < 3; i++)
        {
            Thread.Sleep(1000);

            ((Func<bool>)(() =>
            {
                context.GetImage(ref image);
                if (context.TemplateMatch("诡意行商.png", image, out detail, 0.8, 194, 81, 898, 552) && detail?.HitBox != null)
                {
                    Thread.Sleep(100);
                    return true;
                }
                if (context.TemplateMatch("未知.png", image, out detail, 0.8, 194, 81, 898, 552, order: "Horizontal", index: -1) && detail?.HitBox != null)
                {
                    Thread.Sleep(100);
                    return true;
                }
                return false;
            })).Until(context);
            Thread.Sleep(200);

            ((Func<bool>)(() =>
            {
                context.GetImage(ref image);
                if (context.TemplateMatch("诡意行商.png", image, out detail, 0.8, 194, 81, 898, 552) && detail?.HitBox != null)
                {
                    Thread.Sleep(100);
                    isTrade = true;
                    context.Click(detail.HitBox.X + 30, detail.HitBox.Y + 30);
                    return true;
                }
                if (context.TemplateMatch("未知.png", image, out detail, 0.8, 194, 81, 898, 552, order: "Horizontal", index: -1) && detail?.HitBox != null)
                {
                    Thread.Sleep(100);
                    context.Click(detail.HitBox.X + 30, detail.HitBox.Y + 30);
                    return true;
                }
                return false;
            })).Until(context);
            Thread.Sleep(1000);
            ((Func<bool>)(() =>
            {
                context.GetImage(ref image);
                if (context.TemplateMatch("出发前往.png", image, out detail, 0.8, 913, 460, 367, 180) && detail?.HitBox != null)
                {
                    Thread.Sleep(100);
                    context.Click(detail.HitBox.X + 30, detail.HitBox.Y + 30);
                    return true;
                }
                return false;
            })).Until(context);
            Thread.Sleep(1000);
            if (isTrade) break;
            ((Func<bool>)(() =>
           {
               var image = context.GetImage();
               if (context.TemplateMatch("Roguelike@StageTraderInvestSystem.png", image, out detail, 0.75, 400, 172, 230, 150))
               {
                   isTrade = true;
                   return true;
               }
               if (context.TemplateMatch("不期而遇.png", image, out detail, 0.75, 0, 412, 321, 243))
               {
                   isTrade = false;
                   return true;
               }
               if (context.TemplateMatch("机械师的园圃.png", image, out detail, 0.8, 400, 190, 141, 139))
               {
                   return true;
               }
               return false;
           })).Until(context);
            if (isTrade) break;
            MeetByChance(context);
        }

        return isTrade;
    }

    public bool SaveMoney(IMaaContext context, RunArgs args)
    {
        RecognitionDetail detail;
        var enter1 = () =>
        {
            var image = context.GetImage();
            if (context.TemplateMatch("Roguelike@StageTraderInvestSystem.png", image, out detail, 0.75, 400, 172, 230, 150))
            {
                context.Click(detail.HitBox.X, detail.HitBox.Y);
                return true;
            }
            return false;
        };
        enter1.Until(context, 150);
        Thread.Sleep(300);
        var enter2 = () =>
        {
            var image = context.GetImage();

            if (context.TemplateMatch("Roguelike@StageTraderInvestSystem.png", image, out detail, 0.75, 400, 172, 230, 150))
            {
                context.Click(detail.HitBox.X, detail.HitBox.Y);
            }
            if (context.TemplateMatch("Roguelike@StageTraderInvestSystemEnter.png", image, out detail, 0.9, 460, 273, 420, 200))
            {
                LoggerHelper.Info($"{detail.HitBox.X}, {detail.HitBox.Y}");
                context.Click(640, 360);
                return true;
            }
            return false;
        };
        enter2.Until(context, 200);
        Thread.Sleep(600);
        var imageBuffer = context.GetImage();

        var text = context.GetText(543, 334, 191, 65, imageBuffer);
        var before = text.ToInt();
        if (before == 999)
            return true;
        var result = 0;
        var error = 0;
        var saving = () =>
        {
            var image = context.GetImage();
            if (context.TemplateMatch("Roguelike@StageTraderInvestSystemEnter.png", image, out detail, 0.9, 460, 273, 420, 200))
            {
                context.Click(640, 360);
            }
            if (context.TemplateMatch("Roguelike@StageTraderInvestSystemError.png", image, out detail, 0.9, 454,
                    191,
                    355,
                    279))
            {
                result = 1;
                return true;
            }
            if (context.TemplateMatch("notEnoughMoney.png", image, out detail, 0.9, 794, 448, 390, 94))
            {
                result = 2;
                return true;
            }
            if (context.TemplateMatch("notEnoughMoney1.png", image, out detail, 0.7, 794, 448, 390, 94))
            {
                result = 2;
                return true;
            }
            if (context.OCR("不足", image, out detail, 0.3, 794, 448, 390, 94))
            {
                result = 2;
                return true;
            }
            if (context.TemplateMatch("fullOfMoney.png", image, out detail, 0.8, 728,
                    49,
                    551,
                    475))
            {
                result = 0;
                return true;
            }
            context.Click(980, 495);
            Thread.Sleep(70);
            context.Click(980, 495);
            Thread.Sleep(70);
            context.Click(980, 495);
            error++;
            if (error >= 50)
            {
                result = 0;
                LoggerHelper.Warn("多次未识别到退出条件，已默认存钱完毕。");
                return true;
            }
            return false;
        };
        saving.Until(context, 150, maxCount: 100);
        int after = 0;
        switch (result)
        {
            case 0:
                after = 999;
                break;
            case 1:
                // var leave1 = () =>
                // {
                //     var image = context.GetImage();
                //     if (context.TemplateMatch("Roguelike@StageTraderInvestSystemLeave.png", image, out var detail, 0.75, 480, 472, 300, 70))
                //     {
                //         context.Click(detail.HitBox.X, detail.HitBox.Y);
                //         return true;
                //     }
                //     return false;
                // };
                // leave1.Until(150, errorAction: () =>
                // {
                //     context.OverrideNext(args.NodeName, ["启动检测"]);
                // });
                //
                // var leave2 = () =>
                // {
                //     var image = context.GetImage();
                //     if (context.OCR("算了", image, out var detail, 732, 472, 145, 43))
                //     {
                //         context.Click(detail.HitBox.X, detail.HitBox.Y);
                //         return true;
                //     }
                //     return false;
                // };
                // leave2.Until(150, errorAction: () =>
                // {
                //     context.OverrideNext(args.NodeName, ["启动检测"]);
                // });
                Thread.Sleep(500);
                context.GetImage(ref imageBuffer);

                var text1 = context.GetText(632, 197, 78, 54, imageBuffer);
                after = text1.ToInt();

                break;
            case 2:
                Thread.Sleep(500);
                context.GetImage(ref imageBuffer);

                var text2 = context.GetText(543, 334, 191, 65, imageBuffer);
                after = text2.ToInt();

                break;
        }

        Money += after - before;
        AddLogByColor(
            $"info:已投资 {Money}(+{after - before}),存款: {after}",
            "LightSeaGreen");
        if (result != 0 && after != 999)
            return false;
        return true;
    }
}
