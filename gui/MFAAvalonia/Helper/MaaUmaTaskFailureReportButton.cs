using Avalonia;
using Avalonia.Controls;
using Avalonia.Interactivity;
using MFAAvalonia.ViewModels.Pages;
using System;

namespace MFAAvalonia.Helper;

/// <summary>Only preview the latest failed job. Submission requires a second, explicit click.</summary>
public sealed class MaaUmaTaskFailureReportButton : Button
{
    private bool reporting;

    public MaaUmaTaskFailureReportButton()
    {
        IsVisible=!StrategyPackCatalog.IsSessionLaunch;
        Content="查看并提交失败报告";
        ToolTip.SetTip(this,"先预览最近一次失败，可选择附带停机截图。点击提交后才会发送。");
        Click+=SubmitFailure;
    }

    private async void SubmitFailure(object? sender,RoutedEventArgs args)
    {
        if(reporting || StrategyPackCatalog.IsSessionLaunch)return;
        reporting=true;IsEnabled=false;
        try {
            using var panel=MaaUmaRuntimeStopReportPanel.Local(AppContext.BaseDirectory);
            var current = (DataContext as TaskQueueViewModel)?.Processor.DailyReportContext;
            panel.SetDailyFailure(current);
            var dialog=panel.CreateWindow("日活 · 任务失败报告");
            var closing=new System.Threading.Tasks.TaskCompletionSource<bool>();
            dialog.Closed+=(_,_)=>closing.TrySetResult(true);
            if(TopLevel.GetTopLevel(this) is Window owner)dialog.Show(owner);
            else dialog.Show();
            await panel.LoadEvidenceAsync();
            await closing.Task;
        }catch {
            // Reporting never changes the task queue or propagates into gameplay.
            ToolTip.SetTip(this,"报告未能打开，请重试或使用导出日志。");
        }finally{reporting=false;IsEnabled=true;}
    }
}
