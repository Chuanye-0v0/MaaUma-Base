using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Documents;
using Avalonia.Layout;
using Avalonia.Markup.Xaml.MarkupExtensions;
using Avalonia.Media;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

internal static partial class MaliSeedSearchBridge
{
    private sealed class MaliToolWindow : Window
    {
        private Func<JObject, Task<JObject>> backendRequest;
        private Func<JObject> getContext;
        private Action? onPoolUpdated;
        private Action<string>? onWhiteSkillsEdited;

        private readonly UmaParentPlannerBrowser browser;
        private readonly ComboBox redModeBox = new()
        {
            Name = "MaliSearchRedMode",
            ItemsSource = new[]
            {
                "按当前草稿自动拆分", "不限红因子",
                "中距离", "泥地", "英里", "长距离", "短距离", "草地", "领跑", "跟前", "居中", "后追",
            },
            SelectedIndex = 0,
            Width = 175,
        };
        private readonly ComboBox starModeBox = new()
        {
            Name = "MaliSearchStarMode",
            ItemsSource = new[] { "本体 3★（推荐）", "家系 ≥ 6★", "家系 ≥ 9★", "本体 ≥ 2★" },
            SelectedIndex = 0,
            Width = 150,
        };
        private readonly ComboBox pagesBox = new()
        {
            Name = "MaliSearchPages",
            ItemsSource = new[] { "1 页（最多 20 匹）", "2 页（最多 40 匹）" },
            SelectedIndex = 0,
            Width = 155,
        };
        private readonly CheckBox includeDirtCheck = new() { Name = "MaliSearchIncludeDirt", Content = "顺带补泥地（改泥刷相性）", IsChecked = false, VerticalAlignment = VerticalAlignment.Center };
        private readonly CheckBox filterFullCheck = new() { Name = "MaliSearchFilterFull", Content = "过滤关注已满", IsChecked = true, VerticalAlignment = VerticalAlignment.Center };
        private readonly CheckBox filterPollutedCheck = new() { Name = "MaliSearchFilterPolluted", Content = "自动过滤禁升A污染", IsChecked = true, VerticalAlignment = VerticalAlignment.Center };
        private readonly TextBox characterFilterBox = new() { Name = "MaliSearchCharBox", Watermark = "角色过滤（可留空，不限马；或填 小栗帽、美浦波旁）", MinWidth = 260 };
        private readonly TextBox whiteFilterBox = new() { Name = "MaliSearchWhiteBox", Watermark = "白/技能因子（最多 8 项，逗号分隔，如 地固、弯道加速、川崎赛场、逆时针）", MinWidth = 260 };
        private readonly Button homeButton = new() { Name = "MaliGoHome", Content = "回到吗哩页面" };
        private readonly Button openSystemBrowserButton = new() { Name = "MaliOpenSystemBrowser", Content = "系统浏览器打开 ↗" };
        private readonly Button syncButton = new() { Name = "MaliSyncDraft", Content = "从当前系谱同步条件" };
        private readonly Button searchSaveButton = new() { Name = "MaliSearchAndSave", Content = "🔍 一键检索并存入候选池" };
        private readonly Button clearPoolButton = new() { Name = "MaliClearPool", Content = "清空候选池" };
        private readonly StackPanel previewList = new() { Name = "MaliSearchPreviewList", Spacing = 4 };
        private readonly Expander previewExpander;
        private readonly TextBox fallbackPasteBox = new() { Name = "MaliFallbackPasteBox", Watermark = "若内嵌页暂不可用，可在系统浏览器筛选后复制卡片文字或响应 JSON 粘贴到这里，点右侧导入入池", AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MaxLength = 262144, MinHeight = 56, MaxHeight = 110 };
        private readonly Button fallbackImportButton = new() { Name = "MaliFallbackImportButton", Content = "导入粘贴内容入池", FontSize = 12 };
        private readonly Expander fallbackExpander;
        private readonly TextBlock draftSummaryText = Note("");
        private readonly TextBlock statusText = Note("正在加载吗哩吗哩官网…如尚未登录，请先在下方网页手动登录 B 站账号。");
        private bool busy;
        private bool syncingWhiteBox;

