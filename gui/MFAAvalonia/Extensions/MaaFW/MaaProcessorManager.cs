using System;
using System.Collections.Generic;
using System.Linq;
using MFAAvalonia.Configuration;
using MFAAvalonia.Helper;
using MFAAvalonia.ViewModels.Pages;

namespace MFAAvalonia.Extensions.MaaFW;

public sealed partial class MaaProcessorManager
{
    private static readonly Lazy<MaaProcessorManager> LazyInstance = new(() => new MaaProcessorManager());
    public static MaaProcessorManager Instance => LazyInstance.Value;
    public static bool IsInstanceCreated => LazyInstance.IsValueCreated;

    private readonly Dictionary<string, MaaProcessor> _instances = new();
    private readonly Dictionary<string, string> _instanceNames = new();
    private readonly List<string> _instanceOrder = new();
    private readonly Dictionary<string, TaskQueueViewModel> _viewModels = new();
    private readonly HashSet<string> _initializedInstances = new();
    private readonly Dictionary<string, int> _instancePresetIndexes = new(); // 存储实例对应的 preset 索引
    private readonly object _lock = new();

    public MaaProcessor Current { get; private set; }

    private MaaProcessorManager()
    {
        // 构造函数初始化默认状态，后续 LoadInstanceConfig 可覆盖
        // 注意：不调用 SetValue 写磁盘，避免每次启动都创建 default.json
        // 导致 ScanUnregisteredInstanceFiles 误将其识别为新实例
        Current = CreateInstanceInternal("default", setCurrent: true);
        var defaultName = $"{LangKeys.Config.ToLocalization()} 1";
        _instanceNames["default"] = defaultName;
        _instanceOrder.Add("default");
    }

    public IReadOnlyCollection<MaaProcessor> Instances
    {
        get
        {
            lock (_lock)
            {
                var list = new List<MaaProcessor>();
                // 按顺序添加
                foreach (var id in _instanceOrder)
                {
                    if (_instances.TryGetValue(id, out var processor))
                    {
                        list.Add(processor);
                    }
                }
                // 添加可能遗漏的（不在_instanceOrder中的）
                foreach (var kvp in _instances)
                {
                    if (!_instanceOrder.Contains(kvp.Key))
                    {
                        list.Add(kvp.Value);
                    }
                }
                return list.AsReadOnly();
            }
        }
    }

    public MaaProcessor CreateInstance(bool setCurrent = true)
    {
        return CreateInstance(CreateUniqueId(), setCurrent);
    }

    public MaaProcessor CreateInstance(string instanceId, bool setCurrent = true)
    {
        if (string.IsNullOrWhiteSpace(instanceId))
        {
            instanceId = CreateUniqueId();
        }

        var processor = CreateInstanceInternal(instanceId, setCurrent);

        lock (_lock)
        {
            if (!_instanceOrder.Contains(instanceId))
            {
                _instanceOrder.Add(instanceId);
                if (!_instanceNames.ContainsKey(instanceId))
                {
                    var name = InstanceConfiguration.ReadValueFromFile(instanceId, ConfigurationKeys.InstanceName);
                    if (string.IsNullOrWhiteSpace(name))
                    {
                        var configName = LangKeys.Config.ToLocalization();
                        var nextNumber = GetNextInstanceNumber();
                        name = $"{configName} {nextNumber}";
                    }

                    _instanceNames[instanceId] = name;
                    processor.InstanceConfiguration.SetValue(ConfigurationKeys.InstanceName, name);
                }
                SaveInstanceConfig();
            }
        }

        return processor;
    }

    public bool TryGetInstance(string instanceId, out MaaProcessor processor)
    {
        lock (_lock)
        {
            return _instances.TryGetValue(instanceId, out processor!);
        }
    }

    public bool SwitchCurrent(string instanceId)
    {
        lock (_lock)
        {
            if (!_instances.TryGetValue(instanceId, out var processor))
                return false;

            Current = processor;

            SaveInstanceConfig();
        }

        return true;
    }

    public void PersistCurrentSelection()
    {
        lock (_lock)
        {
            SaveInstanceConfig();
        }
    }

    private MaaProcessor CreateInstanceInternal(string instanceId, bool setCurrent)
    {
        lock (_lock)
        {
            if (_instances.TryGetValue(instanceId, out var existing))
            {
                if (setCurrent)
                {
                    Current = existing;
                }

                return existing;
            }

            var vm = new TaskQueueViewModel(instanceId);
            var processor = vm.Processor;
            _viewModels[instanceId] = vm;
            _instances[instanceId] = processor;

            if (setCurrent)
            {
                Current = processor;
            }

            return processor;
        }
    }

    private string CreateUniqueId()
    {
        string id;
        lock (_lock)
        {
            do
            {
                id = CreateInstanceId();
            } while (_instances.ContainsKey(id));
        }

        return id;
    }

