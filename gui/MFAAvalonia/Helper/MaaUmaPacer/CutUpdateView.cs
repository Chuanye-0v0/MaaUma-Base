using Avalonia.Controls;
using MFAAvalonia.Helper;

namespace UmaCutPanel;

// The suite owns downloads, rollout channels, and rollback.
internal sealed class CutUpdateView : UserControl
{
    public CutUpdateView()
    {
        Name = "PacerUpdateNotice";
        Content = PacerPolishTheme.Card(PacerPolishTheme.TextBlock(
            StrategyPackCatalog.IsSessionLaunch ? "请在主程序中更新版本。" : MaaUmaActivationView.UpdateNotice,
            PacerPolishTheme.BodySize, PacerPolishTheme.Sub));
    }
}