        public MaliToolWindow(
            Func<JObject, Task<JObject>> backendRequest,
            Func<JObject> getContext,
            Action? onPoolUpdated,
            Action<string>? onWhiteSkillsEdited = null)
        {
            this.backendRequest = backendRequest;
            this.getContext = getContext;
            this.onPoolUpdated = onPoolUpdated;
            this.onWhiteSkillsEdited = onWhiteSkillsEdited;

            Title = "吗哩吗哩种马检索 · 本地候选池联动";
            Width = 1120;
            Height = 840;
            MinWidth = 820;
            MinHeight = 640;
            WindowStartupLocation = WindowStartupLocation.CenterOwner;
            this.Bind(TextElement.ForegroundProperty, new DynamicResourceExtension("SukiText"));
            this.Bind(BackgroundProperty, new DynamicResourceExtension("SukiStrongBackground"));

            var profile = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "MaaUma", "web-tools", "parent-planner-mali");
            browser = UmaParentPlannerBrowser.ForMaliTool(profile);
            browser.StatusChanged += text =>
            {
                if (!busy) statusText.Text = text;
                if (text.Contains("启动失败", StringComparison.Ordinal))
                    fallbackExpander.IsExpanded = true;
            };

            var actionRow = new WrapPanel { Orientation = Orientation.Horizontal };
            foreach (var btn in new[] { homeButton, openSystemBrowserButton, syncButton, searchSaveButton, clearPoolButton })
            {
                btn.Margin = new Thickness(0, 0, 8, 4);
                actionRow.Children.Add(btn);
            }

            var optionRow = new WrapPanel { Orientation = Orientation.Horizontal };
            foreach (var ctrl in new Control[] { redModeBox, starModeBox, pagesBox, includeDirtCheck, filterFullCheck, filterPollutedCheck })
            {
                ctrl.Margin = new Thickness(0, 0, 10, 4);
                optionRow.Children.Add(ctrl);
            }

            var textFilterRow = new Grid
            {
                ColumnDefinitions = new("*,*"),
                ColumnSpacing = 8,
            };
            textFilterRow.Children.Add(characterFilterBox);
            Grid.SetColumn(whiteFilterBox, 1);
            textFilterRow.Children.Add(whiteFilterBox);

            previewExpander = new Expander
            {
                Name = "MaliSearchPreviewExpander",
                Header = "最近检索白技能命中预览（0 匹）",
                IsExpanded = false,
                Content = new ScrollViewer { Content = previewList, MaxHeight = 160 },
            };

            fallbackExpander = new Expander
            {
                Name = "MaliFallbackPasteExpander",
                Header = "备选：粘贴吗哩卡片 / JSON 直接入池（免内嵌页兜底）",
                IsExpanded = false,
                Content = new StackPanel
                {
                    Spacing = 5,
                    Children = { fallbackPasteBox, fallbackImportButton },
                },
            };

            var credit = Note("仅使用你在下方手动登录后的 B 站官方页面会话；节流与签名协议参考 MIT 项目 yyahz/umamusume-seed-optimizer。");
            credit.Opacity = 0.78;
            credit.FontSize = 11;

            var topStack = new StackPanel
            {
                Spacing = 5,
                Children = { actionRow, optionRow, textFilterRow, draftSummaryText, statusText, previewExpander, fallbackExpander, credit },
            };
            var topCard = new Border
            {
                Padding = new Thickness(12, 9),
                BorderThickness = new Thickness(0, 0, 0, 1),
                Child = topStack,
            };
            topCard.Bind(Border.BorderBrushProperty, new DynamicResourceExtension("SukiControlBorderBrush"));
            topCard.Bind(Border.BackgroundProperty, new DynamicResourceExtension("SukiStrongBackground"));

            var root = new Grid { RowDefinitions = new("Auto,*") };
            root.Children.Add(topCard);
            Grid.SetRow(browser, 1);
            root.Children.Add(browser);
            Content = root;

