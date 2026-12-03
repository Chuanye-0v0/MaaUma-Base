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
// public partial class JieGardenAction : IMaaCustomAction
// {
//     public string Name { get; set; } = "JieGardenAction";
//     public long Money = 0;
//     public bool Run(in IMaaContext context, in RunArgs args, in RunResults results)
//     {
//         try
//         {
//             return Execute(context, args);
//         }
//         catch (OperationCanceledException)
//         {
//             LoggerHelper.Info("Stopping MaaCustomAction");
//             return false;
//         }
//         catch (MaaStopException)
//         {
//             LoggerHelper.Info("Stopping MaaCustomAction");
//             return false;
//         }
//         catch (MaaErrorHandleException)
//         {
//             LoggerHelper.Info("ErrorHandle MaaCustomAction");
//             try
//             {
//                 ErrorHandle(context, args);
//                 return Run(context, args, results);
//             }
//             catch (Exception e)
//             {
//                 LoggerHelper.Error(e);
//                 return false;
//             }
//         }
//     }
//
//     protected bool Execute(IMaaContext context, RunArgs args)
//     {
//         IMaaImageBuffer image = new MaaImageBuffer();
//         RecognitionDetail? detail;
//         bool shouldContinue = true;
//         //进入
//         while (shouldContinue)
//         {
//             context.GetImage(ref image);
//             var combatCount = 0;
//             ((Func<bool>)(() =>
//             {
//                 context.GetImage(ref image);
//                 if (context.TemplateMatch("Roguelike@ExitThenAbandon.png", image, out detail, 0.75, 0, 0, 130, 60) && detail?.HitBox != null)
//                 {
//                     Leave(context, args);
//                 }
//                 if (context.TemplateMatch("放弃本次探索.png", image, out detail, 0.75, 1002, 184, 274, 250) && detail?.HitBox != null)
//                 {
//                     Leave(context, args, true);
//                 }
//                 if (context.TemplateMatch("开始探索.png", image, out detail, 0.9, 1006, 470, 264, 250) && detail?.HitBox != null)
//                 {
//                     context.Click(detail.HitBox.X, detail.HitBox.Y);
//                     return true;
//                 }
//                 return false;
//             })).Until(context);
//
//             Thread.Sleep(1000);
//
//             ((Func<bool>)(() =>
//             {
//                 context.GetImage(ref image);
//                 if (context.TemplateMatch("指挥分队.png", image, out detail, 0.9, 25, 181, 288, 355) && detail?.HitBox != null)
//                 {
//                     context.Click(detail.HitBox.X, detail.HitBox.Y);
//                     return true;
//                 }
//                 return false;
//             })).Until(context);
//             Thread.Sleep(500);
//             ((Func<bool>)(() =>
//             {
//                 context.GetImage(ref image);
//                 if (context.TemplateMatch("指挥分队.png", image, out detail, 0.9, 25, 181, 288, 355) && detail?.HitBox != null)
//                 {
//                     context.Click(detail.HitBox.X, detail.HitBox.Y);
//                 }
//                 if (context.TemplateMatch("确定.png", image, out detail, 0.9, 51, 485, 233, 168) && detail?.HitBox != null)
//                 {
//                     context.Click(detail.HitBox.X, detail.HitBox.Y);
//                     return true;
//                 }
//                 return false;
//             })).Until(context);
//
//             Thread.Sleep(1000);
//
//             int cz = 0;
//             ((Func<bool>)(() =>
//             {
//                 context.GetImage(ref image);
//                 if (context.TemplateMatch("先手必胜.png", image, out detail, 0.9, 4, 162, 333, 321) && detail?.HitBox != null)
//                 {
//                     Thread.Sleep(200);
//                     context.Click(detail.HitBox.X, detail.HitBox.Y);
//                     return true;
//                 }
//                 if (cz != 1 && context.TemplateMatch("储备金支援.png", image, out detail, 0.9, 214, 205, 840, 292) && detail?.HitBox != null)
//                 {
//                     Thread.Sleep(200);
//                     cz = 1;
//                     context.Click(detail.HitBox.X + 30, detail.HitBox.Y + 30);
//                 }
//                 if (cz != 1 && context.TemplateMatch("随手拿点啥.png", image, out detail, 0.9, 214, 205, 840, 292) && detail?.HitBox != null)
//                 {
//                     Thread.Sleep(200);
//                     cz = 1;
//                     context.Click(detail.HitBox.X + 30, detail.HitBox.Y + 30);
//                 }
//                 if (cz != 1 && context.TemplateMatch("准备好门票.png", image, out detail, 0.9, 214, 205, 840, 292) && detail?.HitBox != null)
//                 {
//                     Thread.Sleep(200);
//                     cz = 1;
//                     context.Click(detail.HitBox.X + 30, detail.HitBox.Y + 30);
//                 }
//                 if (cz != 1 && context.TemplateMatch("更多补给品.png", image, out detail, 0.9, 214, 205, 840, 292) && detail?.HitBox != null)
//                 {
//                     Thread.Sleep(200);
//                     cz = 1;
//                     context.Click(detail.HitBox.X + 30, detail.HitBox.Y + 30);
//                 }
//                 
//                 if (cz == 1 && context.TemplateMatch("确定.png", image, out detail, 0.8, 199, 514, 881, 100) && detail?.HitBox != null)
//                 {
//                     Thread.Sleep(1200);
//                     context.Click(detail.HitBox.X, detail.HitBox.Y);
//                 }
//                 return false;
//             })).Until(context, sleepMilliseconds: 500);
//             Thread.Sleep(1000);
//             ((Func<bool>)(() =>
//             {
//                 context.GetImage(ref image);
//                 if (context.TemplateMatch("先手必胜.png", image, out detail, 0.9, 4, 162, 333, 321) && detail?.HitBox != null)
//                 {
//                     context.Click(detail.HitBox.X, detail.HitBox.Y);
//                 }
//
//                 if (context.TemplateMatch("确定.png", image, out detail, 0.9, 51, 485, 233, 168) && detail?.HitBox != null)
//                 {
//                     context.Click(detail.HitBox.X, detail.HitBox.Y);
//                     return true;
//                 }
//                 return false;
//             })).Until(context);
//
//             Thread.Sleep(1000);
//             for (int i = 0; i < 3; i++)
//             {
//                 ((Func<bool>)(() =>
//                 {
//                     context.GetImage(ref image);
//                     if (context.TemplateMatch("招募.png", image, out detail, 0.9, 188, 471, 1030, 158) && detail?.HitBox != null)
//                     {
//                         Thread.Sleep(200);
//                         context.Click(detail.HitBox.X, detail.HitBox.Y);
//                         return true;
//                     }
//                     return false;
//                 })).Until(context);
//                 Thread.Sleep(1000);
//                 ((Func<bool>)(() =>
//                 {
//                     context.GetImage(ref image);
//                     if (context.TemplateMatch("招募.png", image, out detail, 0.9, 188, 471, 1030, 158) && detail?.HitBox != null)
//                     {
//                         Thread.Sleep(600);
//                         context.Click(detail.HitBox.X, detail.HitBox.Y);
//                     }
//                     if (context.TemplateMatch("放弃招募.png", image, out detail, 0.9, 817, 600, 260, 120) && detail?.HitBox != null)
//                     {
//
//                         Thread.Sleep(100);
//                         context.Click(detail.HitBox.X, detail.HitBox.Y);
//                         return true;
//                     }
//                     return false;
//                 })).Until(context);
//                 Thread.Sleep(1000);
//                 ((Func<bool>)(() =>
//                 {
//                     context.GetImage(ref image);
//                     if (context.TemplateMatch("放弃招募.png", image, out detail, 0.9, 817, 600, 260, 120) && detail?.HitBox != null)
//                     {
//
//                         Thread.Sleep(100);
//                         context.Click(detail.HitBox.X, detail.HitBox.Y);
//                     }
//                     if (context.TemplateMatch("确认放弃.png", image, out detail, 0.9, 594, 410, 533, 168) && detail?.HitBox != null)
//                     {
//                         Thread.Sleep(100);
//                         context.Click(detail.HitBox.X + 70, detail.HitBox.Y + 20);
//                         return true;
//                     }
//                     return false;
//                 })).Until(context);
//             }
//             Thread.Sleep(1000);
//             ((Func<bool>)(() =>
//             {
//                 context.GetImage(ref image);
//                 if (context.TemplateMatch("安全第一.png", image, out detail, 0.9, 1030, 223, 250, 352) && detail?.HitBox != null)
//                 {
//                     context.Click(detail.HitBox.X, detail.HitBox.Y);
//                     return true;
//                 }
//                 return false;
//             })).Until(context);
//             Thread.Sleep(5000);
//             ((Func<bool>)(() =>
//             {
//                 context.GetImage(ref image);
//                 if (context.TemplateMatch("通宝确认.png", image, out detail, 0.9, 1018, 459, 187, 162) && detail?.HitBox != null)
//                 {
//                     Thread.Sleep(800);
//                     context.Click(detail.HitBox.X, detail.HitBox.Y);
//                     return true;
//                 }
//                 context.Click(631, 610);
//                 return false;
//             })).Until(context, maxCount: 50, errorAction: () => context.Click(1103, 528));
//
//             int i1 = 0, res;
//             var level = () =>
//             {
//                 if (i1++ == 0)
//                 {
//                     res = Find(context, 280, 120, 220, 460, args.NodeName, true);
//                 }
//                 else
//                 {
//                     res = Find(context, 480, 90, 485, 520, args.NodeName);
//                 }
//                 switch (res)
//                 {
//                     case -1:
//                         return true;
//                     case 0:
//                         Thread.Sleep(700);
//                         var enteringEncouter = () =>
//                         {
//                             context.GetImage(ref image);
//                             if (context.TemplateMatch("进入不期而遇.png", image, out detail, 0.8, 973, 421, 307, 256) && detail?.HitBox != null)
//                             {
//                                 int x = detail.HitBox.X + 100, y = detail.HitBox.Y + 50;
//                                 context.Click(x, y);
//                                 return true;
//                             }
//                             return false;
//                         };
//                         enteringEncouter.Until(context);
//                         MeetByChance(context, args.NodeName);
//                         break;
//                     case 1:
//                         if (++combatCount > 1)
//                         {
//                             if (Leave(context, args))
//                             {
//                                 return true;
//                             }
//                         }
//                         LoggerHelper.Info("战斗次数:" + combatCount);
//                         Combat(context, args.NodeName);
//                         break;
//                     case 2:
//                         Thread.Sleep(700);
//                         var enteringTrader = () =>
//                         {
//                             context.GetImage(ref image);
//                             if (context.TemplateMatch("进入诡意行商.png", image, out detail, 0.8, 973, 421, 307, 256) && detail?.HitBox != null)
//                             {
//                                 context.Click(detail.HitBox.X + 100, detail.HitBox.Y + 100);
//                                 return true;
//                             }
//                             return false;
//                         };
//                         enteringTrader.Until(context);
//                         if (SaveMoney(context, args))
//                         {
//                             throw new Exception("999源石锭!");
//                         }
//                         else
//                         {
//                             Leave(context, args);
//                             return true;
//                         }
//                     case 3:
//                         Thread.Sleep(700);
//                         var v1 = () =>
//                         {
//                             context.GetImage(ref image);
//                             if (context.TemplateMatch("进入诡意行商.png", image, out detail, 0.8, 973, 421, 307, 256) && detail?.HitBox != null)
//                             {
//                                 int x = detail.HitBox.X + 100, y = detail.HitBox.Y + 50;
//                                 context.Click(x, y);
//                                 return true;
//                             }
//                             return false;
//                         };
//                         v1.Until(context);
//                         GetSomething(context);
//                         break;
//
//                 }
//                 return false;
//             };
//             level.Until(context);
//         }
//         return true;
//     }
//
//     public bool Leave(IMaaContext context, RunArgs args, bool hasExited = false)
//     {
//         if (!hasExited)
//         {
//             ((Func<bool>)(() =>
//             {
//                 var image = context.GetImage();
//                 if (context.TemplateMatch("Roguelike@ExitThenAbandon.png", image, out var detail, 0.75, 0, 0, 130, 60) && detail?.HitBox != null)
//                 {
//                     context.Click(detail.HitBox.X, detail.HitBox.Y);
//                     return true;
//                 }
//                 return false;
//             })).Until(context);
//         }
//         Thread.Sleep(400);
//         ((Func<bool>)(() =>
//         {
//             var image = context.GetImage();
//             if (context.TemplateMatch("Roguelike@ExitThenAbandon.png", image, out var detail, 0.75, 0, 0, 130, 60) && detail?.HitBox != null)
//             {
//                 context.Click(detail.HitBox.X, detail.HitBox.Y);
//             }
//             if (context.TemplateMatch("放弃本次探索.png", image, out detail, 0.75, 1002, 184, 274, 250) && detail?.HitBox != null)
//             {
//                 context.Click(detail.HitBox.X + 50, detail.HitBox.Y + 50);
//                 return true;
//             }
//             return false;
//         })).Until(context);
//         Thread.Sleep(400);
//         ((Func<bool>)(() =>
//         {
//             var image = context.GetImage();
//             if (context.TemplateMatch("放弃本次探索.png", image, out var detail, 0.75, 1002, 184, 274, 250) && detail?.HitBox != null)
//             {
//                 context.Click(detail.HitBox.X + 50, detail.HitBox.Y + 50);
//             }
//             if (context.TemplateMatch("确认放弃.png", image, out detail, 0.9, 594, 410, 533, 168) && detail?.HitBox != null)
//             {
//                 Thread.Sleep(100);
//                 context.Click(detail.HitBox.X + 70, detail.HitBox.Y + 20);
//                 return true;
//             }
//             return false;
//         })).Until(context);
//         ((Func<bool>)(() =>
//         {
//             var image = context.GetImage();
//             if (context.TemplateMatch("开始探索.png", image, out var detail, 0.75, 1006, 470, 264, 250) && detail?.HitBox != null)
//             {
//                 Thread.Sleep(1400);
//                 return true;
//             }
//             context.Click(631, 610);
//             return false;
//         })).Until(context, sleepMilliseconds: 500, maxCount: 300);
//         Thread.Sleep(1400);
//         ((Func<bool>)(() =>
//         {
//             var image = context.GetImage();
//             if (context.TemplateMatch("开始探索.png", image, out var detail, 0.75, 1006, 470, 264, 250) && detail?.HitBox != null)
//             {
//                 return true;
//             }
//             context.Click(631, 610);
//             return false;
//         })).Until(context, sleepMilliseconds: 500, maxCount: 300);
//         Thread.Sleep(1400);
//         ((Func<bool>)(() =>
//         {
//             var image = context.GetImage();
//             if (context.TemplateMatch("开始探索.png", image, out var detail, 0.75, 1006, 470, 264, 250) && detail?.HitBox != null)
//             {
//                 return true;
//             }
//             context.Click(631, 610);
//             return false;
//         })).Until(context, sleepMilliseconds: 500, maxCount: 300);
//         return true;
//     }
//
//     protected virtual void ErrorHandle(IMaaContext context, RunArgs args)
//     {
//         ((Func<bool>)(() =>
//         {
//             var image = context.GetImage();
//             if (context.TemplateMatch("Roguelike@ExitThenAbandon.png", image, out var detail, 0.75, 0, 0, 130, 60) && detail?.HitBox != null)
//             {
//                 Leave(context, args);
//             }
//             if (context.TemplateMatch("放弃本次探索.png", image, out detail, 0.75, 1002, 184, 274, 250) && detail?.HitBox != null)
//             {
//                 Leave(context, args, true);
//             }
//             if (context.TemplateMatch("开始探索.png", image, out detail, 0.9, 1006, 470, 264, 250) && detail?.HitBox != null)
//             {
//                 context.Click(detail.HitBox.X, detail.HitBox.Y);
//                 return true;
//             }
//             return false;
//         })).Until(context, outE: true);
//     }
// }
