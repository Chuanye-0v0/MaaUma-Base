using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using MFAAvalonia.Configuration;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.Converters;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Extensions.MaaFW;

public sealed partial class MaaProcessorManager
{
    private static bool TryValidateInstanceFile(string instanceId, out string reason)
    {
        var filePath = Path.Combine(InstanceConfiguration.InstancesDir, $"{instanceId}.json");
        reason = string.Empty;

        try
        {
            if (!File.Exists(filePath))
            {
                reason = "实例文件不存在";
                return false;
            }

            var json = File.ReadAllText(filePath);
            if (string.IsNullOrWhiteSpace(json))
            {
                reason = "实例文件为空";
                return false;
            }

            var token = JToken.Parse(json);
            if (token is not JObject root)
            {
                reason = "实例文件根节点不是 JSON 对象";
                return false;
            }

            if (root.TryGetValue(ConfigurationKeys.InstanceName, out var instanceNameToken)
                && instanceNameToken.Type is not JTokenType.String and not JTokenType.Null)
            {
                reason = $"{ConfigurationKeys.InstanceName} 字段类型无效: {instanceNameToken.Type}";
                return false;
            }

            if (root.TryGetValue(ConfigurationKeys.TaskItems, out var taskItemsToken)
                && taskItemsToken.Type is not JTokenType.Array and not JTokenType.Null)
            {
                reason = $"{ConfigurationKeys.TaskItems} 字段类型无效: {taskItemsToken.Type}";
                return false;
            }

            if (root.TryGetValue(ConfigurationKeys.CurrentTasks, out var currentTasksToken)
                && currentTasksToken.Type is not JTokenType.Array and not JTokenType.Null)
            {
                reason = $"{ConfigurationKeys.CurrentTasks} 字段类型无效: {currentTasksToken.Type}";
                return false;
            }

            return true;
        }
        catch (JsonException ex)
        {
            reason = $"JSON 解析失败: {ex.Message}";
            return false;
        }
        catch (Exception ex)
        {
            reason = $"读取实例文件失败: {ex.Message}";
            return false;
        }
    }

    private static bool IsBootstrapDefaultInstance(string instanceId)
    {
        var filePath = Path.Combine(InstanceConfiguration.InstancesDir, $"{instanceId}.json");
        if (!File.Exists(filePath))
            return false;

        try
        {
            var token = JToken.Parse(File.ReadAllText(filePath));
            if (token is not JObject root)
                return false;

            if (root.TryGetValue(ConfigurationKeys.InstanceName, out var instanceNameToken)
                && !string.IsNullOrWhiteSpace(instanceNameToken?.ToString()))
            {
                return false;
            }

            if (root.TryGetValue(ConfigurationKeys.TaskItems, out var taskItemsToken)
                && taskItemsToken.Type == JTokenType.Array
                && taskItemsToken.HasValues)
            {
                return false;
            }

            return true;
        }
        catch
        {
            return false;
        }
    }

