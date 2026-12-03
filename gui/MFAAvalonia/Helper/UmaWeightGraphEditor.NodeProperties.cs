using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Layout;
using Avalonia.LogicalTree;
using Avalonia.Media;
using Avalonia.Styling;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWeightGraphEditor
{
    private void BuildProperties()
    {
        properties.Children.Clear(); readProperties = null; draftDirty = false; editingNode = surface.SelectedNode;
        var node = Node(editingNode);
        if (node == null)
        {
            var edge = Edges().FirstOrDefault(e => (string?)e["id"] == surface.SelectedEdge);
            properties.Children.Add(Note(edge == null ? "选中节点后编辑属性；选中连线后可断开。" : $"{Node((string?)edge["from"])?["label"]} · {PortLabel((string)edge["from"]!, (string)edge["port"]!, true)}\n↓\n{Node((string?)edge["to"])?["label"]} · {PortLabel((string)edge["to"]!, (string)edge["input"]!, false)}")); return;
        }
        var type = (string)node["type"]!; var data = node["data"] as JObject ?? new JObject();
        var heading = new TextBlock { Text = TypeLabel(type), FontSize = 16, FontWeight = FontWeight.SemiBold }; heading.Foreground = UmaWeightTheme.Category(heading, type); properties.Children.Add(heading);
        var label = new TextBox { Name = "WeightGraphNodeLabel", Text = (string?)node["label"] }; properties.Children.Add(Labeled("节点名称", label));
        var readers = new List<Action<JObject>>();
        if (type is "stage" or "rule")
        {
            var active = new CheckBox { Name = "WeightGraphNodeEnabled", Content = "启用这个" + TypeLabel(type), IsChecked = (bool?)data["enabled"] ?? true }; properties.Children.Add(active); readers.Add(d => d["enabled"] = active.IsChecked == true);
        }
        if (type == "stage") BuildStageProperties(data, readers);
        if (type == "condition") BuildConditionProperties(data, readers);
        if (type == "priority") BuildPriorityProperties(data, readers);
        if (type == "weights") BuildWeightProperties(data, readers);
        if (UmaWeightGraphModel.WeightGroups.FirstOrDefault(g => g.Key == type) is WeightGroup group) BuildGroupProperties(group, data, readers);
        if (type == "attributes") BuildAttributeProperties(data, readers);
        if (type == "adaptation") BuildAdaptationProperties(data, readers);
        if (type == "rule") properties.Children.Add(Note("“安排顺序”接入前一安排；条件、行动、训练类型倍率、属性收益和可选适应性安排可分别接入。未接项目沿当前策略。"));
        if (type == "start") properties.Children.Add(Note("每个回合重新从这个入口开始。“下一阶段”接入首个育成阶段；每回合都会重新检查。"));
        readProperties = target => { target["label"] = label.Text?.Trim() ?? ""; var value = target["data"] is JObject existing ? (JObject)existing.DeepClone() : new JObject(); foreach (var reader in readers) reader(value); target["data"] = value; };
        properties.Children.Add(Button("WeightGraphApplyProperties", "应用节点属性", () => { if (Prepare()) { RefreshPorts(); surface.InvalidateVisual(); Changed?.Invoke(); status.Text = "节点属性已应用，连线保留。"; } }, primary: true));
        foreach (var control in properties.GetLogicalDescendants().OfType<Control>().Where(c => c is TextBox or ComboBox or CheckBox or NumericUpDown)) control.PropertyChanged += (_, e) => { if (e.Property.Name is "Text" or "SelectedIndex" or "IsChecked" or "Value") MarkDraftDirty(); };
    }
    private void BuildStageProperties(JObject data, List<Action<JObject>> readers)
    {
        var sourceRule = (string?)Edges().FirstOrDefault(e => (string?)e["from"] == editingNode && (string?)e["port"] == "rules")?["to"];
        if (sourceRule != null) properties.Children.Add(Note("本阶段的权重安排：点击一段，集中查看它的六组积木。"));
        var seenRules = new HashSet<string>();
        while (sourceRule != null && seenRules.Add(sourceRule))
        {
            var rule = Node(sourceRule); var weightsId = (string?)Edges().FirstOrDefault(e => (string?)e["to"] == sourceRule && (string?)e["input"] == "weights")?["from"];
            if (weightsId != null)
            {
                var target = weightsId;
                properties.Children.Add(Button("WeightGraphEditSegment_" + sourceRule, "编辑：" + (string?)rule?["label"], () => FocusWeights(target)));
            }
            sourceRule = (string?)Edges().FirstOrDefault(e => (string?)e["from"] == sourceRule && (string?)e["port"] == "next")?["to"];
        }
        var window = data["window"] as JObject ?? new JObject();
        var phase = Choice("WeightGraphStagePhase", new[] { "整个育成", "出道前", "日期区间", "第一年（含出道前）", "第二年", "第三年" }, (string?)window["phase"] switch { "pre_debut" => 1, "dated" => 2, "year" => 2 + ((int?)window["year"] ?? 1), _ => 0 }); properties.Children.Add(Labeled("生效阶段", phase));
        var from = new DateFields("WeightGraphFrom", window["from"]); var to = new DateFields("WeightGraphTo", window["to"]);
        var dates = new StackPanel { Spacing = 10 }; dates.Children.Add(Labeled("起始（包含）", from.Root)); dates.Children.Add(Labeled("结束（包含）", to.Root));
        void RefreshDates() { dates.IsVisible = phase.SelectedIndex >= 2; var year = phase.SelectedIndex >= 3 ? phase.SelectedIndex - 2 : (int?)null; from.SetYear(year); to.SetYear(year); }
        RefreshDates(); phase.SelectionChanged += (_, _) => RefreshDates(); properties.Children.Add(dates);
        properties.Children.Add(Note("全年不限定两端；第一年没有起始日期下界时包含出道前。第二、三年7—9月为远征。"));
        readers.Add(d => { var value = new JObject { ["phase"] = phase.SelectedIndex switch { 1 => "pre_debut", 2 => "dated", >= 3 => "year", _ => "all" }, ["from"] = phase.SelectedIndex >= 2 ? from.Read() : null, ["to"] = phase.SelectedIndex >= 2 ? to.Read() : null }; if (phase.SelectedIndex >= 3) value["year"] = phase.SelectedIndex - 2; d["window"] = value; });
        var cutYear = Numeric("WeightGraphSplitYear", (int?)window["year"] ?? (int?)(window["from"] as JObject)?["year"] ?? 2, 1, 3);
        var middleMonth = (((int?)(window["from"] as JObject)?["month"] ?? 1) + ((int?)(window["to"] as JObject)?["month"] ?? 12) + 1) / 2;
        var cutMonth = Numeric("WeightGraphSplitMonth", middleMonth, 1, 12); var cutHalf = Choice("WeightGraphSplitHalf", new[] { "前半开始", "后半开始" }, 0);
        var cut = new Grid { ColumnDefinitions = new("52,52,*"), ColumnSpacing = 5 }; cut.Children.Add(cutYear); Grid.SetColumn(cutMonth, 1); cut.Children.Add(cutMonth); Grid.SetColumn(cutHalf, 2); cut.Children.Add(cutHalf);
        var splitPanel = new StackPanel { Spacing = 7 }; splitPanel.Children.Add(Note("从这个日期开始拆成新时间段。两段各有独立的安排副本，可分别改权重。")); splitPanel.Children.Add(cut);
        splitPanel.Children.Add(Button("WeightGraphSplitStage", "在此日期切分时间段", () => { if (!Prepare() || editingNode == null) return; try { var sourceId = editingNode; var result = UmaWeightGraphModel.SplitStage(graph, sourceId, (int)(cutYear.Value ?? 2), (int)(cutMonth.Value ?? 7), cutHalf.SelectedIndex == 1 ? "second" : "first"); var rightId = (string)result["edges"]!.OfType<JObject>().First(e => (string?)e["from"] == sourceId && (string?)e["port"] == "next")["to"]!; if (ApplyGraph(result, "已切分成相邻时间段；当前定位新段，可独立调整。")) FocusStage(rightId); } catch(Exception error) { status.Text = error.Message; } }));
        properties.Children.Add(new Expander { Name = "WeightGraphSplitSection", Header = "继续切分这个时间段", Content = splitPanel, IsExpanded = false, HorizontalContentAlignment = HorizontalAlignment.Stretch });
    }
    private void BuildConditionProperties(JObject data, List<Action<JObject>> readers)
    {
        var when = data["when"] as JObject ?? new JObject(); var mode = Choice("WeightGraphConditionMode", new[] { "全部满足（并且）", "任一满足（或者）" }, when["any"] is JArray ? 1 : 0); properties.Children.Add(mode);
        var rows = new StackPanel { Spacing = 10 }; var entries = new List<ConditionFields>();
        void Add(JObject value) { var entry = new ConditionFields(value); entries.Add(entry); rows.Children.Add(entry.Root); entry.Remove.Click += (_, _) => { rows.Children.Remove(entry.Root); entries.Remove(entry); MarkDraftDirty(); }; foreach (var c in entry.Root.GetLogicalDescendants().OfType<Control>().Where(c => c is TextBox or ComboBox)) c.PropertyChanged += (_, e) => { if (e.Property.Name is "Text" or "SelectedIndex") MarkDraftDirty(); }; }
        foreach (var value in when[mode.SelectedIndex == 1 ? "any" : "all"]?.OfType<JObject>() ?? Enumerable.Empty<JObject>()) Add(value);
        properties.Children.Add(rows); properties.Children.Add(Button("WeightGraphAddCondition", "＋条件", () => { Add(new JObject { ["field"] = "vitality", ["op"] = "lt", ["value"] = 40 }); MarkDraftDirty(); }));
        properties.Children.Add(Note("空条件表示总是；所需数值未知时跳过这条安排，继续找下一条。"));
        readers.Add(d => d["when"] = new JObject { [mode.SelectedIndex == 1 ? "any" : "all"] = new JArray(entries.Select(e => e.Read())) });
    }
    private void BuildPriorityProperties(JObject data, List<Action<JObject>> readers)
    {
        var order = data["preferred_actions"]?.Values<string>().Cast<string>().ToList() ?? new List<string>();
        foreach (var action in ActionKeys) if (!order.Contains(action)) order.Add(action);
        var selected = new HashSet<string>(data["preferred_actions"]?.Values<string>().Cast<string>() ?? Enumerable.Empty<string>());
        var items = new StackPanel { Spacing = 6 };
        void Render()
        {
            items.Children.Clear(); foreach (var action in order.ToArray())
            {
                var row = new Grid { ColumnDefinitions = new("*,Auto,Auto"), ColumnSpacing = 4 }; var use = new CheckBox { Content = ActionLabels[Array.IndexOf(ActionKeys, action)], IsChecked = selected.Contains(action) };
                use.IsCheckedChanged += (_, _) => { if (use.IsChecked == true) selected.Add(action); else selected.Remove(action); MarkDraftDirty(); }; row.Children.Add(use);
                var up = Button("WeightGraphPriorityUp_" + action, "↑", () => { var index = order.IndexOf(action); if (index > 0) { order.RemoveAt(index); order.Insert(index - 1, action); MarkDraftDirty(); Render(); } });
                var down = Button("WeightGraphPriorityDown_" + action, "↓", () => { var index = order.IndexOf(action); if (index < order.Count - 1) { order.RemoveAt(index); order.Insert(index + 1, action); MarkDraftDirty(); Render(); } }); Grid.SetColumn(up, 1); Grid.SetColumn(down, 2); row.Children.Add(up); row.Children.Add(down); items.Children.Add(row);
            }
        }
        Render(); properties.Children.Add(items); properties.Children.Add(Note("勾选类别按从上到下比较；同类按分数选。未列类别并列放在后面，原不可执行动作不会被解禁。"));
        readers.Add(d => d["preferred_actions"] = new JArray(order.Where(selected.Contains)));
    }
    private void BuildWeightProperties(JObject data, List<Action<JObject>> readers)
    {
        var baseEdge = Edges().FirstOrDefault(e => (string?)e["to"] == editingNode && (string?)e["input"] == "base");
        var baseId = (string?)baseEdge?["from"];
        var inherited = baseId == null ? new JObject() : UmaWeightGraphModel.ResolveWeights(graph, baseId);
        properties.Children.Add(Note(baseId == null ? "基础来源：原策略与基础取舍。×1沿用各阶段原评分，并不表示各项同权。" : $"基础来源：{Node(baseId)?["label"]}（共用）。未覆盖项随这份基础一起变化。"));
        if (baseId != null) properties.Children.Add(Button("WeightGraphInspectBase", "查看这份共用基础", () => FocusWeights(baseId)));
        var groups = new WrapPanel { Orientation = Orientation.Horizontal };
        foreach (var group in UmaWeightGraphModel.WeightGroups)
        {
            var captured = group;
            groups.Children.Add(Button("WeightGraphOpen_" + group.Key, group.Label, () => OpenWeightGroup(captured)));
        }
        properties.Children.Add(groups);
        properties.Children.Add(Note("点上面的分组直接编辑；缺少积木时会添加并连好。本段分组优先于此节点保留的旧分项。"));
        var training = new Dictionary<string, FactorField>();
        foreach (var pair in StatKeys.Select((key, index) => (key, index)))
        {
            var field = new FactorField("WeightGraphMultiplier_" + pair.key, data.Obj("training_multipliers").Val(pair.key), (decimal?)inherited.Obj("training_multipliers").Val(pair.key) ?? 1, "训练类别最终分倍率"); training[pair.key] = field;
            properties.Children.Add(Labeled(StatLabels[pair.index] + "训练", field.Root));
        }
        properties.Children.Add(Note("训练类别倍率在分项评分之后计算，会同时缩放收益与扣分。×0将分数置零，仍可能被优先行动规则选中。"));
        var components = new Dictionary<string, FactorField>(); var componentPanel = new StackPanel { Spacing = 8 };
        foreach (var component in schema?["components"]?.OfType<JObject>() ?? Enumerable.Empty<JObject>())
        {
            var key = (string?)component["key"]; if (key == null) continue; var reference = ReferenceFor(key); var value = new FactorField("WeightGraphComponent_" + key, data.Obj("component_factors").Val(key), (decimal?)inherited.Obj("component_factors").Val(key) ?? 1, (string?)component["description"] ?? "", reference.Text, reference.Coefficient); components[key] = value; componentPanel.Children.Add(Labeled((string?)component["label"] ?? key, value.Root));
        }
        properties.Children.Add(new Expander { Header = "高级：本节点保留的直接分项", Content = componentPanel, IsExpanded = false, HorizontalContentAlignment = HorizontalAlignment.Stretch });
        readers.Add(d =>
        {
            var multipliers = new JObject();
            foreach (var pair in training)
            {
                if (pair.Value.Read() is JToken factor) multipliers[pair.Key] = factor;
            }
            d["training_multipliers"] = multipliers;
            var factors = d["component_factors"] is JObject existing ? (JObject)existing.DeepClone() : new JObject();
            foreach (var pair in components)
            {
                if (pair.Value.Read() is JToken factor) factors[pair.Key] = factor; else factors.Remove(pair.Key);
            }
            d["component_factors"] = factors;
        });
    }
    private void MarkDraftDirty() { draftDirty = true; DraftChanged?.Invoke(); }
    private void OpenWeightGroup(WeightGroup group)
    {
        if (!Prepare() || editingNode == null) return;
        var owner = editingNode; groupOwner = owner; var linked = Edges().FirstOrDefault(e => (string?)e["to"] == owner && (string?)e["input"] == group.Key);
        if (linked != null) { surface.PinNode((string)linked["from"]!); RefreshPorts(); Select((string?)linked["from"], null); surface.FrameNodes(new[] { owner, (string)linked["from"]! }); return; }
        var candidate = (JObject)graph.DeepClone(); var parent = Node(owner)!;
        var created = UmaWeightGraphModel.NewNode(group.Key, (double)parent["x"]! - 320, (double)parent["y"]!);
        ((JArray)candidate["nodes"]!).Add(created); ((JArray)candidate["edges"]!).Add(UmaWeightGraphModel.NewEdge((string)created["id"]!, "value", owner, group.Key));
        if (ApplyGraph(candidate, "已添加并连接分组，基准数值已展示。")) { surface.PinNode((string)created["id"]!); RefreshPorts(); Select((string?)created["id"], null); surface.FrameNodes(new[] { owner, (string)created["id"]! }); }
    }
    private void BuildGroupProperties(WeightGroup group, JObject data, List<Action<JObject>> readers)
    {
        var owners = Edges().Where(e => (string?)e["from"] == editingNode && (string?)e["input"] == group.Key).Select(e => Node((string)e["to"]!)).Where(n => n != null).Cast<JObject>().ToArray();
        var inherited = new JObject();
        if (owners.Length > 0)
        {
            var owner = owners.FirstOrDefault(n => (string?)n["id"] == groupOwner) ?? owners[0]; var ownerId = (string)owner["id"]!;
            if (owners.Length > 1)
            {
                var context = Choice("WeightGraphGroupOwner", owners.Select(n => (string?)n["label"] ?? (string)n["id"]!).ToArray(), Array.IndexOf(owners, owner));
                context.SelectionChanged += (_, _) => { if (!Prepare() || context.SelectedIndex < 0) return; groupOwner = (string)owners[context.SelectedIndex]["id"]!; BuildProperties(); };
                properties.Children.Add(Labeled("该积木为多处共用；选择继承值参考来源", context));
            }
            var baseId = (string?)Edges().FirstOrDefault(e => (string?)e["to"] == ownerId && (string?)e["input"] == "base")?["from"];
            if (baseId != null) inherited = (JObject?)UmaWeightGraphModel.ResolveWeights(graph, baseId)["component_factors"] ?? new JObject();
            foreach (var property in owner.Obj("data").Obj("component_factors")?.Properties() ?? Enumerable.Empty<JProperty>()) inherited[property.Name] = property.Value.DeepClone();
            properties.Children.Add(Note("连接到：" + string.Join("、", owners.Select(n => (string?)n["label"])) + (owners.Length > 1 ? $"。修改影响全部连接；当前参考 {owner["label"]}。" : "。可直接改数值，重置恢复共用值。")));
            properties.Children.Add(Button("WeightGraphReturnWeights", "收起分组，返回汇总", () => FocusWeights(ownerId)));
        }
        else properties.Children.Add(Note("这块尚未连接，作为草稿保留；接入权重汇总的同名端口后参与评分。"));
        properties.Children.Add(Note("下面直接列出原策略的系数或公式。调整倍率可直接填写；负分项×2会扣得更多，原贡献为0时倍率无法激活它。"));
        var fields = new Dictionary<string, FactorField>();
        foreach (var key in group.Components)
        {
            var definition = schema?["components"]?.OfType<JObject>().FirstOrDefault(c => (string?)c["key"] == key);
            var reference = ReferenceFor(key);
            var field = new FactorField("WeightGraphComponent_" + key, data.Obj("component_factors").Val(key), (decimal?)inherited[key] ?? 1, (string?)definition?["description"] ?? "随当前阶段和候选动作计算；在示例得分中查看实际贡献。", reference.Text, reference.Coefficient);
            fields[key] = field; properties.Children.Add(Labeled((string?)definition?["label"] ?? key, field.Root));
        }
        readers.Add(d => { var factors = new JObject(); foreach (var pair in fields) if (pair.Value.Read() is JToken factor) factors[pair.Key] = factor; d["component_factors"] = factors; });
    }
    private (string Text, decimal? Coefficient) ReferenceFor(string key)
    {
        var reference = schema?["components"]?.OfType<JObject>().FirstOrDefault(c => (string?)c["key"] == key)?["reference"] as JObject;
        if (reference == null) return ("原策略参考信息尚未加载；倍率基准为1。", null);
        var phase = PhaseKeys[Math.Clamp(referencePhase.SelectedIndex, 0, PhaseKeys.Length - 1)];
        var coefficient = (decimal?)reference.Obj("phase_values").Val(phase);
        var text = coefficient.HasValue ? $"原策略基准：{coefficient:0.###} {reference["unit"]}（{referencePhase.SelectedItem}）\n" : "原策略公式：";
        text += (string?)reference["summary"] ?? "随状态计算。";
        var parameters = reference["parameters"]?.OfType<JObject>().Select(p => $"{p["label"]} {p["value"]}{p["unit"]}").ToArray() ?? Array.Empty<string>();
        if (parameters.Length > 0) text += "\n参数：" + string.Join("；", parameters);
        return (text, coefficient);
    }
    private sealed class FactorField
    {
        public StackPanel Root { get; } = new() { Spacing = 5 };
        private readonly ComboBox mode;
        private readonly NumericUpDown number;
        private readonly JToken? original;
        public FactorField(string name, JToken? value, decimal inherited, string explanation, string? reference = null, decimal? coefficient = null)
        {
            original = value?.DeepClone();
            mode = Choice(name + "Mode", new[] { "沿用基础", "本段覆盖" }, value == null ? 0 : 1);
            number = Numeric(name, (decimal?)value ?? inherited, 0, 10, .1m);
            var result = Note(""); var updating = false;
            void Refresh() { var factor = mode.SelectedIndex == 1 ? number.Value ?? 1 : inherited; result.Text = $"共用倍率 {inherited:0.###} · 当前倍率 {factor:0.###}" + (mode.SelectedIndex == 1 ? "（已修改）" : "（未修改）") + (coefficient.HasValue ? $"\n原系数 {coefficient:0.###} × {factor:0.###} = {coefficient * factor:0.###}（基础取舍及训练总倍率前）" : ""); }
            mode.IsVisible = false; mode.SelectionChanged += (_, _) => Refresh();
            number.ValueChanged += (_, _) => { if (!updating) mode.SelectedIndex = 1; Refresh(); };
            var reset = Button(name + "Reset", "重置", () => { updating = true; mode.SelectedIndex = 0; number.Value = inherited; updating = false; Refresh(); });
            ToolTip.SetTip(reset, "恢复共用倍率，不再添加本段覆盖。");
            var row = new Grid { ColumnDefinitions = new("*,90,Auto"), ColumnSpacing = 5 }; row.Children.Add(Note("调整倍率")); Grid.SetColumn(number, 1); row.Children.Add(number); Grid.SetColumn(reset, 2); row.Children.Add(reset);
            if (reference != null) Root.Children.Add(ReferenceCard(reference));
            Root.Children.Add(mode); Root.Children.Add(row); Root.Children.Add(result); Root.Children.Add(Note(explanation)); Refresh();
        }
        public JToken? Read() => mode.SelectedIndex != 1 ? null : original != null && number.Value == (decimal?)original ? original.DeepClone() : new JValue(number.Value ?? 1);
    }
    private void BuildAttributeProperties(JObject data, List<Action<JObject>> readers)
    {
        properties.Children.Add(ReferenceCard("原策略基准：速度1、耐力1、力量1、毅力1、智力1。\n" + (schema.Obj("attribute_defaults").Str("summary") ?? "达标后折扣随当前策略；留空继续使用实际设置。")));
        var values = new Dictionary<string, TextBox>();
        foreach (var pair in StatKeys.Select((key, index) => (key, index)))
        {
            var box = new TextBox { Name = "WeightGraphAttribute_" + pair.key, Text = data.Obj("attribute_weights").Val(pair.key)?.ToString(Newtonsoft.Json.Formatting.None) ?? "", Watermark = "沿当前策略" }; values[pair.key] = box;
            properties.Children.Add(Labeled(StatLabels[pair.index] + "收益权重", box));
        }
        var credit = new TextBox { Name = "WeightGraphAfterTargetCredit", Text = data["after_target_credit"]?.ToString(Newtonsoft.Json.Formatting.None) ?? "", Watermark = "沿当前策略" }; properties.Children.Add(Labeled("达标后收益保留比例（可选）", credit));
        properties.Children.Add(Note("任意训练、SS等行动获得这项属性时，都会使用该属性权重。留空沿当前策略；与“训练类型倍率”分别计算。属性目标仍是偏好，不是硬上限。"));
        readers.Add(d => { var weights = new JObject(); foreach (var pair in values) if (!string.IsNullOrWhiteSpace(pair.Value.Text)) weights[pair.Key] = PositiveNumber(pair.Value.Text!, 10, "属性收益权重"); d["attribute_weights"] = weights; if (string.IsNullOrWhiteSpace(credit.Text)) d.Remove("after_target_credit"); else d["after_target_credit"] = PositiveNumber(credit.Text!, 1, "达标后收益保留比例"); });
    }
    private static JToken PositiveNumber(string text, double maximum, string label)
    {
        if (!double.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out var value) || !double.IsFinite(value) || value <= 0 || value > maximum) throw new InvalidOperationException($"{label}请输入大于0、不超过{maximum}的有效数值。");
        var token = JToken.Parse(text); if (token.Type is not (JTokenType.Integer or JTokenType.Float)) throw new InvalidOperationException(label + "请输入有效数字。"); return token;
    }
    private void BuildAdaptationProperties(JObject data, List<Action<JObject>> readers)
    {
        var mode = Choice("WeightGraphAdaptationMode", new[] { "按当前策略自动购买", "优先指定升级", "暂缓可选成长升级" }, (string?)data["mode"] switch { "prefer" => 1, "defer" => 2, _ => 0 }); properties.Children.Add(Labeled("可选适应性购买", mode));
        var reserve = new TextBox { Name = "WeightGraphAdaptationReserve", Text = data["reserve_points"]?.ToString(Newtonsoft.Json.Formatting.None) ?? "0" }; properties.Children.Add(Labeled("购买后至少保留适应性Pt", reserve));
        var order = data["priorities"]?.Values<string>().Cast<string>().ToList() ?? new List<string>(); foreach (var phase in AdaptationKeys) if (!order.Contains(phase)) order.Add(phase);
        var selected = new HashSet<string>(data["priorities"]?.Values<string>().Cast<string>() ?? Enumerable.Empty<string>()); var items = new StackPanel { Spacing = 6 };
        void Render()
        {
            items.Children.Clear(); foreach (var phase in order.ToArray())
            {
                var row = new Grid { ColumnDefinitions = new("*,Auto,Auto"), ColumnSpacing = 3 }; var use = new CheckBox { Name = "WeightGraphAdaptation_" + phase, Content = AdaptationLabels[Array.IndexOf(AdaptationKeys, phase)], IsChecked = selected.Contains(phase) };
                use.IsCheckedChanged += (_, _) => { if (use.IsChecked == true) selected.Add(phase); else selected.Remove(phase); MarkDraftDirty(); }; row.Children.Add(use);
                var up = Button("WeightGraphAdaptationUp_" + phase, "↑", () => { var index = order.IndexOf(phase); if (index > 0) { order.RemoveAt(index); order.Insert(index - 1, phase); MarkDraftDirty(); Render(); } }); var down = Button("WeightGraphAdaptationDown_" + phase, "↓", () => { var index = order.IndexOf(phase); if (index < order.Count - 1) { order.RemoveAt(index); order.Insert(index + 1, phase); MarkDraftDirty(); Render(); } }); Grid.SetColumn(up, 1); row.Children.Add(up); Grid.SetColumn(down, 2); row.Children.Add(down); items.Children.Add(row);
            }
        }
        Render(); properties.Children.Add(items); properties.Children.Add(Note("勾选的项目从上到下优先考虑，采用已有3级升级方案。只影响当前已解锁、可支付的可选成长购买；必要参赛准备继续按原流程。第一年或尚未开放时暂不适用。"));
        readers.Add(d => { JToken amount; try { amount = JToken.Parse(reserve.Text ?? "0"); } catch { throw new InvalidOperationException("保留适应性Pt请输入非负整数。"); } if (amount.Type != JTokenType.Integer || (double)amount < 0) throw new InvalidOperationException("保留适应性Pt请输入非负整数。"); d["mode"] = mode.SelectedIndex switch { 1 => "prefer", 2 => "defer", _ => "auto" }; d["priorities"] = new JArray(order.Where(selected.Contains)); d["reserve_points"] = amount; });
    }

    private static readonly string[] StatKeys = { "speed", "stamina", "power", "guts", "wisdom" };
    private static readonly string[] StatLabels = { "速度", "耐力", "力量", "毅力", "智力" };
    private static readonly string[] ActionKeys = { "train", "ss", "rest", "outing" };
    private static readonly string[] ActionLabels = { "训练", "SS 对抗", "休息", "外出" };
    private static readonly string[] ConditionKeys = { "vitality", "speed", "stamina", "power", "guts", "wisdom", "skill_pt", "calendar_year", "calendar_month", "calendar_turn", "remaining_turns" };
    private static readonly string[] ConditionLabels = { "体力", "速度", "耐力", "力量", "毅力", "智力", "技能 Pt", "游戏年份（1／2／3）", "游戏月份", "日历回合（日期换算）", "距当前目标剩余回合" };
    private static readonly string[] AdaptationKeys = { "guts_expedition", "stamina_expedition", "power_expedition", "speed_expedition", "french_three", "expedition_skill_pt", "courage_three", "willpower_three" };
    private static readonly string[] AdaptationLabels = { "海外草地 · 毅力", "隆尚适应性 · 耐力", "生活节奏 · 力量", "营养管理 · 速度", "法语能力 · 智力", "海外远征 · 技能Pt", "胆魄", "意志力" };
    private static readonly string[] OpKeys = { "lt", "lte", "eq", "gte", "gt" };
    private static readonly string[] OpLabels = { "低于", "不高于", "等于", "不低于", "高于" };
    public static string TypeLabel(string type) => type switch { "start" => "每回合开始", "stage" => "游戏时间段", "condition" => "条件／回合", "priority" => "优先行动", "weights" => "权重汇总", "attributes" => "属性收益权重", "adaptation" => "适应性购买安排", "rule" => "安排输出", _ => UmaWeightGraphModel.WeightGroups.FirstOrDefault(g => g.Key == type)?.Label ?? type };
    private static TextBlock Note(string text) => PacerPolishTheme.TextBlock(text, PacerPolishTheme.HintSize, PacerPolishTheme.Sub);
    private static TextBlock Heading(string text) { var heading = PacerPolishTheme.TextBlock(text, 16); heading.FontWeight = FontWeight.SemiBold; return heading; }
    private static Border ReferenceCard(string text) { var card = PacerPolishTheme.Card(Note(text), 8); PacerPolishTheme.Bind(card, BackgroundProperty, PacerPolishTheme.Panel2); return card; }
    private static Button Button(string name, string text, Action action, bool primary = false) { var button = new Button { Name = name, Content = text, Margin = new Thickness(0, 0, 5, 0) }; if (primary) PacerPolishTheme.Primary(button); else PacerPolishTheme.Secondary(button); button.Click += (_, _) => action(); return button; }
    private static Control Labeled(string label, Control child) { var stack = new StackPanel { Spacing = 5 }; stack.Children.Add(Note(label)); stack.Children.Add(child); return stack; }
    private static ComboBox Choice(string name, string[] options, int value) => new() { Name = name, ItemsSource = options, SelectedIndex = value,Height=34,MinHeight=0,FontSize=14, HorizontalAlignment = HorizontalAlignment.Stretch };
    private static NumericUpDown Numeric(string name, decimal value, decimal min, decimal max, decimal step = 1) => new() { Name = name, Minimum = min, Maximum = max, Value = Math.Clamp(value, min, max), Increment = step, ShowButtonSpinner = false, FormatString = "0.############################" };
    private sealed class DateFields
    {
        public StackPanel Root { get; } = new() { Spacing = 5 };
        private readonly CheckBox open;
        private readonly NumericUpDown year;
        private readonly NumericUpDown month;
        private readonly ComboBox half;
        public DateFields(string name, JToken? token)
        {
            var date = token as JObject; open = new CheckBox { Name = name + "Open", Content = "不限定这一端", IsChecked = date == null }; year = Numeric(name + "Year", (decimal?)date?["year"] ?? 1, 1, 3); month = Numeric(name + "Month", (decimal?)date?["month"] ?? 1, 1, 12); half = Choice(name + "Half", new[] { "前半", "后半" }, (string?)date?["half"] == "second" ? 1 : 0);
            var row = new Grid { ColumnDefinitions = new("58,58,*"), ColumnSpacing = 5 }; row.Children.Add(year); Grid.SetColumn(month, 1); row.Children.Add(month); Grid.SetColumn(half, 2); row.Children.Add(half); row.IsEnabled = date != null; open.IsCheckedChanged += (_, _) => row.IsEnabled = open.IsChecked != true; Root.Children.Add(open); Root.Children.Add(row);
        }
        public JObject? Read() => open.IsChecked == true ? null : new JObject { ["year"] = (int)(year.Value ?? 1), ["month"] = (int)(month.Value ?? 1), ["half"] = half.SelectedIndex == 1 ? "second" : "first" };
        public void SetYear(int? value) { if (value.HasValue) year.Value = value.Value; year.IsEnabled = !value.HasValue; }
    }
    private sealed class ConditionFields
    {
        public StackPanel Root { get; } = new() { Spacing = 5 };
        public Button Remove { get; } = new() { Content = "删除条件", FontSize = 11 };
        private readonly ComboBox field;
        private readonly ComboBox op;
        private readonly TextBox value;
        public ConditionFields(JObject condition)
        {
            PacerPolishTheme.Secondary(Remove);
            field = Choice("WeightGraphConditionField", ConditionLabels, Math.Max(0, Array.IndexOf(ConditionKeys, (string?)condition["field"]))); op = Choice("WeightGraphConditionOperator", OpLabels, Math.Max(0, Array.IndexOf(OpKeys, (string?)condition["op"]))); value = new TextBox { Name = "WeightGraphConditionValue", Text = condition["value"]?.ToString(Newtonsoft.Json.Formatting.None) ?? "40" };
            var row = new Grid { ColumnDefinitions = new("*,*"), ColumnSpacing = 5 }; row.Children.Add(field); Grid.SetColumn(op, 1); row.Children.Add(op); Root.Children.Add(row); Root.Children.Add(value); Root.Children.Add(Remove);
        }
        public JObject Read()
        {
            if (!double.TryParse(value.Text, NumberStyles.Float, CultureInfo.InvariantCulture, out var number) || !double.IsFinite(number) || number < 0 || number > 100000) throw new InvalidOperationException("条件阈值请输入0～100000的有效数值。");
            var token = JToken.Parse(value.Text!); if (field.SelectedIndex >= 7) { if (number != Math.Truncate(number)) throw new InvalidOperationException("游戏日期和剩余回合条件请输入整数。"); token = new JValue((int)number); } return new JObject { ["field"] = ConditionKeys[field.SelectedIndex], ["op"] = OpKeys[op.SelectedIndex], ["value"] = token };
        }
    }
}
