using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Templates;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Media.Imaging;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWorkflowRunConfigurationEditor
{
    private static string ParentLabel(JObject? node)
    {
        if (node == null) return "未记录";
        var source = node.Value<string>("source");
        var owner = node.Value<string>("owner_name");
        var name = node.Value<string>("character_name") ?? node.Value<string>("character_id");
        var outfit = node.Value<string>("variant_name") ?? node.Value<string>("variant_id");
        var label = string.Join(" · ", new[]{name, outfit}.Where(x => !string.IsNullOrWhiteSpace(x)));
        if (label.Length > 0)
            return source == "friend" && !string.IsNullOrWhiteSpace(owner) ? $"好友「{owner}」· {label}" : label;
        if (source == "friend")
            return !string.IsNullOrWhiteSpace(owner) ? $"好友「{owner}」" : "借用种马";
        if (node.Value<string>("capture_mode") == "picker_lightweight")
            return "自有种马";
        return "名字未识别";
    }

    private static string ParentFacts(JObject? node)
    {
        if (node?["factors"] is not JArray factors) return "";
        return string.Join("  ", factors.OfType<JObject>()
            .Where(f => (string?)f["kind"] is "blue" or "red" or "green")
            .Select(f => UmaParentLibraryView.ShortFactorName(
                (string?)f["factor_key"] ?? (string?)f["raw_name"] ?? "未知") + " ★" + (f["stars"]?.ToString() is { Length: > 0 } n ? n : "?")));
    }

    // Store only the fields visible to the game matcher. Local paths, pictures,
    // account labels and the library's annotations never enter a workflow.
    internal static JObject FinishedParentTarget(JObject row)
    {
        static JObject Node(JObject node)
        {
            var output = new JObject();
            var self = node["self"] as JObject ?? node;
            foreach (var key in new[]{"character_id","character_name","variant_id","variant_name","trained_on","score"})
            {
                var value = self[key]?.Type is JTokenType.String or JTokenType.Integer ? self[key] : node[key];
                if (value?.Type is JTokenType.String or JTokenType.Integer && value.ToString().Length > 0)
                    output[key] = value.DeepClone();
            }
            if (self["factors"] is JArray rows)
            {
                var factors = new JArray();
                foreach (var factor in rows.OfType<JObject>().Where(f => (string?)f["kind"] is "blue" or "red" or "green"))
                {
                    var known = new JObject();
                    foreach (var key in new[]{"kind","factor_key","raw_name","stars"})
                        if (factor[key]?.Type is JTokenType.String or JTokenType.Integer)
                            known[key] = factor[key]!.DeepClone();
                    factors.Add(known);
                }
                if (factors.Count != 0) output["factors"] = factors;
            }
            return output;
        }
        var target = Node(row);
        target["entry_id"] = (string?)row["entry_id"];
        target["source"] = "own";
        if (row["parents"] is JArray parents)
            target["parents"] = new JArray(parents.Take(2).Select(p =>
                p is JObject obj ? (JToken)Node(obj) : JValue.CreateNull()));
        return target;
    }

    private static string ParentMetadata(JObject target)
    {
        var id = (string?)target["entry_id"] ?? "";
        return string.Join("  ·  ", new[] {
            target["score"]?.Type==JTokenType.Integer ? $"评分 {target["score"]}" : "评分未录入",
            (string?)target["trained_on"], id.Length > 0 ? "#" + id[..Math.Min(8,id.Length)] : null
        }.Where(s => !string.IsNullOrWhiteSpace(s)));
    }

    private static string AncestorSummary(JObject target)
    {
        var ancestors = target["parents"] as JArray;
        string One(int index)
        {
            if (ancestors?.ElementAtOrDefault(index) is not JObject row) return "未记录";
            var name = (string?)row["character_name"] ?? (string?)row["variant_name"];
            return !string.IsNullOrWhiteSpace(name) ? name : ParentFacts(row) is { Length: > 0 } s ? s : "未记录";
        }
        return "祖辈  " + One(0) + " / " + One(1);
    }

    private static string FactorName(JObject f) => UmaParentLibraryView.ShortFactorName(
        (string?)f["factor_key"] ?? (string?)f["raw_name"] ?? "");

    private static string FactorAbbreviation(string kind,string name) => kind=="green" ? "固有" : name switch
    {
        "速度"=>"速", "耐力"=>"耐", "力量"=>"力", "根性" or "毅力"=>"毅", "智力"=>"智",
        "草地"=>"草", "泥地"=>"泥", "短距离"=>"短", "英里"=>"英", "中距离"=>"中", "长距离"=>"长",
        "领跑"=>"领", "跟前"=>"跟", "居中"=>"居", "后追"=>"后", _=>name
    };

    private static Control ParentBadges(JObject? member)
    {
        var row=new WrapPanel { HorizontalAlignment=HorizontalAlignment.Center };
        foreach(var factor in MemberFactors(member).Where(x=>x.Kind is "blue" or "red" or "green")
                    .OrderBy(x=>FactorKindOrder(x.Kind)))
        {
            var label=FactorCaption(factor.Kind=="green"?"固":FactorAbbreviation(factor.Kind,factor.Name),10);
            label.MaxWidth=20;
            var stars=FactorCaption(factor.Stars.HasValue?new string('★',factor.Stars.Value):"?",8);
            // CJK fallback fonts can make three glyphs wider than a 20-DIP chip.
            // Measure at natural width, then scale without ellipsizing the count.
            stars.TextTrimming=TextTrimming.None;
            var marks=new Viewbox { Child=stars, Width=20, Height=10, Stretch=Stretch.Uniform,
                StretchDirection=Avalonia.Media.StretchDirection.DownOnly };
            var detail=new StackPanel { Width=20,Children={label,marks} };
            var badge=FactorChip(factor.Kind,detail,new Thickness(0,1));
            badge.Margin=new Thickness(1,0);
            ToolTip.SetTip(badge,factor.Name+(factor.Stars.HasValue?" ★"+factor.Stars:" · 星数未读取"));
            row.Children.Add(badge);
        }
        if(row.Children.Count==0)row.Children.Add(Note("未读因子"));
        return row;
    }

    // Portraits are view-local. Never serialize a thumbnail or use character
    // name alone to substitute a different outfit for a scanned ancestor.
    private static Control ParentFace(JObject? row,JObject? portrait,int size,IEnumerable<UmaTraineeChoice> roster,bool loading)
    {
        var trainee=ParentTrainee(row,roster);
        var encoded=(string?)portrait?["png_base64"];
        var fallback=Note("…");
        fallback.HorizontalAlignment=HorizontalAlignment.Center;
        var image=new Image { Stretch=Stretch.UniformToFill };
        var face=new Border { Width=size,Height=size,CornerRadius=new CornerRadius(size/2.0),ClipToBounds=true,
            BorderThickness=new Thickness(1),Child=new Panel { Children={fallback,image} } };
        PacerPolishTheme.Bind(face,Border.BackgroundProperty,PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(face,Border.BorderBrushProperty,PacerPolishTheme.Line);
        image.Loaded+=(_,_)=>
        {
            if (encoded!=null)
            {
                try
                {
                    using var stream=new System.IO.MemoryStream(Convert.FromBase64String(encoded));
                    image.Source=new Bitmap(stream);
                }
                catch (Exception) { image.Source=null; }
            }
            if(image.Source==null && trainee!=null && System.IO.File.Exists(trainee.IconPath))
            {
                try { image.Source=new Bitmap(trainee.IconPath); }
                catch (Exception) { image.Source=null; }
            }
            fallback.IsVisible=image.Source==null;
            if(fallback.IsVisible && !loading)fallback.Text="未读";
        };
        image.Unloaded+=(_,_)=>{(image.Source as Bitmap)?.Dispose();image.Source=null;};
        return face;
    }

    private static Control ParentFamilyTree(JObject target,JObject? portraits,IEnumerable<UmaTraineeChoice> roster,bool compact=false,bool loading=false)
    {
        var family=target["parents"] as JArray;
        var members=new[]{target,family?.ElementAtOrDefault(0) as JObject,family?.ElementAtOrDefault(1) as JObject};
        var row=new Grid { ColumnDefinitions=new("*,*,*"),RowDefinitions=new("Auto,Auto,Auto"), Margin=compact?new Thickness(0,0,0,6):new Thickness(0) };

        // Equal columns put the three connector stems exactly on the three
        // portrait centres. Only the whole parent record can be replaced.
        var fork=new Grid { ColumnDefinitions=new("*,*,*,*,*,*"), Height=compact?4:11 };
        var rail=new Border { BorderThickness=new Thickness(1.5,1.5,1.5,0),
            CornerRadius=new CornerRadius(5,5,0,0) };
        var stem=new Border { Width=1.5,Opacity=.65 };
        PacerPolishTheme.Bind(rail,Border.BorderBrushProperty,PacerPolishTheme.Mute);
        PacerPolishTheme.Bind(stem,Border.BackgroundProperty,PacerPolishTheme.Mute);
        rail.Opacity=.65;
        Grid.SetColumn(rail,1);Grid.SetColumnSpan(rail,4);
        fork.Children.Add(rail);
        Grid.SetColumnSpan(fork,3);row.Children.Add(fork);
        Grid.SetColumn(stem,1);row.Children.Add(stem);
        for(var i=0;i<3;i++)
        {
            var member=members[i];
            var photo=ParentFace(member,portraits?[i==0?"self":"parent_"+i] as JObject,i==0?(compact?53:70):(compact?40:50),roster,loading);
            var name=(string?)member?["character_name"] ?? (i==0?"直亲":"祖辈 "+i);
            var title=PacerPolishTheme.TextBlock(name,compact?11.5:i==0?14:13);
            title.HorizontalAlignment=HorizontalAlignment.Center;
            title.TextWrapping=TextWrapping.NoWrap;title.TextTrimming=TextTrimming.CharacterEllipsis;
            title.FontWeight=i==0?FontWeight.SemiBold:FontWeight.Normal;
            var cell=new StackPanel { VerticalAlignment=VerticalAlignment.Top };
            if(i>0)
            {
                var extra=new Border { Width=1.5,Height=compact?13:20,Opacity=.65 };
                PacerPolishTheme.Bind(extra,Border.BackgroundProperty,PacerPolishTheme.Mute);
                cell.Children.Add(extra);
            }
            cell.Children.Add(photo);title.Margin=new Thickness(0,compact?1:4,0,0);cell.Children.Add(title);
            ToolTip.SetTip(cell,(i==0?"直亲":"祖辈 "+i)+" · "+ParentLabel(member));
            Grid.SetColumn(cell,i);Grid.SetRow(cell,1);row.Children.Add(cell);
            var badges=ParentBadges(member);
            badges.Margin=new Thickness(0,compact?2:4,0,0);
            Grid.SetColumn(badges,i);Grid.SetRow(badges,2);row.Children.Add(badges);
        }
        if(compact)return row;
        var totals=FactorLines(target,null).Where(x=>x.Kind is "blue" or "red")
            .Select(x=>x.Name+" "+KnownStars(x.All)).ToList();
        var summary=Note("已读蓝红合计  "+(totals.Count>0?string.Join("  ",totals):"暂无星数"));
        var divider=new Border { BorderThickness=new Thickness(0,1,0,0),Padding=new Thickness(0,8,0,0),Child=summary };
        PacerPolishTheme.Bind(divider,Border.BorderBrushProperty,PacerPolishTheme.Line);
        return new StackPanel { Spacing=8, Children={row,divider} };
    }

    private static Button ParentLink(string name,string text)
    {
        var label=PacerPolishTheme.TextBlock(text,12,PacerPolishTheme.Accent);
        label.TextWrapping=TextWrapping.NoWrap;
        return new Button {Name=name,Content=label,Background=Brushes.Transparent,
            BorderBrush=Brushes.Transparent,BorderThickness=new Thickness(0),MinHeight=23,
            MinWidth=0,Padding=new Thickness(4,2),VerticalAlignment=VerticalAlignment.Center};
    }

    private Control ParentSelection(JObject settings,string prefix)=>BuildParentSelection(settings,prefix,null);

    private static readonly ConcurrentDictionary<string, JObject> LightweightPortraitCache = new(StringComparer.Ordinal);
    private static string LightweightPortraitDir => Path.Combine(UmaPublicRuntime.BackendRoot, "runs", "parent-picker-thumbs");

    private static string? LightweightPortraitKey(JObject? target)
    {
        if (target == null || target["score"]?.Type != JTokenType.Integer) return null;
        var source = target.Value<string>("source") == "friend" ? "friend" : "own";
        var score = (int)target["score"]!;
        var owner = (target.Value<string>("owner_name") ?? "").Trim();
        var raw = $"{source}|{score}|{owner}";
        var hash = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(raw)))[..16].ToLowerInvariant();
        return "picker_" + hash;
    }

    private static void SaveLightweightPortrait(JObject target, string pngBase64)
    {
        if (LightweightPortraitKey(target) is not string key || string.IsNullOrWhiteSpace(pngBase64)) return;
        LightweightPortraitCache[key] = new JObject { ["png_base64"] = pngBase64 };
        try
        {
            Directory.CreateDirectory(LightweightPortraitDir);
            File.WriteAllBytes(Path.Combine(LightweightPortraitDir, key + ".png"), Convert.FromBase64String(pngBase64));
        }
        catch (Exception) { }
    }

    private static JObject? LoadLightweightPortrait(JObject? target)
    {
        if (LightweightPortraitKey(target) is not string key) return null;
        if (LightweightPortraitCache.TryGetValue(key, out var cached)) return cached;
        try
        {
            var path = Path.Combine(LightweightPortraitDir, key + ".png");
            if (!File.Exists(path)) return null;
            var obj = new JObject { ["png_base64"] = Convert.ToBase64String(File.ReadAllBytes(path)) };
            LightweightPortraitCache[key] = obj;
            return obj;
        }
        catch (Exception) { return null; }
    }

    private static bool IsLightweightTarget(JObject? node)
    {
        if (node == null) return false;
        return node.Value<string>("capture_mode") == "picker_lightweight"
            || (string.IsNullOrWhiteSpace(node.Value<string>("character_name"))
                && string.IsNullOrWhiteSpace(node.Value<string>("character_id"))
                && string.IsNullOrWhiteSpace(node.Value<string>("variant_id"))
                && node["score"]?.Type == JTokenType.Integer);
    }

    private static Control LightweightParentCard(JObject target, JObject? portrait, IEnumerable<UmaTraineeChoice> roster)
    {
        var source = target.Value<string>("source") == "friend" ? "friend" : "own";
        var photo = ParentFace(target, portrait, 56, roster, loading: false);
        var title = PacerPolishTheme.TextBlock(ParentLabel(target), 13);
        title.FontWeight = FontWeight.SemiBold;
        title.TextWrapping = TextWrapping.NoWrap;
        title.TextTrimming = TextTrimming.CharacterEllipsis;
        var scoreText = target["score"]?.Type == JTokenType.Integer
            ? $"评价分 {((int)target["score"]!).ToString("N0", CultureInfo.InvariantCulture)}"
            : "评价分未填";
        var slotText = target["preferred_slot_index"]?.Type == JTokenType.Integer
            ? $" · 格子位 #{(int)target["preferred_slot_index"]! + 1}"
            : "";
        var meta = Note(scoreText + slotText);
        var tag = Note(source == "friend" ? "借用 · 轻量识别" : "自有 · 轻量识别");
        var info = new StackPanel
        {
            Spacing = 3,
            VerticalAlignment = VerticalAlignment.Center,
            Children = { title, meta, tag },
        };
        var row = new Grid
        {
            ColumnDefinitions = new("Auto,*"),
            ColumnSpacing = 12,
            Margin = new Thickness(12, 16, 12, 16),
            MinHeight = 102,
        };
        photo.VerticalAlignment = VerticalAlignment.Center;
        row.Children.Add(photo);
        Grid.SetColumn(info, 1);
        row.Children.Add(info);
        return row;
    }

    private async Task<JObject?> ShowManualBorrowDialogAsync(Window owner, JObject? existing)
    {
        var ownerBox = new TextBox
        {
            Name = "ManualBorrowOwner",
            Watermark = "好友训练员名（可选，推荐填写防移位）",
            Text = existing?.Value<string>("owner_name") ?? "",
        };
        var scoreBox = new TextBox
        {
            Name = "ManualBorrowScore",
            Watermark = "评价分（必填，如 22804）",
            Text = existing?["score"]?.Type == JTokenType.Integer ? existing["score"]!.ToString() : "",
        };
        var err = Note("");
        PacerPolishTheme.Bind(err, TextBlock.ForegroundProperty, PacerPolishTheme.Warn);
        var cancel = new Button { Content = "取消" };
        var ok = new Button { Content = "确认" };
        PacerPolishTheme.Secondary(cancel);
        PacerPolishTheme.Primary(ok);
        var dialog = new Window
        {
            Title = "手填借用种马信息",
            Width = 380,
            Height = 250,
            MinWidth = 340,
            MinHeight = 220,
            WindowStartupLocation = WindowStartupLocation.CenterOwner,
        };
        PacerPolishTheme.Install(dialog);
        PacerPolishTheme.Bind(dialog, BackgroundProperty, PacerPolishTheme.Bg);
        cancel.Click += (_, _) => dialog.Close(null);
        ok.Click += (_, _) =>
        {
            var rawScore = (scoreBox.Text ?? "").Replace(",", "").Trim();
            if (!int.TryParse(rawScore, NumberStyles.Integer, CultureInfo.InvariantCulture, out var score) || score <= 0 || score > 999999)
            {
                err.Text = "请输入有效的正整数评价分（1 ~ 999999）。";
                return;
            }
            var target = new JObject
            {
                ["source"] = "friend",
                ["score"] = score,
                ["capture_mode"] = "picker_lightweight",
            };
            var ownerName = (ownerBox.Text ?? "").Trim();
            if (ownerName.Length > 0) target["owner_name"] = ownerName[..Math.Min(64, ownerName.Length)];
            dialog.Close(target);
        };
        var buttons = new StackPanel
        {
            Orientation = Orientation.Horizontal,
            HorizontalAlignment = HorizontalAlignment.Right,
            Spacing = 8,
            Children = { cancel, ok },
        };
        dialog.Content = new StackPanel
        {
            Margin = new Thickness(18),
            Spacing = 10,
            Children =
            {
                Heading("填写好友借用种马"),
                ownerBox,
                scoreBox,
                err,
                buttons,
            },
        };
        return await dialog.ShowDialog<JObject?>(owner);
    }

    private Control BuildParentSelection(JObject settings,string prefix,OpeningAptitudes? opening)
    {
        var savedPortraits=new Dictionary<string,JObject>();
        var accounts=new string?[2];
        var unmatched=new HashSet<string>();
        var generation=0;
        var viewingFallback=(settings["parent_rotation"] as JObject)?.Value<string>("preferred_role")=="fallback";
        Window? openDialog=null;
        var notice=Note("当前库未匹配，请重选或沿用游戏");
        notice.Name=prefix+"ParentLibraryMismatch";
        notice.IsVisible=false;
        PacerPolishTheme.Bind(notice,TextBlock.ForegroundProperty,PacerPolishTheme.Warn);
        var captureStatus=Note("");
        captureStatus.Name=prefix+"ParentCaptureStatus";
        captureStatus.IsVisible=false;
        var summary=new ContentControl { HorizontalContentAlignment=HorizontalAlignment.Stretch };
        var surface=new Grid { ColumnDefinitions=new("*,*"), ColumnSpacing=9, RowSpacing=7 };
        var details=ParentLink(prefix+"ParentDetails","继承详情  ›");
        Action? refreshRotation=null;

        string RotationMode() => (settings["parent_rotation"] as JObject)?.Value<string>("mode") ?? "current";
        bool IsBorrowMode(string mode) => mode is "borrow_then_pause" or "borrow_wait_refresh" or "borrow_then_own_resume";

        JObject? GetSlot(string key)
        {
            var sel = settings["parent_selection"] as JObject;
            var rot = settings["parent_rotation"] as JObject;
            return key switch
            {
                "left" => sel?["left"] as JObject ?? rot?["primary"]?["left"] as JObject ?? rot?["fallback"]?["left"] as JObject,
                "right_b" => rot?["primary"]?["right"] as JObject,
                "right_c" => rot?["fallback"]?["right"] as JObject,
                _ => sel?["right"] as JObject,
            };
        }

        string ActiveRightKey()
        {
            var mode = RotationMode();
            if (!IsBorrowMode(mode)) return "right";
            if (mode == "borrow_then_own_resume" && viewingFallback) return "right_c";
            return "right_b";
        }

        void SyncRotationFixedLeft(JObject? left)
        {
            if (settings["parent_rotation"] is not JObject rot) return;
            var mode = rot.Value<string>("mode") ?? "current";
            if (mode == "current") return;
            var next = (JObject)rot.DeepClone();
            if (IsBorrowMode(mode))
            {
                var primary = next["primary"] as JObject ?? new JObject();
                if (left == null) primary.Remove("left");
                else primary["left"] = left.DeepClone();
                if (primary.HasValues) next["primary"] = primary;
                else next.Remove("primary");
            }
            if (mode is "own_only" or "borrow_then_own_resume")
            {
                var fallback = next["fallback"] as JObject ?? new JObject();
                if (left == null) fallback.Remove("left");
                else fallback["left"] = left.DeepClone();
                if (fallback.HasValues) next["fallback"] = fallback;
                else next.Remove("fallback");
            }
            settings["parent_rotation"] = next;
        }

        void ApplySlot(string key, JObject? row)
        {
            var slotSide = key == "left" ? "left" : "right";
            unmatched.Remove(key);
            unmatched.Remove(slotSide);
            if (key == "left")
            {
                var plan=(settings["parent_selection"] as JObject)?.DeepClone() as JObject ?? new JObject();
                if (row==null) plan.Remove("left");
                else plan["left"]=row.DeepClone();
                if (plan.Count==0) settings.Remove("parent_selection");
                else settings["parent_selection"]=plan;
                SyncRotationFixedLeft(row);
            }
            else if (key == "right")
            {
                var plan=(settings["parent_selection"] as JObject)?.DeepClone() as JObject ?? new JObject();
                if (row==null) plan.Remove("right");
                else plan["right"]=row.DeepClone();
                if (plan.Count==0) settings.Remove("parent_selection");
                else settings["parent_selection"]=plan;
                if (settings["parent_rotation"] is JObject rot && rot.Value<string>("mode") == "own_only")
                {
                    var next = (JObject)rot.DeepClone();
                    var fb = next["fallback"] as JObject ?? new JObject();
                    if (row == null) fb.Remove("right");
                    else fb["right"] = row.DeepClone();
                    if (plan["left"] is JObject l) fb["left"] = l.DeepClone();
                    if (fb.HasValues) next["fallback"] = fb;
                    else next.Remove("fallback");
                    settings["parent_rotation"] = next;
                }
            }
            else if (key == "right_b")
            {
                var next = (settings["parent_rotation"] as JObject)?.DeepClone() as JObject ?? new JObject { ["mode"] = RotationMode() };
                var primary = next["primary"] as JObject ?? new JObject();
                if (row == null) primary.Remove("right");
                else primary["right"] = row.DeepClone();
                if (GetSlot("left") is JObject l) primary["left"] = l.DeepClone();
                if (primary.HasValues) next["primary"] = primary;
                else next.Remove("primary");
                settings["parent_rotation"] = next;
            }
            else if (key == "right_c")
            {
                var next = (settings["parent_rotation"] as JObject)?.DeepClone() as JObject ?? new JObject { ["mode"] = RotationMode() };
                var fallback = next["fallback"] as JObject ?? new JObject();
                if (row == null) fallback.Remove("right");
                else fallback["right"] = row.DeepClone();
                if (GetSlot("left") is JObject l) fallback["left"] = l.DeepClone();
                if (fallback.HasValues) next["fallback"] = fallback;
                else next.Remove("fallback");
                settings["parent_rotation"] = next;
            }
            Draw();
            refreshRotation?.Invoke();
            Emit();
        }

        void ShowCaptureMessage(string text, bool warn)
        {
            captureStatus.Text = text;
            captureStatus.IsVisible = !string.IsNullOrWhiteSpace(text);
            PacerPolishTheme.Bind(captureStatus, TextBlock.ForegroundProperty,
                warn ? PacerPolishTheme.Warn : PacerPolishTheme.Sub);
        }

        async Task CaptureSlotAsync(string slotKey, string expectedSource, Button trigger)
        {
            if (bridge == null)
            {
                ShowCaptureMessage("当前环境未连接设备，请先连接模拟器后再读取。", warn: true);
                return;
            }
            var epoch = toolboxEditEpoch;
            var session = generation;
            trigger.IsEnabled = false;
            ShowCaptureMessage("正在读取模拟器当前选中的种马…", warn: false);
            try
            {
                var result = await bridge(new JObject
                {
                    ["action"] = "capture_parent_picker_slot",
                    ["expected_source"] = expectedSource,
                });
                if (epoch != toolboxEditEpoch || session != generation) return;
                if ((bool?)result["ok"] != true)
                {
                    ShowCaptureMessage(result.Value<string>("message") ?? "读取失败，请确认游戏停留在种马列表并选中目标种马。", warn: true);
                    return;
                }
                if (result["target"] is not JObject target)
                {
                    ShowCaptureMessage("未返回有效种马信息，请重试。", warn: true);
                    return;
                }
                var b64 = result.Value<string>("portrait_png_base64");
                if (!string.IsNullOrEmpty(b64))
                {
                    savedPortraits[slotKey] = new JObject { ["png_base64"] = b64 };
                    SaveLightweightPortrait(target, b64);
                }
                else
                    savedPortraits.Remove(slotKey);
                var label = result.Value<string>("label") ?? ParentLabel(target);
                var rem = result["remaining"]?.Type == JTokenType.Integer ? $"（今日剩余 {result["remaining"]} 次）" : "";
                ShowCaptureMessage($"已读取：{label}{rem}", warn: false);
                ApplySlot(slotKey, target);
            }
            catch (Exception ex)
            {
                if (epoch != toolboxEditEpoch || session != generation) return;
                ShowCaptureMessage("读取失败：" + ex.Message, warn: true);
            }
            finally
            {
                trigger.IsEnabled = bridge != null;
            }
        }

        details.Click+=async (_,_)=>{
            if(TopLevel.GetTopLevel(this) is not Window owner)return;
            var epoch=toolboxEditEpoch;
            var session=generation;
            var rightKey = ActiveRightKey();
            var dialog=new ParentFactorDetails([GetSlot("left"),GetSlot(rightKey)],accounts,readParentData);
            openDialog=dialog;
            try { await dialog.ShowDialog(owner); }
            finally { if(openDialog==dialog)openDialog=null; }
            if(session==generation && epoch==toolboxEditEpoch && dialog.Displayed is { } rows)
                summary.Content=MainFactorSummary(rows[0],rows[1],opening);
        };

        bool? stacked=null;
        void Arrange()
        {
            var narrow=surface.Bounds.Width is >0 and <460;
            if(stacked!=narrow)
            {
                surface.ColumnDefinitions=new(narrow?"*":"*,*");
                surface.RowDefinitions=new(narrow?"Auto,Auto":"Auto");
                stacked=narrow;
            }
            Grid.SetColumn(surface.Children[1],narrow?0:1);
            Grid.SetRow(surface.Children[1],narrow?1:0);
        }
        void Draw()
        {
            surface.Children.Clear();
            var mode = RotationMode();
            var borrowMode = IsBorrowMode(mode);
            var hasFallbackToggle = mode == "borrow_then_own_resume";
            if (!hasFallbackToggle) viewingFallback = false;

            foreach(var isRight in new[]{false,true})
            {
                var slotKey = isRight ? ActiveRightKey() : "left";
                var expectedSource = slotKey == "right_b" ? "friend" : "own";
                var row = GetSlot(slotKey);
                var badgeText = !isRight
                    ? (mode == "current" ? "第 1 人" : "第 1 人 · 固定 A")
                    : slotKey switch
                    {
                        "right_b" => hasFallbackToggle ? "第 2 人 · 借用 B · 当前" : "第 2 人 · 借用 B",
                        "right_c" => hasFallbackToggle ? "第 2 人 · 备用 C · 当前" : "第 2 人 · 备用 C",
                        _ => "第 2 人",
                    };
                var tone = !isRight ? "#377DCB" : slotKey == "right_c" ? "#2E8B57" : "#C74682";
                var badge=new TextBlock {Text=badgeText,FontSize=12,
                    Foreground=Brushes.White,FontWeight=FontWeight.SemiBold,VerticalAlignment=VerticalAlignment.Center};
                var tab=new Border {Child=badge,Padding=new Thickness(9,4,11,4),
                    CornerRadius=new CornerRadius(10,0,10,0),Background=SolidColorBrush.Parse(tone)};

                var swapBtn = new Button
                {
                    Name = prefix + "SwapParentRight",
                    Content = new TextBlock
                    {
                        Text = viewingFallback ? "⇄ 切回借用 B" : "⇄ 切到备用 C",
                        FontSize = 11.5,
                        FontWeight = FontWeight.SemiBold,
                    },
                    Padding = new Thickness(7, 2),
                    MinHeight = 22,
                    MinWidth = 0,
                    Margin = new Thickness(6, 0, 0, 0),
                    CornerRadius = new CornerRadius(6),
                    VerticalAlignment = VerticalAlignment.Center,
                    IsVisible = isRight && hasFallbackToggle,
                };
                PacerPolishTheme.Secondary(swapBtn);
                ToolTip.SetTip(swapBtn, viewingFallback
                    ? "点击切回主方案借用种马 B（保存后生效；额度用完仍会自动切到 C）"
                    : "点击直接切到备用自有种马 C（保存后生效；无需改下方下拉框）");
                swapBtn.Click += (_, _) =>
                {
                    viewingFallback = !viewingFallback;
                    var next = (settings["parent_rotation"] as JObject)?.DeepClone() as JObject
                        ?? new JObject { ["mode"] = RotationMode() };
                    if (viewingFallback) next["preferred_role"] = "fallback";
                    else next.Remove("preferred_role");
                    settings["parent_rotation"] = next;
                    Draw();
                    refreshRotation?.Invoke();
                    Emit();
                };

                var captureText = slotKey == "right_b" ? "读取借马" : slotKey == "right_c" ? "读取自出" : "读取当前";
                var captureBtn = ParentLink(prefix + "CaptureParent_" + slotKey, captureText);
                captureBtn.IsEnabled = bridge != null;
                ToolTip.SetTip(captureBtn, bridge != null
                    ? "只读截屏识别游戏当前选中的种马（头像出现绿圈），不发送任何点击操作"
                    : "当前未连接模拟器");
                captureBtn.Click += async (_, _) => await CaptureSlotAsync(slotKey, expectedSource, captureBtn);

                var altBtn = ParentLink(
                    prefix + "PickParent_" + slotKey,
                    expectedSource == "friend" ? "手填" : "种马库");
                altBtn.Click += async (_, _) =>
                {
                    if (TopLevel.GetTopLevel(this) is not Window owner) return;
                    var epoch = toolboxEditEpoch;
                    var session = generation;
                    if (expectedSource == "friend")
                    {
                        var manual = await ShowManualBorrowDialogAsync(owner, row);
                        if (manual == null || epoch != toolboxEditEpoch || session != generation) return;
                        savedPortraits.Remove(slotKey);
                        accounts[1] = null;
                        ApplySlot(slotKey, manual);
                        return;
                    }
                    var other = GetSlot(isRight ? "left" : ActiveRightKey());
                    var dialog = new FinishedHorsePicker(isRight ? "right" : "left", row, other, readParentData);
                    openDialog = dialog;
                    JObject? value;
                    try { value = await dialog.ShowDialog<JObject?>(owner); }
                    finally { if (openDialog == dialog) openDialog = null; }
                    if (value == null || epoch != toolboxEditEpoch || session != generation ||
                        dialog.LibraryAccountId != UmaProfileContext.ActiveId) return;
                    savedPortraits[slotKey] = dialog.SelectedPortraits ?? new JObject();
                    accounts[isRight ? 1 : 0] = dialog.LibraryAccountId;
                    ApplySlot(slotKey, value);
                };

                var clear=ParentLink(prefix+"ClearParent_"+slotKey,"×");
                clear.IsVisible=row!=null;
                ToolTip.SetTip(clear,"清除本槽位配置");
                clear.Click+=(_,_)=>{
                    savedPortraits.Remove(slotKey);
                    accounts[isRight ? 1 : 0]=null;
                    ApplySlot(slotKey,null);
                };

                var top=new Grid{ColumnDefinitions=new("Auto,Auto,*,Auto,Auto,Auto"),Margin=new Thickness(0,0,4,0)};
                var score=PacerPolishTheme.TextBlock(row==null ? (slotKey is "right_b" or "right_c" ? "" : "沿用游戏") :
                    row["score"]?.Type==JTokenType.Integer ? ((int)row["score"]!).ToString("N0",CultureInfo.InvariantCulture)+" 分" : "评分未读",
                    12,PacerPolishTheme.Sub);
                score.Margin=new Thickness(7,0,2,0);
                score.TextWrapping=TextWrapping.NoWrap;score.TextTrimming=TextTrimming.CharacterEllipsis;
                if(row!=null)ToolTip.SetTip(score,ParentLabel(row)+"\n"+ParentMetadata(row));
                top.Children.Add(tab);
                Grid.SetColumn(swapBtn,1);top.Children.Add(swapBtn);
                Grid.SetColumn(score,2);top.Children.Add(score);
                Grid.SetColumn(captureBtn,3);top.Children.Add(captureBtn);
                Grid.SetColumn(altBtn,4);top.Children.Add(altBtn);
                Grid.SetColumn(clear,5);top.Children.Add(clear);

                var body=new StackPanel {Children={top}};
                if(row!=null)
                {
                    if (IsLightweightTarget(row))
                        body.Children.Add(LightweightParentCard(row, savedPortraits.GetValueOrDefault(slotKey) ?? LoadLightweightPortrait(row), characters));
                    else
                        body.Children.Add(ParentFamilyTree(row,savedPortraits.GetValueOrDefault(slotKey),characters,true,
                            loading:!unmatched.Contains(slotKey) && !savedPortraits.ContainsKey(slotKey)
                                    && !string.IsNullOrEmpty((string?)row["entry_id"])));
                }
                else
                {
                    var tipText = slotKey switch
                    {
                        "right_b" => "点「读取借马」识别好友，或点「手填」",
                        "right_c" => "点「读取自出」识别备用自有，或从「种马库」选",
                        _ when mode != "current" => "点「读取当前」识别固定自出 A，或从「种马库」选",
                        _ when !isRight => "沿用游戏内已选直亲，或点「读取当前」",
                        _ => "沿用已选直亲或好友，或点「读取当前」",
                    };
                    var label=Note(tipText);
                    label.HorizontalAlignment=HorizontalAlignment.Center;
                    var empty=new StackPanel{Spacing=7,HorizontalAlignment=HorizontalAlignment.Center,
                        Children={PacerPolishTheme.TextBlock("＋",22,PacerPolishTheme.Mute),label}};
                    ((TextBlock)empty.Children[0]).HorizontalAlignment=HorizontalAlignment.Center;
                    var placeholder=new Button{ Name=prefix+"AddParent_"+slotKey,Content=empty,MinHeight=102,
                        HorizontalAlignment=HorizontalAlignment.Stretch,HorizontalContentAlignment=HorizontalAlignment.Center,
                        Background=Brushes.Transparent,BorderThickness=new Thickness(0) };
                    placeholder.Click+=async (_,_)=>{
                        if (bridge != null) await CaptureSlotAsync(slotKey, expectedSource, captureBtn);
                        else altBtn.RaiseEvent(new Avalonia.Interactivity.RoutedEventArgs(Button.ClickEvent));
                    };
                    body.Children.Add(placeholder);
                }
                var borderHex = !isRight ? "#80377DCB" : slotKey == "right_c" ? "#802E8B57" : "#80C74682";
                var bgHex = !isRight ? "#07377DCB" : slotKey == "right_c" ? "#072E8B57" : "#07C74682";
                var branch=new Border {Child=body,CornerRadius=new CornerRadius(11),BorderThickness=new Thickness(1),
                    BorderBrush=SolidColorBrush.Parse(borderHex),
                    Background=SolidColorBrush.Parse(bgHex)};
                surface.Children.Add(branch);
            }
            notice.IsVisible=unmatched.Count!=0;
            details.IsEnabled=GetSlot("left")!=null || GetSlot(ActiveRightKey())!=null;
            summary.Content=MainFactorSummary(GetSlot("left"),GetSlot(ActiveRightKey()),opening);
            Arrange();
        }
        async Task RestoreSideAsync(string side,JObject saved,string? account,int session)
        {
            var pictures=account==null?null:await ReadParentPortraits(saved,account);
            if(session!=generation || !surface.IsLoaded || UmaProfileContext.ActiveId!=account ||
                !JToken.DeepEquals(saved,GetSlot(side)))return;
            if(pictures==null)unmatched.Add(side);
            else savedPortraits[side]=pictures;
            Draw();
        }
        void ResetPresentation()
        {
            generation++;
            if(openDialog?.IsVisible==true)openDialog.Close();
            savedPortraits.Clear();
            unmatched.Clear();
            Array.Clear(accounts);
        }
        void Restore()
        {
            ResetPresentation();
            var account=UmaProfileContext.ActiveId;
            Draw();
            foreach(var side in new[]{"left","right","right_c"})
            {
                if(GetSlot(side) is not JObject saved || IsLightweightTarget(saved) || string.IsNullOrEmpty((string?)saved["entry_id"]))continue;
                accounts[side=="left"?0:1]=account;
                _=RestoreSideAsync(side,saved,account,generation);
            }
        }
        Draw();
        surface.Loaded+=(_,_)=>{UmaProfileContext.Changed+=Restore;Restore();};
        surface.Unloaded+=(_,_)=>{UmaProfileContext.Changed-=Restore;ResetPresentation();};
        surface.SizeChanged+=(_,_)=>Arrange();
        var dirty=OptionDirty(settings,"parent_selection");
        var title=WithDirtyDot(Heading("种马与因子"),new DirtyComparison(dirty.IsDirty,()=>"未保存的种马选择"));
        ToolTip.SetTip(title,"支持直接点「读取当前」轻量识别游戏列表中已选中的种马（无需扫库）；也可从「种马库」选择完整记录。");
        var header=new Grid{ColumnDefinitions=new("*,Auto")};
        header.Children.Add(title);Grid.SetColumn(details,1);header.Children.Add(details);
        var divider=new Border { BorderThickness=new Thickness(0,1,0,0),Padding=new Thickness(0,7,0,0),Child=summary };
        PacerPolishTheme.Bind(divider,Border.BorderBrushProperty,PacerPolishTheme.Line);
        var rotationRow=ParentRotationRow(settings,prefix,GetSlot,onChanged:()=>{Draw();refreshRotation?.Invoke();},out refreshRotation);
        var content=new StackPanel{Spacing=6,Children={header,surface,captureStatus,divider,rotationRow,notice}};
        var result=PacerPolishTheme.Card(content,10);
        result.Name=prefix+"ParentSelection";
        return result;
    }

    private static readonly (string Key, string Label)[] ParentRotationModes =
    {
        ("current", "沿用当前"),
        ("own_only", "固定双自出"),
        ("borrow_then_pause", "借完暂停"),
        ("borrow_wait_refresh", "等刷新再接"),
        ("borrow_then_own_resume", "借完双自出 · 次日恢复"),
    };

    private Control ParentRotationRow(
        JObject settings,
        string prefix,
        Func<string, JObject?> getSlot,
        Action onChanged,
        out Action refresh)
    {
        var saved = settings["parent_rotation"] as JObject;
        var currentMode = saved?.Value<string>("mode") ?? "current";
        var picker = new ComboBox
        {
            Name = prefix + "ParentRotationMode",
            ItemsSource = ParentRotationModes.Select(x => x.Label).ToArray(),
            SelectedIndex = Math.Max(0, Array.FindIndex(ParentRotationModes, x => x.Key == currentMode)),
            MinWidth = 190,
            VerticalAlignment = VerticalAlignment.Center,
        };
        var hint = Note("");
        hint.Name = prefix + "ParentRotationHint";
        var slotStatus = Note("");
        slotStatus.Name = prefix + "ParentRotationFallbackStatus";

        string BriefSlot(JObject? node)
        {
            if (node == null) return "未设置";
            var lbl = ParentLabel(node);
            return node["score"]?.Type == JTokenType.Integer
                ? $"{lbl} ({((int)node["score"]!).ToString("N0", CultureInfo.InvariantCulture)})"
                : lbl;
        }

        void UpdateHint()
        {
            var rotObj = settings["parent_rotation"] as JObject;
            var mode = rotObj?.Value<string>("mode") ?? "current";
            var prefFallback = rotObj?.Value<string>("preferred_role") == "fallback";
            var a = getSlot("left");
            var b = getSlot("right_b");
            var c = getSlot("right_c");
            slotStatus.IsVisible = mode != "current" && mode != "own_only";
            slotStatus.Text = mode switch
            {
                "borrow_then_own_resume" => $"A 固定：{BriefSlot(a)}　｜　{(prefFallback ? "" : "[当前] ")}B 借用：{BriefSlot(b)}　⇄　{(prefFallback ? "[当前] " : "")}C 备用：{BriefSlot(c)}",
                "borrow_then_pause" or "borrow_wait_refresh" => $"A 固定：{BriefSlot(a)}　｜　B 借用：{BriefSlot(b)}",
                _ => "",
            };
            hint.Text = mode switch
            {
                "own_only" => "仅使用两匹指定自有种马，不消耗每日借用次数。",
                "borrow_then_pause" => "借用次数确认用完后暂停，不自动切换为自出。",
                "borrow_wait_refresh" => "次数用完后释放设备，等待北京时间 05:00 刷新后检查续批。",
                "borrow_then_own_resume" => prefFallback
                    ? "当前手动切在备用 C（双自出），保存后启动将直接换用 C；点「⇄ 切回借用 B」恢复借马。"
                    : "跟随面板当前切换：默认用 A+B（借马），0/15 自动切 A+C（双自出），次日 05:00 恢复借用。",
                _ => "保持游戏内当前亲代选择与原有默认行为。",
            };
        }

        refresh = UpdateHint;
        UpdateHint();

        picker.SelectionChanged += (_, _) =>
        {
            var idx = picker.SelectedIndex;
            if (idx < 0 || idx >= ParentRotationModes.Length) return;
            var mode = ParentRotationModes[idx].Key;
            if (mode == "current")
            {
                settings.Remove("parent_rotation");
            }
            else
            {
                var next = (settings["parent_rotation"] as JObject)?.DeepClone() as JObject ?? new JObject();
                next["mode"] = mode;
                var left = getSlot("left");
                if (left != null)
                {
                    if (mode is "borrow_then_pause" or "borrow_wait_refresh" or "borrow_then_own_resume")
                    {
                        var primary = next["primary"] as JObject ?? new JObject();
                        primary["left"] = left.DeepClone();
                        next["primary"] = primary;
                    }
                    if (mode is "own_only" or "borrow_then_own_resume")
                    {
                        var fallback = next["fallback"] as JObject ?? new JObject();
                        fallback["left"] = left.DeepClone();
                        next["fallback"] = fallback;
                    }
                }
                if (mode == "own_only" && getSlot("right") is JObject rightOwn && rightOwn.Value<string>("source") != "friend")
                {
                    var fallback = next["fallback"] as JObject ?? new JObject();
                    fallback["right"] = rightOwn.DeepClone();
                    next["fallback"] = fallback;
                }
                if (mode != "borrow_then_own_resume")
                {
                    next.Remove("preferred_role");
                }
                settings["parent_rotation"] = next;
            }
            UpdateHint();
            onChanged();
            Emit();
        };

        var label = new TextBlock { Text = "借用轮换", FontSize = 13, FontWeight = FontWeight.SemiBold, VerticalAlignment = VerticalAlignment.Center };
        var top = new Grid { ColumnDefinitions = new("Auto,Auto,*"), ColumnSpacing = 10 };
        top.Children.Add(label);
        Grid.SetColumn(picker, 1);
        top.Children.Add(picker);
        Grid.SetColumn(hint, 2);
        hint.VerticalAlignment = VerticalAlignment.Center;
        top.Children.Add(hint);
        var wrap = new Border
        {
            BorderThickness = new Thickness(0, 1, 0, 0),
            Padding = new Thickness(0, 7, 0, 0),
            Child = new StackPanel { Spacing = 4, Children = { top, slotStatus } },
        };
        PacerPolishTheme.Bind(wrap, Border.BorderBrushProperty, PacerPolishTheme.Line);
        return wrap;
    }

    private sealed class FinishedHorsePicker : Window
    {
        private readonly Func<JObject,Task<JObject>> read;
        private readonly JObject? current, other;
        private readonly TextBox query = new() { Name="ParentFind", Watermark="搜索马娘、衣装、评分、育成日期、因子或编号" };
        private readonly ListBox list = new() { Name="ParentCandidates" };
        private readonly StackPanel preview = new() { Spacing=8 };
        private readonly TextBlock message = Note("正在读取当前资料库…");
        private readonly Button decide = new() { Name="ParentConfirm", Content="选用这匹", IsEnabled=false };
        internal string? LibraryAccountId=>account;
        internal JObject? SelectedPortraits { get; private set; }
        private JObject? previewPictures;
        private JObject[] entries = [];
        private string? account;
        private int version;
        private int generation;
        private JObject? pending;

        internal FinishedHorsePicker(string side,JObject? current,JObject? other,Func<JObject,Task<JObject>> read)
        {
            this.read=read;
            this.current=current;
            this.other=other;
            Title=side=="left" ? "选择左侧直亲" : "选择右侧直亲";
            Width=820; Height=485; MinWidth=665; MinHeight=390;
            WindowStartupLocation=WindowStartupLocation.CenterOwner;
            PacerPolishTheme.Install(this);
            PacerPolishTheme.Bind(this,BackgroundProperty,PacerPolishTheme.Bg);
            var cancel=new Button { Content="取消" };
            PacerPolishTheme.Secondary(cancel);
            PacerPolishTheme.Primary(decide);
            cancel.Click+=(_,_)=>Close();
            decide.Click+=(_,_)=>
            {
                if(pending==null)return;
                // Closing a virtualized list can clear its selection. Keep the
                // confirmed pictures independent of any subsequent preview.
                SelectedPortraits=previewPictures;
                Close(pending);
            };
            list.ItemTemplate=new FuncDataTemplate<JObject>((target,_)=>target==null ? null : new StackPanel {
                Spacing=3, Margin=new Thickness(3), Children={
                    PacerPolishTheme.TextBlock(ParentLabel(target)),
                    Note(ParentMetadata(target)),
                    PacerPolishTheme.TextBlock(ParentFacts(target),13,PacerPolishTheme.Accent)
                }
            });
            var body=new Grid { ColumnDefinitions=new("*,1.12*"),ColumnSpacing=12 };
            body.Children.Add(list);
            var detail=PacerPolishTheme.Card(new ScrollViewer { Content=preview },12);
            Grid.SetColumn(detail,1);body.Children.Add(detail);
            var footer=new Grid { ColumnDefinitions=new("*,Auto,Auto"),ColumnSpacing=8 };
            footer.Children.Add(message);
            Grid.SetColumn(cancel,1);footer.Children.Add(cancel);
            Grid.SetColumn(decide,2);footer.Children.Add(decide);
            var root = new Grid { RowDefinitions=new("Auto,Auto,*,Auto"),RowSpacing=12,Margin=new Thickness(18) };
            root.Children.Add(Heading("从当前种马库选择自有成品"));
            Grid.SetRow(query,1);root.Children.Add(query);
            Grid.SetRow(body,2);root.Children.Add(body);
            Grid.SetRow(footer,3);root.Children.Add(footer);
            Content=root;
            query.TextChanged+=(_,_)=>Filter();
            list.SelectionChanged+=async (_,_)=>await PreviewAsync(list.SelectedItem as JObject);
            Opened+=async (_,_)=>await LoadAsync();
            Closed+=(_,_)=>{generation++;ResetPreview();};
        }

        private async Task LoadAsync()
        {
            try
            {
                var openGeneration=generation;
                var result=await read(new JObject { ["action"]="parent_library_picker_snapshot" });
                if(openGeneration!=generation)return;
                var snapshot=(JObject)result["snapshot"]!;
                account=(string?)result["account_id"];
                version=snapshot.Value<int>("revision");
                entries=((JArray)snapshot["entries"]!).OfType<JObject>().Select(FinishedParentTarget).ToArray();
                Filter();
                if (current?["entry_id"] != null)
                    list.SelectedItem=entries.FirstOrDefault(t=>(string?)t["entry_id"]==(string?)current["entry_id"]);
            }
            catch (Exception e) { message.Text="种马库读取失败。"+e.Message; }
        }

        private void Filter()
        {
            var parts=(query.Text??"").Split(' ',StringSplitOptions.RemoveEmptyEntries|StringSplitOptions.TrimEntries);
            var rows=entries.Where(t=>{
                var search=string.Join(" ",ParentLabel(t),ParentMetadata(t),ParentFacts(t),AncestorSummary(t),(string?)t["entry_id"]);
                return parts.All(part=>search.Contains(part,StringComparison.OrdinalIgnoreCase));
            }).ToArray();
            list.ItemsSource=rows;
            if (list.SelectedItem==null)
                message.Text=entries.Length==0?"种马库暂无记录，可沿用游戏内选择或先到种马库扫描。"
                    :rows.Length==0?"没有匹配的成品，请调整搜索条件。":$"共 {rows.Length} 匹。选中后查看这匹种马的祖辈。";
        }

        private void ResetPreview()
        {
            preview.Children.Clear();

            pending=null;
            decide.IsEnabled=false;
        }

        private static bool SameOutfit(JObject a,JObject b)
        {
            if (a["variant_id"]!=null && b["variant_id"]!=null)
                return (string?)a["variant_id"]==(string?)b["variant_id"];
            var sameCharacter = a["character_id"]!=null && b["character_id"]!=null
                ? (string?)a["character_id"]==(string?)b["character_id"]
                : (string?)a["character_name"]==(string?)b["character_name"];
            if(!sameCharacter)return false;
            string Outfit(JObject obj) => ParentOutfitKey((string?)obj["variant_name"]);
            return string.IsNullOrEmpty(Outfit(a)) || string.IsNullOrEmpty(Outfit(b)) || Outfit(a)==Outfit(b);
        }

        private void CheckScore(JObject target,string? text)
        {
            pending=null;
            decide.IsEnabled=false;
            if (!int.TryParse(text?.Trim(),NumberStyles.None,
                              CultureInfo.InvariantCulture,out var score) || score is <1 or >999999)
            {
                message.Text="请补填这匹成品的游戏评价分，或在游戏中手选。";
                return;
            }
            if (entries.Any(row => (string?)row["entry_id"]!=(string?)target["entry_id"]
                    && (int?)row["score"]==score && SameOutfit(row,target)))
            {
                message.Text="库中有同衣装、同评价分的成品，无法唯一定位。请在游戏中手选并沿用。";
                return;
            }
            pending=(JObject)target.DeepClone();
            pending["score"]=score;
            decide.IsEnabled=true;
            message.Text="祖辈随成品固定，游戏内不能唯一匹配时需手选。";
        }

        private async Task PreviewAsync(JObject? target)
        {
            previewPictures=null;
            var generationAtClick=++generation;
            ResetPreview();
            if(target==null)return;
            message.Text="正在核对这匹种马的记录…";
            try
            {
                var result=await read(new JObject { ["action"]="parent_library_get",["entry_id"]=target["entry_id"]!,
                    ["expected_account_id"]=account });
                if(generationAtClick!=generation)return;
                if ((string?)result["account_id"]!=account || result.Value<int>("version")!=version ||
                    (string?)result["entry"]?["entry_id"]!=(string?)target["entry_id"])
                {
                    message.Text="资料库已变化，请重新打开选择器。";
                    return;
                }
                previewPictures=result["portraits"] as JObject;
                preview.Children.Add(Heading(ParentLabel(target)));
                preview.Children.Add(Note(ParentMetadata(target)));
                preview.Children.Add(ParentFamilyTree(target,previewPictures,Array.Empty<UmaTraineeChoice>()));
                if((string?)target["entry_id"]==(string?)other?["entry_id"])
                {
                    message.Text="另一侧已指定同一匹成品，请选择其他种马。";
                    return;
                }
                if(target["character_name"]==null && target["character_id"]==null && target["variant_id"]==null)
                {
                    message.Text="未识别成品身份，请在种马库校对后再选择。";
                    return;
                }
                if (target["score"]!=null) CheckScore(target,target["score"]!.ToString());
                else
                {
                    var score=new TextBox { Name="ParentManualScore", Watermark="成品评价分（例如 24500）" };
                    preview.Children.Add(Note("本条记录缺评价分。手填仅保存到当前方案。"));
                    preview.Children.Add(score);
                    score.TextChanged+=(_,_)=>{
                        if (generationAtClick==generation)CheckScore(target,score.Text);
                    };
                    if((string?)current?["entry_id"]==(string?)target["entry_id"])
                        score.Text=current?["score"]?.ToString();
                    CheckScore(target,score.Text);
                }
            }
            catch (Exception e)
            {
                if(generationAtClick==generation)message.Text="无法读取成品详情。"+e.Message;
            }
        }
    }
}