            homeButton.Click += (_, _) => browser.Navigate(OfficialToolUrl);
            openSystemBrowserButton.Click += (_, _) =>
            {
                try { using var _ = Process.Start(new ProcessStartInfo(OfficialToolUrl) { UseShellExecute = true }); }
                catch { statusText.Text = "未能调起系统浏览器，可手动访问 " + OfficialToolUrl; }
            };
            syncButton.Click += (_, _) => SyncFromDraft(autoUpdateHintOnly: false);
            searchSaveButton.Click += async (_, _) => await RunSearchAndSaveAsync();
            clearPoolButton.Click += async (_, _) => await ClearPoolAsync();
            fallbackImportButton.Click += async (_, _) => await ImportFallbackPasteAsync();
            whiteFilterBox.TextChanged += (_, _) =>
            {
                if (!syncingWhiteBox) onWhiteSkillsEdited?.Invoke(whiteFilterBox.Text ?? "");
            };

            SyncFromDraft(autoUpdateHintOnly: false);
            browser.Navigate(OfficialToolUrl);
        }

        public void UpdateBindings(
            Func<JObject, Task<JObject>> backendRequest,
            Func<JObject> getContext,
            Action? onPoolUpdated,
            Action<string>? onWhiteSkillsEdited = null)
        {
            this.backendRequest = backendRequest;
            this.getContext = getContext;
            this.onPoolUpdated = onPoolUpdated;
            if (onWhiteSkillsEdited != null) this.onWhiteSkillsEdited = onWhiteSkillsEdited;
        }

        public void SyncFromDraft(bool autoUpdateHintOnly)
        {
            var spec = DeriveSearchSpec(SafeContext());
            var reds = (spec["red_factors"] as JArray ?? new()).Select(Str).Where(x => x.Length > 0).ToArray();
            var avoids = (spec["avoid_red_factors"] as JArray ?? new()).Select(Str).Where(x => x.Length > 0).ToArray();
            var whites = (spec["white_names"] as JArray ?? new()).Select(Str).Where(x => x.Length > 0).ToArray();
            var suggestDirt = (bool?)spec["suggest_dirt"] == true;

            if (!autoUpdateHintOnly && !busy)
            {
                includeDirtCheck.IsChecked = suggestDirt;
                syncingWhiteBox = true;
                try
                {
                    if (whites.Length > 0) whiteFilterBox.Text = string.Join("，", whites);
                }
                finally { syncingWhiteBox = false; }
            }

            var redPart = reds.Length > 0 ? "红目标：" + string.Join(" / ", reds) : "红目标：未指定";
            var avoidPart = avoids.Length > 0 ? "🔒 防污染排除：" + string.Join(" / ", avoids) : "防污染排除：无";
            var whitePart = whites.Length > 0 ? $" · 白技能：{string.Join(" / ", whites.Take(4))}{(whites.Length > 4 ? "…" : "")}" : "";
            var dirtPart = suggestDirt ? " · 💡 检测到待培养亲代，建议顺带补泥地" : "";
            draftSummaryText.Text = $"{redPart} · {avoidPart}{whitePart}{dirtPart}";
        }

        private JObject SafeContext()
        {
            try { return getContext(); }
            catch { return new JObject(); }
        }

        private void SetBusy(bool value)
        {
            busy = value;
            searchSaveButton.IsEnabled = syncButton.IsEnabled = clearPoolButton.IsEnabled = fallbackImportButton.IsEnabled = !value;
        }

        private void RenderPreview(JArray? preview)
        {
            previewList.Children.Clear();
            var rows = (preview ?? new JArray()).OfType<JObject>().ToArray();
            previewExpander.Header = $"最近检索白技能命中预览（{rows.Length} 匹）";
            foreach (var row in rows)
            {
                var name = Str(row["name"]);
                var rid = Str(row["role_id"]);
                var redSum = Str(row["red_summary"]);
                var whites = (row["matched_whites"] as JArray ?? new()).Select(Str).Where(x => x.Length > 0).ToArray();
                var line = $"{name}（ID {rid}）";
                if (redSum.Length > 0) line += " · 红：" + redSum;
                if (whites.Length > 0) line += " · 🎯白：" + string.Join(" / ", whites);
                previewList.Children.Add(Note(line));
            }
            previewExpander.IsExpanded = rows.Length > 0;
        }

