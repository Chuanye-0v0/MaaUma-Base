using CommunityToolkit.Mvvm.ComponentModel;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.Converters;
using Newtonsoft.Json;
using System;
using System.Collections.Generic;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class MaaInterface
{
    public partial class MaaInterfaceResource : ObservableObject
    {
        [JsonProperty("name")]
        public string? Name { get; set; }

        [JsonProperty("label")]
        public string? Label { get; set; }

        [JsonProperty("description")]
        public string? Description { get; set; }

        /// <summary>资源图标文件路径，相对于项目根目录。支持国际化（以$开头）</summary>
        [JsonProperty("icon")]
        public string? Icon { get; set; }

        [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
        [JsonProperty("path")]
        public List<string>? Path { get; set; }

        [JsonProperty("hash")]
        public string? Hash { get; set; }

        /// <summary>
        /// 可选。指定该资源包支持的控制器类型列表。
        /// 数组元素应与 controller 配置中的 name 字段对应。
        /// 若不指定，则表示支持所有控制器类型。
        /// </summary>
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
        [JsonProperty("controller")]
        public List<string>? Controller { get; set; }

        /// <summary>
        /// 可选。指定该资源包下可用的任务列表。
        /// 数组元素应与 task 配置中的 name 字段对应。
        /// 若不指定，则表示所有任务均可在该资源包下使用。
        /// </summary>
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
        [JsonProperty("task")]
        public List<string>? Task { get; set; }

        /// <summary>
        /// 资源包的全局选项配置。
        /// 这些选项会在任务列表中显示为一个特殊的任务项（位于最前面），
        /// checkbox 默认选中且不可更改。
        /// 该项不参与任务执行，但其 option 生成的参数会参与到所有任务的 MaaToken merge 中，
        /// 起到全局参数传递的作用。
        /// </summary>
        [JsonProperty("option")]
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
        public List<string>? Option { get; set; }

        /// <summary>
        /// 运行时使用的选项配置（与 MaaInterfaceTask.Option 类似）
        /// </summary>
        [JsonIgnore]
        public List<MaaInterfaceSelectOption>? SelectOptions { get; set; }

        [JsonIgnore]
        public List<string>? ResolvedPath { get; set; }

        [ObservableProperty] [JsonIgnore] private string _displayName = string.Empty;

        [ObservableProperty] [JsonIgnore] private bool _hasDescription = false;

        [ObservableProperty] [JsonIgnore] private string _displayDescription = string.Empty;

        /// <summary>解析后的图标路径（用于 UI 绑定）</summary>
        [ObservableProperty] [JsonIgnore] private string? _resolvedIcon;

        /// <summary>是否有图标</summary>
        [ObservableProperty] [JsonIgnore] private bool _hasIcon;

        /// <summary>
        /// 初始化显示名称并注册语言变化监听
        /// </summary>
        public void InitializeDisplayName()
        {
            UpdateDisplayName();
            LanguageHelper.LanguageChanged += OnLanguageChanged;
        }

        private void OnLanguageChanged(object? sender, LanguageHelper.LanguageEventArgs e)
        {
            UpdateDisplayName();
        }

        private void UpdateDisplayName()
        {
            DisplayName = LanguageHelper.GetLocalizedDisplayName(Label, Name ?? string.Empty);
            try
            {
                DisplayDescription = LanguageHelper.GetLocalizedString(Description.ResolveContentAsync().Result);
                HasDescription = !string.IsNullOrWhiteSpace(DisplayDescription);
            }
            catch (Exception ex)
            {
                LoggerHelper.Warning($"Failed to resolve resource description for '{Name}': {ex.Message}");
                DisplayDescription = string.Empty;
                HasDescription = false;
            }
            UpdateIcon();
        }

        private void UpdateIcon()
        {
            if (string.IsNullOrWhiteSpace(Icon))
            {
                ResolvedIcon = null;
                HasIcon = false;
                return;
            }

            // 解析图标路径（支持国际化和路径占位符）
            var iconValue = LanguageHelper.GetLocalizedString(Icon);
            ResolvedIcon = ReplacePlaceholder(iconValue, MaaProcessor.ResourceBase, true);
            HasIcon = !string.IsNullOrWhiteSpace(ResolvedIcon);
        }
    }

    public class MaaResourceVersion
    {
        [JsonProperty("name")]
        public string? Name { get; set; }
        [JsonProperty("version")]
        public string? Version { get; set; }
        [JsonProperty("url")]
        public string? Url { get; set; }


        public override string? ToString()
        {
            return Version ?? string.Empty;
        }
    }

    public class MaaResourceControllerAdb
    {
        [JsonProperty("input")]
        public long? Input { get; set; }
        [JsonProperty("screencap")]
        public long? ScreenCap { get; set; }
        [JsonProperty("config")]
        public object? Adb { get; set; }
    }

    public class MaaResourceControllerPlayCover
    {
        [JsonProperty("uuid")]
        public string? Uuid { get; set; }
    }

    public class MaaResourceControllerWin32
    {
        [JsonProperty("class_regex")]
        public string? ClassRegex { get; set; }
        [JsonProperty("window_regex")]
        public string? WindowRegex { get; set; }
        [JsonProperty("input")]
        public object? Input { get; set; }
        [JsonProperty("mouse")]
        public object? Mouse { get; set; }
        [JsonProperty("keyboard")]
        public object? Keyboard { get; set; }
        [JsonProperty("screencap")]
        public object? ScreenCap { get; set; }
    }

    public class MaaResourceControllerMacOS
    {
        [JsonProperty("title_regex")]
        public string? TitleRegex { get; set; }
        [JsonProperty("input")]
        public object? Input { get; set; }
        [JsonProperty("screencap")]
        public object? ScreenCap { get; set; }
    }

    public class MaaResourceControllerWlRoots
    {
        [JsonProperty("use_win32_vk_code")]
        public bool UseWin32VkCode { get; set; }
    }

    /// <summary>
    /// Gamepad 控制器的具体配置（仅 Windows）。
    /// 用于创建虚拟游戏手柄进行游戏控制。需要安装 ViGEm Bus Driver。
    /// </summary>
    public class MaaResourceControllerGamepad
    {
        /// <summary>
        /// 可选。Win32 控制器搜索窗口类名使用的正则表达式。
        /// </summary>
        [JsonProperty("class_regex")]
        public string? ClassRegex { get; set; }

        /// <summary>
        /// 可选。Win32 控制器搜索窗口标题使用的正则表达式。
        /// </summary>
        [JsonProperty("window_regex")]
        public string? WindowRegex { get; set; }

        /// <summary>
        /// 可选。虚拟手柄类型，取值为 Xbox360、DualShock4（或 DS4）。不提供则默认使用 Xbox360。
        /// </summary>
        [JsonProperty("gamepad_type")]
        public string? GamepadType { get; set; }

        /// <summary>
        /// 可选。截图方式，不提供则使用默认。仅当配置了窗口正则时有效。
        /// </summary>
        [JsonProperty("screencap")]
        public object? ScreenCap { get; set; }
    }

    public class MaaInterfaceAgent
    {
        [JsonProperty("child_exec")]
        public string? ChildExec { get; set; }
        [JsonProperty("child_args")]
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
        public List<string>? ChildArgs { get; set; }
        [JsonProperty("identifier")]
        public string? Identifier { get; set; }

        [JsonProperty("timeout")]
        public long? Timeout { get; set; }
    }

    public partial class MaaResourceController : ObservableObject
    {
        [JsonProperty("name")]
        public string? Name { get; set; }

        [JsonProperty("label")]
        public string? Label { get; set; }

        [JsonProperty("description")]
        public string? Description { get; set; }

        [JsonProperty("type")]
        public string? Type { get; set; }

        [JsonProperty("icon")]
        public string? Icon { get; set; }

        [JsonProperty("display_short_side")]
        public long? DisplayShortSide { get; set; }

        [JsonProperty("display_long_side")]
        public long? DisplayLongSide { get; set; }

        [JsonProperty("display_raw")]
        public bool? DisplayRaw { get; set; }

        [JsonProperty("permission_required")]
        public bool? PermissionRequired { get; set; }

        [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
        [JsonProperty("attach_resource_path")]
        public List<string>? AttachResourcePath { get; set; }

        /// <summary>
        /// 可选。控制器级的选项配置，为一个字符串数组，数组元素应与外层 option 配置中的键名对应。
        /// 该选项生成的参数会参与到所有使用该控制器的任务的 pipeline override 中。
        /// </summary>
        [JsonProperty("option")]
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
        public List<string>? Option { get; set; }

        /// <summary>
        /// 可选。指定该控制器下可用的任务列表。
        /// 数组元素应与 task 配置中的 name 字段对应。
        /// 若不指定，则表示所有任务均可在该控制器下使用。
        /// </summary>
        [JsonProperty("task")]
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
        public List<string>? Task { get; set; }

        /// <summary>运行时使用的选项配置（与 MaaInterfaceTask.Option 类似）</summary>
        [JsonIgnore]
        public List<MaaInterface.MaaInterfaceSelectOption>? SelectOptions { get; set; }

        [JsonProperty("adb")]
        public MaaResourceControllerAdb? Adb { get; set; }
        [JsonProperty("win32")]
        public MaaResourceControllerWin32? Win32 { get; set; }
        [JsonProperty("playcover")]
        public MaaResourceControllerPlayCover? PlayCover { get; set; }
        [JsonProperty("gamepad")]
        public MaaResourceControllerGamepad? Gamepad { get; set; }
        [JsonProperty("macos")]
        public MaaResourceControllerMacOS? MacOS { get; set; }
        [JsonProperty("wlroots")]
        public MaaResourceControllerWlRoots? WlRoots { get; set; }

        /// <summary>显示名称（用于 UI 绑定）</summary>
        [ObservableProperty] [JsonIgnore] private string _displayName = string.Empty;

        [ObservableProperty] [JsonIgnore] private bool _hasDescription;

        [ObservableProperty] [JsonIgnore] private string _displayDescription = string.Empty;

        /// <summary>解析后的图标路径（用于 UI 绑定）</summary>
        [ObservableProperty] [JsonIgnore] private string? _resolvedIcon;

        /// <summary>是否有图标</summary>
        [ObservableProperty] [JsonIgnore] private bool _hasIcon;

        /// <summary>控制器类型枚举值</summary>
        [JsonIgnore]
        public MaaControllerTypes ControllerType => Type.ToMaaControllerTypes();

        /// <summary>
        /// 初始化显示名称并注册语言变化监听
        /// </summary>
        public void InitializeDisplayName()
        {
            UpdateDisplayName();
            LanguageHelper.LanguageChanged += OnLanguageChanged;
        }

        private void OnLanguageChanged(object? sender, LanguageHelper.LanguageEventArgs e)
        {
            UpdateDisplayName();
        }

        private void UpdateDisplayName()
        {
            // 如果有Label，使用Label的国际化；否则使用Name或默认的控制器类型名称
            if (!string.IsNullOrWhiteSpace(Label))
            {
                DisplayName = LanguageHelper.GetLocalizedDisplayName(Label, Name ?? string.Empty);
            }
            else if (!string.IsNullOrWhiteSpace(Name))
            {
                DisplayName = Name;
            }
            else
            {
                // 使用默认的控制器类型名称
                DisplayName = ControllerType.ToResourceKey().ToLocalization();
            }

            try
            {
                DisplayDescription = LanguageHelper.GetLocalizedString(Description.ResolveContentAsync().Result);
                HasDescription = !string.IsNullOrWhiteSpace(DisplayDescription);
            }
            catch (Exception ex)
            {
                LoggerHelper.Warning($"Failed to resolve controller description for '{Name}': {ex.Message}");
                DisplayDescription = string.Empty;
                HasDescription = false;
            }

            UpdateIcon();
        }

        private void UpdateIcon()
        {
            if (string.IsNullOrWhiteSpace(Icon))
            {
                ResolvedIcon = null;
                HasIcon = false;
                return;
            }

            // 解析图标路径（支持国际化和路径占位符）
            var iconValue = LanguageHelper.GetLocalizedString(Icon);
            ResolvedIcon = ReplacePlaceholder(iconValue, MaaProcessor.ResourceBase, true);
            HasIcon = !string.IsNullOrWhiteSpace(ResolvedIcon);
        }
    }
}
