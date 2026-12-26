using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Input.Platform;
using Avalonia.Layout;
using Avalonia.Media;
using Newtonsoft.Json.Linq;
using T = UmaCutPanel.PacerPolishTheme;

namespace MFAAvalonia.Helper;

/// <summary>Local text only. Return a previewed change to the caller's draft.</summary>
internal static class SharedTextImport
{
    internal enum Target { Skills, WhiteGroups, WhiteScores }
    internal sealed record Item(string Id, string Name, decimal? Points);
    internal sealed record Selection(Item[] Items, int Destination, bool Fixed);
    private sealed record Row(string Id, string Name, decimal[] Points, bool Exists);
    private sealed record Preview(Row[] Rows, string[] Unknown, int Repeats, bool HasPoints);
    private const int MaxLength = 32000;

    private static string Clean(string value) => Regex.Replace(
        value.Normalize(NormalizationForm.FormKC).Replace('・','·').Replace('〇','○'), @"[\s\u200B\uFEFF]", "");

    // Keep punctuation for exact matches. 马力全开 and 马力全开！ are different skills.
    private sealed class Names
    {
        private readonly Dictionary<string, string> direct = new(StringComparer.OrdinalIgnoreCase);
        private readonly Dictionary<string, string> aliases = new(StringComparer.OrdinalIgnoreCase);
        private readonly Dictionary<string, string> relaxed = new(StringComparer.OrdinalIgnoreCase);
        public readonly Dictionary<string, string> Labels = new(StringComparer.Ordinal);

        private static void Put(Dictionary<string, string> map, string key, string id)
        {
            if (key.Length > 0 && !map.TryAdd(key,id) && map[key] != id) map[key] = "";
        }

        public void Add(string id, string label, IEnumerable<string>? otherNames = null)
        {
            Labels[id] = label;
            var key = Clean(label);
            Put(direct, key, id);
            Put(relaxed, key.TrimEnd('!','。'), id);
            foreach (var name in otherNames ?? [])
            {
                var alias = Clean(name);
                Put(aliases, alias, id);
                Put(relaxed, alias.TrimEnd('!','。'), id);
            }
        }

        public string? Find(string input)
        {
            var key = Clean(input);
            if (direct.TryGetValue(key, out var id) || aliases.TryGetValue(key, out id)) return id;
            if (key.EndsWith('○') || key.EndsWith('◎')) return null;
            // Without an explicit double circle choose the base skill, not its upgrade.
            if (direct.TryGetValue(key+"○",out id) || aliases.TryGetValue(key+"○",out id)) return id;
            return relaxed.GetValueOrDefault(key.TrimEnd('!', '。'));
        }
    }

    private static readonly Lazy<Names> SkillNames = new(() =>
    {
        var index = new Names();
        foreach (var skill in SharedSkillAssets.Catalog.OfType<JObject>())
            index.Add((string)skill["i"]!, (string)skill["n"]!,
                (skill["a"] as JArray)?.Values<string>().OfType<string>());
        return index;
    });

    private static Preview Parse(string raw, Target target, Func<string, string?> resolve,
        Func<string,string> label, HashSet<string> existing)
    {
        var parsed = new Dictionary<string,List<decimal>>(StringComparer.Ordinal);
        var unknown = new HashSet<string>(StringComparer.Ordinal);
        var repeats = 0;
        var hasPoints = false;
        foreach (var part in raw.Normalize(NormalizationForm.FormKC).Split(
                     new[]{',','、',';','\r','\n','\t','|'}, StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries))
        {
            var token = part.TrimEnd('。');
            var split = token.IndexOfAny(['=',':']);
            decimal? points = null;
            var name = token;
            if (split >= 0)
            {
                if (split == 0 || !decimal.TryParse(token[(split+1)..].Trim(), NumberStyles.AllowDecimalPoint,
                    CultureInfo.InvariantCulture, out var amount) || amount is < 0 or > 1000000)
                {
                    unknown.Add(part);
                    continue;
                }
                hasPoints = true;
                if (target == Target.WhiteScores) points = amount;
                name = token[..split].Trim();
            }
            var id = name.Length is > 0 and <= 160 ? resolve(name) : null;
            if (string.IsNullOrEmpty(id))
            {
                unknown.Add(part);
                continue;
            }
            if (!parsed.TryGetValue(id, out var values)) parsed.Add(id, values = []);
            else repeats++;
            if (points != null && !values.Contains(points.Value)) values.Add(points.Value);
        }
        return new Preview(parsed.Select(kv => new Row(kv.Key, label(kv.Key), kv.Value.ToArray(),
            existing.Contains(kv.Key))).ToArray(),unknown.ToArray(),repeats,hasPoints);
    }

    internal static Task<Selection?> Skills(Window owner, string[] tiers, int selected, IEnumerable<string> existing)
        => Open(owner, Target.Skills, tiers, selected, existing, SkillNames.Value.Find, SharedSkillAssets.Name);

