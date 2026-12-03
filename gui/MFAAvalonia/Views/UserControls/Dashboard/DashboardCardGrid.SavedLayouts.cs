using Avalonia.Reactive;
using MFAAvalonia.Configuration;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using Newtonsoft.Json;
using System;
using System.Collections.Generic;
using System.Linq;
using MFAAvalonia.Extensions;

namespace MFAAvalonia.Views.UserControls.Dashboard;

public sealed partial class DashboardCardGrid
{
    private bool _layoutLoaded;
    private bool _suppressLayoutSave;

    private void EnsureLayoutsLoaded()
    {
        if (_layoutLoaded)
        {
            return;
        }

        _layoutLoaded = true;

        var defaults = GetDefaultLayouts();
        var key = GetLayoutKey();
        var layouts = LoadConfigLayouts(defaults, key, out var hasConfigLayouts);
        var layoutMeta = LoadLayoutMeta();
        var resourceLayout = TryLoadResourceLayout(out var resourceLayoutHash);
        var layoutHashKey = GetResourceLayoutHashKey();
        var storedLayoutHash = ConfigurationManager.Current.GetValue(layoutHashKey, string.Empty);
        var resourceLayoutChanged = !string.IsNullOrWhiteSpace(resourceLayoutHash)
            && !string.Equals(resourceLayoutHash, storedLayoutHash, StringComparison.OrdinalIgnoreCase);

        if (resourceLayoutChanged && resourceLayout != null)
        {
            ApplyResourceLayout(resourceLayout, defaults);
            SaveLayouts();
            ConfigurationManager.Current.SetValue(layoutHashKey, resourceLayoutHash);
            ToastHelper.Info(LangKeys.ResourceLayoutUpdatedTitle.ToLocalization(),
                LangKeys.ResourceLayoutUpdatedContent.ToLocalization());
            return;
        }

        if (hasConfigLayouts)
        {
            var effectiveColumns = layoutMeta?.Columns > 0 ? layoutMeta.Columns : Columns;
            var effectiveRows = layoutMeta?.Rows > 0 ? layoutMeta.Rows : Rows;

            if (HasOverlaps(layouts, effectiveColumns, effectiveRows))
            {
                layouts = defaults;
                hasConfigLayouts = false;
            }
        }

        if (resourceLayout == null && !hasConfigLayouts)
        {
            ApplyLayouts(defaults);
            EnsureResourceLayoutFile(defaults);
            return;
        }

        if (!hasConfigLayouts && resourceLayout != null)
        {
            ApplyResourceLayout(resourceLayout, defaults);
            SaveLayouts();
            if (!string.IsNullOrWhiteSpace(resourceLayoutHash))
            {
                ConfigurationManager.Current.SetValue(layoutHashKey, resourceLayoutHash);
            }
            return;
        }

        if (resourceLayout != null
            && layoutMeta != null
            && layoutMeta.Rows > 0
            && layoutMeta.Columns > 0
            && (layoutMeta.Rows != resourceLayout.Rows || layoutMeta.Columns != resourceLayout.Columns))
        {
            ApplyResourceLayout(resourceLayout, defaults);
            SaveLayouts();
            if (!string.IsNullOrWhiteSpace(resourceLayoutHash))
            {
                ConfigurationManager.Current.SetValue(layoutHashKey, resourceLayoutHash);
            }
            return;
        }

        ApplyLayoutMeta(layoutMeta);
        ApplyLayouts(layouts);
        ApplyLayouts(layouts);
    }

    private List<DashboardCardLayout> GetDefaultLayouts()
    {
        return Children
            .OfType<DashboardCard>()
            .Where(card => !string.IsNullOrWhiteSpace(card.CardId))
            .Select(card => new DashboardCardLayout
            {
                Id = card.CardId,
                Col = card.GridColumn,
                Row = card.GridRow,
                ColSpan = card.GridColumnSpan,
                RowSpan = card.GridRowSpan,
                IsCollapsed = card.IsCollapsed,
                IsMaximized = false,
                ExpandedColSpan = card.ExpandedColumnSpan,
                ExpandedRowSpan = card.ExpandedRowSpan
            })
            .ToList();
    }

