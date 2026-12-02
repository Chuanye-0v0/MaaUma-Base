using System.Linq;
using Avalonia.Controls;
using Avalonia.Threading;
using Avalonia.VisualTree;
using MFAAvalonia.Views.Pages;
using SukiUI.Controls;

namespace MFAAvalonia.Helper;

public static class MaaUmaSettingsNavigation
{
    public static void OpenParentWorkspace(Control source, string? section = null)
    {
        var top = TopLevel.GetTopLevel(source) ?? Instances.TopLevel;
        if (top == null) return;
        foreach (var menu in top.GetVisualDescendants().OfType<SukiSideMenu>())
        {
            var item = menu.Items.OfType<SukiSideMenuItem>()
                .FirstOrDefault(row => row.PageContent is UmaParentWorkspacePage);
            if (item?.PageContent is not UmaParentWorkspacePage workspace) continue;
            if (!string.IsNullOrWhiteSpace(section))
                workspace.OpenSection(section);
            menu.SelectedItem = item;
            return;
        }
    }

    public static void Open(Control source,string section="connection")
    {
        var top=TopLevel.GetTopLevel(source)??Instances.TopLevel;
        if(top==null)return;
        var menu=top.GetVisualDescendants().OfType<SukiSideMenu>().FirstOrDefault();
        var item=menu?.FooterMenuItems?.OfType<SukiSideMenuItem>().FirstOrDefault(row=>row.PageContent is SettingsView);
        if(menu==null||item==null)return;
        menu.SelectedItem=item;
        Dispatcher.UIThread.Post(()=> {
            var name=section switch {"notifications"=>"MaaUmaNotificationSettings","updates"=>"MaaUmaUpdateGroup",_=>"MaaUmaConnectionSettings"};
            var target=top.GetVisualDescendants().OfType<Control>().FirstOrDefault(control=>control.Name==name);
            target?.BringIntoView();target?.Focus();
        },DispatcherPriority.Loaded);
    }
}