    public void LoadInstanceConfig()
    {
        // 先迁移旧的 mfa_*.json 配置文件
        MigrateLegacyConfigs();

        // 先扫描 instances 目录，获取实际存在的实例文件（这是真实情况）
        var scannedIds = ScanAllInstanceFiles();
        LoggerHelper.Info($"[调试] instances 目录中实际存在的实例文件数量: {scannedIds.Count}, ID列表: [{string.Join(", ", scannedIds)}]");

        // 构造函数创建的临时 default 实例可能因为大小写不一致被写成 Default.json/default.json。
        // 只有明确属于“仅含启动占位数据”的 bootstrap default 文件才允许清理；
        // 否则用户真实使用 default 作为实例 ID 时会被误删。
        var defaultIds = scannedIds
            .Where(id => string.Equals(id, "default", StringComparison.OrdinalIgnoreCase))
            .ToList();
        var bootstrapDefaultIds = defaultIds
            .Where(IsBootstrapDefaultInstance)
            .ToList();
        if (bootstrapDefaultIds.Count > 0
            && scannedIds.Any(id => !string.Equals(id, "default", StringComparison.OrdinalIgnoreCase)))
        {
            LoggerHelper.Info($"[调试] 检测到 {bootstrapDefaultIds.Count} 个临时 default 实例文件，正在删除...");
            foreach (var tempDefaultId in bootstrapDefaultIds)
            {
                DeleteBootstrapFileIfPossible(tempDefaultId);
            }

            scannedIds.RemoveAll(id => bootstrapDefaultIds.Contains(id));
        }
        else if (defaultIds.Count > 0
                 && scannedIds.Any(id => !string.Equals(id, "default", StringComparison.OrdinalIgnoreCase)))
        {
            LoggerHelper.Info("[调试] 检测到存在其他实例的 default 实例文件，但其包含真实配置，已保留");
        }

        if (scannedIds.Count == 1
            && string.Equals(scannedIds[0], "default", StringComparison.OrdinalIgnoreCase)
            && IsBootstrapDefaultInstance(scannedIds[0]))
        {
            LoggerHelper.Info("[调试] 检测到仅包含临时启动数据的 default 实例文件，按首次启动处理");
            DeleteBootstrapFileIfPossible(scannedIds[0]);

            scannedIds.Clear();
        }

        var ids = scannedIds.ToArray();

        // 如果没有任何实例配置，检查是否有 preset，基于 preset 创建初始实例
        if (ids.Length == 0)
        {
            if (MaaProcessor.Interface == null)
            {
                LoggerHelper.Info("MaaProcessor.Interface 为 null，正在读取...");
                MaaProcessor.ReadInterface();
            }

            LoggerHelper.Info($"MaaProcessor.Interface.Preset 数量: {MaaProcessor.Interface?.Preset?.Count ?? 0}");

            // 检查是否存在 preset 定义
            if (MaaProcessor.Interface?.Preset is { Count: > 0 } presets)
            {
                LoggerHelper.Info($"[初始化] 未找到实例配置，将基于 {presets.Count} 个 preset 创建初始实例");

                lock (_lock)
                {
                    // 清理构造函数创建的 default 实例
                    if (_instances.TryGetValue("default", out var defaultProcessor))
                    {
                        defaultProcessor.InstanceConfiguration.DeleteConfigFile();
                        defaultProcessor.Dispose();
                        _instances.Remove("default");
                        _instanceNames.Remove("default");
                        _instanceOrder.Remove("default");
                    }
                    // 为每个 preset 创建一个实例
                    for (int i = 0; i < presets.Count; i++)
                    {
                        var preset = presets[i];
                        var instanceId = CreateUniqueId();
                        var instanceName = LanguageHelper.GetLocalizedDisplayName(
                            preset.Label,
                            preset.Name ?? $"{LangKeys.Config.ToLocalization()} {_instanceOrder.Count + 1}");

                        _instanceNames[instanceId] = instanceName;
                        _instanceOrder.Add(instanceId);
                        _instancePresetIndexes[instanceId] = i; // 记录 preset 索引

                        // 创建实例对象
                        var processor = CreateInstanceInternal(instanceId, setCurrent: false);

                        // 保存实例名称到配置文件
                        processor.InstanceConfiguration.SetValue(ConfigurationKeys.InstanceName, instanceName);
                        ApplyPresetSettings(processor, preset, i);
                        // 先应用 preset，再写入专属配置，避免 preset 命令覆盖模板设置。

                        LoggerHelper.Info($"[初始化] 基于 preset '{preset.Name}' 创建实例 {instanceId} (显示名称: {instanceName})");
                    }


                    // 加载第一个实例作为当前活跃实例
                    if (_instanceOrder.Count > 0)
                    {
                        var firstId = _instanceOrder[0];
                        LoadSingleInstance(firstId);
                        Current = _instances[firstId];
                        SaveInstanceConfig();

                        // 应用对应的 preset 到该实例
                        var firstPreset = presets[0];
                        if (Current.ViewModel != null)
                        {
                            DispatcherHelper.PostOnMainThread(() =>
                            {
                                Current.ViewModel.ApplyPresetCommand.Execute(firstPreset);
                                ApplyPresetSettings(Current, firstPreset, 0);
                            });
                        }

                        // 收集剩余待加载的实例ID
                        _pendingInstanceIds.Clear();
                        for (int i = 1; i < _instanceOrder.Count; i++)
                        {
                            _pendingInstanceIds.Add(_instanceOrder[i]);
                        }

                    }

                    return;
                }
            }

            // 如果没有 preset，继续使用 default 实例，并将其作为真正的初始实例持久化。
            // 否则本次启动虽然看起来已有“默认配置”，但重启后因为磁盘上仍无实例文件，
            // 一旦 interface 后续新增 preset，就会被误判为“首次初始化”，从而被 preset 替换。
            LoggerHelper.Info("没有 preset，将继续使用默认的 default 实例并持久化到配置");

            lock (_lock)
            {
                if (!_instanceOrder.Contains("default"))
                    _instanceOrder.Add("default");

                if (!_instanceNames.ContainsKey("default"))
                    _instanceNames["default"] = $"{LangKeys.Config.ToLocalization()} 1";

                LoadSingleInstance("default");
                Current = _instances["default"];
                Current.InstanceConfiguration.SetValue(ConfigurationKeys.InstanceName, _instanceNames["default"]);
                SaveInstanceConfig();
                _pendingInstanceIds.Clear();
            }

            return;
        }
        lock (_lock)
        {
            if (MaaProcessor.Interface == null)
            {
                MaaProcessor.ReadInterface();
            }

            var validIds = new HashSet<string>(ids, StringComparer.OrdinalIgnoreCase);

            foreach (var staleId in _instanceNames.Keys.Where(id => !validIds.Contains(id)).ToList())
                _instanceNames.Remove(staleId);

            foreach (var staleId in _instancePresetIndexes.Keys.Where(id => !validIds.Contains(id)).ToList())
                _instancePresetIndexes.Remove(staleId);

            // 1. 恢复顺序和名称（不创建实例）
            var orderStr = GlobalConfiguration.GetValue(ConfigurationKeys.InstanceOrder, "");
            _instanceOrder.Clear();
            if (!string.IsNullOrEmpty(orderStr))
            {
                var orders = orderStr.Split(',', StringSplitOptions.RemoveEmptyEntries);
                foreach (var o in orders)
                {
                    if (ids.Contains(o))
                        _instanceOrder.Add(o);
                }
            }

            foreach (var id in ids)
            {
                if (!_instanceOrder.Contains(id))
                    _instanceOrder.Add(id);

                // 优先从实例独立配置文件读取名称
                var name = InstanceConfiguration.ReadValueFromFile(id, ConfigurationKeys.InstanceName);
                var migratedFromGlobal = false;
                if (string.IsNullOrEmpty(name))
                {
                    // 回退：从全局配置的旧格式读取（兼容迁移）
                    var nameKey = string.Format(ConfigurationKeys.InstanceNameTemplate, id);
                    name = GlobalConfiguration.GetValue(nameKey, "");
                    if (!string.IsNullOrEmpty(name))
                        migratedFromGlobal = true;
                }

                if (!string.IsNullOrEmpty(name))
                {
                    _instanceNames[id] = name;
                    // 如果是从全局配置回退读取的，写入实例文件完成迁移
                    if (migratedFromGlobal)
                    {
                        BackfillInstanceNameIfPossible(id, name);
                    }
                }
                else if (!_instanceNames.ContainsKey(id))
                {
                    name = CreateDefaultInstanceName();
                    _instanceNames[id] = name;

                    BackfillInstanceNameIfPossible(id, name);
                }
            }

            // 先仅同步实例列表/顺序，避免在读取上次活跃实例前把其覆盖掉
            SaveInstanceConfig(false);

            // 2. 清理不在配置中的实例（含磁盘文件，防止构造函数创建的临时实例残留）
            var toRemove = _instances.Keys.Where(k => !validIds.Contains(k)).ToList();
            foreach (var key in toRemove)
            {
                if (_instances.TryGetValue(key, out var p))
                {
                    p.InstanceConfiguration.DeleteConfigFile();
                    p.Dispose();
                    _instances.Remove(key);
                    _instanceNames.Remove(key);
                }
            }

            // 3. 优先加载 ActiveTab 实例
            var lastActive = GlobalConfiguration.GetValue(ConfigurationKeys.LastActiveInstance, "");
            if (string.IsNullOrWhiteSpace(lastActive) || !validIds.Contains(lastActive))
            {
                var lastActiveName = GlobalConfiguration.GetValue(ConfigurationKeys.LastActiveInstanceName, "");
                if (!string.IsNullOrWhiteSpace(lastActiveName))
                {
                    var matchedIdByName = _instanceOrder.FirstOrDefault(id =>
                        validIds.Contains(id)
                        && _instanceNames.TryGetValue(id, out var instanceName)
                        && instanceName.Equals(lastActiveName, StringComparison.OrdinalIgnoreCase));

                    if (!string.IsNullOrWhiteSpace(matchedIdByName))
                        lastActive = matchedIdByName;
                }
            }

            if (string.IsNullOrWhiteSpace(lastActive) || !validIds.Contains(lastActive))
                lastActive = _instanceOrder.FirstOrDefault() ?? ids[0];

            // 支持 -c/-i/--instance 按实例 ID 或名称激活实例。
            if (AppRuntime.RequestedInstance is { } instanceSelector)
            {
                var matchedId = _instanceOrder.FirstOrDefault(id =>
                                    id.Equals(instanceSelector, StringComparison.OrdinalIgnoreCase))
                                ?? _instanceOrder.FirstOrDefault(id =>
                                    _instanceNames.TryGetValue(id, out var name)
                                    && name.Equals(instanceSelector, StringComparison.OrdinalIgnoreCase));
                if (matchedId != null)
                    lastActive = matchedId;
            }

            LoadSingleInstance(lastActive);
            Current = _instances[lastActive];
            SaveInstanceConfig();

            // 4. 收集剩余待加载的实例ID
            _pendingInstanceIds.Clear();
            foreach (var id in _instanceOrder)
            {
                if (id != lastActive && validIds.Contains(id))
                    _pendingInstanceIds.Add(id);
            }

        }
    }
    /// <summary>
    /// 扫描 config/instances/ 目录，返回所有实例文件的 ID
    /// </summary>
    private static List<string> ScanAllInstanceFiles()
    {
        var instanceIds = new List<string>();
        if (!Directory.Exists(InstanceConfiguration.InstancesDir))
            return instanceIds;

        foreach (var file in Directory.EnumerateFiles(InstanceConfiguration.InstancesDir, "*.json"))
        {
            var id = Path.GetFileNameWithoutExtension(file);
            if (!string.IsNullOrWhiteSpace(id))
            {
                if (TryValidateInstanceFile(id, out var reason))
                {
                    instanceIds.Add(id);
                }
                else
                {
                    LoggerHelper.Error($"[实例加载] 已排除异常实例文件: {file}，原因: {reason}");
                }
            }
        }
        return instanceIds;
    }

