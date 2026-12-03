using CommunityToolkit.Mvvm.ComponentModel;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.Converters;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using System;
using System.Collections.Generic;
using System.Linq;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class MaaInterface
{
    public partial class MaaInterfaceTask : ObservableObject
    {
        /// <summary>任务唯一标识符，用作任务ID</summary>
        [JsonProperty("name")] public string? Name;

        /// <summary>任务显示名称，用于在用户界面中展示。支持国际化字符串（以$开头）。如果未设置，则显示 Name 字段的值。</summary>
        [JsonProperty("label")] public string? Label;

        /// <summary>任务显示名称覆盖（仅配置文件使用，不影响接口定义）</summary>
        [JsonProperty("display_name_override")] public string? DisplayNameOverride;

        /// <summary>任务备注（仅配置文件使用，不影响接口定义）</summary>
        [JsonProperty("remark")] public string? Remark;

        /// <summary>任务入口，为 pipeline 中 Task 的名称</summary>
        [JsonProperty("entry")] public string? Entry;

        /// <summary>是否默认选中该任务。Client在初始化时会根据该值决定是否默认勾选该任务。</summary>
        [JsonProperty("default_check",
            NullValueHandling = NullValueHandling.Include,
            DefaultValueHandling = DefaultValueHandling.Include)]
        public bool? Check = false;

        /// <summary>任务详细描述信息，帮助用户理解任务功能。支持文件路径、URL或直接文本，内容支持Markdown格式。</summary>
        [JsonProperty("description")] public string? Description;

        /// <summary>任务图标文件路径</summary>
        [JsonProperty("icon")] public string? Icon;

        /// <summary>
        /// 可选。指定该任务支持的资源包列表。
        /// 数组元素应与 resource 配置中的 name 字段对应。
        /// 若不指定，则表示该任务在所有资源包中都可用。
        /// 当用户选择了某个资源包时，只有支持该资源包的任务才会显示在用户界面中供选择。
        /// 这允许为不同资源包提供专门的任务配置，比如活动任务只在特定资源包中可用。
        /// </summary>
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))] [JsonProperty("resource")]
        public List<string>? Resource;

        /// <summary>
        /// 可选。指定该任务支持的控制器类型列表。
        /// 数组元素应与 controller 配置中的 name 字段对应。
        /// 若不指定，则表示该任务在所有控制器类型中都可用。
        /// 当用户选择了某个控制器时，只有支持该控制器的任务才会显示在用户界面中供选择。
        /// 这允许为不同控制器类型提供专门的任务配置，比如某些任务只适用于 Adb 控制器，某些任务只适用于 Win32 控制器。
        /// </summary>
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))] [JsonProperty("controller")]
        public List<string>? Controller;

        /// <summary>
        /// 可选。指定该任务所属的分组列表。
        /// 数组元素应与顶层 group 配置中的 name 字段对应。
        /// 若不指定，则表示该任务不属于任何显式分组。
        /// </summary>
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))] [JsonProperty("group")]
        public List<string>? Group;

        /// <summary>文档说明（旧版兼容）</summary>
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))] [JsonProperty("doc")]
        public List<string>? Document;

        [JsonProperty("repeatable")] public bool? Repeatable;
        [JsonProperty("repeat_count")] public int? RepeatCount;
        [JsonProperty("advanced")] public List<MaaInterfaceSelectAdvanced>? Advanced;
        [JsonProperty("option")] public List<MaaInterfaceSelectOption>? Option;

        [JsonProperty("pipeline_override")] public Dictionary<string, JToken>? PipelineOverride;

        /// <summary>获取显示名称（优先 Label，否则 Name）</summary>
        [JsonIgnore]
        public string DisplayName => Label ?? Name ?? string.Empty;

        /// <summary>解析后的图标路径（用于 UI 绑定）</summary>
        [ObservableProperty] [JsonIgnore] private string? _resolvedIcon;

        /// <summary>是否有图标</summary>
        [ObservableProperty] [JsonIgnore] private bool _hasIcon;

        /// <summary>
        /// 初始化图标（解析图标路径）
        /// </summary>
        public void InitializeIcon()
        {
            UpdateIcon();
            LanguageHelper.LanguageChanged += OnLanguageChangedForIcon;
        }

        private void OnLanguageChangedForIcon(object? sender, LanguageHelper.LanguageEventArgs e)
        {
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

        public override string ToString()
        {
            var settings = new JsonSerializerSettings
            {
                Formatting = Formatting.Indented,
                NullValueHandling = NullValueHandling.Ignore,
                DefaultValueHandling = DefaultValueHandling.Ignore
            };

            return JsonConvert.SerializeObject(this, settings);
        }

        /// <summary>
        /// Creates a deep copy of the current <see cref="MaaInterfaceTask"/> instance.
        /// </summary>
        /// <returns>A new <see cref="MaaInterfaceTask"/> instance that is a deep copy of the current instance.</returns>
        public MaaInterfaceTask Clone()
        {
            return JsonConvert.DeserializeObject<MaaInterfaceTask>(ToString()) ?? new MaaInterfaceTask();
        }

        public void Merge(MaaInterfaceTask other)
        {
             if (other == null) return;
             // Name is essentially the key, so we don't need to merge it if we found it by key
             if (!string.IsNullOrEmpty(other.Label)) Label = other.Label;
             if (!string.IsNullOrEmpty(other.DisplayNameOverride)) DisplayNameOverride = other.DisplayNameOverride;
             if (!string.IsNullOrEmpty(other.Remark)) Remark = other.Remark;
             if (!string.IsNullOrEmpty(other.Entry)) Entry = other.Entry;
             if (other.Check != null) Check = other.Check;
             if (!string.IsNullOrEmpty(other.Description)) Description = other.Description;
             if (!string.IsNullOrEmpty(other.Icon)) Icon = other.Icon;
             if (other.Resource != null) Resource = other.Resource;
             if (other.Controller != null) Controller = other.Controller;
             if (other.Group != null) Group = other.Group;
             if (other.Document != null) Document = other.Document;
             if (other.Repeatable != null) Repeatable = other.Repeatable;
             if (other.RepeatCount != null) RepeatCount = other.RepeatCount;
             if (other.Advanced != null) Advanced = other.Advanced;
             if (other.Option != null) Option = other.Option;
             if (other.PipelineOverride != null) PipelineOverride = other.PipelineOverride;
        }
    }

    public class MaaInterfacePreTask
    {
        [JsonProperty("name")] public string? Name { get; set; }
        [JsonProperty("label")] public string? Label { get; set; }
        [JsonProperty("description")] public string? Description { get; set; }
        [JsonProperty("icon")] public string? Icon { get; set; }
        [JsonProperty("exec")] public string? Exec { get; set; }
        [JsonProperty("args")] public List<string>? Args { get; set; }
        [JsonProperty("option")]
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
        public List<string>? Option { get; set; }
        [JsonProperty("controller")]
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
        public List<string>? Controller { get; set; }
        [JsonProperty("resource")]
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
        public List<string>? Resource { get; set; }
    }

    public class MaaInterfaceSetting
    {
        [JsonProperty("name")] public string? Name { get; set; }
        [JsonProperty("label")] public string? Label { get; set; }
        [JsonProperty("description")] public string? Description { get; set; }
        [JsonProperty("icon")] public string? Icon { get; set; }
        [JsonProperty("option")]
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
        public List<string>? Option { get; set; }
        [JsonProperty("default_expand")] public bool? DefaultExpand { get; set; }
    }

    /// <summary>
    /// 预设任务配置（preset.task 中的单个任务项）
    /// </summary>
    public class MaaInterfacePresetTask
    {
        /// <summary>与顶层 task[].name 对应的任务名称</summary>
        [JsonProperty("name")]
        public string? Name { get; set; }

        /// <summary>任务显示名称，用于在应用预设后覆盖任务展示名，支持国际化（以$开头）</summary>
        [JsonProperty("label")]
        public string? Label { get; set; }

        /// <summary>该任务在预设中是否勾选，默认 true</summary>
        [JsonProperty("enabled")]
        public bool? Enabled { get; set; }

        /// <summary>
        /// 该任务各配置项的预设值。
        /// key 为顶层 option 中的键名，value 类型取决于 option.type：
        /// - select/switch: string（case.name）
        /// - checkbox: string[]（case.name 数组）
        /// - input: Dictionary&lt;string, string&gt;（输入字段 name → 值）
        /// </summary>
        [JsonProperty("option")]
        public Dictionary<string, JToken>? Option { get; set; }
    }

    /// <summary>
    /// 预设配置（一套预定义的任务勾选状态与选项值的快照）
    /// </summary>
    public partial class MaaInterfacePreset : ObservableObject, IDisposable
    {
        /// <summary>唯一标识符，用作预设 ID</summary>
        [JsonProperty("name")]
        public string? Name { get; set; }

        /// <summary>显示名称，支持国际化（以$开头）</summary>
        [JsonProperty("label")]
        public string? Label { get; set; }

        /// <summary>预设详细描述，支持文件路径/URL/Markdown文本，支持国际化</summary>
        [JsonProperty("description")]
        public string? Description { get; set; }

        /// <summary>预设图标文件路径，相对于项目根目录，支持国际化</summary>
        [JsonProperty("icon")]
        public string? Icon { get; set; }

        /// <summary>预设包含的任务配置列表</summary>
        [JsonProperty("task")]
        public List<MaaInterfacePresetTask>? Task { get; set; }

        [ObservableProperty] [JsonIgnore] private string _displayName = string.Empty;

        [ObservableProperty] [JsonIgnore] private bool _hasDescription;

        [ObservableProperty] [JsonIgnore] private string _displayDescription = string.Empty;

        [ObservableProperty] [JsonIgnore] private string? _resolvedIcon;

        [ObservableProperty] [JsonIgnore] private bool _hasIcon;

        [ObservableProperty] [JsonIgnore] private string _taskCountText = string.Empty;

        [ObservableProperty] [JsonIgnore] private bool _canExpandDescription;

        public void InitializeDisplayName()
        {
            UpdateDisplayName();
            LanguageHelper.LanguageChanged += OnLanguageChanged;
        }

        private void OnLanguageChanged(object? sender, LanguageHelper.LanguageEventArgs e) => UpdateDisplayName();

        private void UpdateDisplayName()
        {
            DisplayName = LanguageHelper.GetLocalizedDisplayName(Label, Name ?? string.Empty);
            var totalCount = Task?.Count ?? 0;
            var enabledCount = Task?.Count(task => task.Enabled != false) ?? 0;
            TaskCountText = LangKeys.InstancePresetTaskCountFormat.ToLocalizationFormatted(false, enabledCount.ToString(), totalCount.ToString());
            try
            {
                DisplayDescription = LanguageHelper.GetLocalizedString(Description.ResolveContentAsync().Result);
                HasDescription = !string.IsNullOrWhiteSpace(DisplayDescription);
                CanExpandDescription = IsDescriptionLikelyOverflowing(DisplayDescription);
            }
            catch (Exception ex)
            {
                LoggerHelper.Warning($"Failed to resolve preset description for '{Name}': {ex.Message}");
                DisplayDescription = string.Empty;
                HasDescription = false;
                CanExpandDescription = false;
            }
            if (!string.IsNullOrWhiteSpace(Icon))
            {
                var iconValue = LanguageHelper.GetLocalizedString(Icon);
                ResolvedIcon = ReplacePlaceholder(iconValue, MaaProcessor.ResourceBase, true);
                HasIcon = !string.IsNullOrWhiteSpace(ResolvedIcon);
            }
            else
            {
                ResolvedIcon = null;
                HasIcon = false;
            }
        }

        public void Dispose()
        {
            LanguageHelper.LanguageChanged -= OnLanguageChanged;
        }

        private static bool IsDescriptionLikelyOverflowing(string description)
        {
            var normalized = description.Replace("\r\n", "\n", StringComparison.Ordinal).Replace('\r', '\n');
            if (normalized.Count(character => character == '\n') >= 2)
                return true;

            var visualUnits = normalized.Sum(character => character <= sbyte.MaxValue ? 1 : 2);
            return visualUnits > 84;
        }
    }

    public partial class MaaInterfaceTaskGroup : ObservableObject, IDisposable
    {
        [JsonProperty("name")]
        public string? Name { get; set; }

        [JsonProperty("label")]
        public string? Label { get; set; }

        [JsonProperty("description")]
        public string? Description { get; set; }

        /// <summary>分组图标文件路径，相对于项目根目录。支持国际化（以$开头）</summary>
        [JsonProperty("icon")]
        public string? Icon { get; set; }

        [JsonProperty("default_expand")]
        public bool? DefaultExpand { get; set; } = true;

        [ObservableProperty] [JsonIgnore] private string _displayName = string.Empty;

        [ObservableProperty] [JsonIgnore] private bool _hasDescription;

        [ObservableProperty] [JsonIgnore] private string _displayDescription = string.Empty;

        [ObservableProperty] [JsonIgnore] private string? _resolvedIcon;

        [ObservableProperty] [JsonIgnore] private bool _hasIcon;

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
                LoggerHelper.Warning($"Failed to resolve group description for '{Name}': {ex.Message}");
                DisplayDescription = string.Empty;
                HasDescription = false;
            }

            if (!string.IsNullOrWhiteSpace(Icon))
            {
                var iconValue = LanguageHelper.GetLocalizedString(Icon);
                ResolvedIcon = ReplacePlaceholder(iconValue, MaaProcessor.ResourceBase, true);
                HasIcon = !string.IsNullOrWhiteSpace(ResolvedIcon);
            }
            else
            {
                ResolvedIcon = null;
                HasIcon = false;
            }
        }

        public void Dispose()
        {
            LanguageHelper.LanguageChanged -= OnLanguageChanged;
        }
    }
}