    private void ApplyLayouts(IEnumerable<DashboardCardLayout> layouts)
    {
        _suppressLayoutSave = true;

        foreach (var layout in layouts)
        {
            if (string.IsNullOrWhiteSpace(layout.Id))
            {
                continue;
            }

            var card = Children.OfType<DashboardCard>()
                .FirstOrDefault(c => string.Equals(c.CardId, layout.Id, StringComparison.OrdinalIgnoreCase));

            if (card == null)
            {
                continue;
            }

            card.IsMaximized = false;
            card.GridColumn = layout.Col;
            card.GridRow = layout.Row;
            card.GridColumnSpan = Math.Max(1, layout.ColSpan);
            card.ExpandedColumnSpan = Math.Max(1, layout.ExpandedColSpan);
            card.ExpandedRowSpan = Math.Max(1, layout.ExpandedRowSpan);
            card.IsCollapsed = layout.IsCollapsed;
            card.GridRowSpan = layout.IsCollapsed ? 1 : Math.Max(1, layout.RowSpan);
        }

        _suppressLayoutSave = false;
        InvalidateMeasure();
        InvalidateArrange();
    }

    private void SaveLayouts()
    {
        if (_suppressLayoutSave)
        {
            return;
        }

        var layouts = Children
            .OfType<DashboardCard>()
            .Where(card => !string.IsNullOrWhiteSpace(card.CardId))
            .Select(card => new DashboardCardLayout
            {
                Id = card.CardId,
                Col = card.GridColumn,
                Row = card.GridRow,
                ColSpan = card.GridColumnSpan,
                RowSpan = card.GridRowSpan,
                IsCollapsed = card.IsCollapsed,
                IsMaximized = false,
                ExpandedColSpan = card.ExpandedColumnSpan,
                ExpandedRowSpan = card.ExpandedRowSpan
            })
            .ToList();

        ConfigurationManager.Current.SetValue(GetLayoutKey(), layouts);
        SaveLayoutMeta();
    }

    private string GetLayoutKey()
    {
        return string.IsNullOrWhiteSpace(GridId)
            ? ConfigurationKeys.DashboardCardGridLayout
            : $"{ConfigurationKeys.DashboardCardGridLayout}.{GridId}";
    }

    private string GetLayoutMetaKey()
    {
        return string.IsNullOrWhiteSpace(GridId)
            ? ConfigurationKeys.TaskQueueDashboardLayout
            : $"{ConfigurationKeys.TaskQueueDashboardLayout}.{GridId}";
    }

    private List<DashboardCardLayout> LoadConfigLayouts(List<DashboardCardLayout> defaults, string key, out bool hasConfigLayouts)
    {
        var layouts = ConfigurationManager.Current.GetValue(key, new List<DashboardCardLayout>());
        hasConfigLayouts = ConfigurationManager.Current.ContainsKey(key) && layouts is { Count: > 0 };

        if (layouts == null || layouts.Count == 0)
        {
            layouts = defaults;

            if (!string.Equals(key, ConfigurationKeys.DashboardCardGridLayout, StringComparison.OrdinalIgnoreCase))
            {
                var legacy = ConfigurationManager.Current.GetValue(ConfigurationKeys.DashboardCardGridLayout, defaults);
                if (legacy != null && legacy.Count > 0)
                {
                    layouts = legacy;
                }
            }
        }

        return layouts;
    }

    private sealed class DashboardGridMeta
    {
        [JsonProperty("rows")]
        public int Rows { get; set; }

        [JsonProperty("columns")]
        public int Columns { get; set; }

        [JsonProperty("spacing")]
        public double Spacing { get; set; }
    }

    private DashboardGridMeta? LoadLayoutMeta()
    {
        var key = GetLayoutMetaKey();
        if (!ConfigurationManager.Current.ContainsKey(key))
        {
            return null;
        }

        var meta = ConfigurationManager.Current.GetValue(key, new DashboardGridMeta());
        if (meta.Rows <= 0 || meta.Columns <= 0)
        {
            return null;
        }

        return meta;
    }

    private void SaveLayoutMeta()
    {
        var key = GetLayoutMetaKey();
        var meta = new DashboardGridMeta
        {
            Rows = Rows,
            Columns = Columns,
            Spacing = CellSpacing
        };

        ConfigurationManager.Current.SetValue(key, meta);
    }

    private void ApplyLayoutMeta(DashboardGridMeta? meta)
    {
        if (meta == null)
        {
            return;
        }

        if (meta.Columns > 0)
        {
            Columns = meta.Columns;
        }

        if (meta.Rows > 0)
        {
            Rows = meta.Rows;
        }

        if (meta.Spacing > 0)
        {
            CellSpacing = meta.Spacing;
        }
    }
}