    private static void ApplyPresetSettings(MaaProcessor processor, MaaInterface.MaaInterfacePreset? preset, int presetIndex = -1)
    {
        var settings = new Dictionary<string, object>();
        foreach (var value in ConfigurationManager.GetTemplateSettings())
            settings[value.Key] = value.Value;
        if (ConfigurationManager.Current.Config.TryGetValue(ConfigurationKeys.EnableLiveView, out var globalLiveView))
            settings[ConfigurationKeys.EnableLiveView] = globalLiveView;
        if (ConfigurationManager.Current.Config.TryGetValue(ConfigurationKeys.LiveViewRefreshRate, out var globalRefreshRate))
            settings[ConfigurationKeys.LiveViewRefreshRate] = globalRefreshRate;

        // preset 专属值优先于全局默认值。
        var presetSettings = presetIndex >= 0
            ? ConfigurationManager.GetPresetSettings(presetIndex, preset?.Name, preset?.Label, preset?.DisplayName)
            : ConfigurationManager.GetPresetSettings(preset?.Name, preset?.Label, preset?.DisplayName);
        foreach (var value in presetSettings)
            settings[value.Key] = value.Value;

        if (settings.Count == 0)
        {
            LoggerHelper.Info($"[初始化] preset '{preset?.Name}' 未找到专属配置");
            return;
        }

        processor.InstanceConfiguration.SetValues(settings);
        LoggerHelper.Info($"[初始化] preset '{preset?.Name}' 已写入 {settings.Count} 项实例配置");

        // TaskQueueViewModel 读取这些值发生在实例构造时；同步刷新可见属性，
        // 使首次按 preset 初始化时立即反映模板配置。
        if (settings.TryGetValue(ConfigurationKeys.EnableLiveView, out var liveView)
            && bool.TryParse(liveView?.ToString(), out var enableLiveView)
            && processor.ViewModel != null)
        {
            processor.ViewModel.EnableLiveView = enableLiveView;
        }

        if (settings.TryGetValue(ConfigurationKeys.LiveViewRefreshRate, out var refreshRate)
            && double.TryParse(refreshRate?.ToString(), out var rate)
            && processor.ViewModel != null)
        {
            processor.ViewModel.LiveViewRefreshRate = rate;
        }
    }

