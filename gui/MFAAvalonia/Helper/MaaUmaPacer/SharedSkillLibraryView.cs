using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Platform.Storage;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using T = UmaCutPanel.PacerPolishTheme;

namespace MFAAvalonia.Helper;

/// <summary>Manage named skill lists. Consumers choose their own cutoff and learning schedule.</summary>
public sealed partial class SharedSkillLibraryView : UserControl
{
    private readonly TextBlock caption = Text("", 20, T.Text, true);
    private readonly TextBox title = new() { Name = "SkillListTitle", Width = 220, MaxLength = 160,
        Watermark = "输入清单名称", FontSize = 16, IsVisible = false };
    private readonly TextBlock summary = Text("", 13, T.Sub);
    private readonly TextBlock status = Text("", 13, T.Sub);
    private readonly Button save = Action("SkillListSave", "保存清单", true);
    private readonly Button saveCopy = Action("SkillListSaveCopy", "保存副本", true);
    private readonly Button copy = Action("SkillListCopy", "复制");
    private readonly Button delete = Action("SkillListDelete", "删除");
    private readonly Button rename = Action("SkillListRename", "改名");
    private readonly Button discard = Action("SkillListDiscard", "放弃修改");
    private readonly Grid body = new() { ColumnSpacing = 16, RowSpacing = 12 };
    private readonly ScrollViewer bodyScroll = new()
    {
        VerticalScrollBarVisibility = ScrollBarVisibility.Auto, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled
    };
    private readonly WrapPanel toolbar = new() { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
    private readonly Grid top = new() { ColumnSpacing = 10, RowSpacing = 6 };
    private readonly Grid host = new() { RowDefinitions = new("Auto,Auto,*"), RowSpacing = 8 };
    private JObject draft = null!, baseline = null!;
    private JObject? original;
    private bool loading, compact, stacked, shortFilters;
    private int selected;
    private JArray Tiers => (JArray)draft["tiers"]!;
    private JArray Group(int i) => i == Tiers.Count ? (JArray)draft["avoid"]! : (JArray)Tiers[i]!["skills"]!;
    private string GroupName(int i) => i == Tiers.Count ? "禁买" : (string)Tiers[i]!["label"]!;
    public bool HasChanges => !JToken.DeepEquals(draft, baseline);

    public SharedSkillLibraryView()
    {
        Name = "SharedSkillLibrary";
        T.Install(this);
        T.Bind(this, BackgroundProperty, T.Bg);
        T.Bind(host, Grid.BackgroundProperty, T.Bg);
        caption.Name = "SkillListHeading";
        Trim(caption);
        var heading = Line("Auto,*,Auto", browse, new Grid { Children = { caption, title } }, rename);
        heading.HorizontalAlignment = HorizontalAlignment.Left;
        top.Children.Add(new StackPanel { Spacing = 3, Children = { heading, summary } });
        top.Children.Add(toolbar);
        var create = Action("SkillListNew", "＋ 新建");
        var import = Action("SkillListImport", "导入");
        var export = Action("SkillListExport", "导出");
        foreach (var button in new[] { create, copy, delete, import, export, discard, save, saveCopy })
        {
            button.Margin = new Thickness(0, 2, 6, 2);
            toolbar.Children.Add(button);
        }

        summary.Name = "SkillListSummary";
        status.Name = "SkillListFeedback";
        status.IsVisible = false;
        Grid.SetRow(status, 1);
        body.Children.Add(BuildCatalog());
        body.Children.Add(BuildBoard());
        bodyScroll.Content = body;
        BuildBrowser();
        Grid.SetRow(workspace, 2);
        host.Children.Add(top);
        host.Children.Add(status);
        host.Children.Add(workspace);
        bodyScroll.SizeChanged += (_, e) => body.Height = Math.Max(stacked ? 850 : 375, e.NewSize.Height);
        Content = new Border { Padding = new Thickness(14), Child = host };

        title.TextChanged += (_, _) =>
        {
            if (loading || !title.IsVisible) return;
            draft["name"] = (title.Text ?? "").Trim();
            UpdateHeading();
        };
        title.KeyDown += (_, e) =>
        {
            if (e.Key == Key.Enter) { e.Handled = true; SaveDraft(); }
        };
        rename.Click += (_, _) => StartRename();
        create.Click += async (_, _) =>
        {
            if (!await DiscardChanges()) return;
            LoadDraft(null);
            StartRename();
        };
        copy.Click += (_, _) =>
        {
            var clone = (JObject)draft.DeepClone();
            clone["name"] = SharedSkillLibraryStore.Unused((string?)draft["name"] + " 副本", SavedNames);
            LoadDraft(null, clone);
            StartRename();
        };
        delete.Click += async (_, _) =>
        {
            if (original == null || !await Confirm("删除技能清单", $"删除「{original["name"]}」和此处的草稿？使用它的方案需重新选择清单，已启动的任务不受影响。", "删除")) return;
            TryWork(() =>
            {
                SharedSkillLibraryStore.Write(original);
                ReadLists();
                LoadDraft(savedLists.FirstOrDefault());
                Feedback("已删除清单。");
            });
        };
        discard.Click += (_, _) => LoadDraft(original);
        save.Click += (_, _) => SaveDraft();
        saveCopy.Click += (_, _) => SaveHistoryCopy();
        import.Click += (_, _) => ChooseImport(import);
        export.Click += async (_, _) => await FileAction(Export);
        SizeChanged += (_, e) => Reflow(e.NewSize.Width);
        Reflow(1150, true);
        ReadLists();
        LoadDraft(savedLists.FirstOrDefault());
        var firstAttach = true;
        AttachedToVisualTree += (_, _) =>
        {
            if (firstAttach) { firstAttach = false; return; }
            // A modal opened from the daily panel can edit this same data.
            ReadLists();
            if (HasChanges || title.IsVisible) return;
            if (IsHistory)
            {
                var match = historyLists.FirstOrDefault(x => JToken.DeepEquals(x["source"], draft["source"])
                    && JToken.DeepEquals(x["name"], draft["name"]) && JToken.DeepEquals(x["tiers"], draft["tiers"])
                    && JToken.DeepEquals(x["avoid"], draft["avoid"]));
                if (match != null) { LoadDraft(match, history: true); return; }
            }
            var active = savedLists.FirstOrDefault(l => (string?)l["id"] == (string?)draft["id"]);
            if (!JToken.DeepEquals(active, original) || IsHistory || (original == null && savedLists.Length > 0))
                LoadDraft(active ?? savedLists.FirstOrDefault());
        };
    }

    private void Reflow(double width, bool first = false)
    {
        var wide = width >= 1150;
        var editorWidth = width - (wide ? 240 : 0);
        var narrow = editorWidth < 740;
        var wrapHeader = width < 1030;
        var shorter = !narrow && editorWidth < 940;
        if (!first && sideBySide == wide && stacked == narrow && compact == wrapHeader && shorter == shortFilters) return;
        LayoutBrowser(wide);
        stacked = narrow;
        compact = wrapHeader;
        shortFilters = shorter;
        body.Height = Math.Max(stacked ? 850 : 375, bodyScroll.Bounds.Height);
        RefreshFilters();
        top.ColumnDefinitions = compact ? new ColumnDefinitions("*") : new ColumnDefinitions("*,Auto");
        top.RowDefinitions = compact ? new RowDefinitions("Auto,Auto") : new RowDefinitions("Auto");
        Grid.SetColumn(toolbar, compact ? 0 : 1);
        Grid.SetRow(toolbar, compact ? 1 : 0);
        toolbar.HorizontalAlignment = compact ? HorizontalAlignment.Left : HorizontalAlignment.Right;
        body.ColumnDefinitions = stacked ? new ColumnDefinitions("*") : shorter ? new ColumnDefinitions("46*,54*") : new ColumnDefinitions("42*,58*");
        body.RowDefinitions = stacked ? new RowDefinitions("*,*") : new RowDefinitions("*");
        Grid.SetColumn(body.Children[1], stacked ? 0 : 1);
        Grid.SetRow(body.Children[1], stacked ? 1 : 0);
    }

    private void StartRename()
    {
        caption.IsVisible = rename.IsVisible = false;
        title.IsVisible = true;
        title.Focus();
        title.SelectAll();
        UpdateHeading();
    }

    public async void SelectList(string id)
    {
        ReadLists();
        var row = savedLists.FirstOrDefault(l => (string?)l["id"] == id);
        if (row != null) await ShowEntry(row, false);
        else if (string.IsNullOrEmpty(id))
        {
            if (await DiscardChanges()) LoadDraft(null);
        }
        else Feedback("这份清单已被删除，请选择其他清单。");
    }

    private Task<bool> DiscardChanges() => !HasChanges ? Task.FromResult(true)
        : Confirm("有未保存的清单", "继续切换会放弃当前草稿。要保留修改，请取消并保存清单。", "放弃并继续");

    private void LoadDraft(JObject? saved, JObject? copy = null, bool history = false)
    {
        loading = true;
        try
        {
            IsHistory = history;
            original = history ? null : saved;
            draft = saved == null
                ? SharedSkillLibraryStore.Blank(SharedSkillLibraryStore.Unused("新技能清单", SavedNames))
                : (JObject)saved.DeepClone();
            baseline = (JObject)draft.DeepClone();
            if (copy != null)
            {
                copy["id"] = draft["id"]!.DeepClone();
                draft = copy;
            }
            title.Text = caption.Text = (string)draft["name"]!;
            ToolTip.SetTip(caption, caption.Text);
            title.IsVisible = false;
            caption.IsVisible = true;
            rename.IsVisible = !history;
            selected = 0;
            boardScroll.Offset = default;
        }
        finally { loading = false; }
        OpenBrowser(false);
        RenderBrowser();
        Feedback(SharedSkillLibraryStore.LoadError ?? (history ? (string?)draft["note"] : null) ?? "");
        UpdateContent();
    }

    private void UpdateHeading()
    {
        var changed = HasChanges;
        summary.Text = $"{Tiers.Sum(t => t["skills"]!.Count())} 项技能   ·   {Group(Tiers.Count).Count} 项禁买"
            + (IsHistory ? $"   ·   {draft["source"]}   ·   只读" : changed ? "   ·   未保存" : original == null ? "   ·   新清单" : "");
        saveCopy.IsVisible = IsHistory;
        copy.IsVisible = save.IsVisible = delete.IsVisible = !IsHistory;
        save.IsEnabled = original == null || changed || title.IsVisible;
        delete.IsEnabled = original != null;
        discard.IsVisible = changed || title.IsVisible;
    }

    public bool SaveDraft()
    {
        if (IsHistory) return false;
        if (title.IsVisible) draft["name"] = (title.Text ?? "").Trim();
        if (string.IsNullOrWhiteSpace((string?)draft["name"]))
        {
            Feedback("请先填写清单名称。");
            return false;
        }
        return TryWork(() =>
        {
            if (original == null || HasChanges)
                SharedSkillLibraryStore.Write(original, draft);
            original = baseline = (JObject)draft.DeepClone();
            loading = true;
            try
            {
                browserQuery.Text = "";
                ReadLists();
                title.Text = caption.Text = (string)draft["name"]!;
                ToolTip.SetTip(caption, caption.Text);
                title.IsVisible = false;
                caption.IsVisible = rename.IsVisible = true;
            }
            finally { loading = false; }
            UpdateHeading();
            Feedback("清单已保存。");
        });
    }

    private bool TryWork(System.Action work)
    {
        try { work(); return true; }
        catch (Exception error)
        {
            Feedback("操作未完成。" + error.Message);
            return false;
        }
    }

    private void Feedback(string message)
    {
        status.Text = message;
        status.IsVisible = message.Length > 0;
    }

    private Task<bool> Confirm(string heading, string detail, string action) =>
        TopLevel.GetTopLevel(this) is Window owner ? SharedSkillWorkspace.Confirm(owner, heading, detail, action) : Task.FromResult(false);

    private async Task FileAction(Func<IStorageProvider,Task> operation)
    {
        if (TopLevel.GetTopLevel(this) is not { } top) return;
        try { await operation(top.StorageProvider); }
        catch (Exception error) { Feedback("文件操作未完成。" + error.Message); }
    }

    private static readonly FilePickerFileType JsonFile = new("JSON 清单") { Patterns = new[] { "*.json" } };

    private void ChooseImport(Button button)
    {
        var harvest = Path.Combine(UmaPublicRuntime.BackendRoot, "runs", "harvest-presets.json");
        var pacer = Path.Combine(AppContext.BaseDirectory, "pacer", "backend", "runs", "standalone-panel", "career-workflow-library-v2.json");
        var menu = new MenuFlyout();
        void Option(string caption, Func<IStorageProvider,Task> operation)
        {
            var item = new MenuItem { Header = caption };
            item.Click += async (_, _) => await FileAction(operation);
            menu.Items.Add(item);
        }
        var text = new MenuItem { Name="SkillListPaste", Header="粘贴群消息…", IsEnabled=!IsHistory };
        text.Click += async (_, _) => await PasteSkills();
        menu.Items.Add(text);
        Option("从 JSON 文件导入…", Import);
        if(!StrategyPackCatalog.IsSessionLaunch && StrategyPackCatalog.SkillLadderPresets.Count>0)
        {
            var templates=new MenuItem{Header="从内置预设导入…",Name="SkillListPresetImport"};
            foreach(var preset in StrategyPackCatalog.SkillLadderPresets)
            {
                var entry=new MenuItem{Header=preset.Name};
                entry.Click+=async(_,_)=>await FileAction(async _=>{
                    if(await DiscardChanges())
                        await ImportJson(new JObject{["name"]=preset.Name,["policy"]=JObject.Parse(preset.PolicyJson)}.ToString());
                });
                templates.Items.Add(entry);
            }
            menu.Items.Add(templates);
        }
        if (File.Exists(harvest)) Option("从本机收菜清单导入…", _ => ImportLocal(harvest));
        if (File.Exists(pacer)) Option("从本机育成方案导入…", _ => ImportLocal(pacer));
        menu.ShowAt(button);
    }

    private async Task PasteSkills()
    {
        if (IsHistory || TopLevel.GetTopLevel(this) is not Window owner) return;
        var currentDraft = draft;
        var destinations = Tiers.OfType<JObject>().Select((tier,i) =>
            $"{tier["id"]}  {GroupName(i)}").ToArray();
        var result = await SharedTextImport.Skills(owner,destinations,
            selected < Tiers.Count ? selected : 0,membership.Keys);
        if (result == null || IsHistory || !ReferenceEquals(draft,currentDraft)) return;
        selected = result.Destination;
        var changes = result.Items.Where(item => !membership.ContainsKey(item.Id)).ToArray();
        foreach (var item in changes) Group(selected).Add(item.Id);
        UpdateContent();
        Feedback($"已将 {changes.Length} 项加入「{GroupName(selected)}」，保存清单后生效。");
    }

    private async Task ImportLocal(string path)
    {
        if (await DiscardChanges()) await ImportJson(await File.ReadAllTextAsync(path, Encoding.UTF8));
    }

    private async Task Import(IStorageProvider storage)
    {
        if (!await DiscardChanges()) return;
        var files = await storage.OpenFilePickerAsync(new FilePickerOpenOptions
            { Title = "导入清单、收菜清单或育成方案", FileTypeFilter = [JsonFile] });
        if (files.Count == 0) return;
        await using var input = await files[0].OpenReadAsync();
        using var reader = new StreamReader(input, Encoding.UTF8);
        await ImportJson(await reader.ReadToEndAsync());
    }

    private async Task ImportJson(string text)
    {
        var data = JObject.Parse(text);
        var rows = SharedSkillLibraryExchange.Import(data, SavedNames, out var report);
        if (!await Confirm($"导入 {rows.Count} 份新清单", report + "\n仅导入技能、顺序与禁买项。旧收菜清单将放在第一档。", "导入并保存")) return;
        SharedSkillLibraryStore.Write(null, rows.ToArray());
        ReadLists();
        browserQuery.Text = "";
        LoadDraft(rows[0]);
        Feedback($"已导入 {rows.Count} 份清单，原方案未改动。");
    }

    private async Task Export(IStorageProvider storage)
    {
        var rawName = ((string?)draft["name"] ?? "").Trim();
        var name = string.Concat(rawName.Select(c => Path.GetInvalidFileNameChars().Contains(c) ? '_' : c)).Trim().Trim('.');
        if (string.IsNullOrWhiteSpace(name)) name = "技能清单";
        var file = await storage.SaveFilePickerAsync(new FilePickerSaveOptions
        {
            Title = "导出当前技能清单", SuggestedFileName = name + ".json", DefaultExtension = "json", FileTypeChoices = [JsonFile]
        });
        if (file == null) return;
        var json = SharedSkillLibraryExchange.Export(draft).ToString(Formatting.Indented);
        if (file.TryGetLocalPath() is string localPath && !string.IsNullOrWhiteSpace(localPath))
        {
            var dir = Path.GetDirectoryName(localPath);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            File.WriteAllText(localPath, json, new UTF8Encoding(false));
            Feedback("已导出当前清单：" + localPath);
            return;
        }
        await using var stream = await file.OpenWriteAsync();
        stream.SetLength(0);
        await using var writer = new StreamWriter(stream, new UTF8Encoding(false));
        await writer.WriteAsync(json);
        await writer.FlushAsync();
        Feedback("已导出当前清单。");
    }

    private static StackPanel Horizontal(double spacing, params Control[] children)
    {
        var row = new StackPanel { Orientation = Orientation.Horizontal, Spacing = spacing, VerticalAlignment = VerticalAlignment.Center };
        foreach (var child in children) row.Children.Add(child);
        return row;
    }

    private static TextBlock Text(string value, double size = 14, string color = T.Text, bool bold = false)
    {
        var text = T.TextBlock(value, size, color);
        if (bold) text.FontWeight = FontWeight.SemiBold;
        return text;
    }

    private static Button Action(string name, string content, bool primary = false)
    {
        var button = new Button { Name = name, Content = content, CornerRadius = new CornerRadius(8) };
        if (primary) T.Primary(button);
        else T.Secondary(button);
        button.Padding = new Thickness(11, 5);
        button.FontSize = 14;
        return button;
    }

    private static Button Flat(string name, string content, bool active = false)
    {
        var button = new Button
        {
            Name = name, Content = content, FontSize = 13, Padding = new Thickness(9, 4),
            FontWeight = active ? FontWeight.Bold : FontWeight.Normal, CornerRadius = new CornerRadius(7),
            BorderThickness = new Thickness(0), MinHeight = 26, Height = 29, MinWidth = 0
        };
        T.Bind(button, Button.ForegroundProperty, active ? T.Accent : T.Sub);
        if (active) T.Bind(button, Button.BackgroundProperty, T.AccentSoft);
        else button.Background = Brushes.Transparent;
        return button;
    }
}
