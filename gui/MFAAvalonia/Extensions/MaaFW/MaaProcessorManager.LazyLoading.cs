using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using MFAAvalonia.Helper;

namespace MFAAvalonia.Extensions.MaaFW;

public sealed partial class MaaProcessorManager
{
    /// <summary>
    /// 加载单个实例（内部方法，需在锁内调用或确保线程安全）
    /// </summary>
    private void LoadSingleInstance(string id)
    {
        if (!_instances.ContainsKey(id))
        {
            CreateInstanceInternal(id, setCurrent: false);
        }

        // 防止同一实例被重复初始化（如 LoadInstanceConfig 被调用两次）
        if (_initializedInstances.Add(id))
        {
            _instances[id].InitializeData();
        }
    }

    /// <summary>
    /// 在懒加载阶段后台恢复实例已保存的连接目标，避免首次点进页签时才补恢复。
    /// </summary>
    private static void WarmupConnectionSelection(MaaProcessor? processor)
    {
        var vm = processor?.ViewModel;
        if (vm == null)
            return;

        if (vm.CurrentController == MaaControllerTypes.PlayCover)
        {
            DispatcherHelper.PostOnMainThread(vm.TryReadPlayCoverConfig);
            return;
        }

        _ = Task.Run(() =>
        {
            try
            {
                vm.TryReadAdbDeviceFromConfig(inTask: false, refresh: false, allowAutoDetect: true);
            }
            catch (Exception ex)
            {
                LoggerHelper.Warning($"[懒加载] 预热实例连接目标失败：实例={processor?.InstanceId}，原因={ex.Message}");
            }
        });
    }

    /// <summary>
    /// 懒加载第二阶段：加载当天有定时任务的实例
    /// </summary>
    public void LoadScheduledInstances()
    {
        var timerModel = MFAAvalonia.ViewModels.Other.TimerModel.Instance;
        var scheduledInstanceIds = new HashSet<string>();

        var now = DateTime.Now;
        foreach (var timer in timerModel.Timers)
        {
            if (timer.IsOn
                && timer.ScheduleConfig.ShouldTrigger(now)
                && !string.IsNullOrEmpty(timer.TimerConfig))
            {
                scheduledInstanceIds.Add(timer.TimerConfig);
            }
        }

        lock (_lock)
        {
            var loaded = new List<string>();
            foreach (var id in _pendingInstanceIds)
            {
                if (scheduledInstanceIds.Contains(id))
                {
                    LoadSingleInstance(id);
                    if (_instances.TryGetValue(id, out var processor))
                    {
                        WarmupConnectionSelection(processor);
                    }
                    loaded.Add(id);
                }
            }

            foreach (var id in loaded)
                _pendingInstanceIds.Remove(id);
        }
    }

    /// 懒加载第三阶段：逐个加载剩余实例
    /// </summary>
    public async Task LoadRemainingInstancesAsync()
    {
        // 获取 preset 列表用于自动应用（如果是基于 preset 创建的初始实例）
        var presets = MaaProcessor.Interface?.Preset;

        while (true)
        {
            string? nextId = null;
            int presetIndex = -1;
            MaaProcessor? processor = null;

            lock (_lock)
            {
                if (_pendingInstanceIds.Count == 0)
                {
                    return;
                }

                nextId = _pendingInstanceIds[0];
                _pendingInstanceIds.RemoveAt(0);

                LoadSingleInstance(nextId);
                _instances.TryGetValue(nextId, out processor);

                // 检查是否有对应的 preset 索引
                if (_instancePresetIndexes.TryGetValue(nextId, out var idx))
                {
                    presetIndex = idx;
                }
            }

            // 如果实例有对应的 preset，应用它
            if (presetIndex >= 0 && presets is { Count: > 0 } && presetIndex < presets.Count && processor?.ViewModel != null)
            {
                var preset = presets[presetIndex];
                DispatcherHelper.PostOnMainThread(() =>
                {
                    processor.ViewModel.ApplyPresetCommand.Execute(preset);
                    ApplyPresetSettings(processor, preset, presetIndex);
                });
            }

            WarmupConnectionSelection(processor);

            // 每加载一个实例后等待0.5秒，缓慢加载避免卡UI
            await Task.Delay(500);
        }
    }


    /// <summary>
    /// 检查实例是否已加载
    /// </summary>
    public bool IsInstanceLoaded(string instanceId)
    {
        lock (_lock)
        {
            return _instances.ContainsKey(instanceId);
        }
    }

    /// <summary>
    /// 确保指定实例已加载（按需加载）
    /// </summary>
    public void EnsureInstanceLoaded(string instanceId)
    {
        lock (_lock)
        {
            if (!_instances.ContainsKey(instanceId))
            {
                LoadSingleInstance(instanceId);
                _pendingInstanceIds.Remove(instanceId);
            }
        }
    }

    /// <summary>
    /// 获取所有实例ID和名称（包括尚未加载的），供定时器UI使用
    /// </summary>
    public List<(string Id, string Name)> GetAllInstanceIdsAndNames()
    {
        lock (_lock)
        {
            var result = new List<(string, string)>();
            foreach (var id in _instanceOrder)
            {
                var name = _instanceNames.TryGetValue(id, out var n) ? n : id;
                result.Add((id, name));
            }
            return result;
        }
    }

    public string? ResolveInstanceId(string selector)
    {
        if (string.IsNullOrWhiteSpace(selector)) return null;

        lock (_lock)
        {
            return _instanceOrder.FirstOrDefault(id =>
                       id.Equals(selector, StringComparison.OrdinalIgnoreCase))
                   ?? _instanceOrder.FirstOrDefault(id =>
                       _instanceNames.TryGetValue(id, out var name)
                       && name.Equals(selector, StringComparison.OrdinalIgnoreCase));
        }
    }

    /// <summary>
    /// 启动懒加载流程（三阶段）
    /// </summary>
    public async System.Threading.Tasks.Task StartLazyLoadingAsync()
    {
        try
        {
            // 阶段2：加载当天有定时任务的实例
            LoadScheduledInstances();
            LoggerHelper.Info("[懒加载] 已加载当天有定时任务的实例");

            // 让UI有时间响应
            await System.Threading.Tasks.Task.Delay(100);

            // 阶段3：逐个加载剩余实例
            await LoadRemainingInstancesAsync();
            LoggerHelper.Info("[懒加载] 所有实例加载完成");
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"[懒加载] 加载实例失败: {ex}");
        }
    }
}
