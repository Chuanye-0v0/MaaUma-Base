using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

internal sealed record UmaAccountChoice(string AccountId, string Name, bool IsDefault, bool IsActive)
{
    public string DisplayLabel =>
        $"{Name}{(IsActive ? " (当前)" : "")}{(IsDefault ? " [默认]" : "")}";

    public override string ToString() => DisplayLabel;
}

/// <summary>Dialog for managing multi-account profiles via hub.api.</summary>
internal sealed class UmaAccountManageDialog : Window
{
    private readonly ListBox accountList = new() { Name = "AccountManageList", MinHeight = 140, MaxHeight = 220 };
    private readonly TextBox createNameBox = new() { Name = "AccountManageCreateName", Watermark = "输入新账号名称…" };
    private readonly Button createButton = new() { Name = "AccountManageCreateBtn", Content = "新建" };
    private readonly TextBox renameBox = new() { Name = "AccountManageRenameName", Watermark = "输入新名称…" };
    private readonly Button renameButton = new() { Name = "AccountManageRenameBtn", Content = "重命名" };
    private readonly Button switchButton = new() { Name = "AccountManageSwitchBtn", Content = "设为当前" };
    private readonly Button deleteButton = new() { Name = "AccountManageDeleteBtn", Content = "删除" };
    private readonly Button closeButton = new() { Name = "AccountManageCloseBtn", Content = "关闭" };
    private readonly TextBlock statusText = PacerPolishTheme.TextBlock("正在读取账号列表…", PacerPolishTheme.HintSize, PacerPolishTheme.Sub);

    private bool busy;
    private bool closed;

    internal bool Changed { get; private set; }