        private async Task ImportFallbackPasteAsync()
        {
            if (busy) return;
            var raw = (fallbackPasteBox.Text ?? "").Trim();
            if (raw.Length == 0)
            {
                statusText.Text = "请先在备选框粘贴吗哩种马卡片文字或官方搜索结果 JSON。";
                return;
            }
            SetBusy(true);
            try
            {
                var ctx = SafeContext();
                var cmd = new JObject
                {
                    ["action"] = "parent_planning_external_compare",
                    ["mode"] = "pool_save",
                    ["candidates"] = raw,
                };
                if (ctx["library_id"] is JToken lib && lib.Type != JTokenType.Null) cmd["library_id"] = lib.DeepClone();
                if (ctx["account_id"] is JToken acc && acc.Type != JTokenType.Null) cmd["account_id"] = acc.DeepClone();
                var reply = await backendRequest(cmd);
                var added = Number(reply["added_count"]) ?? 0;
                var total = Number(reply["pool_count"]) ?? 0;
                fallbackPasteBox.Text = "";
                statusText.Text = $"✅ 已导入并存入候选池（新增 {added} 匹，池内共 {total} 匹）。回到主界面点『一键推演三档方案』即可选用！";
                onPoolUpdated?.Invoke();
            }
            catch (InvalidOperationException ex)
            {
                statusText.Text = ex.Message;
            }
            catch
            {
                statusText.Text = "备选导入失败，请确认粘贴内容为种马卡片文字或搜索 JSON。";
            }
            finally
            {
                SetBusy(false);
            }
        }

