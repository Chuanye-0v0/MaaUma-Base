// using MaaFramework.Binding;
// using MaaFramework.Binding.Buffers;
// using MaaFramework.Binding.Custom;
// using MFAAvalonia.Helper;
// using MFAAvalonia.Views.Windows;
// using System;
// using System.Threading;
//
// namespace MFAAvalonia.Extensions.MaaFW.Custom;
//
// public partial class JieGardenAction
// {
//     public void MeetByChance(IMaaContext context, string NodeName)
//     {
//         Thread.Sleep(1000);
//         for (int i = 0; i < 3; i++)
//         {
//             context.Click(624, 355);
//             Thread.Sleep(150);
//         }
//         var image = context.GetImage();
//         RecognitionDetail detail;
//         int ix = -1;
//         int count = 0;
//         var entering = () =>
//         {
//             context.GetImage(ref image);
//             if (context.TemplateMatch("护鸭金刚.png", image, out detail, 0.8, 286, 15, 552, 517)) //336, 65, 452, 417
//             {
//                 ix = 0;
//                 RootView.AddLogByColor("事件: 护鸭金刚");
//                 return true;
//             }
//             if (context.TemplateMatch("来者不拒.png", image, out detail, 0.8, 286, 15, 552, 517))
//             {
//                 ix = 1;
//                 RootView.AddLogByColor("事件: 来者不拒");
//                 return true;
//             }
//             if (context.TemplateMatch("偏安.png", image, out detail, 0.8, 286, 15, 552, 517))
//             {
//                 ix = 2;
//                 RootView.AddLogByColor("事件: 偏安");
//                 return true;
//             }
//             if (context.TemplateMatch("传讯.png", image, out detail, 0.8, 286, 15, 552, 517))
//             {
//                 ix = 3;
//                 RootView.AddLogByColor("事件: 传讯");
//                 return true;
//             }
//             if (context.TemplateMatch("岔路.png", image, out detail, 0.8, 286, 15, 552, 517))
//             {
//                 ix = 4;
//                 RootView.AddLogByColor("事件: 岔路");
//                 return true;
//             }
//             if (context.TemplateMatch("石山.png", image, out detail, 0.8, 286, 15, 552, 517))
//             {
//                 ix = 5;
//                 RootView.AddLogByColor("事件: 石山");
//                 return true;
//             }
//             if (context.TemplateMatch("饕餮廊.png", image, out detail, 0.8, 286, 15, 552, 517))
//             {
//                 ix = 6;
//                 RootView.AddLogByColor("事件: 饕餮廊");
//                 return true;
//             }
//             if (context.TemplateMatch("石山.png", image, out detail, 0.8, 286, 15, 552, 517))
//             {
//                 ix = 7;
//                 RootView.AddLogByColor("事件: 石山");
//                 return true;
//             }
//             count++;
//             if (count >= 6)
//             {
//                 return true;
//             }
//             return false;
//         };
//         entering.Until(context);
//         HandleAllMeeting(context, NodeName, ix);
//         var leaving = () =>
//         {
//             context.GetImage(ref image);
//             if (context.TemplateMatch("rougelikeInfo.png", image, out detail, 0.8, 53, 1, 178, 64))
//             {
//                 return true;
//             }
//             context.Click(628, 621);
//             return false;
//         };
//         leaving.Until(context);
//     }
//
//     public void HandleAllMeeting(IMaaContext context, string NodeName, int i)
//     {
//         switch (i)
//         {
//             case 0:
//                 SelectOne(context, 2, 2);
//                 break;
//             case 1:
//                 SelectOne(context, 3, 3);
//                 break;
//             case 2:
//                 SelectOne(context, 2, 2);
//                 break;
//             case 3:
//                 SelectOne(context, 1, 3);
//                 break;
//             case 4:
//                 SelectOne(context, 1, 4);
//                 break;
//             case 5:
//                 SelectOne(context, 3, 3);
//                 break;
//             case 6:
//                 SelectOne(context, 3, 3);
//                 break;
//             default:
//                 SelectOne(context, 3, 3);
//                 break;
//         }
//     }
//     public void Combat(IMaaContext context, string NodeName)
//     {
//         IMaaImageBuffer image = new MaaImageBuffer();
//         RecognitionDetail detail;
//         ((Func<bool>)(() =>
//         {
//             context.GetImage(ref image);
//             if (context.TemplateMatch("进入作战.png", image, out detail, 0.9, 973, 421, 307, 256) && detail?.HitBox != null)
//             {
//                 Thread.Sleep(800);
//                 context.Click(detail.HitBox.X + 100, detail.HitBox.Y + 50);
//                 return true;
//             }
//             return false;
//         })).Until(context);
//         ((Func<bool>)(() =>
//         {
//             context.GetImage(ref image);
//             if (context.TemplateMatch("开始作战.png", image, out detail, 0.9, 894, 571, 386, 149) && detail?.HitBox != null)
//             {
//                 Thread.Sleep(800);
//                 context.Click(detail.HitBox.X + 100, detail.HitBox.Y + 50);
//                 return true;
//             }
//             return false;
//         })).Until(context);
//         ((Func<bool>)(() =>
//         {
//             context.GetImage(ref image);
//             if (context.TemplateMatch("确认放弃.png", image, out detail, 0.9, 594, 410, 533, 168) && detail?.HitBox != null)
//             {
//                 Thread.Sleep(800);
//                 context.Click(detail.HitBox.X + 100, detail.HitBox.Y + 30);
//                 return true;
//             }
//             return false;
//         })).Until(context);
//
//         Thread.Sleep(9000);
//         ((Func<bool>)(() =>
//         {
//             context.GetImage(ref image);
//             if (context.TemplateMatch("局内设置.png", image, out detail, 0.9, 0, 0, 169, 162) && detail?.HitBox != null)
//             {
//                 Thread.Sleep(1000);
//                 context.Click(detail.HitBox.X + 30, detail.HitBox.Y + 30);
//                 return true;
//             }
//             return false;
//         })).Until(context, maxCount: 300, sleepMilliseconds: 500);
//         ((Func<bool>)(() =>
//         {
//             context.GetImage(ref image);
//             if (context.TemplateMatch("局内设置.png", image, out detail, 0.9, 0, 0, 169, 162) && detail?.HitBox != null)
//             {
//                 context.Click(detail.HitBox.X + 30, detail.HitBox.Y + 30);
//             }
//             if (context.TemplateMatch("局内放弃行动.png", image, out detail, 0.9, 633, 214, 249, 271) && detail?.HitBox != null)
//             {
//                 Thread.Sleep(800);
//                 context.Click(detail.HitBox.X + 100, detail.HitBox.Y + 50);
//                 return true;
//             }
//             return false;
//         })).Until(context, maxCount: 300, sleepMilliseconds: 500);
//         ((Func<bool>)(() =>
//         {
//             context.GetImage(ref image);
//             if (context.TemplateMatch("局内放弃行动.png", image, out detail, 0.9, 633, 214, 249, 271) && detail?.HitBox != null)
//             {
//                 Thread.Sleep(800);
//                 context.Click(detail.HitBox.X + 100, detail.HitBox.Y + 50);
//             }
//             if (context.TemplateMatch("确认放弃行动.png", image, out detail, 0.9, 682, 411, 319, 164) && detail?.HitBox != null)
//             {
//                 Thread.Sleep(800);
//                 context.Click(detail.HitBox.X + 70, detail.HitBox.Y + 50);
//                 return true;
//             }
//             return false;
//         })).Until(context);
//
//         ((Func<bool>)(() =>
//         {
//             context.GetImage(ref image);
//             if (context.TemplateMatch("一败涂地.png", image, out detail, 0.9, 418, 47, 450, 401) && detail?.HitBox != null)
//             {
//                 Thread.Sleep(800);
//                 context.Click(detail.HitBox.X, detail.HitBox.Y);
//                 return true;
//             }
//             return false;
//         })).Until(context);
//
//         Thread.Sleep(5000);
//         ((Func<bool>)(() =>
//         {
//             context.GetImage(ref image);
//             if (context.TemplateMatch("rougelikeInfo.png", image, out detail, 0.8, 53, 1, 178, 64))
//             {
//                 return true;
//             }
//             context.Click(628, 621);
//             return false;
//         })).Until(context);
//     }
//
//     public void SelectOne(IMaaContext context, int targetOptionIndex, int totalOptions)
//     {
//         Thread.Sleep(600);
//         var screenHeight = 720;
//
//         var optionHeight = 140;
//
//         var verticalSpacing = 12.5;
//
//         var totalOptionsHeight = totalOptions * optionHeight + (totalOptions - 1) * verticalSpacing;
//
//         var remainingSpace = screenHeight - totalOptionsHeight;
//
//         var topMargin = remainingSpace / 2;
//
//         var clickY = topMargin + (targetOptionIndex - 1) * (optionHeight + verticalSpacing) + optionHeight / 2d;
//
//         var clickX = 1100;
//         IMaaImageBuffer image = new MaaImageBuffer();
//         Thread.Sleep(500);
//         var select = () =>
//         {
//             context.GetImage(ref image);
//             if (context.TemplateMatch("确认这么做.png", image, out var detail, 0.8, 1032, 0, 247, 720) && detail?.HitBox != null)
//             {
//                 context.Click(detail.HitBox.X, detail.HitBox.Y);
//                 return true;
//             }
//             LoggerHelper.Info($"{clickX}, {(int)clickY}");
//             context.Click(clickX, (int)clickY);
//             return false;
//         };
//         select.Until(context);
//     }
//
//     public int Find(IMaaContext context, int x, int y, int width, int height, string NodeName, bool spec = false)
//     {
//         int i = 0;
//         var selectFirst = false;
//         var find = () =>
//         {
//             RecognitionDetail detail;
//             var image = context.GetImage();
//             if (spec && context.TemplateMatch("不期而遇.png", image, out detail, 0.76, 740, 171, 221, 140) && detail?.HitBox != null)
//             {
//                 selectFirst = true;
//             }
//             if (spec && context.TemplateMatch("得偿所愿.png", image, out detail, 0.76, 740, 171, 221, 140) && detail?.HitBox != null)
//             {
//                 selectFirst = true;
//             }
//             if (!spec && context.TemplateMatch("诡意行商.png", image, out detail, 0.8, x, y, width, height) && detail?.HitBox != null)
//             {
//                 context.Click(detail.HitBox.X, detail.HitBox.Y);
//                 RootView.AddLogByColor("关卡: 诡意行商", "ForestGreen");
//                 i = 2;
//                 return true;
//             }
//             if (!spec && context.TemplateMatch("不期而遇.png", image, out detail, 0.87, x, y, width, height) && detail?.HitBox != null)
//             {
//                 if (context.ColorMatch(31, 170, 159, 1, 117, 108, image, out detail, 0.87, detail.HitBox.X, detail.HitBox.Y, detail.HitBox.Width, detail.HitBox.Height, 16) && detail?.HitBox != null)
//                 {
//                     context.Click(detail.HitBox.X, detail.HitBox.Y);
//                     i = 0;
//                     Thread.Sleep(400);
//                     context.Click(detail.HitBox.X, detail.HitBox.Y);
//                     return true;
//                 }
//             }
//             if (!spec && context.TemplateMatch("得偿所愿.png", image, out detail, 0.87, x, y, width, height) && detail?.HitBox != null)
//             {
//                 if (context.ColorMatch(70, 168, 93, 0, 86, 56, image, out detail, 0.87, detail.HitBox.X, detail.HitBox.Y, detail.HitBox.Width, detail.HitBox.Height, 16) && detail?.HitBox != null)
//                 {
//                     context.Click(detail.HitBox.X, detail.HitBox.Y);
//                     RootView.AddLogByColor("关卡: 得偿所愿", "ForestGreen");
//                     i = 3;
//                     Thread.Sleep(400);
//                     context.Click(detail.HitBox.X, detail.HitBox.Y);
//                     return true;
//                 }
//             }
//             if (context.TemplateMatch("作战.png", image, out detail, 0.8, x, y, width, height, order: selectFirst ? "Vertical" : "Score") && detail?.HitBox != null)
//             {
//                 context.Click(detail.HitBox.X, detail.HitBox.Y);
//                 RootView.AddLogByColor("关卡: 作战", "MediumPurple");
//                 i = 1;
//                 Thread.Sleep(400);
//                 context.Click(detail.HitBox.X, detail.HitBox.Y);
//                 return true;
//             }
//             if (context.TemplateMatch("紧急作战.png", image, out detail, 0.85, x, y, width, height, order: selectFirst ? "Vertical" : "Score") && detail?.HitBox != null)
//             {
//                 context.Click(detail.HitBox.X, detail.HitBox.Y);
//                 RootView.AddLogByColor("关卡: 紧急作战", "MediumPurple");
//                 i = 1;
//                 Thread.Sleep(400);
//                 context.Click(detail.HitBox.X, detail.HitBox.Y);
//                 return true;
//             }
//
//             return false;
//         };
//         find.Until(context, 700, maxCount: 12);
//         return i;
//     }
//
// }
