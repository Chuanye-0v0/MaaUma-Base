using System;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Input;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Avalonia.Threading;
using MFAAvalonia.Helper;
using SukiUI.Controls;

namespace UmaCutPanel;

internal sealed partial class PacerCenterLayout
{
    private Action<string, bool, string> AddToastBanner(Grid workspace, UmaWorkflowLibraryView? libView)
    {
        // Inline toast banner with 1-step Purify Undo
        var toastText = new TextBlock { Name = "PacerToastText", FontSize = 12, TextWrapping = TextWrapping.Wrap, VerticalAlignment = VerticalAlignment.Center };
        var toastUndoBtn = new Button { Name = "PacerToastUndo", Content = "↶ 撤销", Height = 26, MinHeight = 0, Padding = new Thickness(10, 0), FontSize = 12, FontWeight = FontWeight.SemiBold, Margin = new Thickness(8, 0, 0, 0) };
        var toastCloseBtn = new Button { Name = "PacerToastClose", Content = "知道了", Height = 26, MinHeight = 0, Padding = new Thickness(10, 0), FontSize = 12, Margin = new Thickness(6, 0, 0, 0) };
        var toastActions = new StackPanel { Orientation = Orientation.Horizontal, Children = { toastUndoBtn, toastCloseBtn } };
        var toastGrid = new Grid { ColumnDefinitions = new("*,Auto"), ColumnSpacing = 10 };
        toastGrid.Children.Add(toastText);
        Grid.SetColumn(toastActions, 1);
        toastGrid.Children.Add(toastActions);
        var toastBanner = new Border
        {
            Name = "PacerToastBanner",
            IsVisible = false,
            Margin = new Thickness(16, 8, 16, 0),
            Padding = new Thickness(12, 8),
            CornerRadius = new CornerRadius(10),
            BorderThickness = new Thickness(1),
            Child = toastGrid
        };
        Grid.SetRow(toastBanner, 2);
        workspace.Children.Add(toastBanner);

        // Save and discard confirmations expire on the next edit or after four seconds.
        // Warnings and reversible operations retain their own dismissal controls.
        var toastGeneration=0;
        var isSaveToast=false;
        void HideToast()
        {
            ++toastGeneration;isSaveToast=false;toastBanner.IsVisible=false;
        }
        async Task HideSaveToastAfterDelay(int generation)
        {
            await Task.Delay(TimeSpan.FromSeconds(4)).ConfigureAwait(false);
            Dispatcher.UIThread.Post(()=>{
                if(isSaveToast&&toastGeneration==generation)HideToast();
            });
        }
        DetachedFromVisualTree+=(_,_)=>HideToast();
        void ShowToast(string message, bool canUndo, string kind)
        {
            var generation=++toastGeneration;
            isSaveToast=!canUndo && (
                kind=="ok" && (message.StartsWith("已保存",StringComparison.Ordinal)||message.StartsWith("已另存为",StringComparison.Ordinal))
                || kind=="info" && message.StartsWith("已放弃未保存修改",StringComparison.Ordinal));
            toastText.Text = message;
            toastUndoBtn.IsVisible = canUndo;
            if (kind == "ok")
            {
                toastBanner.BorderBrush = new SolidColorBrush(Color.FromRgb(22, 163, 74));
                toastBanner.Background = new SolidColorBrush(Color.FromArgb(24, 34, 197, 94));
            }
            else if (kind == "warn")
            {
                toastBanner.BorderBrush = new SolidColorBrush(Color.FromRgb(217, 119, 6));
                toastBanner.Background = new SolidColorBrush(Color.FromArgb(24, 245, 158, 11));
            }
            else
            {
                toastBanner.Bind(Border.BorderBrushProperty, new DynamicResourceExtension("SukiControlBorderBrush"));
                toastBanner.Background = new SolidColorBrush(Color.FromArgb(16, 100, 116, 139));
            }
            toastBanner.IsVisible = true;
            if(isSaveToast)_=HideSaveToastAfterDelay(generation);
        }
        toastUndoBtn.Click += (_, _) => { HideToast(); libView?.UndoPurifyDraft(); };
        toastCloseBtn.Click += (_, _) => HideToast();
        if (libView != null) {
            libView.ToastRequested += ShowToast;
            libView.PolishDirtyChanged+=()=>{if(isSaveToast&&libView.HasPolishUnsavedChanges)HideToast();};
        }
        return ShowToast;
    }
    private void AttachWorkspace(Grid workspace, GlassCard connectionCard, Border selectorBar,
        PacerPurityDrawer purityDrawer, UmaWorkflowLibraryView? libView, UmaPacerView runtime,
        Action<string, bool, string> showToast, Action<bool> applySidebarCollapsed)
    {
        var workspaceHost = new ContentControl
        {
            Name = "PacerWorkspaceHost",
            HorizontalContentAlignment = HorizontalAlignment.Stretch,
            VerticalContentAlignment = VerticalAlignment.Stretch,
            ClipToBounds = true,
            Content = workspace
        };
        var compactScroller = new ScrollViewer
        {
            Name = "PacerWorkspaceScroller",
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            HorizontalContentAlignment = HorizontalAlignment.Stretch
        };
        var compact = false;
        var updatingScroll = false;
        void UpdateWorkspaceScrolling()
        {
            if (updatingScroll || workspaceHost.Bounds.Height <= 0) return;
            var topH = (connectionCard.IsVisible ? connectionCard.DesiredSize.Height : 0) + (selectorBar.IsVisible ? selectorBar.DesiredSize.Height : 0);
            // The grid's second row already accounts for the entire fixed save bar.
            var avail = workspaceHost.Bounds.Height - topH;
            var needsScroll = PacerLayoutGuard.NeedsCompactHeight(avail, compact, 410, 470);
            if (needsScroll == compact) return;
            updatingScroll = true;
            try
            {
                compact = needsScroll;
                workspaceHost.Content = null;
                if (compact)
                {
                    compactScroller.Content = workspace;
                    workspaceHost.Content = compactScroller;
                }
                else
                {
                    compactScroller.Content = null;
                    workspaceHost.Content = workspace;
                }
            }
            finally { updatingScroll = false; }
        }
        var workspaceFrame = new Grid { RowDefinitions=new("*,Auto") };
        workspaceFrame.Children.Add(workspaceHost);
        if(libView!=null)
        {
            libView.PolishSaveBar.Margin = new Thickness(16,4,16,8);
            Grid.SetRow(libView.PolishSaveBar,1);workspaceFrame.Children.Add(libView.PolishSaveBar);
            workspaceHost.SizeChanged+=(_,_)=>Dispatcher.UIThread.Post(UpdateWorkspaceScrolling,DispatcherPriority.Loaded);
            AddHandler(KeyDownEvent,async (_,e)=>{
                if(e.Key==Key.S && e.KeyModifiers.HasFlag(KeyModifiers.Control) && skillLibrary?.IsEffectivelyVisible==true
                    && TopLevel.GetTopLevel(skillLibrary)!=null)
                {
                    e.Handled=true;
                    skillLibrary.SaveDraft();
                    return;
                }
                if(e.Key!=Key.S||!e.KeyModifiers.HasFlag(KeyModifiers.Control)||!libView.HasPolishUnsavedChanges)return;
                e.Handled=true;
                // Same single save operation, whether clicked or invoked by shortcut.
                try{await libView.SaveFromPolishBarAsync();}catch(Exception error){showToast(error.Message,false,"warn");}
            },Avalonia.Interactivity.RoutingStrategies.Tunnel);
        }
        Grid.SetColumn(workspaceFrame, 1);
        Children.Add(Navigation);
        Children.Add(workspaceFrame);
        Children.Add(purityDrawer);

        Navigation.PropertyChanged += (_, args) =>
        {
            if (args.Property == SukiSideMenu.SelectedItemProperty)
                compactScroller.Offset = default;
        };
        connectionCard.SizeChanged += (_, _) => Dispatcher.UIThread.Post(UpdateWorkspaceScrolling, DispatcherPriority.Loaded);
        selectorBar.SizeChanged += (_, _) => Dispatcher.UIThread.Post(UpdateWorkspaceScrolling, DispatcherPriority.Loaded);
        Loaded += (_, _) => { runtime.SetSettingsHostVisible(true); if(TopLevel.GetTopLevel(this) is Window owner) {var guard=closeGuards.GetValue(owner,_=>new CloseGuard());if(!guard.Layouts.Contains(this))guard.Layouts.Add(this);} };
        Unloaded += (_, _) => runtime.SetSettingsHostVisible(false);
        bool? lastWide = null;
        SizeChanged += (_, _) =>
        {
            if (Bounds.Width > 0)
            {
                var narrowSidebar = PacerLayoutGuard.NextNarrow(Bounds.Width, 1020, lastWide.HasValue ? !lastWide.Value : null, 24);
                var wide = !narrowSidebar;
                if (lastWide != wide)
                {
                    lastWide = wide;
                    applySidebarCollapsed(wide);
                }
            }
            Dispatcher.UIThread.Post(UpdateWorkspaceScrolling, DispatcherPriority.Loaded);
        };
    }
}
