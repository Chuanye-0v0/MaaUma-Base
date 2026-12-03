using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using System;
using System.Collections.Generic;
using System.Linq;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class MaaProcessor
{
    #region 开始任务

    public class NodeAndParam
    {
        public int Index { get; set; }
        public string? Name { get; set; }
        public string? Entry { get; set; }
        public int? Count { get; set; }

        // public Dictionary<string, MaaNode>? Tasks
        // {
        //     get;
        //     set;
        // }
        public string? Param { get; set; }
        public DragItemViewModel? SourceItem { get; set; }
        public long RunId { get; set; }
    }

    private void UpdateTaskDictionary(ref MaaToken taskModels,
        List<MaaInterface.MaaInterfaceSelectOption>? options,
        List<MaaInterface.MaaInterfaceSelectAdvanced>? advanceds)
    {
        // Instance.NodeDictionary = Instance.NodeDictionary.MergeMaaNodes(taskModels);
        if (options != null)
        {
            ProcessOptions(ref taskModels, options);
        }

        if (advanceds != null)
        {
            foreach (var selectAdvanced in advanceds)
            {
                if (Interface?.Advanced?.TryGetValue(selectAdvanced.Name ?? string.Empty, out var interfaceAdvanced) == true)
                {
                    var inputValues = selectAdvanced.Data
                        .Where(kv => kv.Value != null)
                        .ToDictionary(kv => kv.Key, kv => kv.Value!);
                    selectAdvanced.PipelineOverride = interfaceAdvanced.GenerateProcessedPipeline(inputValues);
                }

                if (!string.IsNullOrWhiteSpace(selectAdvanced.PipelineOverride) && selectAdvanced.PipelineOverride != "{}")
                {
                    var param = DeserializePipelineOverrideJsonc(selectAdvanced.PipelineOverride);
                    //       Instance.NodeDictionary = Instance.NodeDictionary.MergeMaaNodes(param);
                    taskModels.Merge(param);
                }
            }
        }
    }

    /// <summary>
    /// 处理 option 列表（支持 select/switch/input 类型及子配置项）
    /// </summary>
    /// <param name="taskModels">任务参数</param>
    /// <param name="allOptions">任务的所有 option 列表</param>
    /// <param name="optionNamesToProcess">要处理的 option 名称列表（null 表示处理所有直接引用的 options）</param>
    /// <param name="processedOptions">已处理的 option 名称（避免重复处理）</param>
    private void ProcessOptions(
        ref MaaToken taskModels,
        List<MaaInterface.MaaInterfaceSelectOption> allOptions,
        List<string>? optionNamesToProcess = null,
        HashSet<string>? processedOptions = null)
    {
        processedOptions ??= new HashSet<string>();
        var currentControllerName = GetCurrentControllerNameForOptionMerge();
        var currentResourceName = ViewModel?.CurrentResource;

        // 确定要处理的 options
        IEnumerable<MaaInterface.MaaInterfaceSelectOption> optionsToProcess;

        if (optionNamesToProcess == null)
        {
            // 根级调用：处理所有 options（按顺序）
            optionsToProcess = allOptions;
        }
        else
        {
            // 递归调用：只处理指定名称的 options
            optionsToProcess = allOptions.Where(o => optionNamesToProcess.Contains(o.Name ?? string.Empty));
        }

        foreach (var selectOption in optionsToProcess)
        {
            var optionName = selectOption.Name ?? string.Empty;

            // 避免重复处理同一个 option
            if (processedOptions.Contains(optionName))
                continue;

            processedOptions.Add(optionName);

            if (Interface?.Option?.TryGetValue(optionName, out var interfaceOption) != true)
                continue;

            // v2.3.1: 不适用于当前 controller/resource 的 option 视为未激活，
            // 它自身及其子 option 都不参与 pipeline_override 合并。
            if (!MaaInterfaceActivationHelper.IsOptionApplicable(
                    Interface,
                    interfaceOption,
                    currentControllerName,
                    currentResourceName))
            {
                continue;
            }

            // 处理 checkbox 类型（多选，任务 10）
            if (interfaceOption.IsCheckbox && interfaceOption.Cases != null)
            {
                var selectedCases = selectOption.SelectedCases ?? new List<string>();
                // 按 cases 定义顺序合并所有选中 case 的 pipeline_override
                foreach (var caseItem in interfaceOption.Cases)
                {
                    if (caseItem.Name != null && selectedCases.Contains(caseItem.Name))
                    {
                        if (caseItem.PipelineOverride != null)
                        {
                            taskModels.Merge(caseItem.PipelineOverride);
                        }

                        // 递归处理被选中 case 的子配置项
                        if (caseItem.Option != null && caseItem.Option.Count > 0)
                        {
                            var unprocessedSubOptionNames = caseItem.Option
                                .Where(name => !processedOptions.Contains(name))
                                .ToList();

                            if (unprocessedSubOptionNames.Count > 0 && selectOption.SubOptions != null)
                            {
                                var subOptionsToProcess = selectOption.SubOptions
                                    .Where(s => unprocessedSubOptionNames.Contains(s.Name ?? string.Empty))
                                    .ToList();

                                if (subOptionsToProcess.Count > 0)
                                {
                                    ProcessOptions(ref taskModels, subOptionsToProcess, unprocessedSubOptionNames, processedOptions);
                                }
                            }

                            var missingSubOptionNames = unprocessedSubOptionNames
                                .Where(name => !processedOptions.Contains(name))
                                .ToList();

                            if (missingSubOptionNames.Count > 0)
                            {
                                var defaultSubOptions = CreateDefaultSelectOptions(missingSubOptionNames);
                                if (defaultSubOptions.Count > 0)
                                {
                                    ProcessOptions(ref taskModels, defaultSubOptions, missingSubOptionNames, processedOptions);
                                }
                            }
                        }
                    }
                }
            }
            // 处理 input 类型
            else if (interfaceOption.IsInput)
            {
                if ((selectOption.Data == null || selectOption.Data.Count == 0) && interfaceOption.Inputs is { Count: > 0 })
                {
                    selectOption.Data = interfaceOption.Inputs
                        .Where(input => !string.IsNullOrEmpty(input.Name))
                        .ToDictionary(input => input.Name!, input => input.Default ?? string.Empty);
                }

                // 运行前始终按最新 Data 重建，避免 UI 某些路径未刷新缓存时继续使用旧值。
                string? pipelineOverride = selectOption.PipelineOverride;
                if (selectOption.Data != null && interfaceOption.PipelineOverride != null)
                {
                    pipelineOverride = interfaceOption.GenerateProcessedPipeline(
                        selectOption.Data.Where(kv => kv.Value != null)
                            .ToDictionary(kv => kv.Key, kv => kv.Value!));
                    selectOption.PipelineOverride = pipelineOverride;
                }

                if (!string.IsNullOrWhiteSpace(pipelineOverride) && pipelineOverride != "{}")
                {
                    var param = DeserializePipelineOverrideJsonc(pipelineOverride);
                    taskModels.Merge(param);
                }
            }
            // 处理 select/switch 类型
            else if (selectOption.Index is int index
                     && interfaceOption.Cases is { } cases
                     && index >= 0
                     && index < cases.Count)
            {
                var selectedCase = cases[index];

                // 合并当前 case 的 pipeline_override
                if (selectedCase.PipelineOverride != null)
                {
                    taskModels.Merge(selectedCase.PipelineOverride);
                }

                // 只递归处理被选中 case 的子配置项（且未被处理过的）
                if (selectedCase.Option != null && selectedCase.Option.Count > 0)
                {
                    // 过滤掉已处理的
                    var unprocessedSubOptionNames = selectedCase.Option
                        .Where(name => !processedOptions.Contains(name))
                        .ToList();

                    if (unprocessedSubOptionNames.Count > 0 && selectOption.SubOptions != null)
                    {
                        // 从 selectOption.SubOptions 中获取子选项（已保存的用户选择值）
                        var subOptionsToProcess = selectOption.SubOptions
                            .Where(s => unprocessedSubOptionNames.Contains(s.Name ?? string.Empty))
                            .ToList();

                        if (subOptionsToProcess.Count > 0)
                        {
                            ProcessOptions(ref taskModels, subOptionsToProcess, unprocessedSubOptionNames, processedOptions);
                        }
                    }

                    var missingSubOptionNames = unprocessedSubOptionNames
                        .Where(name => !processedOptions.Contains(name))
                        .ToList();

                    if (missingSubOptionNames.Count > 0)
                    {
                        var defaultSubOptions = CreateDefaultSelectOptions(missingSubOptionNames);
                        if (defaultSubOptions.Count > 0)
                        {
                            ProcessOptions(ref taskModels, defaultSubOptions, missingSubOptionNames, processedOptions);
                        }
                    }
                }
            }
        }
    }

    private List<MaaInterface.MaaInterfaceSelectOption> CreateDefaultSelectOptions(IEnumerable<string> optionNames)
    {
        var result = new List<MaaInterface.MaaInterfaceSelectOption>();
        foreach (var optionName in optionNames.Distinct())
        {
            if (string.IsNullOrWhiteSpace(optionName) || Interface?.Option?.ContainsKey(optionName) != true)
                continue;

            var option = new MaaInterface.MaaInterfaceSelectOption
            {
                Name = optionName
            };
            TaskLoader.SetDefaultOptionValue(Interface, option);
            result.Add(option);
        }

        return result;
    }

    private string SerializeTaskParams(MaaToken taskModels)
    {
        // var settings = new JsonSerializerSettings
        // {
        //     Formatting = Formatting.Indented,
        //     NullValueHandling = NullValueHandling.Ignore,
        //     DefaultValueHandling = DefaultValueHandling.Ignore
        // };

        try
        {
            return taskModels.ToString();
            //     return JsonConvert.SerializeObject(taskModels.Tokens, settings);
        }
        catch (Exception)
        {
            return "{}";
        }
    }

    private NodeAndParam CreateNodeAndParam(DragItemViewModel task, int index, long runId)
    {
        var taskModels = JsonConvert.DeserializeObject<Dictionary<string, JToken>>(JsonConvert.SerializeObject(task.InterfaceItem?.PipelineOverride ?? new Dictionary<string, JToken>(), new JsonSerializerSettings()
        {
            Formatting = Formatting.Indented,
            NullValueHandling = NullValueHandling.Ignore,
            DefaultValueHandling = DefaultValueHandling.Ignore
        })).ToMaaToken();

        // PI v2.3.0 合并顺序：global_option < resource.option < controller.option < task.option
        // 1. 合并全局选项（global_option，最低优先级）
        MergeGlobalOptionParams(ref taskModels);

        // 2. 合并当前资源的全局选项参数（resource.option）
        MergeResourceOptionParams(ref taskModels);

        // 3. 合并当前控制器的选项参数（controller.option）
        MergeControllerOptionParams(ref taskModels);

        // 4. 合并任务自身的 option（task.option，最高优先级）
        UpdateTaskDictionary(ref taskModels, task.InterfaceItem?.Option, task.InterfaceItem?.Advanced);

        var taskParams = SerializeTaskParams(taskModels);
        // var settings = new JsonSerializerSettings
        // {
        //     Formatting = Formatting.Indented,
        //     NullValueHandling = NullValueHandling.Ignore,
        //     DefaultValueHandling = DefaultValueHandling.Ignore
        // };
        // var json = JsonConvert.SerializeObject(Instance.BaseNodes, settings);
        //
        // var tasks = JsonConvert.DeserializeObject<Dictionary<string, MaaNode>>(json, settings);
        // tasks = tasks.MergeMaaNodes(taskModels);
        LoggerHelper.Info($"[任务管线合并] 任务#{index} 名称=[{task.Name ?? task.InterfaceItem?.Name ?? "<未命名>"}] 入口=[{task.InterfaceItem?.Entry ?? "<空>"}] 参数={taskParams}");
        return new NodeAndParam
        {
            Index = index,
            Name = task.Name,
            Entry = task.InterfaceItem?.Entry,
            Count = task.InterfaceItem?.Repeatable == true ? (task.InterfaceItem?.RepeatCount ?? 1) : 1,
            // Tasks = tasks,
            Param = taskParams,
            SourceItem = task,
            RunId = runId
        };
    }

    /// <summary>
    /// 合并全局选项参数（global_option，最低优先级）
    /// </summary>
    private void MergeGlobalOptionParams(ref MaaToken taskModels)
    {
        var globalSelectOptions = Interface?.GlobalSelectOptions;
        if (globalSelectOptions == null || globalSelectOptions.Count == 0)
            return;

        ProcessOptions(ref taskModels, globalSelectOptions);
    }

    /// <summary>
    /// 合并当前资源的全局选项参数到任务参数中（resource.option）
    /// </summary>
    private void MergeResourceOptionParams(ref MaaToken taskModels)
    {
        // 获取当前资源
        var currentResourceName = ViewModel?.CurrentResource;
        var currentResource = ViewModel?.CurrentResources
            .FirstOrDefault(r => r.Name == currentResourceName);

        if (currentResource?.SelectOptions == null || currentResource.SelectOptions.Count == 0)
            return;

        // 查找任务列表中的资源设置项，获取用户选择的值
        var resourceOptionItem = ViewModel?.TaskItemViewModels
            .FirstOrDefault(t => t.IsResourceOptionItem && t.ResourceItem?.Name == currentResourceName);

        var selectOptions = resourceOptionItem?.ResourceItem?.SelectOptions ?? currentResource.SelectOptions;

        // 处理资源的全局选项
        ProcessOptions(ref taskModels, selectOptions);
    }

    /// <summary>
    /// 合并当前控制器的选项参数（controller.option）
    /// </summary>
    private void MergeControllerOptionParams(ref MaaToken taskModels)
    {
        var controllerType = ViewModel?.CurrentController ?? MaaControllerTypes.Adb;
        var controllerName = controllerType.ToJsonKey();
        var controllerConfig = Interface?.Controller?.FirstOrDefault(c =>
            c.Type != null && c.Type.Equals(controllerName, StringComparison.OrdinalIgnoreCase));

        var selectOptions = controllerConfig?.SelectOptions;
        if (selectOptions == null || selectOptions.Count == 0)
            return;

        ProcessOptions(ref taskModels, selectOptions);
    }

    private string? GetCurrentControllerNameForOptionMerge()
    {
        var controllerType = ViewModel?.CurrentController ?? MaaControllerTypes.None;
        return MaaInterfaceActivationHelper.ResolveControllerName(Interface, controllerType)
            ?? controllerType.ToJsonKey();
    }

    #endregion
}
