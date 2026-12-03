using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Media;
using Avalonia.Styling;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWeightGraphEditor
{
    /// <summary>Actual Avalonia drawing and pointer interaction surface.</summary>
    public sealed class GraphSurface : Control
    {
        private const double NodeWidth = 254;
        private const double HeaderHeight = 35;
        private const double PortStep = 25;
        private readonly Func<JObject> graph;
        private Point offset = new(24, 40);
        private Point lastPointer;
        private Point? panOrigin;
        private string? draggingNode;
        private Point dragOrigin;
        private Point originalNode;
        private bool moved;
        private (string Node, string Port)? wire;
        private bool wireDragged;
        private HashSet<string>? scope;
        private readonly HashSet<string> pins = new();
        private bool allNodes;
        private bool expandGroups;
        private string? hoveredNode;
        private readonly Dictionary<string, IBrush> themeBrushes = new();
        private IBrush Themed(string role)
        {
            var key = "role:" + role; if (!themeBrushes.TryGetValue(key, out var brush)) themeBrushes[key] = brush = UmaWeightTheme.Brush(this, role); return brush;
        }
        private IBrush CategoryBrush(string type)
        {
            var key = "category:" + type; if (!themeBrushes.TryGetValue(key, out var brush)) themeBrushes[key] = brush = UmaWeightTheme.Category(this, type); return brush;
        }
        private IBrush ForegroundBrush => Themed("text");
        private IBrush MutedBrush => Themed("muted");
        public double Zoom { get; private set; } = .8;
        public bool Overview => Zoom < .65;
        public double TitleFontSize => Math.Max(11, 14 * Zoom);
        private double ScreenHeader => Math.Max(24, HeaderHeight * Zoom);
        public string ReferencePhase { get; set; } = "junior_early";
        public JObject? ReferenceSchema { get; set; }
        public int VisibleNodeCount => VisibleNodes.Count();
        public int VisibleEdgeCount => VisibleEdges.Count();
        public string? SelectedNode { get; set; }
        public string? SelectedEdge { get; set; }
        public Func<bool>? BeforeMutation { get; set; }
        public Func<string?, string?, bool>? SelectionRequested { get; set; }
        public Func<string, string, string, string, bool>? ConnectionRequested { get; set; }
        public Action<string, string>? GroupRequested { get; set; }
        public event Action? GraphChanged;
        public event Action? ViewChanged;
        public event Action<string>? Error;
        public IReadOnlyDictionary<string, string> ComponentNames { get; set; } = new Dictionary<string, string>();
        public GraphSurface(Func<JObject> source)
        {
            // Canvas focus must not scroll the calendar out of its outer viewport.
            AddHandler(Control.RequestBringIntoViewEvent, (_, e) => e.Handled = true);
            graph = source; ClipToBounds = true;
            PointerPressed += Pressed; PointerMoved += Moved; PointerReleased += Released;
            PointerWheelChanged += (_, e) => { ZoomAt(Math.Pow(1.12, e.Delta.Y), e.GetPosition(this)); e.Handled = true; };
        }
        public void CancelInteraction()
        {
            wire = null; wireDragged = false; draggingNode = null; panOrigin = null; InvalidateVisual();
        }
        private IEnumerable<JObject> Nodes => graph()["nodes"]?.OfType<JObject>() ?? Enumerable.Empty<JObject>();
        private IEnumerable<JObject> Edges => graph()["edges"]?.OfType<JObject>() ?? Enumerable.Empty<JObject>();
        private IEnumerable<JObject> VisibleNodes => Nodes.Where(n => IsNodeVisible((string)n["id"]!));
        private IEnumerable<JObject> VisibleEdges => Edges.Where(e => IsEdgeVisible((string)e["id"]!));
        private JObject? Node(string id) => Nodes.FirstOrDefault(n => (string?)n["id"] == id);
        private static bool IsGroup(string type) => UmaWeightGraphModel.WeightGroups.Any(g => g.Key == type);
        public void SetScope(IEnumerable<string> identifiers, bool preservePins = false) { scope = new HashSet<string>(identifiers); if (!preservePins) pins.Clear(); CancelInteraction(); }
        public void PinNode(string id) { pins.Add(id); InvalidateVisual(); }
        public void ConfigureView(bool all, bool expanded) { if (all != allNodes || expanded != expandGroups) pins.Clear(); allNodes = all; expandGroups = expanded; CancelInteraction(); }
        public bool IsNodeVisible(string id) => Node(id) is JObject node && (pins.Contains(id) || (allNodes || scope == null || scope.Contains(id)) && (expandGroups || !IsGroup((string)node["type"]!)));
        public bool IsInputVisible(string id, string key) => !IsGroup(key) || expandGroups || Edges.Any(e => (string?)e["to"] == id && (string?)e["input"] == key && IsNodeVisible((string)e["from"]!));
        public bool IsEdgeVisible(string id) => Edges.FirstOrDefault(e => (string?)e["id"] == id) is JObject edge && IsNodeVisible((string)edge["from"]!) && IsNodeVisible((string)edge["to"]!) && IsInputVisible((string)edge["to"]!, (string)edge["input"]!);
        public Point WorldAt(Point screen) => new((screen.X - offset.X) / Zoom, (screen.Y - offset.Y) / Zoom);
        private Point Screen(Point world) => new(world.X * Zoom + offset.X, world.Y * Zoom + offset.Y);
        public Point NodePosition(string id) { var node = Node(id) ?? throw new ArgumentException(id); var rect = NodeRect(node); return new Point(rect.X + Math.Min(rect.Width / 2, 80 * Zoom), rect.Y + ScreenHeader / 2); }
        public Point PortPosition(string id, string key, bool output)
        {
            var node = Node(id) ?? throw new ArgumentException(id); var ports = output ? UmaWeightGraphModel.OutputPorts((string)node["type"]!) : UmaWeightGraphModel.InputPorts((string)node["type"]!); var index = Array.FindIndex(ports, p => p.Key == key); if (index < 0) throw new ArgumentException(key);
            var rect = NodeRect(node);
            return new Point(output ? rect.Right : rect.Left, Overview ? rect.Y + ScreenHeader / 2 : rect.Y + ScreenHeader + 16 * Zoom + index * PortStep * Zoom);
        }
        public void ZoomAt(double factor, Point anchor)
        {
            var world = WorldAt(anchor); Zoom = Math.Clamp(Zoom * factor, .32, 1.6); if (Overview) wire = null; offset = new Point(anchor.X - world.X * Zoom, anchor.Y - world.Y * Zoom); InvalidateVisual(); ViewChanged?.Invoke();
        }
        public void FocusActualSize()
        {
            var node = SelectedNode == null ? VisibleNodes.FirstOrDefault() : Node(SelectedNode);
            if (node == null) return; Zoom = 1;
            offset = new Point(Bounds.Width / 2 - ((double)node["x"]! + NodeWidth / 2), Bounds.Height / 2 - ((double)node["y"]! + NodeHeight(node) / 2));
            InvalidateVisual(); ViewChanged?.Invoke();
        }
        public void Fit()
        {
            FrameNodes(VisibleNodes.Select(n => (string)n["id"]!));
        }
        public void FrameNodes(IEnumerable<string> identifiers)
        {
            var ids = new HashSet<string>(identifiers); var nodes = VisibleNodes.Where(n => ids.Contains((string)n["id"]!)).ToArray(); if (nodes.Length == 0 || Bounds.Width < 10 || Bounds.Height < 10) return;
            var left = nodes.Min(n => (double?)n["x"] ?? 0); var top = nodes.Min(n => (double?)n["y"] ?? 0); var right = nodes.Max(n => ((double?)n["x"] ?? 0) + NodeWidth); var bottom = nodes.Max(n => ((double?)n["y"] ?? 0) + NodeHeight(n));
            Zoom = Math.Clamp(Math.Min((Bounds.Width - 70) / (right - left), (Bounds.Height - 90) / (bottom - top)), .32, 1);
            offset = new Point((Bounds.Width - (right - left) * Zoom) / 2 - left * Zoom, (Bounds.Height - (bottom - top) * Zoom) / 2 - top * Zoom); InvalidateVisual(); ViewChanged?.Invoke();
        }
        public static IBrush TypeBrush(string type) => Brush.Parse(type switch { "start" => "#7188B4", "stage" => "#9B79D2", "condition" => "#56C2B4", "priority" => "#E5AE58", "weights" => "#D38FD6", "attributes" or "score_attributes" => "#77C99A", "score_bond" => "#E3B86E", "score_charge" => "#7CB6EC", "score_recovery" => "#79C9BA", "score_stage" => "#AB9AE5", "score_risk" => "#E49393", "adaptation" => "#D69A66", "rule" => "#79A7E3", "stage_flow" => "#A78BD2", "rule_flow" => "#83ADE4", _ => "#9CA8BC" });
        private IBrush PortBrush(string type) => CategoryBrush(type);
        private string ReferenceSummary(string key)
        {
            var phase = ReferenceSchema.Obj("phase_coefficients").Obj(ReferencePhase);
            string Value(string name) => (double?)phase?[name] is double amount ? amount.ToString("0.###", CultureInfo.InvariantCulture) : "?";
            return key switch { "score_attributes" => $"{Value("stats")}/{Value("skill_pt")}", "score_bond" => Value("effective_bond"), "score_charge" => $"{Value("net_charge")}/{Value("newly_full")}/{Value("ss_preparation")}", "score_recovery" => "体力势能／心情公式", "score_stage" => "随阶段动态计算", "score_risk" => "−0.5×失败率等", _ => "见右侧基准" };
        }
        private string[] Summary(JObject node)
        {
            var type = (string?)node["type"]; var data = node["data"] as JObject ?? new JObject();
            if (type == "start") return new[] { "每回合重新检查", "连接“下一阶段”开始" };
            if (type == "stage") { var window = data["window"] as JObject ?? new JObject(); var phase = (string?)window["phase"]; return new[] { phase switch { "pre_debut" => "出道前", "dated" => "指定游戏日期", "year" => $"第{window["year"]}年" + ((int?)window["year"] == 1 && window["from"] is not JObject ? "（含出道前）" : ""), _ => "整个育成期间" }, phase is "year" or "dated" ? $"{DateText(window["from"], "开始")} — {DateText(window["to"], "结束")}" : "沿“阶段内安排”查找" }; }
            if (type == "condition")
            {
                var when = data["when"] as JObject ?? new JObject(); var any = when["any"] is JArray; var rows = when[any ? "any" : "all"]?.OfType<JObject>().ToArray() ?? Array.Empty<JObject>();
                if (rows.Length == 0) return new[] { "总是满足" };
                return rows.Take(3).Select(c => $"{Lookup(ConditionKeys, ConditionLabels, (string?)c["field"])}{Lookup(OpKeys, OpLabels, (string?)c["op"])} {c["value"]}").Prepend(any ? "任一满足（或者）" : "全部满足（并且）").ToArray();
            }
            if (type == "priority") { var actions = data["preferred_actions"]?.Values<string>().Select(a => Lookup(ActionKeys, ActionLabels, a)).ToArray() ?? Array.Empty<string>(); return new[] { actions.Length == 0 ? "沿原策略评分" : string.Join(" › ", actions), "只比较原本可执行的动作" }; }
            if (type == "weights") { var factors = data["training_multipliers"] as JObject; var changed = factors?.Properties().Select(p => $"{Lookup(StatKeys, StatLabels, p.Name)} ×{(double)p.Value:0.###}").ToArray() ?? Array.Empty<string>(); var hasBase = Edges.Any(e => (string?)e["to"] == (string?)node["id"] && (string?)e["input"] == "base"); return new[] { hasBase ? "继承共用基础 + 本段六组覆盖" : "原策略 + 六组权重", changed.Length == 0 ? "训练类别倍率：沿用基础" : string.Join("  ", changed.Take(2)), "点选后可直接打开六组积木" }; }
            if (UmaWeightGraphModel.WeightGroups.FirstOrDefault(g => g.Key == type) is WeightGroup group) { var factors = (data["component_factors"] as JObject)?.Properties().ToArray() ?? Array.Empty<JProperty>(); return new[] { "基准：" + ReferenceSummary(group.Key), $"{group.Components.Length}项 · 已改{factors.Length}项" }.Concat(factors.Take(2).Select(p => $"{ComponentNames.GetValueOrDefault(p.Name, p.Name)} ×{(double)p.Value:0.###}")).ToArray(); }
            if (type == "attributes") { var factors = data["attribute_weights"] as JObject; var rows = StatKeys.Select((key, i) => factors?[key] == null ? $"{StatLabels[i]} 沿原值" : $"{StatLabels[i]} ×{(double)factors[key]!:0.###}").Chunk(2).Select(p => string.Join("   ", p)); return rows.Append(data["after_target_credit"] == null ? "达标折扣沿当前策略" : $"达标后保留 {(double)data["after_target_credit"]!:0.###}").ToArray(); }
            if (type == "adaptation") { var mode = (string?)data["mode"]; var order = data["priorities"]?.Values<string>().Select(v => Lookup(AdaptationKeys, AdaptationLabels, v)).Take(2).ToArray() ?? Array.Empty<string>(); return new[] { mode switch { "defer" => "暂缓可选成长购买", "prefer" => "优先：" + (order.Length == 0 ? "按当前策略" : string.Join(" › ", order)), _ => "按当前策略自动购买" }, $"购买后保留 {data["reserve_points"] ?? 0} Pt", "必要参赛准备继续照常" }; }
            return new[] { (bool?)data["enabled"] == false ? "这条安排已停用" : "首条条件成立的安排生效", "未接条件＝总是" };
        }
        private static string DateText(JToken? token, string fallback) => token is JObject date ? $"{date["month"]}月{((string?)date["half"] == "second" ? "后半" : "前半")}" : fallback;
        private static string Lookup(string[] keys, string[] labels, string? key) { var index = Array.IndexOf(keys, key); return index < 0 ? key ?? "" : labels[index]; }
        private double NodeHeight(JObject node) => HeaderHeight + Math.Max(UmaWeightGraphModel.InputPorts((string)node["type"]!).Length, UmaWeightGraphModel.OutputPorts((string)node["type"]!).Length) * PortStep + Summary(node).Length * 19 + 18;
        private Rect NodeRect(JObject node)
        {
            var location = Screen(new Point((double?)node["x"] ?? 0, (double?)node["y"] ?? 0));
            var count = Math.Max(UmaWeightGraphModel.InputPorts((string)node["type"]!).Length, UmaWeightGraphModel.OutputPorts((string)node["type"]!).Length);
            var height = Overview ? ScreenHeader + 22 : ScreenHeader + count * PortStep * Zoom + Summary(node).Length * Math.Max(14, 19 * Zoom) + 18 * Zoom;
            return new Rect(new Point(Math.Round(location.X), Math.Round(location.Y)), new Size(NodeWidth * Zoom, height));
        }
        public override void Render(DrawingContext context)
        {
            base.Render(context); context.FillRectangle(Themed("canvas"), new Rect(Bounds.Size));
            var step = 26 * Zoom;
            for (var x = offset.X % step; x < Bounds.Width; x += step) for (var y = offset.Y % step; y < Bounds.Height; y += step) context.DrawEllipse(Themed("grid"), null, new Point(x, y), .9, .9);
            foreach (var edge in VisibleEdges)
            {
                try { var from = PortPosition((string)edge["from"]!, (string)edge["port"]!, true); var to = PortPosition((string)edge["to"]!, (string)edge["input"]!, false); var source = Node((string)edge["from"]!)!; var port = UmaWeightGraphModel.OutputPorts((string)source["type"]!).First(p => p.Key == (string?)edge["port"]); DrawWire(context, from, to, (string?)edge["id"] == SelectedEdge ? Themed("wireSelected") : PortBrush(port.Type), (string?)edge["id"] == SelectedEdge ? 4 : 2.5); }
                catch (ArgumentException)
                {
                    // An edge whose node or port is gone has nothing to draw.
                }
            }
            foreach (var node in VisibleNodes)
            {
                var rect = NodeRect(node); var type = (string)node["type"]!; var selected = (string?)node["id"] == SelectedNode;
                context.DrawRectangle(Themed("card"), new Pen(selected ? Themed("selected") : Themed("nodeBorder"), selected ? 2 : 1), rect, 7 * Zoom, 7 * Zoom);
                context.DrawRectangle(TypeBrush(type), null, new Rect(rect.X, rect.Y, rect.Width, ScreenHeader), 7 * Zoom, 7 * Zoom);
                using var clip = context.PushClip(rect);
                DrawText(context, (string?)node["label"] ?? TypeLabel(type), new Point(rect.X + 6, rect.Y + (ScreenHeader - TitleFontSize * 1.5) / 2), TitleFontSize, Themed("headerText"), true, rect.Width - 12);
                if (Overview) { DrawText(context, OverviewSummary(node), new Point(rect.X + 5, rect.Y + ScreenHeader + 2), 10, MutedBrush, false, rect.Width - 10); continue; }
                var ins = UmaWeightGraphModel.InputPorts(type); var outs = UmaWeightGraphModel.OutputPorts(type);
                for (var i = 0; i < ins.Length; i++)
                {
                    if (!expandGroups && type == "weights" && IsGroup(ins[i].Key)) DrawGroupEntry(context, node, ins[i]);
                    else if (IsInputVisible((string)node["id"]!, ins[i].Key)) DrawPort(context, node, ins[i], false);
                }
                for (var i = 0; i < outs.Length; i++) DrawPort(context, node, outs[i], true);
                var summaryY = rect.Y + ScreenHeader + (Math.Max(ins.Length, outs.Length) * PortStep + 7) * Zoom;
                foreach (var line in Summary(node)) { DrawText(context, line, new Point(rect.X + 8, summaryY), Math.Max(11, 12 * Zoom), MutedBrush, false, rect.Width - 16); summaryY += Math.Max(14, 19 * Zoom); }
            }
            if (wire is { } pending)
            {
                try
                {
                    DrawWire(context, PortPosition(pending.Node, pending.Port, true), lastPointer, Themed("wirePending"), 2);
                }
                catch (ArgumentException)
                {
                    // The dragged port may have been removed before this frame.
                }
            }
            DrawText(context, $"显示 {VisibleNodeCount}/{Nodes.Count()} 块 · " + (Overview ? "概览：点击选择，100%看选中后编辑端口" : "点彩色分组行编辑 · 滚轮缩放 · 空白处平移"), new Point(15, Bounds.Height - 25), 11, MutedBrush);
        }
        private string OverviewSummary(JObject node)
        {
            if ((string?)node["type"] == "weights") return "六组参数 · 点击查看";
            if (IsGroup((string)node["type"]!)) return $"已改 {node.Obj("data").Obj("component_factors")?.Count ?? 0} 项";
            return Summary(node).FirstOrDefault() ?? "";
        }
        private Rect GroupEntryRect(JObject node, string key)
        {
            var point = PortPosition((string)node["id"]!, key, false); var rect = NodeRect(node);
            return new Rect(rect.X + 9, point.Y - Math.Max(8, 10 * Zoom), Math.Max(0, rect.Width - 18), Math.Max(16, 20 * Zoom));
        }
        public Point GroupEntryPosition(string id, string key) => GroupEntryRect(Node(id) ?? throw new ArgumentException(id), key).Center;
        private void DrawGroupEntry(DrawingContext context, JObject node, GraphPort port)
        {
            var area = GroupEntryRect(node, port.Key); var id = (string)node["id"]!;
            var sourceId = (string?)Edges.FirstOrDefault(e => (string?)e["to"] == id && (string?)e["input"] == port.Key)?["from"];
            var count = sourceId == null ? 0 : (Node(sourceId).Obj("data").Obj("component_factors"))?.Count ?? 0;
            context.DrawRectangle(Themed("entry"), null, area, 3, 3);
            context.FillRectangle(CategoryBrush(port.Key), new Rect(area.X, area.Y, 3, area.Height));
            DrawText(context, port.Label + (count > 0 ? $" · 改{count}项" : " · " + ReferenceSummary(port.Key)), new Point(area.X + 7, area.Y + 2), Math.Max(11, 11 * Zoom), ForegroundBrush, false, area.Width - 14);
            if (sourceId != null && IsNodeVisible(sourceId)) { var point = PortPosition(id, port.Key, false); context.DrawEllipse(CategoryBrush(port.Key), null, point, 4 * Zoom, 4 * Zoom); }
        }
        private void DrawPort(DrawingContext context, JObject node, GraphPort port, bool output)
        {
            var position = PortPosition((string)node["id"]!, port.Key, output); context.DrawEllipse(PortBrush(port.Type), new Pen(Themed("nodeBorder"), 1.5), position, 6 * Zoom, 6 * Zoom);
            var size = Math.Max(11, 11 * Zoom); var width = NodeWidth * Zoom * .6; var text = TextToFit(port.Label, size, ForegroundBrush, false, width);
            context.DrawText(text, new Point(position.X + (output ? -text.Width - 8 : 8), position.Y - text.Height / 2));
        }
        private static FormattedText TextToFit(string text, double size, IBrush brush, bool bold, double width)
        {
            FormattedText Format(string value) => new(value, CultureInfo.CurrentCulture, FlowDirection.LeftToRight, new Typeface("Microsoft YaHei UI", FontStyle.Normal, bold ? FontWeight.SemiBold : FontWeight.Normal), size, brush);
            var result = Format(text); if (result.Width <= width) return result;
            var lower = 0; var upper = text.Length;
            while (lower < upper) { var middle = (lower + upper + 1) / 2; if (Format(text[..middle] + "…").Width <= width) lower = middle; else upper = middle - 1; }
            if (lower > 0 && char.IsHighSurrogate(text[lower - 1])) lower--;
            return Format(text[..lower] + "…");
        }
        private static void DrawText(DrawingContext context, string text, Point point, double size, IBrush brush, bool bold = false, double width = double.MaxValue) => context.DrawText(TextToFit(text, size, brush, bold, width), point);
        private static (Point C1, Point C2) Controls(Point from, Point to) { var span = Math.Max(65, Math.Abs(to.X - from.X) * .5); return (new Point(from.X + span, from.Y), new Point(to.X - span, to.Y)); }
        private static void DrawWire(DrawingContext context, Point from, Point to, IBrush brush, double width)
        {
            var curve = Controls(from, to); var geometry = new StreamGeometry(); using (var path = geometry.Open()) { path.BeginFigure(from, false); path.CubicBezierTo(curve.C1, curve.C2, to); path.EndFigure(false); } context.DrawGeometry(null, new Pen(brush, width), geometry);
        }
        private (string Node, GraphPort Port, bool Output)? HitPort(Point point)
        {
            if (Overview) return null;
            var top = VisibleNodes.Reverse().FirstOrDefault(n => NodeRect(n).Contains(point));
            foreach (var node in top == null ? VisibleNodes.Reverse() : new[] { top }) foreach (var output in new[] { true, false }) foreach (var port in output ? UmaWeightGraphModel.OutputPorts((string)node["type"]!) : UmaWeightGraphModel.InputPorts((string)node["type"]!))
            { if (!output && !IsInputVisible((string)node["id"]!, port.Key)) continue; var position = PortPosition((string)node["id"]!, port.Key, output); if (Distance(position, point) <= Math.Max(7, 7 * Zoom)) return ((string)node["id"]!, port, output); }
            return null;
        }
        private string? HitEdge(Point point)
        {
            foreach (var edge in VisibleEdges.Reverse())
            {
                var from = PortPosition((string)edge["from"]!, (string)edge["port"]!, true); var to = PortPosition((string)edge["to"]!, (string)edge["input"]!, false); var c = Controls(from, to);
                for (var i = 0; i <= 64; i++) { var t = i / 64.0; var s = 1 - t; var p = new Point(s * s * s * from.X + 3 * s * s * t * c.C1.X + 3 * s * t * t * c.C2.X + t * t * t * to.X, s * s * s * from.Y + 3 * s * s * t * c.C1.Y + 3 * s * t * t * c.C2.Y + t * t * t * to.Y); if (Distance(p, point) < 8) return (string?)edge["id"]; }
            }
            return null;
        }
        private void Pressed(object? sender, PointerPressedEventArgs e)
        {
            Focus(); var point = e.GetPosition(this); lastPointer = point; var keys = e.GetCurrentPoint(this).Properties;
            if (keys.IsMiddleButtonPressed || keys.IsRightButtonPressed) { panOrigin = point; e.Pointer.Capture(this); e.Handled = true; return; }
            if (!keys.IsLeftButtonPressed) return;
            var topNode = VisibleNodes.Reverse().FirstOrDefault(n => NodeRect(n).Contains(point));
            if (!expandGroups && !Overview && (string?)topNode?["type"] == "weights")
            {
                foreach (var group in UmaWeightGraphModel.WeightGroups)
                    if (GroupEntryRect(topNode!, group.Key).Contains(point)) { if (BeforeMutation?.Invoke() != false) GroupRequested?.Invoke((string)topNode!["id"]!, group.Key); e.Handled = true; return; }
            }
            var port = HitPort(point);
            if (port is { } hit)
            {
                if (BeforeMutation?.Invoke() == false) return;
                if (hit.Output) { wire = (hit.Node, hit.Port.Key); wireDragged = false; e.Pointer.Capture(this); }
                else if (wire is { } source) { ConnectionRequested?.Invoke(source.Node, source.Port, hit.Node, hit.Port.Key); wire = null; }
                else Error?.Invoke("先选中输出圆点，再点击相同类型的输入圆点。");
                InvalidateVisual(); e.Handled = true; return;
            }
            wire = null;
            var node = topNode;
            if (node != null)
            {
                if (SelectionRequested?.Invoke((string?)node["id"], null) == false) return;
                if (point.Y <= NodeRect(node).Y + ScreenHeader && BeforeMutation?.Invoke() != false)
                { draggingNode = (string?)node["id"]; dragOrigin = point; var current = Node(draggingNode!)!; originalNode = new Point((double?)current["x"] ?? 0, (double?)current["y"] ?? 0); moved = false; e.Pointer.Capture(this); }
                e.Handled = true; return;
            }
            var edge = HitEdge(point); if (edge != null) { SelectionRequested?.Invoke(null, edge); InvalidateVisual(); e.Handled = true; return; }
            if (SelectionRequested?.Invoke(null, null) == false) return;
            panOrigin = point; e.Pointer.Capture(this); e.Handled = true;
        }
        private void Moved(object? sender, PointerEventArgs e)
        {
            var point = e.GetPosition(this); lastPointer = point;
            var hovered = VisibleNodes.Reverse().FirstOrDefault(n => NodeRect(n).Contains(point));
            if ((string?)hovered?["id"] != hoveredNode) { hoveredNode = (string?)hovered?["id"]; ToolTip.SetTip(this, hovered == null ? null : (string?)hovered["label"] + "\n" + string.Join("\n", Summary(hovered))); }
            if (panOrigin is Point previous) { offset += point - previous; panOrigin = point; InvalidateVisual(); }
            if (draggingNode != null && Node(draggingNode) is JObject node) { var delta = (point - dragOrigin) / Zoom; node["x"] = originalNode.X + delta.X; node["y"] = originalNode.Y + delta.Y; moved |= Distance(point, dragOrigin) > .5; InvalidateVisual(); }
            if (wire != null) { wireDragged |= Distance(point, PortPosition(wire.Value.Node, wire.Value.Port, true)) > 8; InvalidateVisual(); }
        }
        private void Released(object? sender, PointerReleasedEventArgs e)
        {
            if (wire != null && wireDragged && e.InitialPressMouseButton == MouseButton.Left)
            {
                var target = HitPort(e.GetPosition(this)); if (target is { Output: false } input) ConnectionRequested?.Invoke(wire.Value.Node, wire.Value.Port, input.Node, input.Port.Key); else Error?.Invoke("请把线放到相同类型的输入圆点上。"); wire = null;
            }
            if (draggingNode != null && moved) GraphChanged?.Invoke();
            draggingNode = null; panOrigin = null; e.Pointer.Capture(null); InvalidateVisual();
        }
        private static double Distance(Point a, Point b) => Math.Sqrt((a.X - b.X) * (a.X - b.X) + (a.Y - b.Y) * (a.Y - b.Y));
    }
}
