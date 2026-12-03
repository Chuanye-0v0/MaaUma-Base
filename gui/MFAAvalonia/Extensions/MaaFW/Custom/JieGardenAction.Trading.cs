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
//     public bool SaveMoney(IMaaContext context, RunArgs args)
//     {
//         RecognitionDetail detail;
//         var enter1 = () =>
//         {
//             var image = context.GetImage();
//             if (context.TemplateMatch("Roguelike@StageTraderInvestSystem.png", image, out detail, 0.75, 400, 172, 230, 150))
//             {
//                 context.Click(detail.HitBox.X, detail.HitBox.Y);
//                 return true;
//             }
//             return false;
//         };
//         enter1.Until(context, 150);
//         Thread.Sleep(300);
//         var enter2 = () =>
//         {
//             var image = context.GetImage();
//
//             if (context.TemplateMatch("Roguelike@StageTraderInvestSystem.png", image, out detail, 0.75, 400, 172, 230, 150))
//             {
//                 context.Click(detail.HitBox.X, detail.HitBox.Y);
//             }
//             if (context.TemplateMatch("Roguelike@StageTraderInvestSystemEnter.png", image, out detail, 0.9, 460, 273, 420, 200))
//             {
//                 LoggerHelper.Info($"{detail.HitBox.X}, {detail.HitBox.Y}");
//                 context.Click(640, 360);
//                 return true;
//             }
//             return false;
//         };
//         enter2.Until(context, 200);
//         Thread.Sleep(600);
//         var imageBuffer = context.GetImage();
//
//         var text = context.GetText(543, 334, 191, 65, imageBuffer);
//         var before = text.ToInt();
//         if (before == 999)
//             return true;
//         var result = 0;
//         var saving = () =>
//         {
//             var image = context.GetImage();
//             if (context.TemplateMatch("Roguelike@StageTraderInvestSystemEnter.png", image, out detail, 0.9, 460, 273, 420, 200))
//             {
//                 context.Click(640, 360);
//             }
//             if (context.TemplateMatch("Roguelike@StageTraderInvestSystemError.png", image, out detail, 0.9, 454,
//                     191,
//                     355,
//                     279))
//             {
//                 result = 1;
//                 return true;
//             }
//             if (context.TemplateMatch("notEnoughMoney.png", image, out detail, 0.9, 787,
//                     457,
//                     413,
//                     80))
//             {
//                 result = 2;
//                 return true;
//             }
//             if (context.TemplateMatch("fullOfMoney.png", image, out detail, 0.8, 728,
//                     49,
//                     551,
//                     475))
//             {
//                 result = 0;
//                 return true;
//             }
//             context.Click(980, 495);
//             Thread.Sleep(70);
//             context.Click(980, 495);
//             Thread.Sleep(70);
//             context.Click(980, 495);
//             return false;
//         };
//         saving.Until(context, 150, maxCount: 100);
//         int after = 0;
//         switch (result)
//         {
//             case 0:
//                 after = 999;
//                 break;
//             case 1:
//                 // var leave1 = () =>
//                 // {
//                 //     var image = context.GetImage();
//                 //     if (context.TemplateMatch("Roguelike@StageTraderInvestSystemLeave.png", image, out var detail, 0.75, 480, 472, 300, 70))
//                 //     {
//                 //         context.Click(detail.HitBox.X, detail.HitBox.Y);
//                 //         return true;
//                 //     }
//                 //     return false;
//                 // };
//                 // leave1.Until(150, errorAction: () =>
//                 // {
//                 //     context.OverrideNext(args.NodeName, ["启动检测"]);
//                 // });
//                 //
//                 // var leave2 = () =>
//                 // {
//                 //     var image = context.GetImage();
//                 //     if (context.OCR("算了", image, out var detail, 732, 472, 145, 43))
//                 //     {
//                 //         context.Click(detail.HitBox.X, detail.HitBox.Y);
//                 //         return true;
//                 //     }
//                 //     return false;
//                 // };
//                 // leave2.Until(150, errorAction: () =>
//                 // {
//                 //     context.OverrideNext(args.NodeName, ["启动检测"]);
//                 // });
//                 Thread.Sleep(500);
//                 context.GetImage(ref imageBuffer);
//
//                 var text1 = context.GetText(632, 197, 78, 54, imageBuffer);
//                 after = text1.ToInt();
//
//                 break;
//             case 2:
//                 Thread.Sleep(500);
//                 context.GetImage(ref imageBuffer);
//
//                 var text2 = context.GetText(543, 334, 191, 65, imageBuffer);
//                 after = text2.ToInt();
//
//                 break;
//         }
//
//         Money += after - before;
//         RootView.AddLogByColor(
//             $"已投资 {Money}(+{after - before}),存款: {after}",
//             "LightSeaGreen");
//         if (result != 0 && after != 999)
//             return false;
//         return true;
//     }
//     public void GetSomething(IMaaContext context)
//     {
//         IMaaImageBuffer image = new MaaImageBuffer();
//         Thread.Sleep(1000);
//         for (int i = 0; i < 3; i++)
//         {
//             context.Click(624, 355);
//             Thread.Sleep(150);
//         }
//         var xh = () =>
//         {
//             context.GetImage(ref image);
//             if (context.TemplateMatch("相会.png", image, out _, 0.8, 286, 15, 552, 517))
//             {
//                 Thread.Sleep(1000);
//                 return true;
//             }
//             context.Click(624, 355);
//             return false;
//         };
//         xh.Until(context);
//         Thread.Sleep(1000);
//
//         SelectOne(context, 1, 1);
//         Thread.Sleep(1000);
//         context.Click(624, 355);
//         Thread.Sleep(1000);
//         SelectOne(context, 1, 3);
//         var leaving = () =>
//         {
//             context.GetImage(ref image);
//             if (context.TemplateMatch("rougelikeInfo.png", image, out _, 0.8, 53, 1, 178, 64))
//             {
//                 return true;
//             }
//             context.Click(628, 621);
//             return false;
//         };
//         leaving.Until(context);
//     }
// }
