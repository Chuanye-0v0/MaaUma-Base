using Avalonia.Controls;
using MFAAvalonia.Helper;

namespace UmaCutPanel;

// Replay files stay local. The public feedback page never receives an attachment here.
internal sealed class CutFeedbackView : UserControl
{
    public CutFeedbackView()
    {
        var feedback = new Button { Name = "OpenCommunityFeedback", Content = "打开问题反馈页" };
        PacerPolishTheme.Secondary(feedback);
        var note = PacerPolishTheme.TextBlock("请先检查本机导出的复盘内容。打开反馈页不会自动提交文件。",
            PacerPolishTheme.HintSize, PacerPolishTheme.Sub);
        feedback.Click += (_, _) =>
        {
            try
            {
                using var browser = System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(
                    MaaUmaActivationView.FeedbackUrl) { UseShellExecute = true });
            }
            catch { note.Text = "无法打开浏览器，请稍后重试。"; }
        };
        Content = new StackPanel { Spacing = 8, Children = { note, feedback } };
    }
}
