using Avalonia;
using Avalonia.Controls;
using Avalonia.Interactivity;
using System;
using System.Threading.Tasks;

namespace MFAAvalonia.Helper;

/// <summary>Open the most recent failure locally. Nothing is submitted.</summary>
public sealed class MaaUmaTaskFailureReportButton : Button
{
    private bool reporting;

    public MaaUmaTaskFailureReportButton()
    {
        IsVisible=!StrategyPackCatalog.IsSessionLaunch;
        Content="查看失败报告";
        ToolTip.SetTip(this,"读取最近失败任务的本地脱敏摘要，不上传。");
        Click+=SubmitFailure;
    }

    private async void SubmitFailure(object? sender,RoutedEventArgs args)
    {
        if(reporting || StrategyPackCatalog.IsSessionLaunch)return;
        reporting=true;IsEnabled=false;
        try {
            var panel=new MaaUmaErrorFeedbackPanel();
            panel.SetLatestTaskFailure();
            var copy=new Button {Content="复制脱敏报告"};
            var body=new StackPanel {Margin=new Thickness(20),Spacing=12,Children={panel,copy}};
            var dialog=new Window {Title="任务失败报告",Width=620,Height=300,Content=body,
                WindowStartupLocation=WindowStartupLocation.CenterOwner};
            copy.Click+=async(_,_)=>{
                if(dialog.Clipboard is { } clipboard)await panel.CopyCurrentAsync(clipboard.SetTextAsync);
            };
            if(TopLevel.GetTopLevel(this) is Window owner)dialog.Show(owner);
            else dialog.Show();
            await panel.PreviewCurrentAsync();
        }catch {
            // Reporting never changes the task queue or propagates into gameplay.
            ToolTip.SetTip(this,"报告未能打开，请重试或使用导出日志。");
        }finally{reporting=false;IsEnabled=true;}
    }
}
