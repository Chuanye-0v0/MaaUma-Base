using Avalonia.Media;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.Converters;
using MFAAvalonia.ViewModels.Pages;
using Newtonsoft.Json.Linq;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Threading.Tasks;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class MaaProcessor
{
    #region 属性

    private static Dictionary<string, JToken> DeserializePipelineOverrideJsonc(string json)
    {
        var token = JToken.Parse(json, JsoncLoadSettings);
        return token.ToObject<Dictionary<string, JToken>>() ?? new Dictionary<string, JToken>();
    }

    /// <summary>
    /// 获取 interface 文件路径，优先返回 .jsonc，其次 .json
    /// </summary>
    public static string? GetInterfaceFilePath()
    {
        var jsoncPath = AppPaths.InterfaceJsoncPath;
        if (File.Exists(jsoncPath))
            return jsoncPath;

        var jsonPath = AppPaths.InterfaceJsonPath;
        if (File.Exists(jsonPath))
            return jsonPath;

        return null;
    }

    public static MaaInterface? Interface
    {
        get => field;
        private set
        {
            // 释放旧 Preset 的事件订阅，防止 LanguageChanged 泄漏
            field?.Preset?.ForEach(p => p.Dispose());
            field = value;

            foreach (var customResource in value?.Resource ?? Enumerable.Empty<MaaInterface.MaaInterfaceResource>())
            {
                var nameKey = customResource.Name?.Trim() ?? string.Empty;
                var paths = MaaInterface.ReplacePlaceholder(customResource.Path ?? new(), AppPaths.DataRoot);
                customResource.ResolvedPath = paths;
                value!.Resources[nameKey] = customResource;
            }

            // 为 Option 字典中的每个项设置 Name（因为 Name 是 JsonIgnore 的）
            if (value?.Option != null)
            {
                foreach (var kvp in value.Option)
                {
                    kvp.Value.Name = kvp.Key;
                }
            }

            // 为 Advanced 字典中的每个项设置 Name（因为 Name 是 JsonIgnore 的）
            if (value?.Advanced != null)
            {
                foreach (var kvp in value.Advanced)
                {
                    kvp.Value.Name = kvp.Key;
                }
            }

            if (value != null)
            {
                if (Instances.IsResolved<SettingsViewModel>())
                {
                    Instances.SettingsViewModel.ApplyInterfaceMetadata(value);
                }

                // 加载多语言配置
                if (value.Languages is { Count: > 0 })
                {
                    LanguageHelper.LoadLanguagesFromInterface(value.Languages, AppPaths.DataRoot);
                }

                if (MaaProcessorManager.IsInstanceCreated)
                {
                    DispatcherHelper.PostOnMainThread(() =>
                    {
                        foreach (var processor in Processors)
                        {
                            processor.ViewModel?.InitializeControllerOptions();
                            processor.ViewModel?.RefreshPresets();
                        }
                        Instances.InstanceTabBarViewModel.RefreshInstancePresets();
                    });
                }

                // 异步加载 Contact 和 Description 内容
                _ = LoadContactAndDescriptionAsync(value);
            }

        }
    }

    /// <summary>
    /// 异步加载 Contact 和 Description 内容
    /// </summary>
    async private static Task LoadContactAndDescriptionAsync(MaaInterface maaInterface)
    {
        var projectDir = AppPaths.DataRoot;

        if (!Instances.IsResolved<SettingsViewModel>())
        {
            return;
        }

        var settingsViewModel = Instances.SettingsViewModel;

        // 加载 Description
        if (!string.IsNullOrWhiteSpace(maaInterface.Description))
        {
            var description = await maaInterface.Description.ResolveContentAsync(projectDir);
            settingsViewModel.ResourceDescription = description;
            settingsViewModel.HasResourceDescription = !string.IsNullOrWhiteSpace(description);
        }
        else
        {
            settingsViewModel.ResourceDescription = string.Empty;
            settingsViewModel.HasResourceDescription = false;
        }

        // 加载 Contact
        if (!string.IsNullOrWhiteSpace(maaInterface.Contact))
        {
            var contact = await maaInterface.Contact.ResolveContentAsync(projectDir);
            settingsViewModel.ResourceContact = contact;
            settingsViewModel.HasResourceContact = !string.IsNullOrWhiteSpace(contact);
        }
        else
        {
            settingsViewModel.ResourceContact = string.Empty;
            settingsViewModel.HasResourceContact = false;
        }

        // 加载 License
        if (!string.IsNullOrWhiteSpace(maaInterface.License))
        {
            var license = await maaInterface.License.ResolveContentAsync(projectDir);
            settingsViewModel.ResourceLicense = license;
            settingsViewModel.HasResourceLicense = !string.IsNullOrWhiteSpace(license);
        }
        else
        {
            settingsViewModel.ResourceLicense = string.Empty;
            settingsViewModel.HasResourceLicense = false;
        }
    }

    #endregion

    #region MaaTasker初始化

    public static bool CheckInterface(out string Name, out string NameFallBack, out string Version, out string CustomTitle, out string CustomTitleFallBack)
    {
        // 支持 interface.json 和 interface.jsonc
        if (GetInterfaceFilePath() == null)
        {
            LoggerHelper.Info("未找到界面资源定义文件，准备生成默认 interface.json");
            Interface = new MaaInterface
            {
                Version = "1.0",
                Name = "Debug",
                Task = [],
                Resource =
                [
                    new MaaInterface.MaaInterfaceResource()
                    {
                        Name = "默认",
                        Path =
                        [
                            "{PROJECT_DIR}/resource/base",
                        ],
                    },
                ],
                Option = new Dictionary<string, MaaInterface.MaaInterfaceOption>
                {
                    {
                        "测试", new MaaInterface.MaaInterfaceOption()
                        {
                            Cases =
                            [

                                new MaaInterface.MaaInterfaceOptionCase
                                {
                                    Name = "测试1",
                                    PipelineOverride = new Dictionary<string, JToken>()
                                },
                                new MaaInterface.MaaInterfaceOptionCase
                                {
                                    Name = "测试2",
                                    PipelineOverride = new Dictionary<string, JToken>()
                                }
                            ]
                        }
                    }
                }
            };
            string resourceDir = Path.Combine(AppPaths.ResourceDirectory, "base");
            if (!Directory.Exists(resourceDir))
                Directory.CreateDirectory(resourceDir);
            JsonHelper.SaveJson(AppPaths.InterfaceJsonPath,
                Interface, new MaaInterfaceSelectAdvancedConverter(true), new MaaInterfaceSelectOptionConverter(true));
            Name = Interface?.Label ?? string.Empty;
            NameFallBack = Interface?.Name ?? string.Empty;
            Version = Interface?.Version ?? string.Empty;
            CustomTitle = Interface?.Title ?? string.Empty;
            CustomTitleFallBack = Interface?.CustomTitle ?? string.Empty;
            return true;
        }
        Name = string.Empty;
        Version = string.Empty;
        CustomTitle = string.Empty;
        NameFallBack = string.Empty;
        CustomTitleFallBack = string.Empty;
        return false;
    }

    /// <summary>
    /// 在 UI 和实例初始化期间并行预加载 interface。此阶段只读取和解析数据，
    /// 不设置 Interface，避免从后台线程触发语言及 UI 刷新。
    /// </summary>
    public static void StartInterfacePreload()
    {
        lock (InterfacePreloadLock)
        {
            if (Interface != null || _interfacePreloadTask != null)
            {
                return;
            }

            var interfacePath = GetInterfaceFilePath();
            if (interfacePath == null)
            {
                return;
            }

            _interfacePreloadTask = Task.Run(() =>
            {
                var stopwatch = Stopwatch.StartNew();
                var result = LoadMaaInterfaceRecursive(interfacePath);
                LoggerHelper.Info($"[Interface] 预加载完成，耗时 {stopwatch.ElapsedMilliseconds} ms");
                return result;
            });
        }
    }

    private static int? GetPreloadedInterfaceVersion()
    {
        if (Interface != null)
        {
            return Interface.InterfaceVersion;
        }

        StartInterfacePreload();

        Task<MaaInterface>? preloadTask;
        lock (InterfacePreloadLock)
        {
            preloadTask = _interfacePreloadTask;
        }

        if (preloadTask == null)
        {
            return null;
        }

        try
        {
            return preloadTask.GetAwaiter().GetResult().InterfaceVersion;
        }
        catch
        {
            // ReadInterface 会在管理器构造完成后统一记录并展示解析错误。
            // 此处等待任务也确保预加载异常已被观察，不会落到终结器线程。
            return null;
        }
    }

    public static (string Key, string Fallback, string Version, string CustomTitle, string CustomFallback) ReadInterface()
    {
        if (Interface != null)
        {
            return (Interface.Label ?? string.Empty, Interface.Name ?? string.Empty, Interface.Version ?? string.Empty,
                Interface.Title ?? string.Empty, Interface.CustomTitle ?? string.Empty);
        }

        if (CheckInterface(out string name, out string back, out string version, out string customTitle, out var fallBack))
        {
            return (name, back, version, customTitle, fallBack);
        }

        var interfacePath = GetInterfaceFilePath() ?? AppPaths.InterfaceJsonPath;
        var interfaceFileName = Path.GetFileName(interfacePath);
        var defaultValue = new MaaInterface();

        try
        {
            Task<MaaInterface>? preloadTask;
            lock (InterfacePreloadLock)
            {
                preloadTask = _interfacePreloadTask;
            }

            // 优先复用启动阶段的预加载结果；非标准启动流程仍同步加载。
            Interface = preloadTask?.GetAwaiter().GetResult() ?? LoadMaaInterfaceRecursive(interfacePath);
        }
        catch (Exception ex)
        {
            Interface = defaultValue;
            var error = "";
            LoggerHelper.Error($"加载界面资源定义失败：file={interfaceFileName}, reason={ex.Message}", ex);

            try
            {
                if (File.Exists(interfacePath))
                {
                    var content = File.ReadAllText(interfacePath);
                    // 使用 JsonLoadSettings 忽略注释，支持 JSONC 格式
                    var @interface = JObject.Parse(content, JsoncLoadSettings);
                    if (@interface != null)
                    {
                        defaultValue.MFAMinVersion = @interface["mfa_min_version"]?.ToString();
                        defaultValue.MFAMaxVersion = @interface["mfa_max_version"]?.ToString();
                        defaultValue.CustomTitle = @interface["custom_title"]?.ToString();
                        defaultValue.Title = @interface["title"]?.ToString();
                        defaultValue.Name = @interface["name"]?.ToString();
                        defaultValue.Url = @interface["url"]?.ToString();
                        defaultValue.Github = @interface["github"]?.ToString();
                    }
                }
                // 在 UI 层面显示 Toast 错误提示（只显示一次）
                if (!_interfaceLoadErrorShown)
                {
                    _interfaceLoadErrorShown = true;
                    error = LangKeys.FileLoadFailed.ToLocalizationFormatted(false, interfaceFileName);
                    var errorDetail = LangKeys.FileLoadFailedDetail.ToLocalizationFormatted(false, interfaceFileName);
                    // 延迟添加 UI 日志，确保 TaskQueueViewModel 已初始化
                    foreach (var processor in Processors)
                    {
                        processor.ViewModel?.AddLog($"error:{error}", (IBrush?)null);
                    }
                    ToastHelper.Error(error, errorDetail, duration: 15);
                }
            }
            catch (Exception e)
            {
                LoggerHelper.Error($"加载界面资源定义失败：file={interfaceFileName}, reason={e.Message}", e);
                // 即使解析失败也显示 Toast 错误提示（只显示一次）
                if (!_interfaceLoadErrorShown)
                {
                    _interfaceLoadErrorShown = true;
                    error = LangKeys.FileLoadFailed.ToLocalizationFormatted(false, interfaceFileName);
                    foreach (var processor in Processors)
                    {
                        processor.ViewModel?.AddLog($"error:{error}", (IBrush?)null);
                    }
                    ToastHelper.Error(
                        error,
                        e.Message,
                        duration: 10);
                }
            }
        }

        return (Interface?.Label ?? string.Empty, Interface?.Name ?? string.Empty, Interface?.Version ?? string.Empty, Interface?.Title ?? string.Empty, Interface?.CustomTitle ?? string.Empty);
    }

    private static MaaInterface LoadMaaInterfaceRecursive(string path, HashSet<string>? loadedPaths = null)
    {
        loadedPaths ??= new HashSet<string>();
        var fullPath = Path.GetFullPath(path);

        if (loadedPaths.Contains(fullPath))
        {
            LoggerHelper.Warning($"检测到循环依赖：{fullPath}");
            return new MaaInterface();
        }
        loadedPaths.Add(fullPath);

        // 使用 JsonHelper 加载，如果失败会抛出异常
        var loaded = JsonHelper.LoadJson<MaaInterface>(fullPath, null, new MaaInterfaceSelectAdvancedConverter(false), new MaaInterfaceSelectOptionConverter(false));

        if (loaded == null)
            throw new Exception($"Failed to load interface file: {fullPath}");

        // PI import 的顺序为主文件在前、随后按 import 数组顺序追加；同名 option 以后导入者为准。
        var result = loaded;

        if (loaded.Import != null)
        {
            foreach (var importPath in loaded.Import)
            {
                var resolvedPath = MaaInterface.ReplacePlaceholder(importPath, Path.GetDirectoryName(fullPath));
                if (string.IsNullOrWhiteSpace(resolvedPath)) continue;

                try
                {
                    var imported = LoadMaaInterfaceRecursive(resolvedPath, loadedPaths);

                    // 仅支持导入与任务配置直接相关的字段
                    var filteredImport = new MaaInterface
                    {
                        Group = imported.Group,
                        Option = imported.Option,
                        PreTask = imported.PreTask,
                        GlobalOption = imported.GlobalOption,
                        Setting = imported.Setting
                    };

                    result.Merge(filteredImport);
                    // 协议规定 task / preset 按 import 顺序追加，不按名称覆盖或去重。
                    if (imported.Task is { Count: > 0 })
                        result.Task = [.. result.Task ?? [], .. imported.Task];
                    if (imported.Preset is { Count: > 0 })
                        result.Preset = [.. result.Preset ?? [], .. imported.Preset];
                }
                catch (Exception ex)
                {
                    LoggerHelper.Warning($"加载导入的 interface 文件失败：{resolvedPath}，原因：{ex.Message}");
                }
            }
        }

        return result;
    }

    #endregion
}
