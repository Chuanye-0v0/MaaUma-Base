using MaaFramework.Binding;
using MaaFramework.Binding.Buffers;
using MFAAvalonia.Helper;
using System;
using System.Threading;

namespace MFAAvalonia.Extensions.MaaFW.Custom;

public partial class HeiLiuAction
{
    public void GetSomething(IMaaContext context)
    {
        IMaaImageBuffer image = new MaaImageBuffer();
        Thread.Sleep(1000);
        for (int i = 0; i < 3; i++)
        {
            context.Click(624, 355);
            Thread.Sleep(150);
        }
        var xh = () =>
        {
            context.GetImage(ref image);
            if (context.TemplateMatch("相会.png", image, out _, 0.8, 286, 15, 552, 517))
            {
                Thread.Sleep(1000);
                return true;
            }
            context.Click(624, 355);
            return false;
        };
        xh.Until(context);
        Thread.Sleep(1000);

        SelectOne(context, 1, 1);
        Thread.Sleep(1000);
        context.Click(624, 355);
        Thread.Sleep(1000);
        SelectOne(context, 1, 3);
        var leaving = () =>
        {
            context.GetImage(ref image);
            if (context.TemplateMatch("rougelikeInfo.png", image, out _, 0.8, 53, 1, 178, 64))
            {
                return true;
            }
            context.Click(628, 621);
            return false;
        };
        leaving.Until(context);
    }
    public void SeedShop(IMaaContext context)
    {
        Thread.Sleep(500);
        var image = context.GetImage();
        RecognitionDetail detail;
        var leaving = () =>
{
    context.GetImage(ref image);
    if (context.TemplateMatch("离开苗圃.png", image, out detail, 0.8, 998, 480, 282, 134))
    {
        return true;
    }
    context.Click(628, 621);
    return false;
};
        leaving.Until(context);
        var confirmleaving = () =>
{
    context.GetImage(ref image);
    if (context.TemplateMatch("确认离开苗圃.png", image, out detail, 0.8, 998, 480, 282, 134))
    {
        return true;
    }
    context.Click(628, 621);
    return false;
};
        confirmleaving.Until(context);
    }

    public void MeetByChance(IMaaContext context)
    {
        Thread.Sleep(1000);
        for (int i = 0; i < 3; i++)
        {
            context.Click(624, 355);
            Thread.Sleep(150);
        }
        var image = context.GetImage();
        RecognitionDetail detail;
        int ix = -1;
        int count = 0;
        var entering = () =>
        {
            context.GetImage(ref image);
            if (context.TemplateMatch("思乡心切.png", image, out detail, 0.8, 36, 56, 909, 582)) //336, 65, 452, 417
            {
                ix = 0;
                AddLogByColor("事件: 思乡心切");
                return true;
            }
            if (context.TemplateMatch("沉寂之屋.png", image, out detail, 0.8, 36, 56, 909, 582)) //336, 65, 452, 417
            {
                ix = 1;
                AddLogByColor("事件: 沉寂之屋");
                return true;
            }
            if (context.TemplateMatch("无人商店.png", image, out detail, 0.8, 36, 56, 909, 582))
            {
                ix = 2;
                AddLogByColor("事件: 无人商店");
                return true;
            }
            if (context.TemplateMatch("险路尽头.png", image, out detail, 0.8, 36, 56, 909, 582))
            {
                ix = 3;
                AddLogByColor("事件: 险路尽头");
                return true;
            }
            if (context.TemplateMatch("三重身.png", image, out detail, 0.8, 36, 56, 909, 582))
            {
                ix = 4;
                AddLogByColor("事件: 三重身");
                return true;
            }
            if (context.TemplateMatch("桑尼的邀请.png", image, out detail, 0.8, 36, 56, 909, 582))
            {
                ix = 5;
                AddLogByColor("事件: 桑尼的邀请");
                return true;
            }
            // if (context.TemplateMatch("饕餮廊.png", image, out detail, 0.8, 36, 56, 909, 582))
            // {
            //     ix = 6;
            //     RootView.AddLogByColor("事件: 饕餮廊");
            //     return true;
            // }
            // if (context.TemplateMatch("石山.png", image, out detail, 0.8, 36, 56, 909, 582))
            // {
            //     ix = 7;
            //     RootView.AddLogByColor("事件: 石山");
            //     return true;
            // }
            count++;
            if (count >= 6)
            {
                return true;
            }
            return false;
        };
        entering.Until(context);
        HandleAllMeeting(context, ix);
        var leaving = () =>
        {
            context.GetImage(ref image);
            if (context.TemplateMatch("rougelikeInfo.png", image, out detail, 0.8, 53, 1, 178, 64))
            {
                return true;
            }
            context.Click(628, 621);
            return false;
        };
        leaving.Until(context);
    }