    /// <summary>
    /// 扫描 config/instances/ 目录，返回未在已注册列表中的实例 ID
    /// </summary>
    private static List<string> ScanUnregisteredInstanceFiles(string[] registeredIds)
    {
        var extra = new List<string>();
        if (!Directory.Exists(InstanceConfiguration.InstancesDir))
            return extra;

        var knownSet = new HashSet<string>(registeredIds, StringComparer.OrdinalIgnoreCase);
        foreach (var file in Directory.EnumerateFiles(InstanceConfiguration.InstancesDir, "*.json"))
        {
            var id = Path.GetFileNameWithoutExtension(file);
            if (!string.IsNullOrWhiteSpace(id) && !knownSet.Contains(id))
            {
                if (TryValidateInstanceFile(id, out var reason))
                {
                    extra.Add(id);
                    LoggerHelper.Info($"[扫描] 发现未注册的实例配置文件: {id}，将自动加载");
                }
                else
                {
                    LoggerHelper.Error($"[实例加载] 已排除异常实例文件: {file}，原因: {reason}");
                }
            }
        }
        return extra;
    }

    private static void DeleteBootstrapFileIfPossible(string instanceId)
    {
        try
        {
            var path = Path.Combine(InstanceConfiguration.InstancesDir, $"{instanceId}.json");
            if (File.Exists(path))
                File.Delete(path);
        }
        catch
        {
            // 文件删除失败时，扫描仍会跳过这个临时实例。
            return;
        }
    }

    private static void BackfillInstanceNameIfPossible(string id, string name)
    {
        try
        {
            var instanceFilePath = Path.Combine(InstanceConfiguration.InstancesDir, $"{id}.json");
            var data = File.Exists(instanceFilePath)
                ? JsonHelper.LoadJson(instanceFilePath, new Dictionary<string, object>())
                : new Dictionary<string, object>();
            data[ConfigurationKeys.InstanceName] = name;
            JsonHelper.SaveJson(instanceFilePath, data,
                new MaaInterfaceSelectAdvancedConverter(false),
                new MaaInterfaceSelectOptionConverter(false));
        }
        catch
        {
            // 名称已在内存中恢复，回填文件失败时继续加载。
            return;
        }
    }
}