    internal UmaAccountManageDialog()
    {
        Title = "管理账号";
        Width = 460;
        SizeToContent = SizeToContent.Height;
        CanResize = false;
        WindowStartupLocation = WindowStartupLocation.CenterOwner;

        PacerPolishTheme.Install(this);
        PacerPolishTheme.Bind(this, BackgroundProperty, PacerPolishTheme.Bg);
        PacerPolishTheme.Bind(this, Avalonia.Controls.Documents.TextElement.ForegroundProperty, PacerPolishTheme.Text);

        PacerPolishTheme.Bind(createNameBox, TextBox.BackgroundProperty, PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(createNameBox, TextBox.BorderBrushProperty, PacerPolishTheme.Line);
        PacerPolishTheme.Bind(createNameBox, TextBox.ForegroundProperty, PacerPolishTheme.Text);
        PacerPolishTheme.Bind(renameBox, TextBox.BackgroundProperty, PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(renameBox, TextBox.BorderBrushProperty, PacerPolishTheme.Line);
        PacerPolishTheme.Bind(renameBox, TextBox.ForegroundProperty, PacerPolishTheme.Text);

        PacerPolishTheme.Primary(createButton);
        PacerPolishTheme.Secondary(renameButton);
        PacerPolishTheme.Secondary(switchButton);
        PacerPolishTheme.Secondary(deleteButton);
        PacerPolishTheme.Secondary(closeButton);

        var createRow = new Grid { ColumnDefinitions = new("*,Auto"), ColumnSpacing = 8 };
        createRow.Children.Add(createNameBox);
        createRow.Children.Add(createButton);
        Grid.SetColumn(createButton, 1);

        var renameRow = new Grid { ColumnDefinitions = new("*,Auto"), ColumnSpacing = 8 };
        renameRow.Children.Add(renameBox);
        renameRow.Children.Add(renameButton);
        Grid.SetColumn(renameButton, 1);

        var listCard = PacerPolishTheme.Card(new StackPanel
        {
            Spacing = 8,
            Children =
            {
                PacerPolishTheme.TextBlock("已有账号（种马库、支援卡库与马娘库随账号隔离）", PacerPolishTheme.HintSize, PacerPolishTheme.Sub),
                accountList
            }
        }, 12);

        var editCard = PacerPolishTheme.Card(new StackPanel
        {
            Spacing = 8,
            Children =
            {
                PacerPolishTheme.TextBlock("新建账号", PacerPolishTheme.HintSize, PacerPolishTheme.Sub),
                createRow,
                PacerPolishTheme.TextBlock("重命名选中账号", PacerPolishTheme.HintSize, PacerPolishTheme.Sub),
                renameRow
            }
        }, 12);

        var footerRow = new Grid { ColumnDefinitions = new("Auto,Auto,*,Auto"), ColumnSpacing = 8 };
        footerRow.Children.Add(switchButton);
        footerRow.Children.Add(deleteButton);
        footerRow.Children.Add(closeButton);
        Grid.SetColumn(deleteButton, 1);
        Grid.SetColumn(closeButton, 3);

        Content = new StackPanel
        {
            Margin = new Thickness(18),
            Spacing = 12,
            Children = { listCard, editCard, statusText, footerRow }
        };

        accountList.SelectionChanged += (_, _) => OnSelectionChanged();
        createButton.Click += async (_, _) => await CreateAccountAsync();
        renameButton.Click += async (_, _) => await RenameAccountAsync();
        switchButton.Click += async (_, _) => await SwitchSelectedAsync();
        deleteButton.Click += async (_, _) => await DeleteSelectedAsync();
        closeButton.Click += (_, _) => Close();
        Opened += async (_, _) => await RefreshListAsync();
        Closed += (_, _) => closed = true;
        UpdateButtons();
    }

    private void OnSelectionChanged()
    {
        if (accountList.SelectedItem is UmaAccountChoice selected)
            renameBox.Text = selected.Name;
        UpdateButtons();
    }

    private void UpdateButtons()
    {
        var selected = accountList.SelectedItem as UmaAccountChoice;
        createButton.IsEnabled = !busy;
        renameButton.IsEnabled = !busy && selected != null;
        switchButton.IsEnabled = !busy && selected != null && !selected.IsActive;
        deleteButton.IsEnabled = !busy && selected != null && !selected.IsDefault && accountList.ItemCount > 1;
    }

    private async Task RefreshListAsync(string? preferId = null)
    {
        if (busy || closed) return;
        busy = true;
        UpdateButtons();
        try
        {
            var result = await CallHubApiAsync(new JObject { ["action"] = "accounts.list" });
            if (closed) return;
            var (activeId, choices) = ParseAccounts(result);
            accountList.ItemsSource = choices;
            accountList.SelectedItem =
                choices.FirstOrDefault(x => x.AccountId == preferId)
                ?? choices.FirstOrDefault(x => x.AccountId == activeId)
                ?? choices.FirstOrDefault();
            statusText.Text = $"共 {choices.Length} 个账号。";
        }
        catch (Exception ex)
        {
            if (!closed) statusText.Text = $"读取账号失败：{ex.Message}";
        }
        finally
        {
            busy = false;
            UpdateButtons();
        }
    }

    private async Task CreateAccountAsync()
    {
        if (busy || closed) return;
        var name = createNameBox.Text?.Trim() ?? "";
        if (name.Length == 0)
        {
            statusText.Text = "请输入新账号名称。";
            return;
        }
        busy = true;
        UpdateButtons();
        try
        {
            var result = await CallHubApiAsync(new JObject { ["action"] = "accounts.create", ["label"] = name, ["name"] = name });
            Changed = true;
            createNameBox.Text = "";
            var createdId = (string?)result["account_id"] ?? (string?)result["id"] ?? (string?)result["account"]?["account_id"];
            busy = false;
            await RefreshListAsync(createdId);
            if (!closed) statusText.Text = $"已创建账号「{name}」。";
        }
        catch (Exception ex)
        {
            if (!closed) statusText.Text = $"新建失败：{ex.Message}";
        }
        finally
        {
            busy = false;
            UpdateButtons();
        }
    }

    private async Task RenameAccountAsync()
    {
        if (busy || closed || accountList.SelectedItem is not UmaAccountChoice selected) return;
        var name = renameBox.Text?.Trim() ?? "";
        if (name.Length == 0)
        {
            statusText.Text = "请输入新名称。";
            return;
        }
        busy = true;
        UpdateButtons();
        try
        {
            await CallHubApiAsync(new JObject
            {
                ["action"] = "accounts.rename",
                ["account_id"] = selected.AccountId,
                ["label"] = name,
                ["name"] = name
            });
            Changed = true;
            busy = false;
            await RefreshListAsync(selected.AccountId);
            if (!closed) statusText.Text = $"已重命名为「{name}」。";
        }
        catch (Exception ex)
        {
            if (!closed) statusText.Text = $"重命名失败：{ex.Message}";
        }
        finally
        {
            busy = false;
            UpdateButtons();
        }
    }

    private async Task SwitchSelectedAsync()
    {
        if (busy || closed || accountList.SelectedItem is not UmaAccountChoice selected) return;
        busy = true;
        UpdateButtons();
        try
        {
            await CallHubApiAsync(new JObject
            {
                ["action"] = "accounts.switch",
                ["account_id"] = selected.AccountId
            });
            Changed = true;
            busy = false;
            await RefreshListAsync(selected.AccountId);
            if (!closed) statusText.Text = $"已切换到账号「{selected.Name}」。";
        }
        catch (Exception ex)
        {
            if (!closed) statusText.Text = $"切换失败：{ex.Message}";
        }
        finally
        {
            busy = false;
            UpdateButtons();
        }
    }

    private async Task DeleteSelectedAsync()
    {
        if (busy || closed || accountList.SelectedItem is not UmaAccountChoice selected) return;
        busy = true;
        UpdateButtons();
        try
        {
            await CallHubApiAsync(new JObject
            {
                ["action"] = "accounts.delete",
                ["account_id"] = selected.AccountId
            });
            Changed = true;
            busy = false;
            await RefreshListAsync();
            if (!closed) statusText.Text = $"已删除账号「{selected.Name}」。";
        }
        catch (Exception ex)
        {
            if (!closed) statusText.Text = $"删除失败：{ex.Message}";
        }
        finally
        {
            busy = false;
            UpdateButtons();
        }
    }

    internal static (string? ActiveId, UmaAccountChoice[] Accounts) ParseAccounts(JObject result)
    {
        var activeId = (string?)result["active_account"] ?? (string?)result["active_account_id"] ?? (string?)result["active_id"];
        var list = new List<UmaAccountChoice>();
        if (result["accounts"] is JArray array)
        {
            foreach (var item in array.OfType<JObject>())
            {
                var id = (string?)item["account_id"] ?? (string?)item["id"] ?? "";
                if (string.IsNullOrWhiteSpace(id)) continue;
                var name = (string?)item["name"] ?? (string?)item["label"] ?? (string?)item["display_name"] ?? id;
                var isDefault = (bool?)item["is_default"] == true || string.Equals(id, "default", StringComparison.Ordinal);
                var isActive = (bool?)item["is_active"] == true || string.Equals(id, activeId, StringComparison.Ordinal);
                if (isActive && string.IsNullOrWhiteSpace(activeId))
                    activeId = id;
                list.Add(new UmaAccountChoice(id, name, isDefault, isActive));
            }
        }
        return (activeId, list.ToArray());
    }

    internal static string ResolveKnowledgeToolsDir(string? repo)
    {
        var envDir = Environment.GetEnvironmentVariable("MAAUMA_KNOWLEDGE_TOOLS_DIR");
        if (!string.IsNullOrWhiteSpace(envDir) && Directory.Exists(envDir))
            return Path.GetFullPath(envDir);

        var bundled = Path.Combine(AppContext.BaseDirectory, "knowledge-tools");
        if (Directory.Exists(bundled))
            return Path.GetFullPath(bundled);

        if (!string.IsNullOrWhiteSpace(repo))
        {
            var sibling = Path.GetFullPath(Path.Combine(repo, "..", "knowledge-tools"));
            if (Directory.Exists(sibling))
                return sibling;
        }

        throw new InvalidOperationException("未找到 knowledge-tools 目录，无法执行账号操作。");
    }

    internal static async Task<JObject> CallHubApiAsync(JObject payload)
    {
        var config = MaaUmaPortableCatalogConfig.Config();
        var python = (string?)config["python"];
        var repo = (string?)config["repo"];
        if (string.IsNullOrWhiteSpace(python))
            throw new InvalidOperationException("未找到本地 Python 配置。");

        var ktDir = ResolveKnowledgeToolsDir(repo);
        const string runnerScript =
            "import json, os, sys; " +
            "kt = os.environ.get('MAAUMA_KNOWLEDGE_TOOLS_DIR', ''); " +
            "sys.path.insert(0, kt) if kt and kt not in sys.path else None; " +
            "from hub.api import dispatch; " +
            "print(json.dumps(dispatch(json.load(sys.stdin)), ensure_ascii=False))";

        var info = new ProcessStartInfo(python)
        {
            WorkingDirectory = ktDir,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false),
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        info.ArgumentList.Add("-B");
        info.ArgumentList.Add("-X");
        info.ArgumentList.Add("utf8");
        info.ArgumentList.Add("-c");
        info.ArgumentList.Add(runnerScript);
        info.Environment["MAAUMA_KNOWLEDGE_TOOLS_DIR"] = ktDir;

        using var process = Process.Start(info) ?? throw new IOException("账号服务未能启动。");
        var outputTask = process.StandardOutput.ReadToEndAsync();
        var errorTask = process.StandardError.ReadToEndAsync();
        await process.StandardInput.WriteAsync(payload.ToString(Formatting.None));
        process.StandardInput.Close();
        await process.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(15));
        await errorTask;

        var raw = await outputTask;
        if (string.IsNullOrWhiteSpace(raw))
            throw new InvalidOperationException("账号服务未返回结果。");
        var response = JObject.Parse(raw);
        if ((bool?)response["ok"] != true)
            throw new InvalidOperationException((string?)response["error"] ?? (string?)response["message"] ?? "账号操作未完成。");

        return (response["result"] as JObject) ?? response;
    }
}