        private async Task RunSearchAndSaveAsync()
        {
            if (busy) return;
            var now = DateTimeOffset.UtcNow;
            if (now < riskCooldownUntil)
            {
                var sec = Math.Max(1, (int)Math.Ceiling((riskCooldownUntil - now).TotalSeconds));
                statusText.Text = $"触发 B 站接口频控冷却，请等待 {sec} 秒后再检索。";
                return;
            }
            if (now < nextSearchAt)
            {
                var sec = Math.Max(1, (int)Math.Ceiling((nextSearchAt - now).TotalSeconds));
                statusText.Text = $"为保护账号请求频率，请稍等 {sec} 秒再点检索。";
                return;
            }

            var ctx = SafeContext();
            var spec = DeriveSearchSpec(ctx);
            var avoidNames = (spec["avoid_red_factors"] as JArray ?? new()).Select(Str).Where(x => x.Length > 0).ToArray();
            var avoidSet = new HashSet<string>(avoidNames.Select(NormalizeRedName), StringComparer.Ordinal);

            var redList = new List<string>();
            var modeIdx = redModeBox.SelectedIndex;
            if (modeIdx == 0)
            {
                redList.AddRange((spec["red_factors"] as JArray ?? new()).Select(Str).Where(x => x.Length > 0));
            }
            else if (modeIdx >= 2 && redModeBox.SelectedItem is string fixedRed)
            {
                redList.Add(fixedRed);
            }

            if (includeDirtCheck.IsChecked == true && !avoidSet.Contains("泥地") && !redList.Contains("泥地", StringComparer.Ordinal))
                redList.Add("泥地");

            var starMode = starModeBox.SelectedIndex switch
            {
                1 => "total6",
                2 => "total9",
                3 => "self2",
                _ => "self3",
            };
            var maxPages = pagesBox.SelectedIndex == 1 ? 2 : 1;
            var whiteTerms = ParseTerms(whiteFilterBox.Text);
            var charTerms = ParseTerms(characterFilterBox.Text);

            var jsPayload = new JObject
            {
                ["redFactors"] = new JArray(redList.Take(3)),
                ["whiteNames"] = new JArray(whiteTerms.Take(8)),
                ["characterNames"] = new JArray(charTerms.Take(8)),
                ["starMode"] = starMode,
                ["filterFollowReachLimit"] = filterFullCheck.IsChecked != false,
                ["maxPages"] = maxPages,
            };

            SetBusy(true);
            statusText.Text = whiteTerms.Length > 0
                ? $"正在通过已登录会话多维度拆查白技能【{string.Join(" / ", whiteTerms.Take(4))}】（自动按命中数排序）…"
                : redList.Count > 0
                    ? $"正在通过已登录会话按【{string.Join(" / ", redList.Take(3))}】温和检索（含间隔保护）…"
                    : "正在通过已登录会话按当前条件温和检索…";

            try
            {
                var job = await browser.ExecuteMaliJobAsync(MaliSearchAsyncFunction, jsPayload, TimeSpan.FromSeconds(24));
                if ((bool?)job["ok"] != true)
                {
                    var err = job["error"] as JObject;
                    if ((bool?)err?["riskControl"] == true)
                        riskCooldownUntil = DateTimeOffset.UtcNow.AddSeconds(60);
                    statusText.Text = Str(err?["message"]) is { Length: > 0 } msg ? msg : "检索未成功，请确认已在下方登录 B 站账号。";
                    return;
                }

                nextSearchAt = DateTimeOffset.UtcNow.AddSeconds(2);
                var data = job["data"] as JObject ?? new JObject();
                var rawRecords = data["records"] as JArray ?? new JArray();
                var filtered = filterPollutedCheck.IsChecked != false
                    ? FilterRecordsByAvoidA(rawRecords, avoidNames)
                    : (JArray)rawRecords.DeepClone();
                var dropped = rawRecords.Count - filtered.Count;
                var unmatched = (data["unmatched_terms"] as JArray ?? new()).Select(Str).Where(x => x.Length > 0).ToArray();
                var warnSuffix = unmatched.Length > 0 ? $"（未匹配词：{string.Join("、", unmatched)}）" : "";

                RenderPreview(data["preview"] as JArray);

                if (filtered.Count == 0)
                {
                    statusText.Text = rawRecords.Count == 0
                        ? $"官方接口返回 0 匹匹配候选{warnSuffix}；可放宽星数档位或减少白因子筛选词再试。"
                        : $"官方接口返回 {rawRecords.Count} 匹，但全部触发防污染排除（{string.Join("、", avoidNames)}）已被过滤{warnSuffix}。";
                    return;
                }

                var cmd = new JObject
                {
                    ["action"] = "parent_planning_external_compare",
                    ["mode"] = "pool_save",
                    ["candidates"] = new JObject
                    {
                        ["code"] = 0,
                        ["data"] = new JObject { ["records"] = filtered },
                    },
                };
                if (ctx["library_id"] is JToken lib && lib.Type != JTokenType.Null) cmd["library_id"] = lib.DeepClone();
                if (ctx["account_id"] is JToken acc && acc.Type != JTokenType.Null) cmd["account_id"] = acc.DeepClone();

                var saveReply = await backendRequest(cmd);
                var added = Number(saveReply["added_count"]) ?? 0;
                var total = Number(saveReply["pool_count"]) ?? 0;
                var droppedPart = dropped > 0 ? $"（已拦截防污染 {dropped} 匹）" : "";
                statusText.Text = $"✅ 检索并筛选 {rawRecords.Count} 匹{droppedPart}，新增 {added} 匹写入本地候选池（池内共 {total} 匹）{warnSuffix}。回到主界面勾上『祖辈优先白技能』再点『一键推演三档方案』！";
                onPoolUpdated?.Invoke();
            }
            catch (InvalidOperationException ex)
            {
                statusText.Text = ex.Message;
                if (!string.IsNullOrWhiteSpace(browser.LastInitError)) fallbackExpander.IsExpanded = true;
            }
            catch
            {
                statusText.Text = "检索或写入候选池失败，请确认已手动登录 B 站且未满 200 匹上限。";
            }
            finally
            {
                SetBusy(false);
            }
        }

        private async Task ClearPoolAsync()
        {
            if (busy) return;
            SetBusy(true);
            try
            {
                var ctx = SafeContext();
                var cmd = new JObject
                {
                    ["action"] = "parent_planning_external_compare",
                    ["mode"] = "pool_clear",
                };
                if (ctx["library_id"] is JToken lib && lib.Type != JTokenType.Null) cmd["library_id"] = lib.DeepClone();
                if (ctx["account_id"] is JToken acc && acc.Type != JTokenType.Null) cmd["account_id"] = acc.DeepClone();
                await backendRequest(cmd);
                onPoolUpdated?.Invoke();
                statusText.Text = "已清空本地吗哩候选池，可重新一键检索。";
            }
            catch (InvalidOperationException ex)
            {
                statusText.Text = ex.Message;
            }
            catch
            {
                statusText.Text = "清空候选池失败，请稍后重试。";
            }
            finally
            {
                SetBusy(false);
            }
        }

        private static TextBlock Note(string text) => new() { Text = text, FontSize = 12, TextWrapping = TextWrapping.Wrap };
    }
}
