using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;

namespace MFAAvalonia.Views.UserControls.Dashboard;

public sealed partial class DashboardCardGrid
{
    private sealed class LayoutCell
    {
        public int Row { get; init; }
        public int Col { get; init; }
        public int RowSpan { get; init; }
        public int ColSpan { get; init; }
    }

    private sealed class ResourceLayoutDefinition
    {
        public int Rows { get; init; }
        public int Columns { get; init; }
        public double Spacing { get; init; }
        public Dictionary<string, LayoutCell> Cards { get; init; } = new();
    }

    private ResourceLayoutDefinition? TryLoadResourceLayout(out string? layoutHash)
    {
        layoutHash = null;

        if (!TryGetResourceLayoutPath(out var layoutPath, forWrite: false) || !File.Exists(layoutPath))
        {
            return null;
        }

        try
        {
            var json = File.ReadAllText(layoutPath);
            layoutHash = ComputeLayoutHash(json);
            var root = JObject.Parse(json);

            var rows = root["rows"]?.Value<int>() ?? 0;
            var columns = root["columns"]?.Value<int>() ?? 0;
            var spacing = root["spacing"]?.Value<double>() ?? 0;

            var cards = new Dictionary<string, LayoutCell>(StringComparer.OrdinalIgnoreCase);
            foreach (var property in root.Properties())
            {
                if (string.Equals(property.Name, "rows", StringComparison.OrdinalIgnoreCase)
                    || string.Equals(property.Name, "columns", StringComparison.OrdinalIgnoreCase)
                    || string.Equals(property.Name, "spacing", StringComparison.OrdinalIgnoreCase))
                {
                    continue;
                }

                if (property.Value is not JObject cardObject)
                {
                    continue;
                }

                var row = cardObject["row"]?.Value<int>() ?? 0;
                var col = cardObject["col"]?.Value<int>() ?? 0;
                var rowSpan = cardObject["row_span"]?.Value<int>()
                    ?? cardObject["rowSpan"]?.Value<int>()
                    ?? 1;
                var colSpan = cardObject["col_span"]?.Value<int>()
                    ?? cardObject["colSpan"]?.Value<int>()
                    ?? 1;

                cards[property.Name] = new LayoutCell
                {
                    Row = row,
                    Col = col,
                    RowSpan = rowSpan,
                    ColSpan = colSpan
                };
            }

            return new ResourceLayoutDefinition
            {
                Rows = rows > 0 ? rows : Rows,
                Columns = columns > 0 ? columns : Columns,
                Spacing = spacing > 0 ? spacing : CellSpacing,
                Cards = cards
            };
        }
        catch
        {
            layoutHash = null;
            return null;
        }
    }

    private void ApplyResourceLayout(ResourceLayoutDefinition layout, List<DashboardCardLayout> defaults)
    {
        _suppressLayoutSave = true;

        Columns = layout.Columns > 0 ? layout.Columns : Columns;
        Rows = layout.Rows > 0 ? layout.Rows : Rows;
        CellSpacing = layout.Spacing > 0 ? layout.Spacing : CellSpacing;

        ApplyLayouts(defaults);

        foreach (var card in Children.OfType<DashboardCard>())
        {
            if (string.IsNullOrWhiteSpace(card.CardId))
            {
                continue;
            }

            if (!layout.Cards.TryGetValue(card.CardId, out var cell))
            {
                continue;
            }

            var colSpan = Math.Max(1, cell.ColSpan);
            var rowSpan = Math.Max(1, cell.RowSpan);

            card.GridColumn = cell.Col;
            card.GridRow = cell.Row;
            card.GridColumnSpan = colSpan;
            card.GridRowSpan = card.IsCollapsed ? 1 : rowSpan;
            card.ExpandedColumnSpan = colSpan;
            card.ExpandedRowSpan = rowSpan;
        }

        _suppressLayoutSave = false;
        InvalidateMeasure();
        InvalidateArrange();
    }

    private void EnsureResourceLayoutFile(List<DashboardCardLayout> defaults)
    {
        if (!TryGetResourceLayoutPath(out var layoutPath, forWrite: true))
        {
            return;
        }

        if (File.Exists(layoutPath))
        {
            return;
        }

        try
        {
            var layout = BuildResourceLayout(defaults);
            var json = JsonConvert.SerializeObject(layout, Formatting.Indented);
            File.WriteAllText(layoutPath, json);
        }
        catch (Exception ex)
        {
            // 资源目录可能只读，当前布局仍可使用。
            LoggerHelper.Warning($"无法写入仪表盘布局文件 {layoutPath}：{ex.Message}");
        }
    }

    private string GetResourceLayoutHashKey()
    {
        return string.IsNullOrWhiteSpace(GridId)
            ? ConfigurationKeys.DashboardCardGridResourceLayoutHash
            : $"{ConfigurationKeys.DashboardCardGridResourceLayoutHash}.{GridId}";
    }

    private static string ComputeLayoutHash(string content)
    {
        var bytes = Encoding.UTF8.GetBytes(content);
        var hash = SHA256.HashData(bytes);
        return Convert.ToHexString(hash);
    }

    private bool TryGetResourceLayoutPath(out string layoutPath, bool forWrite)
    {
        layoutPath = string.Empty;

        var resourceRoot = MaaProcessor.Resource;

        if (forWrite)
        {
            if (!Directory.Exists(resourceRoot))
            {
                Directory.CreateDirectory(resourceRoot);
            }

            layoutPath = Path.Combine(resourceRoot, "mfa_layout.json");
            return true;
        }

        if (Directory.Exists(resourceRoot))
        {
            var candidate = Directory
                .EnumerateFiles(resourceRoot, "mfa_layout.json", SearchOption.AllDirectories)
                .OrderBy(path => path, StringComparer.OrdinalIgnoreCase)
                .FirstOrDefault();

            if (!string.IsNullOrWhiteSpace(candidate))
            {
                layoutPath = candidate;
                return true;
            }
        }

        return false;
    }

    private static IEnumerable<string> GetCurrentResourcePaths()
    {
        var model = Instances.InstanceTabBarViewModel.ActiveTab?.TaskQueueViewModel;
        if (model == null)
        {
            return Array.Empty<string>();
        }

        var current = model.CurrentResources.FirstOrDefault(r => r.Name == model.CurrentResource);
        var paths = current?.ResolvedPath ?? current?.Path ?? new List<string>();

        return paths;
    }

    private JObject BuildResourceLayout(IEnumerable<DashboardCardLayout> defaults)
    {
        var obj = new JObject
        {
            ["rows"] = Rows,
            ["columns"] = Columns,
            ["spacing"] = CellSpacing
        };

        foreach (var layout in defaults)
        {
            if (string.IsNullOrWhiteSpace(layout.Id))
            {
                continue;
            }

            var card = new JObject
            {
                ["row"] = layout.Row,
                ["col"] = layout.Col,
                ["row_span"] = Math.Max(1, layout.RowSpan),
                ["col_span"] = Math.Max(1, layout.ColSpan)
            };

            obj[layout.Id] = card;
        }

        return obj;
    }
}