    public static string CreateInstanceId()
    {
        var id = Guid.NewGuid().ToString("N");
        return id.Length > 8 ? id[..8] : id;
    }

    /// <summary>
    /// 获取下一个可用的实例编号
    /// </summary>
    private int GetNextInstanceNumber()
    {
        var configName = LangKeys.Config.ToLocalization();
        var usedNumbers = new HashSet<int>();

        foreach (var name in _instanceNames.Values)
        {
            if (name.StartsWith(configName))
            {
                var suffix = name[configName.Length..].Trim();
                if (int.TryParse(suffix, out var num))
                {
                    usedNumbers.Add(num);
                }
            }
        }

        // 找到最小的未使用编号
        var next = 1;
        while (usedNumbers.Contains(next))
            next++;
        return next;
    }

    private string CreateDefaultInstanceName()
    {
        return $"{LangKeys.Config.ToLocalization()} {GetNextInstanceNumber()}";
    }

    public MFAAvalonia.ViewModels.Pages.TaskQueueViewModel? GetViewModel(string instanceId)
    {
        lock (_lock)
        {
            if (_viewModels.TryGetValue(instanceId, out var vm))
                return vm;

            // 已被移除的实例不再自动创建
            if (!_instanceOrder.Contains(instanceId))
                return null;

            vm = new MFAAvalonia.ViewModels.Pages.TaskQueueViewModel(instanceId);
            _viewModels[instanceId] = vm;
            _instances[instanceId] = vm.Processor;
            return vm;
        }
    }

    public string GetInstanceName(string instanceId)
    {
        lock (_lock)
        {
            if (_instanceNames.TryGetValue(instanceId, out var name))
                return name;
            return instanceId;
        }
    }

    public void SetInstanceName(string instanceId, string name)
    {
        lock (_lock)
        {
            _instanceNames[instanceId] = name;
            // 写入实例独立配置文件
            if (_instances.TryGetValue(instanceId, out var processor))
            {
                processor.InstanceConfiguration.SetValue(ConfigurationKeys.InstanceName, name);
            }
        }
    }

    public bool RemoveInstance(string instanceId)
    {
        lock (_lock)
        {
            if (_instances.Count <= 1)
                return false; // 不能删除最后一个实例

            if (_instances.TryGetValue(instanceId, out var processor))
            {
                // 如果删除的是当前实例，切换到其他实例
                if (Current.InstanceId == instanceId)
                {
                    var otherId = _instanceOrder.FirstOrDefault(id => id != instanceId)
                        ?? _instances.Keys.FirstOrDefault(k => k != instanceId);

                    if (otherId != null && _instances.TryGetValue(otherId, out var other))
                    {
                        Current = other;
                    }
                }

                // 删除实例独立配置文件 config/instances/{id}.json
                processor.InstanceConfiguration.DeleteConfigFile();

                if (_viewModels.TryGetValue(instanceId, out var viewModel))
                {
                    viewModel.Dispose();
                }

                processor.Dispose();
                _instances.Remove(instanceId);
                _instanceNames.Remove(instanceId);
                _instanceOrder.Remove(instanceId);
                _viewModels.Remove(instanceId);

                SaveInstanceConfig();
                return true;
            }
        }
        return false;
    }

    private void SaveInstanceConfig(bool saveLastActive = true)
    {
        // 使用 _instanceOrder 作为实例列表源，因为迁移阶段实例已注册到 _instanceOrder 但尚未创建到 _instances
        var list = string.Join(",", _instanceOrder);
        var order = string.Join(",", _instanceOrder);

        GlobalConfiguration.SetValue(ConfigurationKeys.InstanceList, list);
        GlobalConfiguration.SetValue(ConfigurationKeys.InstanceOrder, order);

        if (!saveLastActive || Current == null)
            return;

        var lastActiveName = _instanceNames.TryGetValue(Current.InstanceId, out var name)
            ? name
            : Current.InstanceId;

        GlobalConfiguration.SetValue(ConfigurationKeys.LastActiveInstance, Current.InstanceId);
        GlobalConfiguration.SetValue(ConfigurationKeys.LastActiveInstanceName, lastActiveName);
    }

    /// <summary>
    /// 更新实例顺序（拖拽排序后调用）
    /// </summary>
    public void UpdateInstanceOrder(IEnumerable<string> orderedIds)
    {
        lock (_lock)
        {
            _instanceOrder.Clear();
            foreach (var id in orderedIds)
            {
                if (_instances.ContainsKey(id) || _pendingInstanceIds.Contains(id))
                    _instanceOrder.Add(id);
            }
            SaveInstanceConfig();
        }
    }

    /// <summary>
    /// 需要延迟加载的实例ID列表
    /// </summary>
    private readonly List<string> _pendingInstanceIds = new();
}