    internal static Task<Selection?> Whites(Window owner, Target target, string[] options,
        IEnumerable<string> existing, IEnumerable<(string Id,string Label)> available,
        IReadOnlyDictionary<string,string> skillToWhite)
    {
        var index = new Names();
        foreach (var (key,name) in available) index.Add(key,name);
        string? Resolve(string name)
        {
            // Explicit skill punctuation must be resolved before relaxing a factor name.
            var skill = SkillNames.Value.Find(name);
            if (!string.IsNullOrEmpty(skill) && skillToWhite.TryGetValue(skill,out var mapped)
                && index.Labels.ContainsKey(mapped)) return mapped;
            return index.Find(name);
        }
        return Open(owner,target,options,0,existing,Resolve,id => index.Labels[id]);
    }

    private static async Task<Selection?> Open(Window owner, Target target, string[] options,
        int selected, IEnumerable<string> existing, Func<string,string?> resolve, Func<string,string> label)
    {
        var scores = target == Target.WhiteScores;
        var skill = target == Target.Skills;
        var used = existing.ToHashSet(StringComparer.Ordinal);
        var dialog = new Window
        {
            Name = "SharedTextImport", Title = skill ? "粘贴技能清单" : scores ? "粘贴白因子评分" : "粘贴白因子条件",
            WindowStartupLocation = WindowStartupLocation.CenterOwner,
            Width = Math.Clamp(owner.Bounds.Width-48,480,714),
            Height = Math.Clamp(owner.Bounds.Height-44,450,668), MinWidth = 444, MinHeight = 394
        };
        T.Install(dialog);
        T.Bind(dialog, Window.BackgroundProperty, T.Bg);
        static TextBlock Text(string s,double size=13,string color=T.Sub)
        {
            var t = T.TextBlock(s,size,color);
            t.TextWrapping = TextWrapping.Wrap;
            return t;
        }
        static Button ButtonOf(string id, string value, bool primary = false)
        {
            var b = new Button { Name=id, Content=value, Padding=new Thickness(12,6), CornerRadius=new CornerRadius(8) };
            if (primary) T.Primary(b); else T.Secondary(b);
            return b;
        }
        var input = new TextBox
        {
            Name="GroupText", AcceptsReturn=true, TextWrapping=TextWrapping.Wrap,
            Watermark = scores ? "例　锐利脚步=25，十万马力=30，居中直线=20" : "例　顺时针、登山家、居中直线、长距离弯道",
            MinHeight=104, Height=136, Padding=new Thickness(10),
            VerticalContentAlignment=VerticalAlignment.Top
        };
        ScrollViewer.SetVerticalScrollBarVisibility(input,ScrollBarVisibility.Auto);
        var paste=ButtonOf("GroupPaste","粘贴");
        var clear=ButtonOf("GroupClear","清空");
        var destination=new ComboBox
        {
            Name="GroupDestination", ItemsSource=options,SelectedIndex=selected,
            HorizontalAlignment=HorizontalAlignment.Stretch
        };
        var replace=new CheckBox { Name="GroupReplace", IsVisible=scores, Content="用明确写出的分值更新已有评分", IsChecked=false };
        var totals=Text("",14,T.Text);
        totals.Name="GroupSummary";
        totals.FontWeight=FontWeight.SemiBold;
        var warnings=Text("",13,T.Warn);
        warnings.Name="GroupWarnings";
        var results=Text("",13,T.Text);
        results.Name="GroupPreview";
        var conflicts=new StackPanel { Name="GroupConflicts",Spacing=6 };
        var confirm=ButtonOf("GroupImport","加入草稿",true);
        var cancel=ButtonOf("GroupCancel","取消");
        cancel.IsCancel=true;
        var help = Text(scores
            ? "支持“名称=分数”和纯名称，多个项目用逗号、顿号、分号或换行分隔。未写分数的新项默认给 10 分。"
            : "用逗号、顿号、分号或换行分隔。已有项和禁买项保持不变。");
        var heading=new DockPanel {LastChildFill=true};
        var tools=new StackPanel {Orientation=Orientation.Horizontal,Spacing=6,Children={paste,clear}};
        DockPanel.SetDock(tools,Dock.Right);
        heading.Children.Add(tools);
        heading.Children.Add(Text("粘贴群消息",17,T.Text));
        var first=new StackPanel { Spacing=9, Children={heading,help,input,
            Text(skill?"加入档位":scores?"新评分的计分方式":"白因子分组",14,T.Text),destination,replace}};
        var output=new StackPanel {Spacing=10,Children={totals,conflicts,warnings,results}};
        var lower=new StackPanel {Spacing=8,Orientation=Orientation.Horizontal,
            HorizontalAlignment=HorizontalAlignment.Right,Children={cancel,confirm}};
        var body=new StackPanel {Spacing=13,Children={first,T.Card(output,13)}};
        var scroll=new ScrollViewer {Content=body,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,
            HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,Padding=new Thickness(0,0,6,0)};
        var root=new Grid {RowDefinitions=new RowDefinitions("*,Auto"),RowSpacing=12,Margin=new Thickness(18)};
        Grid.SetRow(lower,1);root.Children.Add(scroll);root.Children.Add(lower);dialog.Content=root;

        var parsed=new Preview([],[],0,false);
        var choices=new Dictionary<string,ComboBox>(StringComparer.Ordinal);
        Item[] changes=[];
        void Update()
        {
            var items=new List<Item>();
            int skipped=0, changed=0, unresolved=0;
            foreach (var row in parsed.Rows)
            {
                if (row.Exists && (!scores || replace.IsChecked!=true || row.Points.Length==0))
                {
                    skipped++;
                    continue;
                }
                decimal? points=row.Points.Length==0?null:row.Points[0];
                if (row.Points.Length>1)
                {
                    var index=choices[row.Id].SelectedIndex-1;
                    if (index<0) { unresolved++; continue; }
                    points=row.Points[index];
                }
                items.Add(new Item(row.Id,row.Name,points));
                if (row.Exists) changed++;
            }
            changes=items.ToArray();
            totals.Text = $"新增 {items.Count-changed} 项  ·  更新 {changed} 项  ·  已有 {skipped} 项  ·  未匹配 {parsed.Unknown.Length} 项";
            var notices=new List<string>();
            if (!scores && parsed.HasPoints) notices.Add("此处只导入名称，分值请在评分页粘贴。");
            if (parsed.Repeats>0) notices.Add($"已合并 {parsed.Repeats} 条重复项。");
            if (unresolved>0) notices.Add($"有 {unresolved} 项分值冲突，未选择的项目将跳过。");
            if (parsed.Unknown.Length>0) notices.Add("未匹配或分值无效　"+string.Join("、",parsed.Unknown.Take(30)).TrimEnd()
                +(parsed.Unknown.Length>30?" …":""));
            warnings.Text=string.Join("\n",notices);
            warnings.IsVisible=notices.Count>0;
            conflicts.IsVisible=choices.Count>0;
            results.Text=items.Count==0?"没有待导入的项目。":string.Join("、",items.Select(i=>
                scores ? $"{i.Name} = {i.Points??10m}" : i.Name));
            confirm.IsEnabled=items.Count>0 && destination.SelectedIndex>=0;
            confirm.Content=items.Count>0?$"加入草稿 · {items.Count} 项":"加入草稿";
        }
        void Refresh()
        {
            var raw=input.Text??"";
            choices.Clear();
            conflicts.Children.Clear();
            if (raw.Length>MaxLength)
            {
                parsed=new Preview([],[],0,false);Update();
                warnings.Text="这段消息过长，请分成几段粘贴。";warnings.IsVisible=true;
                return;
            }
            parsed=Parse(raw,target,resolve,label,used);
            foreach(var row in parsed.Rows.Where(r=>r.Points.Length>1))
            {
                var picker=new ComboBox
                {
                    Name="GroupConflict"+choices.Count, MinWidth=145,SelectedIndex=0,
                    ItemsSource=new[]{"跳过这项"}.Concat(row.Points.Select(p=>$"采用 {p} 分")).ToArray()
                };
                choices.Add(row.Id,picker);
                var line=new DockPanel{LastChildFill=true};
                DockPanel.SetDock(picker,Dock.Right);line.Children.Add(picker);
                line.Children.Add(Text(row.Name+"　分值冲突",14,T.Warn));
                conflicts.Children.Add(line);
            }
            foreach (var picker in choices.Values) picker.SelectionChanged+=(_,_)=>Update();
            Update();
        }
        input.TextChanged+=(_,_)=>Refresh();
        replace.IsCheckedChanged+=(_,_)=>Update();
        destination.SelectionChanged+=(_,_)=>Update();
        clear.Click+=(_,_)=>input.Text="";
        paste.Click+=async (_,_)=>{
            try
            {
                var clipboard=dialog.Clipboard;
                var value=clipboard==null?null:await clipboard.TryGetTextAsync();
                if (!string.IsNullOrWhiteSpace(value)) { input.Text=value; input.Focus(); return; }
            }
            catch (Exception) { /* Manual paste remains available. */ }
            warnings.IsVisible=true; warnings.Text="剪贴板没有可读文字，请在文本框里粘贴。";
            input.Focus();
        };
        dialog.Opened+=(_,_)=>input.Focus();
        cancel.Click+=(_,_)=>dialog.Close(false);
        confirm.Click+=(_,_)=>{ if (changes.Length>0 && destination.SelectedIndex>=0) dialog.Close(true); };
        Refresh();
        if (!await dialog.ShowDialog<bool>(owner)) return null;
        return new Selection(changes,destination.SelectedIndex,scores && destination.SelectedIndex==1);
    }
}
