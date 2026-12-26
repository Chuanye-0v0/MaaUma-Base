using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Templates;
using Avalonia.Data;
using Avalonia.Data.Converters;
using Avalonia.Layout;
using Avalonia.Media;
using MFAAvalonia.Extensions.MaaFW;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UmaCutPanel;

namespace MFAAvalonia.Helper;

/// <summary>One harvest settings page with shared skill lists and separate factor profiles.</summary>
public static class UmaHarvestPresets
{
    private static string StorePath => Path.Combine(UmaPublicRuntime.BackendRoot,"runs","harvest-presets.json");

    public static void Apply(List<MaaProcessor.NodeAndParam> nodes)
    {
        if(!nodes.Any(n=>n.Entry=="UmaHarvest"))return;
        var snapshot=SharedSkillUse.HarvestSnapshot(File.Exists(StorePath)?JObject.Parse(File.ReadAllText(StorePath)):null);
        foreach(var node in nodes.Where(n=>n.Entry=="UmaHarvest")) {
            var value=JToken.Parse(node.Param ?? "[]");IEnumerable<JToken> entries=value is JArray a ? a.Children() : new[]{value};
            JObject? target=null;
            var merged = new JObject();
            foreach(var entry in entries)if(entry.Obj("UmaHarvest") is JObject harvest) {
                target=harvest;
                // Maa replaces a whole custom_action_param. Fold task options
                // first, keeping snapshots atomic and later overrides authoritative.
                if (harvest["custom_action_param"] is JObject oldOptions)
                {
                    foreach (var field in oldOptions.Properties()) merged[field.Name] = field.Value.DeepClone();
                    harvest.Remove("custom_action_param");
                }
            }
            if (snapshot != null) merged["preset"] = snapshot.DeepClone();
            if (!merged.HasValues) continue;
            if(target!=null) {
                target["custom_action_param"]=merged;
            } else {
                var extra=new JObject { ["UmaHarvest"]=new JObject { ["custom_action_param"]=merged } };
                if(value is JArray array)array.Add(extra);else value=new JArray(value,extra);
            }
            node.Param=value.ToString(Formatting.None);
        }
    }

    private static TextBlock Text(string value,int size=13)=>new() { Text=value,FontSize=size,TextWrapping=TextWrapping.Wrap };

    public static Control CreateControls(Func<bool> running, bool continuous = false) =>
        CreateControls(running, null, () => { }, continuous);

    internal static Control CreateControls(Func<bool> running, HarvestLearning? learning, Action save,
        bool continuous = false)
    {
        var root = new StackPanel { Name = "HarvestSettings", Spacing = 12, Margin = new Thickness(0, 8, 0, 12) };
        root.Bind(Control.IsEnabledProperty, new Binding("IsRunning") {
            Converter = new FuncValueConverter<bool, bool>(value => !value) });
        PacerPolishTheme.Install(root);

        JObject? store = null;
        var status = Text("");
        status.IsVisible = false;
        void Error(string message)
        {
            status.Text = message;
            status.IsVisible = true;
        }
        try
        {
            if (File.Exists(StorePath)) store = JObject.Parse(File.ReadAllText(StorePath));
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException)
        {
            Error("无法读取已有收菜设置。" + ex.Message);
        }
        // The legacy choice remains a read-only fallback. Changing a factor
        // profile must never clear its id or replace the shared list binding.
        var legacyId = (string?)store?["selection"]?["skill_list_id"];
        var legacy = store?.Arr("skills")?.OfType<JObject>().FirstOrDefault(r => (string?)r["id"] == legacyId);
        var fallback = legacy == null ? "请选择技能清单" : $"沿用历史 · {legacy["name"]}";
        var shared = new SharedSkillSelector(SharedSkillUse.Daily, fallback, local: true);
        var legacyNote = PacerPolishTheme.TextBlock(
            $"历史清单共 {legacy?.Arr("skill_ids")?.Count ?? 0} 项。可在「管理清单」里查看历史并保存副本。",
            13, PacerPolishTheme.Sub);
        legacyNote.Name = "HarvestHistoricalList";
        void LegacyVisibility() => legacyNote.IsVisible = legacy != null && shared.SelectedId == null;
        shared.Refreshed += LegacyVisibility;
        LegacyVisibility();
        var fill = new CheckBox { Name="HarvestSpendDown", Content="用剩余 Pt 补技能",
            IsChecked=SharedSkillUse.SpendDown(SharedSkillUse.Daily), IsEnabled=!running() };
        fill.IsCheckedChanged+=(_,_)=>{
            if(!running())SharedSkillUse.SaveSpendDown(SharedSkillUse.Daily,fill.IsChecked==true);
        };
        var lists = new StackPanel { Spacing = 6, Children = { shared, legacyNote, fill,
            PacerPolishTheme.TextBlock("收菜时先买清单内技能。开启后再用余下的 Pt 补学清单外的合适技能，禁买仍生效。",13,PacerPolishTheme.Sub) } };
        root.Children.Add(PacerPolishTheme.Card(learning?.Editor(lists, save) ?? lists, 14));

        var factors=new FactorPlanPicker("Harvest",running:running);
        var controls=new StackPanel {Spacing=8,Children={factors,status,
            PacerPolishTheme.TextBlock("连续育成若另设总目标，命中总目标才提前结束循环。未另设时按方案的达标条件停止。",13,PacerPolishTheme.Sub),
            UmaSeedCycle.CreateGoalControls(running)}};
        root.Children.Add(PacerPolishTheme.Card(controls,14));
        return root;
    }

    public static Task ShowEditor(Window owner)=>FactorPlanPicker.ManageAsync(owner);

    internal static Window FactorEditor(JObject original,JObject catalog,Func<JObject,Task> persist)
        =>FactorPlanPicker.EditorWindow(original,catalog,null,persist);
}
