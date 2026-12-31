using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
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
        var name = node.Value<string>("character_name") ?? node.Value<string>("character_id");
        var outfit = node.Value<string>("variant_name") ?? node.Value<string>("variant_id");
        var label = string.Join(" · ", new[]{name, outfit}.Where(x => !string.IsNullOrWhiteSpace(x)));
        return label.Length == 0 ? "名字未识别" : label;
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

    private Control BuildParentSelection(JObject settings,string prefix,OpeningAptitudes? opening)
    {
        var savedPortraits=new Dictionary<string,JObject>();
        var accounts=new string?[2];
        var unmatched=new HashSet<string>();
        var generation=0;
        Window? openDialog=null;
        var notice=Note("当前库未匹配，请重选或沿用游戏");
        notice.Name=prefix+"ParentLibraryMismatch";
        notice.IsVisible=false;
        PacerPolishTheme.Bind(notice,TextBlock.ForegroundProperty,PacerPolishTheme.Warn);
        var summary=new ContentControl { HorizontalContentAlignment=HorizontalAlignment.Stretch };
        var surface=new Grid { ColumnDefinitions=new("*,*"), ColumnSpacing=9, RowSpacing=7 };
        var details=ParentLink(prefix+"ParentDetails","继承详情  ›");
        JObject? Selected(string side)=>(settings["parent_selection"] as JObject)?[side] as JObject;
        details.Click+=async (_,_)=>{
            if(TopLevel.GetTopLevel(this) is not Window owner)return;
            var epoch=toolboxEditEpoch;
            var session=generation;
            var dialog=new ParentFactorDetails([Selected("left"),Selected("right")],accounts,readParentData);
            openDialog=dialog;
            try { await dialog.ShowDialog(owner); }
            finally { if(openDialog==dialog)openDialog=null; }
            if(session==generation && epoch==toolboxEditEpoch && dialog.Displayed is { } rows)
                summary.Content=MainFactorSummary(rows[0],rows[1],opening);
        };
        void Apply(string side,JObject? row)
        {
            unmatched.Remove(side);
            var plan=(settings["parent_selection"] as JObject)?.DeepClone() as JObject ?? new JObject();
            if (row==null)plan.Remove(side);
            else plan[side]=row.DeepClone();
            if (plan.Count==0) settings.Remove("parent_selection");
            else settings["parent_selection"]=plan;
            Draw();
            Emit();
        }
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
            foreach(var side in new[]{"left","right"})
            {
                var index=side=="left"?0:1;
                var row=Selected(side);
                var badge=new TextBlock {Text=index==0?"第 1 人":"第 2 人",FontSize=12,
                    Foreground=Brushes.White,FontWeight=FontWeight.SemiBold,VerticalAlignment=VerticalAlignment.Center};
                var tone=index==0?"#377DCB":"#C74682";
                var tab=new Border {Child=badge,Padding=new Thickness(9,4,11,4),
                    CornerRadius=new CornerRadius(10,0,10,0),Background=SolidColorBrush.Parse(tone)};
                var pick=ParentLink(prefix+"PickParent_"+side,row==null?"选种马":"更换");
                var clear=ParentLink(prefix+"ClearParent_"+side,"×");
                clear.IsVisible=row!=null;
                ToolTip.SetTip(clear,"取消本侧指定，沿用游戏内选择");
                clear.Click+=(_,_)=>{
                    savedPortraits.Remove(side);accounts[index]=null;
                    Apply(side,null);
                };
                pick.Click+=async (_,_)=>{
                    if(TopLevel.GetTopLevel(this) is not Window owner)return;
                    var epoch=toolboxEditEpoch;
                    var other=Selected(side=="left"?"right":"left");
                    var session=generation;
                    var dialog=new FinishedHorsePicker(side,row,other,readParentData);
                    openDialog=dialog;
                    JObject? value;
                    try { value=await dialog.ShowDialog<JObject?>(owner); }
                    finally { if(openDialog==dialog)openDialog=null; }
                    if(value==null || epoch!=toolboxEditEpoch || session!=generation ||
                       dialog.LibraryAccountId!=UmaProfileContext.ActiveId)return;
                    savedPortraits[side]=dialog.SelectedPortraits??new JObject();
                    accounts[index]=dialog.LibraryAccountId;
                    Apply(side,value);
                };
                var top=new Grid{ColumnDefinitions=new("Auto,*,Auto,Auto"),Margin=new Thickness(0,0,4,0)};
                var score=PacerPolishTheme.TextBlock(row==null ? "沿用游戏" :
                    row["score"]?.Type==JTokenType.Integer ? ((int)row["score"]!).ToString("N0",CultureInfo.InvariantCulture)+" 分" : "评分未读",
                    12,PacerPolishTheme.Sub);
                score.Margin=new Thickness(7,0,2,0);
                score.TextWrapping=TextWrapping.NoWrap;score.TextTrimming=TextTrimming.CharacterEllipsis;
                if(row!=null)ToolTip.SetTip(score,ParentLabel(row)+"\n"+ParentMetadata(row));
                top.Children.Add(tab);Grid.SetColumn(score,1);top.Children.Add(score);
                Grid.SetColumn(pick,2);top.Children.Add(pick);Grid.SetColumn(clear,3);top.Children.Add(clear);
                var body=new StackPanel {Children={top}};
                if(row!=null)
                    body.Children.Add(ParentFamilyTree(row,savedPortraits.GetValueOrDefault(side),characters,true,
                        loading:!unmatched.Contains(side) && !savedPortraits.ContainsKey(side)
                                && !string.IsNullOrEmpty((string?)row["entry_id"])));
                else
                {
                    var label=Note(index==0?"沿用游戏内已选直亲":"沿用已选直亲或好友");
                    label.HorizontalAlignment=HorizontalAlignment.Center;
                    var empty=new StackPanel{Spacing=7,HorizontalAlignment=HorizontalAlignment.Center,
                        Children={PacerPolishTheme.TextBlock("＋",22,PacerPolishTheme.Mute),label}};
                    ((TextBlock)empty.Children[0]).HorizontalAlignment=HorizontalAlignment.Center;
                    var placeholder=new Button{ Name=prefix+"AddParent_"+side,Content=empty,MinHeight=102,
                        HorizontalAlignment=HorizontalAlignment.Stretch,HorizontalContentAlignment=HorizontalAlignment.Center,
                        Background=Brushes.Transparent,BorderThickness=new Thickness(0) };
                    placeholder.Click+=(_,_)=>pick.RaiseEvent(new Avalonia.Interactivity.RoutedEventArgs(Button.ClickEvent));
                    body.Children.Add(placeholder);
                }
                var branch=new Border {Child=body,CornerRadius=new CornerRadius(11),BorderThickness=new Thickness(1),
                    BorderBrush=SolidColorBrush.Parse(index==0?"#80377DCB":"#80C74682"),
                    Background=SolidColorBrush.Parse(index==0?"#07377DCB":"#07C74682")};
                surface.Children.Add(branch);
            }
            notice.IsVisible=unmatched.Count!=0;
            details.IsEnabled=Selected("left")!=null || Selected("right")!=null;
            summary.Content=MainFactorSummary(Selected("left"),Selected("right"),opening);
            Arrange();
        }
        async Task RestoreSideAsync(string side,JObject saved,string? account,int session)
        {
            var pictures=account==null?null:await ReadParentPortraits(saved,account);
            // A late response from a previous tab, selection or account must
            // never replace the visible branch. This path never emits edits.
            if(session!=generation || !surface.IsLoaded || UmaProfileContext.ActiveId!=account ||
                !JToken.DeepEquals(saved,Selected(side)))return;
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
            for(var i=0;i<2;i++)
            {
                var side=i==0?"left":"right";
                if(Selected(side) is not JObject saved || string.IsNullOrEmpty((string?)saved["entry_id"]))continue;
                accounts[i]=account;
                _=RestoreSideAsync(side,saved,account,generation);
            }
        }
        Draw();
        surface.Loaded+=(_,_)=>{UmaProfileContext.Changed+=Restore;Restore();};
        surface.Unloaded+=(_,_)=>{UmaProfileContext.Changed-=Restore;ResetPresentation();};
        surface.SizeChanged+=(_,_)=>Arrange();
        var dirty=OptionDirty(settings,"parent_selection");
        var title=WithDirtyDot(Heading("种马与因子"),new DirtyComparison(dirty.IsDirty,()=>"未保存的种马选择"));
        ToolTip.SetTip(title,"更换整匹成品。两位祖辈来自本匹种马的记录，不能单独更改。");
        var header=new Grid{ColumnDefinitions=new("*,Auto")};
        header.Children.Add(title);Grid.SetColumn(details,1);header.Children.Add(details);
        var divider=new Border { BorderThickness=new Thickness(0,1,0,0),Padding=new Thickness(0,7,0,0),Child=summary };
        PacerPolishTheme.Bind(divider,Border.BorderBrushProperty,PacerPolishTheme.Line);
        var rotationRow=ParentRotationRow(settings,prefix);
        var content=new StackPanel{Spacing=6,Children={header,surface,divider,rotationRow,notice}};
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

    private Control ParentRotationRow(JObject settings, string prefix)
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
        var setFallback = new Button
        {
            Name = prefix + "ParentRotationSetFallback",
            Content = "将当前双自出设为备用",
            Padding = new Thickness(8, 3),
            FontSize = 12,
            VerticalAlignment = VerticalAlignment.Center,
            IsVisible = false,
        };
        PacerPolishTheme.Secondary(setFallback);
        var fallbackStatus = Note("");
        fallbackStatus.Name = prefix + "ParentRotationFallbackStatus";
        void UpdateHint(string mode)
        {
            var rot = settings["parent_rotation"] as JObject;
            var hasFb = rot?["fallback"] is JObject fb && fb["left"] is JObject && fb["right"] is JObject;
            var sel = settings["parent_selection"] as JObject;
            var dualOwnSelected = sel?["left"] is JObject sl && sl.Value<string>("source") != "friend"
                && sel?["right"] is JObject sr && sr.Value<string>("source") != "friend";
            setFallback.IsVisible = mode == "borrow_then_own_resume";
            setFallback.IsEnabled = dualOwnSelected;
            fallbackStatus.IsVisible = mode == "borrow_then_own_resume";
            fallbackStatus.Text = hasFb
                ? $"备用双自出已设置：{ParentLabel(rot!["fallback"]!["left"] as JObject)} + {ParentLabel(rot["fallback"]!["right"] as JObject)}"
                : "尚未设置备用双自出：请先在上方选两匹自有种马，再点「将当前双自出设为备用」。";
            hint.Text = mode switch
            {
                "own_only" => "仅使用两匹指定自有种马，不消耗每日借用次数。",
                "borrow_then_pause" => "借用次数确认用完后暂停，不自动切换为自出。",
                "borrow_wait_refresh" => "次数用完后释放设备，等待北京时间 05:00 刷新后检查续批。",
                "borrow_then_own_resume" => "次数用完后改用双自出备用方案，次日 05:00 后恢复借用。",
                _ => "保持游戏内当前亲代选择与原有默认行为。",
            };
        }
        setFallback.Click += (_, _) =>
        {
            var sel = settings["parent_selection"] as JObject;
            if (sel?["left"] is not JObject sl || sel?["right"] is not JObject sr
                || sl.Value<string>("source") == "friend" || sr.Value<string>("source") == "friend")
            {
                fallbackStatus.Text = "当前上方不是两匹自有种马，未写入备用。";
                return;
            }
            var next = (settings["parent_rotation"] as JObject)?.DeepClone() as JObject ?? new JObject();
            next["fallback"] = new JObject { ["left"] = sl.DeepClone(), ["right"] = sr.DeepClone() };
            settings["parent_rotation"] = next;
            UpdateHint(next.Value<string>("mode") ?? "current");
            Emit();
        };
        UpdateHint(currentMode);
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
                if (settings["parent_selection"] is JObject sel && sel.HasValues && next["primary"] == null)
                    next["primary"] = sel.DeepClone();
                settings["parent_rotation"] = next;
            }
            UpdateHint(mode);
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
        var fbRow = new WrapPanel { Orientation = Orientation.Horizontal, Margin = new Thickness(0, 4, 0, 0) };
        setFallback.Margin = new Thickness(0, 0, 8, 0);
        fbRow.Children.Add(setFallback);
        fallbackStatus.VerticalAlignment = VerticalAlignment.Center;
        fbRow.Children.Add(fallbackStatus);
        var wrap = new Border
        {
            BorderThickness = new Thickness(0, 1, 0, 0),
            Padding = new Thickness(0, 7, 0, 0),
            Child = new StackPanel { Spacing = 2, Children = { top, fbRow } },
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
