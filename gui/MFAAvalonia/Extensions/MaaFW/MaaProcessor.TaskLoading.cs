using MFAAvalonia.Configuration;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.ValueType;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class MaaProcessor
{
    #region MaaTasker初始化

    private async Task<bool> RunPreTasksAsync(CancellationToken token)
    {
        if (Interface?.PreTask is not { Count: > 0 }) return false;
        var controllerName = ViewModel?.GetCurrentControllerName()
            ?? MaaInterfaceActivationHelper.ResolveControllerName(
                Interface, ViewModel?.CurrentController ?? MaaControllerTypes.None)
            ?? ViewModel?.CurrentController.ToJsonKey();
        var resourceName = ViewModel?.CurrentResource;
        var executed = false;

        foreach (var preTask in Interface.PreTask)
        {
            if (string.IsNullOrWhiteSpace(preTask.Exec))
                throw new InvalidDataException("pretask.exec is required");
            if (preTask.Controller is { Count: > 0 }
                && !preTask.Controller.Any(name => string.Equals(name, controllerName, StringComparison.OrdinalIgnoreCase))) continue;
            if (preTask.Resource is { Count: > 0 }
                && !preTask.Resource.Any(name => string.Equals(name, resourceName, StringComparison.OrdinalIgnoreCase))) continue;

            var exec = MaaInterface.ReplacePlaceholder(preTask.Exec, ResourceBase) ?? preTask.Exec;
            var info = new ProcessStartInfo
            {
                FileName = exec,
                WorkingDirectory = ResourceBase,
                UseShellExecute = false,
                CreateNoWindow = true
            };
            foreach (var arg in preTask.Args ?? []) info.ArgumentList.Add(arg);
            if (preTask.Option is { Count: > 0 })
                info.ArgumentList.Add(BuildPreTaskOptionJson(preTask.Option, controllerName, resourceName));

            LoggerHelper.Info($"执行 pretask：{preTask.Name ?? preTask.Exec}");
            executed = true;
            await RunPreTaskProcessAsync(info, preTask.Name ?? preTask.Exec, token, TimeSpan.FromSeconds(30));
        }

        return executed;
    }

    internal static async Task RunPreTaskProcessAsync(ProcessStartInfo info, string name,
        CancellationToken token, TimeSpan guardTimeout)
    {
        token.ThrowIfCancellationRequested();
        var guard = name == "D1LocalPreflight" && info.ArgumentList.Contains("--guard");
        using var process = Process.Start(info) ?? throw new InvalidOperationException($"无法启动 pretask: {name}");
        if (guard)
        {
            // Only this one-shot check and its own worker belong to us. Never
            // terminate a panel, another instance's agent or the device itself.
            using var deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
            deadline.CancelAfter(guardTimeout);
            try
            {
                await process.WaitForExitAsync(deadline.Token);
            }
            catch (OperationCanceledException)
            {
                try
                {
                    if (!process.HasExited) process.Kill(entireProcessTree: true);
                    await process.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(2));
                }
                catch (InvalidOperationException) when (process.HasExited) { }
                token.ThrowIfCancellationRequested();
                throw new TimeoutException("日活启动检查超时，未开始任务。请检查面板与日活组件是否配套。");
            }
            token.ThrowIfCancellationRequested();
            if (process.ExitCode == 78)
                throw new InvalidOperationException("日活启动检查未通过，组件与面板版本不匹配，未启动任务。请重新安装同一版本的完整包。");
        }
        else
            await process.WaitForExitAsync(token);
        if (process.ExitCode != 0)
            throw new InvalidOperationException($"pretask '{name}' exited with code {process.ExitCode}");
    }

    private string BuildPreTaskOptionJson(IEnumerable<string> optionNames, string? controllerName, string? resourceName)
    {
        var result = new JObject();
        var selected = ViewModel?.TaskItemViewModels
            .SelectMany(item => item.IsResourceOptionItem
                ? item.ResourceItem?.SelectOptions ?? []
                : item.InterfaceItem?.Option ?? [])
            .Where(option => !string.IsNullOrWhiteSpace(option.Name))
            .GroupBy(option => option.Name!)
            .ToDictionary(group => group.Key, group => group.First())
            ?? new Dictionary<string, MaaInterface.MaaInterfaceSelectOption>();

        foreach (var name in optionNames)
        {
            if (Interface?.Option?.TryGetValue(name, out var definition) != true) continue;
            if (!MaaInterfaceActivationHelper.IsOptionApplicable(Interface, definition, controllerName, resourceName)) continue;
            selected.TryGetValue(name, out var value);
            if (definition.IsCheckbox)
                result[name] = JToken.FromObject(value?.SelectedCases ?? definition.DefaultCases ?? []);
            else if (definition.IsInput || definition.IsHotkey)
            {
                var data = value?.Data ?? new Dictionary<string, string?>();
                var defaults = definition.IsHotkey
                    ? definition.Hotkeys?.ToDictionary(x => x.Name ?? string.Empty, x => x.Default ?? string.Empty)
                    : definition.Inputs?.ToDictionary(x => x.Name ?? string.Empty, x => x.Default ?? string.Empty);
                result[name] = JObject.FromObject(defaults == null
                    ? data
                    : defaults.Concat(data).GroupBy(x => x.Key).ToDictionary(x => x.Key, x => x.Last().Value));
            }
            else
            {
                var index = value?.Index ?? Math.Max(0, definition.Cases?.FindIndex(x => x.Name == definition.DefaultCase) ?? 0);
                result[name] = definition.Cases?.ElementAtOrDefault(index)?.Name ?? definition.DefaultCase ?? string.Empty;
            }
        }
        return result.ToString(Formatting.None);
    }

    public bool InitializeData(Collection<DragItemViewModel>? dragItem = null)
    {
        // 如果 Interface 已加载（静态缓存），直接提取元数据，避免重复读取和解析 interface.json
        string name, back, version, customTitle, fallback;
        if (Interface != null)
        {
            name = Interface.Label ?? string.Empty;
            back = Interface.Name ?? string.Empty;
            version = Interface.Version ?? string.Empty;
            customTitle = Interface.Title ?? string.Empty;
            fallback = Interface.CustomTitle ?? string.Empty;
        }
        else
        {
            (name, back, version, customTitle, fallback) = ReadInterface();
        }
        if ((!string.IsNullOrWhiteSpace(name) && !name.Equals("debug", StringComparison.OrdinalIgnoreCase)) || !string.IsNullOrWhiteSpace(back))
            Instances.RootViewModel.ShowResourceKeyAndFallBack(name, back);
        if (!string.IsNullOrWhiteSpace(version) && !version.Equals("debug", StringComparison.OrdinalIgnoreCase))
        {
            Instances.RootViewModel.ShowResourceVersion(version);
            Instances.VersionUpdateSettingsUserControlModel.ResourceVersion = version;

            // 首次初始化时，根据资源版本自动设置更新来源
            // 更新通道优先级为 Alpha(0) > Beta(1) > Stable(2)
            // 只有当资源版本的优先级高于当前设置时才修改
            if (!ConfigurationManager.Current.GetValue(ConfigurationKeys.ResourceUpdateChannelInitialized, false))
            {
                var resourceVersionType = version.ToVersionType();
                var currentChannelIndex = Instances.VersionUpdateSettingsUserControlModel.ResourceUpdateChannelIndex;
                var currentChannelType = currentChannelIndex.ToVersionType();

                // 如果资源版本类型的优先级更高（数值更小），则更新设置
                if (resourceVersionType < currentChannelType)
                {
                    var newIndex = (int)resourceVersionType;
                    Instances.VersionUpdateSettingsUserControlModel.ResourceUpdateChannelIndex = newIndex;
                    LoggerHelper.Info($"根据资源版本 '{version}' 自动将更新来源设置为 {resourceVersionType}");
                }
                // 标记已初始化
                ConfigurationManager.Current.SetValue(ConfigurationKeys.ResourceUpdateChannelInitialized, true);
            }
        }

        if (!string.IsNullOrWhiteSpace(customTitle) || !string.IsNullOrWhiteSpace(fallback))
            Instances.RootViewModel.ShowCustomTitleAndFallBack(customTitle, fallback);

        if (Interface != null)
        {
            AppendVersionLog(Interface.Version);
            TasksSource.Clear();
            LoadTasks(Interface.Task ?? new List<MaaInterface.MaaInterfaceTask>(), dragItem);
        }
        return LoadTask();
    }

    private bool LoadTask()
    {
        try
        {
            var fileCount = 0;
            if (ViewModel?.CurrentResources.Count > 0)
            {
                if (string.IsNullOrWhiteSpace(ViewModel?.CurrentResource) && !string.IsNullOrWhiteSpace(ViewModel?.CurrentResources[0].Name))
                    ViewModel!.CurrentResource = ViewModel.CurrentResources[0].Name;
            }
            if (ViewModel?.CurrentResources.Any(r => r.Name == ViewModel.CurrentResource) == true)
            {
                var resources = ViewModel.CurrentResources.FirstOrDefault(r => r.Name == ViewModel.CurrentResource);
                // 优先使用 ResolvedPath（运行时路径），如果没有则使用 Path
                var resourcePaths = resources?.ResolvedPath ?? resources?.Path;
                if (resourcePaths != null)
                {
                    foreach (var resourcePath in resourcePaths)
                    {
                        var pipeline = Path.Combine(resourcePath, "pipeline");
                        if (!Path.Exists(pipeline))
                            break;
                        var jsonFiles = Directory.GetFiles(Path.GetFullPath(pipeline), "*.json", SearchOption.AllDirectories);
                        var jsoncFiles = Directory.GetFiles(Path.GetFullPath(pipeline), "*.jsonc", SearchOption.AllDirectories);
                        var allFiles = jsonFiles.Concat(jsoncFiles).ToArray();
                        fileCount = allFiles.Length;
                        // var taskDictionaryA = new Dictionary<string, MaaNode>();
                        // foreach (var file in allFiles)
                        // {
                        //     if (file.Contains("default_pipeline.json", StringComparison.OrdinalIgnoreCase))
                        //         continue;
                        //     var content = File.ReadAllText(file);
                        //     LoggerHelper.Info($"Loading Pipeline: {file}");
                        //     try
                        //     {
                        //         var taskData = JsonConvert.DeserializeObject<Dictionary<string, MaaNode>>(content);
                        //         if (taskData == null || taskData.Count == 0)
                        //             continue;
                        //         foreach (var task in taskData)
                        //         {
                        //             if (!taskDictionaryA.TryAdd(task.Key, task.Value))
                        //             {
                        //                 ToastHelper.Error(LangKeys.DuplicateTaskError.ToLocalizationFormatted(false, task.Key));
                        //                 return false;
                        //             }
                        //         }
                        //     }
                        //     catch (Exception e)
                        //     {
                        //         LoggerHelper.Warning(e);
                        //     }
                        // }

                        // taskDictionary = taskDictionary.MergeMaaNodes(taskDictionaryA);
                    }
                }
            }
            // 优先使用 ResolvedPath（运行时路径），如果没有则使用 Path
            var currentRes = ViewModel?.CurrentResources.FirstOrDefault(c => c.Name == ViewModel?.CurrentResource);
            var resourceP = string.IsNullOrWhiteSpace(ViewModel?.CurrentResource)
                ? ResourceBase
                : (currentRes?.ResolvedPath?[0] ?? currentRes?.Path?[0]) ?? ResourceBase;
            var resourcePs = string.IsNullOrWhiteSpace(ViewModel?.CurrentResource)
                ? [ResourceBase]
                : (currentRes?.ResolvedPath ?? currentRes?.Path);

            if (resourcePs is { Count: > 0 })
            {
                foreach (var rp in resourcePs)
                {
                    if (string.IsNullOrWhiteSpace(rp))
                        continue;

                    try
                    {
                        // 验证路径是否有效
                        var fullPath = Path.GetFullPath(rp);
                        if (!Directory.Exists(fullPath))
                            Directory.CreateDirectory(fullPath);
                    }
                    catch (Exception ex)
                    {
                        LoggerHelper.Warning($"创建资源目录失败：{rp}，原因：{ex.Message}");
                    }
                }
            }
            if (fileCount == 0)
            {
                var pipeline = Path.Combine(resourceP, "pipeline");
                if (!string.IsNullOrWhiteSpace(pipeline) && !Directory.Exists(pipeline))
                {
                    try
                    {
                        Directory.CreateDirectory(pipeline);
                    }
                    catch (Exception ex)
                    {
                        LoggerHelper.Error($"创建任务管线目录失败：path={pipeline}, reason={ex.Message}", ex);
                    }
                }

                if (!File.Exists(Path.Combine(pipeline, "sample.json")))
                {
                    try
                    {
                        File.WriteAllText(Path.Combine(pipeline, "sample.json"),
                            JsonConvert.SerializeObject(new Dictionary<string, MaaNode>
                            {
                                {
                                    "MFAAvalonia", new MaaNode
                                    {
                                        Action = "DoNothing"
                                    }
                                }
                            }, new JsonSerializerSettings()
                            {
                                Formatting = Formatting.Indented,
                                NullValueHandling = NullValueHandling.Ignore,
                                DefaultValueHandling = DefaultValueHandling.Ignore
                            }));
                    }
                    catch (Exception ex)
                    {
                        LoggerHelper.Error($"写入默认任务管线示例失败：path={Path.Combine(pipeline, "sample.json")}, reason={ex.Message}", ex);
                    }
                }
            }

            // PopulateTasks(taskDictionary);

            return true;
        }
        catch (Exception ex)
        {
            ToastHelper.Error(LangKeys.PipelineLoadError.ToLocalizationFormatted(false, ex.Message)
            );
            LoggerHelper.Error($"加载任务管线失败：reason={ex.Message}", ex);
            return false;
        }
    }

    private void PopulateTasks(Dictionary<string, MaaNode> taskDictionary)
    {
        // BaseNodes = taskDictionary;
        // foreach (var task in taskDictionary)
        // {
        //     task.Value.Name = task.Key;
        //     ValidateTaskLinks(taskDictionary, task);
        // }
    }

    private void ValidateTaskLinks(Dictionary<string, MaaNode> taskDictionary,
        KeyValuePair<string, MaaNode> task)
    {
        ValidateNextTasks(taskDictionary, task.Value.Name, task.Value.Next);
        ValidateNextTasks(taskDictionary, task.Value.Name, task.Value.OnError, "on_error");
        ValidateNextTasks(taskDictionary, task.Value.Name, task.Value.Interrupt, "interrupt");
    }

    private void ValidateNextTasks(Dictionary<string, MaaNode> taskDictionary,
        string? taskName,
        object? nextTasks,
        string name = "next")
    {
        if (nextTasks is List<string> tasks)
        {
            foreach (var task in tasks)
            {
                if (!taskDictionary.ContainsKey(task))
                {
                    ToastHelper.Error(LangKeys.Error.ToLocalization(), LangKeys.TaskNotFoundError.ToLocalizationFormatted(false, taskName, name, task));
                    LoggerHelper.Error(LangKeys.TaskNotFoundError.ToLocalizationFormatted(false, taskName, name, task));
                }
            }
        }
    }

    private void LoadTasks(List<MaaInterface.MaaInterfaceTask> tasks, IList<DragItemViewModel>? oldDrags = null)
    {
        _taskLoader ??= new TaskLoader(Interface, ViewModel!);
        _taskLoader.LoadTasks(tasks, TasksSource, ref FirstTask, oldDrags);
    }

    #endregion
}
