using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Documents;
using Avalonia.Layout;
using Avalonia.Media;
using Avalonia.Media.Imaging;
using Avalonia.Styling;
using Newtonsoft.Json.Linq;

using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaParentLibraryView
{
    private static string Kind(string? kind)=>kind switch{"blue"=>"蓝因子","red"=>"红因子","white"=>"白因子","green"=>"绿因子",_=>"类型待校对"};
    private static string Stars(JToken? value)=>value?.Type==JTokenType.Integer&&value.Value<int>() is >=1 and <=3?new string('★',value.Value<int>()):"星级未识别";

    internal static string ShortFactorName(string key) => key[(key.IndexOf(':') + 1)..] switch
    {
        "speed" => "速度", "stamina" => "耐力", "power" => "力量", "guts" => "毅力",
        "wisdom" or "intelligence" => "智力", "turf" => "草地", "dirt" => "泥地",
        "short" or "sprint" => "短距离", "mile" => "英里", "middle" or "medium" => "中距离",
        "long" => "长距离", "nige" => "领跑", "senko" or "senkou" => "跟前",
        "sashi" => "居中", "oikomi" => "后追", var other => other
    };

    private IEnumerable<(string Kind, string Name, int Stars)> MiniFactors(JObject? scope)
    {
        if (scope?["known_stars"] is not JObject stars) yield break;
        foreach (var property in stars.Properties())
        {
            if (property.Value.Type != JTokenType.Integer || (int)property.Value <= 0) continue;
            var key = property.Name;
            var sep = key.IndexOf(':');
            if (sep <= 0) continue;
            var kind = key[..sep];
            if (kind is not ("blue" or "red")) continue;
            var name = Value(catalogByKey[key].FirstOrDefault(), "name", ShortFactorName(key));
            yield return (kind, name, (int)property.Value);
        }
    }

    private Control EntryRow(JObject? row)
    {
        var item = new StackPanel { Margin = new Thickness(4, 5), Spacing = 2 };
        var assessment = row?["assessment"] as JObject;
        var summary = assessment?["summary"] as JObject;
        var pedigree = summary?["pedigree"] as JObject;
        var kinds = pedigree?["complete_kinds"] as JArray;
        var complete = kinds != null && new[] { "blue", "red", "green", "white" }.All(k => kinds.Values<string>().Contains(k))
            && pedigree?["missing"] is not JArray { Count: > 0 };

        var top = new DockPanel();
        var flags = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 4, Margin = new Thickness(4, 0, 0, 0) };
        var dot = new Border { Width = 8, Height = 8, CornerRadius = new CornerRadius(4), VerticalAlignment = VerticalAlignment.Center };
        PacerPolishTheme.Bind(dot, Border.BackgroundProperty, complete ? PacerPolishTheme.Ok : PacerPolishTheme.Warn);
        ToolTip.SetTip(dot, complete ? "因子已读全" : "待校对或未读全");
        flags.Children.Add(dot);
        if (selectedFactors.Count > 0 && Value(assessment, "status", "") == "known_satisfied")
            flags.Children.Add(Badge(SingleLine("✓ 命中", 11, PacerPolishTheme.Ok), PacerPolishTheme.OkSoft, new Thickness(5, 1)));
        DockPanel.SetDock(flags, Dock.Right);
        top.Children.Add(flags);
        var title = SingleLine(EntryTitle(row), 14);
        title.FontWeight = FontWeight.SemiBold;
        var nickname = Value(row, "nickname", "");
        if (!string.IsNullOrWhiteSpace(nickname))
        {
            var alias = new Run("  " + nickname) { FontSize = 11.5, FontWeight = FontWeight.Normal };
            PacerPolishTheme.Bind(alias, TextElement.ForegroundProperty, PacerPolishTheme.Sub);
            title.Inlines!.Add(alias);
        }
        top.Children.Add(title);
        item.Children.Add(top);

        var self = summary?["self"] as JObject;
        var pedigreeBlue = MiniFactors(pedigree).Where(x => x.Kind == "blue").ToArray();
        var pedigreeRed = MiniFactors(pedigree).Where(x => x.Kind == "red").ToArray();
        var selfFactors = pedigreeBlue.Length == 0 || pedigreeRed.Length == 0 ? MiniFactors(self).ToArray() : [];
        var blues = pedigreeBlue.Length > 0 ? pedigreeBlue : selfFactors.Where(x => x.Kind == "blue").ToArray();
        var reds = pedigreeRed.Length > 0 ? pedigreeRed : selfFactors.Where(x => x.Kind == "red").ToArray();
        var pills = new WrapPanel();
        foreach (var kind in new[] { "blue", "red" })
        {
            var blue = kind == "blue";
            var source = blue ? blues : reds;
            foreach (var factor in source.OrderByDescending(x => x.Stars)
                         .ThenBy(x => x.Name, StringComparer.Ordinal).Take(blue ? 3 : 2))
            {
                var label = SingleLine($"{factor.Name} {factor.Stars}★", 11, blue ? PacerPolishTheme.Accent : PacerPolishTheme.Bad);
                var pill = Badge(label, blue ? PacerPolishTheme.AccentSoft : PacerPolishTheme.BadSoft, new Thickness(6, 1), 5);
                pill.Margin = new Thickness(0, 2, 4, 0);
                pills.Children.Add(pill);
            }
        }
        var hasAnyKnown = new[] { pedigree?["known_stars"], pedigree?["known_raw_stars"], self?["known_stars"], self?["known_raw_stars"] }
            .Any(obj => obj is JObject { Count: > 0 });
        var emptyHint = complete ? "无蓝 / 红因子" : hasAnyKnown ? "已有其他因子，点右侧查看" : "待读取详细因子";
        item.Children.Add(pills.Children.Count > 0 ? pills : SingleLine(emptyHint, 11, PacerPolishTheme.Sub));
        return item;
    }

    private void ClearDetails(){details.Children.Clear();foreach(var image in portraitBitmaps)image.Dispose();portraitBitmaps.Clear();}
    private void ShowEmpty(){ClearDetails();details.Children.Add(Card(Text("选择一匹成品查看本体与两名亲代的因子。未读到的信息会保留为未知，不会算作没有。")));}

    private async Task LoadSelection()
    {
        var generation=++selectionGeneration;
        var account=accountGeneration;
        selected=null;
        ShowEmpty();
        if(entries.SelectedItem is not JObject row){selected=null;ShowEmpty();return;}
        var id=Value(row,"entry_id","");if(id.Length==0){ShowEmpty();return;}
        try {
            var command=FilterRequest("parent_library_get");command["entry_id"]=id;var result=await RequestBound(command,account);
            if(generation!=selectionGeneration||account!=accountGeneration)return;
            if((int?)result["version"]!=revision){status.Text="种马库已更新，请先刷新再校对。";return;}
            selected=result["entry"] as JObject??throw new InvalidOperationException();RenderEntry(result);
        }catch(Exception){if(generation==selectionGeneration){selected=null;details.Children.Clear();details.Children.Add(Card(Text("这匹成品的详情暂未读取成功。")));}}
    }
    private void RenderEntry(JObject result)
    {
        ClearDetails();if(selected==null){ShowEmpty();return;}
        var header = new StackPanel { Spacing = 8 };
        var headline = new WrapPanel();
        var title = Text(EntryTitle(selected), 20);
        title.FontWeight = FontWeight.SemiBold;
        title.Margin = new Thickness(0, 0, 10, 0);
        headline.Children.Add(title);
        header.Children.Add(headline);
        var parents=selected["parents"] as JArray;
        var nodes=new JObject?[]{selected["self"] as JObject,parents?.ElementAtOrDefault(0) as JObject,parents?.ElementAtOrDefault(1) as JObject};
        var states=nodes.Select(ParentLibraryUiLogic.NodeState).ToArray();
        var state=states.Contains("unread")?"unread":states.Contains("review")?"review":"complete";
        var complete = state == "complete";
        var readState = SingleLine(complete ? "✓ 因子已读全" : state == "review" ? "⚠ 因子待校对" : "⚠ 因子未读全",
            12, complete ? PacerPolishTheme.Ok : PacerPolishTheme.Warn);
        readState.Name = "ParentLibraryCompleteness";
        readState.FontWeight = FontWeight.SemiBold;
        var readBadge = Badge(readState, complete ? PacerPolishTheme.OkSoft : PacerPolishTheme.WarnSoft, new Thickness(10, 3));
        var readExplanation = complete ? "已读取本体与两亲代的完整范围。" : "合计只含已确认星数，未知项以问号显示。";
        ToolTip.SetTip(readBadge, readExplanation);
        headline.Children.Add(readBadge);
        var entryId = Value(selected, "entry_id", "");
        if (entryId.Length > 0)
        {
            var routeBar = new WrapPanel { Orientation = Orientation.Horizontal };
            var titleText = EntryTitle(selected);
            if (assignParent != null)
            {
                var toA = new Button { Name = "ParentLibraryAssignParentA", Content = "→ 设为亲代 A（去配种）", Margin = new Thickness(0, 0, 8, 2) };
                var toB = new Button { Name = "ParentLibraryAssignParentB", Content = "→ 设为亲代 B（去配种）", Margin = new Thickness(0, 0, 8, 2) };
                CompactSecondary(toA);
                CompactSecondary(toB);
                toA.Click += (_, _) => assignParent(0, entryId, titleText);
                toB.Click += (_, _) => assignParent(1, entryId, titleText);
                routeBar.Children.Add(toA);
                routeBar.Children.Add(toB);
            }
            var removeBtn = new Button { Name = "ParentLibraryDeleteEntry", Content = "删除此记录", Margin = new Thickness(0, 0, 0, 2) };
            CompactSecondary(removeBtn);
            removeBtn.Click += async (_, _) => await ConfirmAndDeleteEntry(entryId, titleText);
            routeBar.Children.Add(removeBtn);
            header.Children.Add(routeBar);
        }
        var portraitRow=new Grid{ColumnDefinitions=new("*,*,*"),ColumnSpacing=8};
        var portraits=result["portraits"] as JObject;
        var titles=new[]{"本体","亲代 1","亲代 2"};var portraitKeys=new[]{"self","parent_1","parent_2"};
        for(var i=0;i<3;i++){
            var visual=PortraitCard(titles[i],i==0?selected:nodes[i],portraits?[portraitKeys[i]] as JObject,i==0);
            Grid.SetColumn(visual,i);portraitRow.Children.Add(visual);
        }
        header.Children.Add(portraitRow);
        var information=new StackPanel{Spacing=4};information.Children.Add(Text(readExplanation,12));
        information.Children.Add(Text("成品编号："+Value(selected,"entry_id","未记录"),12));
        information.Children.Add(Text(Value(selected,"nickname","")+"  "+Value(selected,"trained_on","育成时间未记录"),13));
        var assessment=result["assessment"] as JObject;
        if(assessment!=null){
            information.Children.Add(Text(Value(assessment,"label","可用程度以已读取的因子为准；未知项不作满足。"),13));
            if(assessment["self"] is JObject self)information.Children.Add(Text("仅看本体："+Value(self,"label","信息不足"),13));
            if(assessment["pedigree"] is JObject pedigree)information.Children.Add(Text("连同亲代："+Value(pedigree,"label","信息不足"),13));
        }
        var duplicates=result["duplicate_candidates"] as JArray;
        if(duplicates?.Count>0){
            header.Children.Add(Text($"有 {duplicates.Count} 条相似记录待核对，未自动合并；可点上方「删除此记录」清理重复项。",12));
            information.Children.Add(Text("相似记录编号："+string.Join("、",duplicates.Select(x=>x is JObject o?Value(o,"entry_id","未记录"):x.ToString())),12));
        }
        var recordInformation=new Expander{Header="记录信息与评估",Content=information};
        details.Children.Add(Card(header));
        var summary = assessment?["summary"] as JObject;
        var overviewRows = ParentLibraryUiLogic.Overview(selected, summary, factorCatalog, scenarioNames);
        details.Children.Add(FactorOverview(overviewRows, summary));
        for (var i = 0; i < nodes.Length; i++)
            details.Children.Add(NodeCard(i == 0 ? "本体因子" : titles[i] + " 因子", i == 0 ? "self" : "parent" + i, nodes[i]));
        details.Children.Add(recordInformation);
    }

    private static Border FactorOverview(JObject[] rows, JObject? summary)
    {
        var cardBody = new StackPanel { Spacing = 8 };
        var heading = new DockPanel();
        var categories = new[] { ("blue", "蓝"), ("red", "红"), ("green", "绿"), ("scenario", "剧本"), ("white", "白") };
        var counts = string.Join(" · ", categories.Select(c => c.Item2 + " " + rows.Count(r => Value(r, "category", "") == c.Item1)));
        var factorCounts = SingleLine(counts, 12, PacerPolishTheme.Sub);
        factorCounts.Name = "ParentLibraryFactorCounts";
        factorCounts.Margin = new Thickness(8, 0, 0, 0);
        DockPanel.SetDock(factorCounts, Dock.Right);
        heading.Children.Add(factorCounts);
        var title = Text("因子合计（本体 + 两亲代）", 16);
        title.FontWeight = FontWeight.SemiBold;
        heading.Children.Add(title);
        cardBody.Children.Add(heading);

        var groups = new StackPanel { Name = "ParentLibraryFactorOverview", Spacing = 5 };
        cardBody.Children.Add(groups);
        var core = new WrapPanel();
        var white = new WrapPanel();
        foreach (var row in rows)
        {
            var group = Value(row, "category", "") == "white" ? white : core;
            group.Children.Add(OverviewPill(row));
        }
        groups.Children.Add(Text("核心因子（蓝 · 红 · 绿 · 剧本）", 12));
        if (core.Children.Count > 0) groups.Children.Add(core);
        else groups.Children.Add(Text("暂无核心因子记录", 12));
        if (white.Children.Count > 0)
        {
            var line = new Border { Height = 1, Margin = new Thickness(0, 1) };
            PacerPolishTheme.Bind(line, Border.BackgroundProperty, PacerPolishTheme.Line);
            groups.Children.Add(line);
            groups.Children.Add(Text($"白因子（技能 · 比赛，共 {white.Children.Count} 项）", 12));
            groups.Children.Add(white);
        }
        if (summary.Obj("pedigree").Arr("duplicate_nodes")?.Count > 0)
            cardBody.Children.Add(Text("重复亲代引用只计一次星数。", 12));
        return Card(cardBody);
    }

    private static Border OverviewPill(JObject row)
    {
        var total = (int?)row["known_total_stars"];
        var own = (int?)row["self_stars"];
        var category = Value(row, "category", "white");
        var (fill, stroke) = category switch
        {
            "blue" => (PacerPolishTheme.AccentSoft, PacerPolishTheme.Accent),
            "red" => (PacerPolishTheme.BadSoft, PacerPolishTheme.Bad),
            "green" => (PacerPolishTheme.OkSoft, PacerPolishTheme.Ok),
            "scenario" => (PacerPolishTheme.WarnSoft, PacerPolishTheme.Warn),
            _ => (PacerPolishTheme.Panel2, PacerPolishTheme.Line)
        };
        var label = Text(Value(row, "name", "未识别因子") + " ", category == "white" ? 12 : 13);
        PacerPolishTheme.Bind(label, TextBlock.ForegroundProperty, PacerPolishTheme.Text);
        label.Inlines!.Add(new Run((total?.ToString() ?? "?") + "★") { FontWeight = FontWeight.Bold });
        if (own != 0)
        {
            var self = new Run("（本体" + (own.HasValue ? own + "★" : "?") + "）") { FontSize = 11 };
            PacerPolishTheme.Bind(self, TextElement.ForegroundProperty, PacerPolishTheme.Sub);
            label.Inlines.Add(self);
        }
        var chip = Badge(label, fill, category == "white" ? new Thickness(7, 2) : new Thickness(9, 3), 6);
        chip.MaxWidth = 300;
        chip.Margin = new Thickness(0, 0, 5, 4);
        chip.BorderThickness = new Thickness(1);
        PacerPolishTheme.Bind(chip, Border.BorderBrushProperty, stroke);
        ToolTip.SetTip(chip, ((bool?)row["contains_unmatched_raw"] == true ? "含待匹配原文：仅按同色同名合计，未改写原记录。\n"
            : (bool?)row["unmatched"] == true ? "未匹配目录，保留原文。\n" : "") +
            (!total.HasValue ? "合计星数待确认。" : (bool?)row["complete"] == true ? "已知范围内的合计星数。" : "仅含已确认的星数，尚有信息待核对。") +
            (!own.HasValue ? "\n本体星数未知，未按0计算。" : ""));
        return chip;
    }

    private Control PortraitCard(string title,JObject? identity,JObject? portrait,bool isSelf)
    {
        var body=new Grid{ColumnDefinitions=new("44,*"),ColumnSpacing=6};
        Control picture=new TextBlock{Text="无头像",FontSize=10,TextWrapping=TextWrapping.Wrap,HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center};
        var encoded=Value(portrait,"png_base64","");
        if(encoded.Length>0)try{
            using var stream=new MemoryStream(Convert.FromBase64String(encoded));var bitmap=new Bitmap(stream);portraitBitmaps.Add(bitmap);
            picture=new Image{Source=bitmap,Width=44,Height=44,Stretch=Stretch.Uniform};
        }catch{picture=Text("图未读",10);}
        var portraitBox=new Border{Width=44,Height=44,CornerRadius=new CornerRadius(6),Child=picture};
        PacerPolishTheme.Bind(portraitBox,Border.BackgroundProperty,PacerPolishTheme.Panel2);
        if(picture is TextBlock placeholder)
        {
            PacerPolishTheme.Bind(placeholder,TextBlock.ForegroundProperty,PacerPolishTheme.Sub);
            portraitBox.BorderThickness=new Thickness(1);
            PacerPolishTheme.Bind(portraitBox,Border.BorderBrushProperty,PacerPolishTheme.Mute);
        }
        ToolTip.SetTip(portraitBox,encoded.Length==0?"未提供头像；不会根据名字猜图。":title+" · 保存的来源截图");body.Children.Add(portraitBox);
        var names=new StackPanel{Spacing=2,VerticalAlignment=VerticalAlignment.Center};var role = SingleLine(title, 11, isSelf ? PacerPolishTheme.Accent : PacerPolishTheme.Sub);
        role.FontWeight = FontWeight.SemiBold;
        names.Children.Add(role);
        var identityText=Text(identity==null?"未读取":EntryTitle(identity),12);identityText.MaxLines=2;identityText.TextTrimming=TextTrimming.CharacterEllipsis;
        ToolTip.SetTip(identityText,identityText.Text);names.Children.Add(identityText);Grid.SetColumn(names,1);body.Children.Add(names);
        var card = new Border
        {
            Child = body, CornerRadius = new CornerRadius(8), BorderThickness = new Thickness(1), Padding = new Thickness(8, 6)
        };
        PacerPolishTheme.Bind(card, Border.BackgroundProperty, PacerPolishTheme.Panel2);
        PacerPolishTheme.Bind(card, Border.BorderBrushProperty, PacerPolishTheme.Line);
        return card;
    }

    private Control NodeCard(string title,string nodeKey,JObject? node)
    {
        var nodeState = ParentLibraryUiLogic.NodeState(node);
        var panel = new StackPanel { Spacing = 4 };
        var expander = new Expander
        {
            Header = title + "  ·  " + (nodeState == "complete" ? "已读全" : nodeState == "review" ? "待校对" : "未读全"),
            Content = panel, IsExpanded = nodeKey == "self" || nodeState != "complete",
            HorizontalAlignment = HorizontalAlignment.Stretch, HorizontalContentAlignment = HorizontalAlignment.Stretch
        };
        var card = Card(expander);
        card.Padding = new Thickness(4);
        if (node == null)
        {
            panel.Children.Add(Text("尚未读取这条因子记录。", 13));
            return card;
        }
        if (nodeKey != "self") panel.Children.Add(Text(EntryTitle(node), 13));
        if(node["scope"] is JArray scope)panel.Children.Add(Text("读取范围："+string.Join("、",scope.Values<string>().Select(Kind)),12));
        if(node["missing"] is JArray missing&&missing.Count>0)panel.Children.Add(Text("缺失信息："+string.Join("、",missing.Select(x=>x.ToString())),12));
        var factors=(node["factors"] as JArray??new()).OfType<JObject>().ToArray();
        if(factors.Length==0)panel.Children.Add(Text("暂无因子记录。",13));
        for(var index=0;index<factors.Length;index++){
            var factor=factors[index];var row=new Grid{ColumnDefinitions=new("*,Auto"),ColumnSpacing=8};var lines=new StackPanel{Spacing=3};
            lines.Children.Add(Text(Kind((string?)factor["kind"])+" · "+Value(factor,"raw_name","名称未识别")+"  "+Stars(factor["stars"]),14));
            var key=Value(factor,"factor_key","");
            if(key.Length==0)lines.Children.Add(Text("名称尚未匹配目录，待校对",12));
            if(factor["sources"] is JArray sources&&sources.Count>0)lines.Children.Add(Text("来源页："+string.Join("、",sources.OfType<JObject>().Select(x=>x["page"]?.ToString()??"未知")),11));
            var edit=new Button{Content="校对",Name=$"ParentFactorEdit_{nodeKey}_{index}"};
            CompactSecondary(edit);
            var captured=index;
            edit.Click+=async(_,_)=>await EditFactor(nodeKey,captured,(JObject)factor.DeepClone());
            row.Children.Add(lines);Grid.SetColumn(edit,1);row.Children.Add(edit);panel.Children.Add(row);
        }
        return card;
    }

    private static string MutationFailure(Exception error)=>error.Message.Contains("账号")?"种马库账号已变化，请刷新后重试。":error.Message.Contains("revision",StringComparison.OrdinalIgnoreCase)||error.Message.Contains("冲突")||error.Message.Contains("已更新")||error.Message.Contains("另一面板")||error.Message.Contains("正在保存")
        ?"另一面板已更新种马库，本次修改未覆盖。请刷新后重新校对或导入。":"保存未完成，请核对内容后重试；原记录未被替换。";

    public async Task<bool> DeleteEntry(string entryId, int expectedRevision)
    {
        if (busy || scanRunning || revision != expectedRevision || libraryAccountId == null) return false;
        var generation = accountGeneration;
        Lock(true);
        try
        {
            var result = await RequestBound(new JObject
            {
                ["action"] = "parent_library_delete",
                ["entry_id"] = entryId,
                ["expected_revision"] = expectedRevision,
            }, generation);
            if (generation != accountGeneration) return false;
            revision = (int?)result.Obj("library").Val("revision") ?? revision;
            selected = null;
            status.Text = "已删除该种马记录。";
            return true;
        }
        catch (Exception error)
        {
            if (generation == accountGeneration) status.Text = MutationFailure(error);
            return false;
        }
        finally
        {
            if (generation == accountGeneration) Lock(false);
        }
    }

    private async Task ConfirmAndDeleteEntry(string entryId, string titleText)
    {
        if (busy || scanRunning || !revision.HasValue || TopLevel.GetTopLevel(this) is not Window owner) return;
        var expectedRevision = revision.Value;
        var confirmed = await SharedSkillWorkspace.Confirm(
            owner,
            "确认删除这条种马记录？",
            $"「{titleText}」\n仅从本地种马库移除该条记录，不会影响游戏内数据。",
            "确认删除");
        if (!confirmed) return;
        if (await DeleteEntry(entryId, expectedRevision))
            await Refresh();
    }

    public async Task<bool> CorrectFactor(string entryId,string node,int index,JObject changes,int expectedRevision,string note="")
    {
        if(busy||scanRunning||revision!=expectedRevision||libraryAccountId==null)return false;
        var generation=accountGeneration;
        Lock(true);
        try {
            var result=await RequestBound(new JObject{["action"]="parent_library_correct",["entry_id"]=entryId,["node"]=node,
                ["factor_index"]=index,["changes"]=changes.DeepClone(),["note"]=note,["expected_revision"]=expectedRevision},generation);
            if(generation!=accountGeneration)return false;
            revision=(int?)result.Obj("library").Val("revision")??revision;
            status.Text="校对已保存，原始来源保留；单项修正不会把未读完整的页面标成完整。";
            return true;
        }catch(Exception error){if(generation==accountGeneration)status.Text=MutationFailure(error);return false;}
        finally{if(generation==accountGeneration)Lock(false);}
    }

    private async Task EditFactor(string node,int index,JObject factor)
    {
        if(busy||scanRunning||selected==null||!revision.HasValue||TopLevel.GetTopLevel(this) is not Window owner)return;
        var generation=accountGeneration;var selection=selectionGeneration;var account=libraryAccountId;
        var entryId=Value(selected,"entry_id","");var expectedRevision=revision.Value;
        bool StillEditing()=>generation==accountGeneration&&selection==selectionGeneration&&account==libraryAccountId&&
            expectedRevision==revision&&Value(selected,"entry_id","")==entryId;
        JObject[] catalog=[];
        try{var result=await request(new JObject{["action"]="parent_library_catalog"});catalog=(result["factors"] as JArray??new()).OfType<JObject>().ToArray();}catch{/* Manual raw-name/star corrections remain available. */}
        if(!StillEditing())return;
        var window=new Window{Title="校对因子 · "+EntryTitle(selected),Width=530,Height=650,MinWidth=400,MinHeight=450,WindowStartupLocation=WindowStartupLocation.CenterOwner};
        PacerPolishTheme.Install(window);PacerPolishTheme.Bind(window,Window.BackgroundProperty,PacerPolishTheme.Bg);
        var kind=new ComboBox{ItemsSource=new[]{"蓝因子","红因子","白因子","绿因子"},SelectedIndex=Array.IndexOf(new[]{"blue","red","white","green"},(string?)factor["kind"])};
        var name=new TextBox{Name="ParentFactorRawName",Text=Value(factor,"raw_name",""),Watermark="填写游戏中实际显示的名称"};
        var stars=new ComboBox{Name="ParentFactorStars",ItemsSource=new[]{"未识别","1 星","2 星","3 星"},SelectedIndex=(int?)factor["stars"]??0};
        var catalogSearch=new TextBox{Watermark="搜索目录中的因子名称"};
        var matched=new ComboBox{Name="ParentFactorCatalog",HorizontalAlignment=HorizontalAlignment.Stretch};
        var originalKey=Value(factor,"factor_key","");
        void FilterCatalog(string? keep=null){
            var selectedKey=keep??(matched.SelectedItem as CatalogChoice)?.Key;
            var selectedKind=kind.SelectedIndex is >=0 and <=3?new[]{"blue","red","white","green"}[kind.SelectedIndex]:"";
            var query=catalogSearch.Text??"";
            var choices=catalog.Where(x=>(string?)x["kind"]==selectedKind&&Value(x,"name","").Contains(query,StringComparison.OrdinalIgnoreCase))
                .Select(x=>new CatalogChoice((string?)x["factor_key"],selectedKind,Value(x,"name","未命名目录项"))).ToList();
            if(!string.IsNullOrEmpty(selectedKey)&&selectedKey.StartsWith(selectedKind+":",StringComparison.Ordinal)&&choices.All(x=>x.Key!=selectedKey))
                choices.Insert(0,new CatalogChoice(selectedKey,selectedKind,"保留当前匹配："+selectedKey));
            choices.Insert(0,new CatalogChoice(null,"","尚未匹配目录（保持未知）"));
            matched.ItemsSource=choices;matched.SelectedItem=choices.FirstOrDefault(x=>x.Key==selectedKey)??choices[0];
        }
        FilterCatalog(originalKey);catalogSearch.TextChanged+=(_,_)=>FilterCatalog();kind.SelectionChanged+=(_,_)=>FilterCatalog();
        var note=new TextBox{Watermark="校对说明（可选）"};
        var body=new StackPanel{Margin=new Thickness(22),Spacing=10};
        body.Children.Add(Text("只修正这匹成品的这一条因子，来源及原读数会保留。",13));
        foreach(var pair in new (string,Control)[]{("颜色",kind),("游戏中显示的名称",name),("星级",stars),("校对说明",note)}){
            body.Children.Add(Text(pair.Item1,12));body.Children.Add(pair.Item2);
        }
        body.Children.Add(Text("匹配因子目录（不确定时保持未知）",12));body.Children.Add(catalogSearch);body.Children.Add(matched);
        if(catalog.Length==0)body.Children.Add(Text("当前没有可用目录，仍可修正名称与星级；原有匹配保留，未知项不会自动猜测。",12));
        var message=Text("",12);body.Children.Add(message);
        var buttons=new StackPanel{Orientation=Orientation.Horizontal,Spacing=8};var save=new Button{Name="ParentFactorSave",Content="保存校对"};var cancel=new Button{Name="ParentFactorCancel",Content="取消"};PacerPolishTheme.Primary(save);PacerPolishTheme.Secondary(cancel);
        buttons.Children.Add(save);buttons.Children.Add(cancel);body.Children.Add(buttons);window.Content=new ScrollViewer{Content=body};
        cancel.Click+=(_,_)=>window.Close(false);
        save.Click+=async(_,_)=>{
            if(kind.SelectedIndex is <0 or >3||stars.SelectedIndex is <0 or >3||string.IsNullOrWhiteSpace(name.Text)){message.Text="请填写实际名称并选择颜色；星级不清楚可保持未识别。";return;}
            save.IsEnabled=false;
            var changes=new JObject{["kind"]=new[]{"blue","red","white","green"}[kind.SelectedIndex],["raw_name"]=name.Text!.Trim(),
                ["stars"]=stars.SelectedIndex==0?null:stars.SelectedIndex,["factor_key"]=(matched.SelectedItem as CatalogChoice)?.Key};
            if(!StillEditing()){message.Text="账号或种马库已变化，请关闭窗口并重新读取。";return;}
            if(await CorrectFactor(entryId,node,index,changes,expectedRevision,note.Text??""))window.Close(true);
            else{message.Text=status.Text;save.IsEnabled=true;}
        };
        if(await window.ShowDialog<bool>(owner)&&generation==accountGeneration&&account==libraryAccountId)
        {
            var savedStatus = status.Text;
            await Refresh();
            if (generation==accountGeneration && status.Text == "已读取本地种马库。") status.Text = savedStatus;
        }
    }
}