    public void HandleAllMeeting(IMaaContext context, int i)
    {
        switch (i)
        {
            case 0:
                SelectOne(context, 2, 2);
                break;
            case 1:
                SelectOne(context, 3, 3);
                break;
            case 2:
                SelectOne(context, 1, 3);
                break;
            case 3:
                SelectOne(context, 3, 3);
                break;
            case 4:
                SelectOne(context, 2, 2);
                break;
            case 5:
                SelectOne(context, 2, 2);
                break;
            case 6:
                SelectOne(context, 3, 3);
                break;
            default:
                SelectOne(context, 3, 3);
                break;
        }
    }
    public void Combat(IMaaContext context, string NodeName)
    {
        IMaaImageBuffer image = new MaaImageBuffer();
        RecognitionDetail detail;
        ((Func<bool>)(() =>
        {
            context.GetImage(ref image);
            if (context.TemplateMatch("进入作战.png", image, out detail, 0.9, 973, 421, 307, 256) && detail?.HitBox != null)
            {
                Thread.Sleep(800);
                context.Click(detail.HitBox.X + 100, detail.HitBox.Y + 50);
                return true;
            }
            return false;
        })).Until(context);
        ((Func<bool>)(() =>
        {
            context.GetImage(ref image);
            if (context.TemplateMatch("开始作战.png", image, out detail, 0.9, 894, 571, 386, 149) && detail?.HitBox != null)
            {
                Thread.Sleep(800);
                context.Click(detail.HitBox.X + 100, detail.HitBox.Y + 50);
                return true;
            }
            return false;
        })).Until(context);
        ((Func<bool>)(() =>
        {
            context.GetImage(ref image);
            if (context.TemplateMatch("确认放弃.png", image, out detail, 0.9, 594, 410, 533, 168) && detail?.HitBox != null)
            {
                Thread.Sleep(800);
                context.Click(detail.HitBox.X + 100, detail.HitBox.Y + 30);
                return true;
            }
            return false;
        })).Until(context);

        Thread.Sleep(9000);
        ((Func<bool>)(() =>
        {
            context.GetImage(ref image);
            if (context.TemplateMatch("局内设置.png", image, out detail, 0.9, 0, 0, 169, 162) && detail?.HitBox != null)
            {
                Thread.Sleep(1000);
                context.Click(detail.HitBox.X + 30, detail.HitBox.Y + 30);
                return true;
            }
            return false;
        })).Until(context, maxCount: 300, sleepMilliseconds: 500);
        ((Func<bool>)(() =>
        {
            context.GetImage(ref image);
            if (context.TemplateMatch("局内设置.png", image, out detail, 0.9, 0, 0, 169, 162) && detail?.HitBox != null)
            {
                context.Click(detail.HitBox.X + 30, detail.HitBox.Y + 30);
            }
            if (context.TemplateMatch("局内放弃行动.png", image, out detail, 0.9, 633, 214, 249, 271) && detail?.HitBox != null)
            {
                Thread.Sleep(800);
                context.Click(detail.HitBox.X + 100, detail.HitBox.Y + 50);
                return true;
            }
            return false;
        })).Until(context, maxCount: 300, sleepMilliseconds: 500);
        ((Func<bool>)(() =>
        {
            context.GetImage(ref image);
            if (context.TemplateMatch("局内放弃行动.png", image, out detail, 0.9, 633, 214, 249, 271) && detail?.HitBox != null)
            {
                Thread.Sleep(800);
                context.Click(detail.HitBox.X + 100, detail.HitBox.Y + 50);
            }
            if (context.TemplateMatch("确认放弃行动.png", image, out detail, 0.9, 682, 411, 319, 164) && detail?.HitBox != null)
            {
                Thread.Sleep(800);
                context.Click(detail.HitBox.X + 70, detail.HitBox.Y + 50);
                return true;
            }
            return false;
        })).Until(context);

        ((Func<bool>)(() =>
        {
            context.GetImage(ref image);
            if (context.TemplateMatch("一败涂地.png", image, out detail, 0.9, 418, 47, 450, 401) && detail?.HitBox != null)
            {
                Thread.Sleep(800);
                context.Click(detail.HitBox.X, detail.HitBox.Y);
                return true;
            }
            return false;
        })).Until(context);

        Thread.Sleep(5000);
        ((Func<bool>)(() =>
        {
            context.GetImage(ref image);
            if (context.TemplateMatch("rougelikeInfo.png", image, out detail, 0.8, 53, 1, 178, 64))
            {
                return true;
            }
            context.Click(628, 621);
            return false;
        })).Until(context);
    }

    public void SelectOne(IMaaContext context, int targetOptionIndex, int totalOptions)
    {
        Thread.Sleep(600);
        var screenHeight = 720;

        var optionHeight = 140;

        var verticalSpacing = 12.5;

        var totalOptionsHeight = totalOptions * optionHeight + (totalOptions - 1) * verticalSpacing;

        var remainingSpace = screenHeight - totalOptionsHeight;

        var topMargin = remainingSpace / 2;

        var clickY = topMargin + (targetOptionIndex - 1) * (optionHeight + verticalSpacing) + optionHeight / 2d;

        var clickX = 1100;
        IMaaImageBuffer image = new MaaImageBuffer();
        Thread.Sleep(500);
        var select = () =>
        {
            context.GetImage(ref image);
            if (context.TemplateMatch("确认这么做.png", image, out var detail, 0.8, 1032, 0, 247, 720) && detail?.HitBox != null)
            {
                context.Click(detail.HitBox.X, detail.HitBox.Y);
                return true;
            }
            LoggerHelper.Info($"{clickX}, {(int)clickY}");
            context.Click(clickX, (int)clickY);
            return false;
        };
        select.Until(context);
    }
}
