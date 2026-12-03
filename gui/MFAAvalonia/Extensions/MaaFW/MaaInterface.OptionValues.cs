using CommunityToolkit.Mvvm.ComponentModel;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.Converters;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using System;
using System.Collections.Generic;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class MaaInterface
{
    /// <summary>
    /// Option 配置项的选项（用于 select/switch 类型）
    /// </summary>
    public partial class MaaInterfaceOptionCase : ObservableObject
    {
        /// <summary>选项唯一标识符</summary>
        [JsonProperty("name")]
        public string? Name { get; set; }

        /// <summary>选项显示名称，支持国际化（以$开头）</summary>
        [JsonProperty("label")]
        public string? Label { get; set; }

        [JsonProperty("description")]
        public string? Description { get; set; }

        /// <summary>选项图标文件路径</summary>
        [JsonProperty("icon")]
        public string? Icon { get; set; }

        /// <summary>子配置项列表（选中时显示）</summary>
        [JsonProperty("option")]
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
        public List<string>? Option { get; set; }

        /// <summary>选项激活时的管道覆盖配置</summary>
        [JsonProperty("pipeline_override")]
        public Dictionary<string, JToken>? PipelineOverride { get; set; }

        [ObservableProperty] [JsonIgnore] private string _displayName = string.Empty;

        [ObservableProperty] [JsonIgnore] private bool _hasDescription;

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
                LoggerHelper.Warning($"Failed to resolve option case description for '{Name}': {ex.Message}");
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

        public override string? ToString()
        {
            var settings = new JsonSerializerSettings
            {
                Formatting = Formatting.Indented,
                NullValueHandling = NullValueHandling.Ignore,
                DefaultValueHandling = DefaultValueHandling.Ignore
            };
            return JsonConvert.SerializeObject(PipelineOverride, settings);
        }
    }

    /// <summary>
    /// Option 配置项的输入字段（用于 input 类型）
    /// </summary>
    public class MaaInterfaceOptionInput
    {
        /// <summary>输入字段唯一标识符</summary>
        [JsonProperty("name")]
        public string? Name { get; set; }

        /// <summary>输入字段显示名称，支持国际化（以$开头）</summary>
        [JsonProperty("label")]
        public string? Label { get; set; }

        // /// <summary>输入字段详细描述，支持 Markdown</summary>
        [JsonProperty("description")]
        public string? Description { get; set; }

        /// <summary>输入字段的默认值</summary>
        [JsonProperty("default")]
        public string? Default { get; set; }

        /// <summary>pipeline_override 中的数据类型: "string", "int", "bool"</summary>
        [JsonProperty("pipeline_type")]
        public string? PipelineType { get; set; }

        /// <summary>正则表达式，用于校验用户输入</summary>
        [JsonProperty("verify")]
        public string? Verify { get; set; }

        /// <summary>正则校验错误时显示的信息，支持国际化</summary>
        [JsonProperty("pattern_msg")]
        public string? PatternMsg { get; set; }

        /// <summary>获取显示名称（优先 Label，否则 Name）</summary>
        [JsonIgnore]
        public string DisplayName => Label ?? Name ?? string.Empty;
    }

    /// <summary>
    /// Option 配置项定义
    /// </summary>
    public class MaaInterfaceOptionHotkey
    {
        [JsonProperty("name")] public string? Name { get; set; }
        [JsonProperty("label")] public string? Label { get; set; }
        [JsonProperty("description")] public string? Description { get; set; }
        [JsonProperty("default")] public string? Default { get; set; }
    }

    public class MaaInterfaceSelectAdvanced
    {
        [JsonProperty("name")]
        public string? Name { get; set; }

        [JsonProperty("data")] public Dictionary<string, string?> Data = new();

        [JsonIgnore] public string PipelineOverride = "{}";

        public override string? ToString()
        {
            return Name ?? string.Empty;
        }
    }

    public class MaaInterfaceSelectOption
    {
        [JsonProperty("name")]
        public string? Name { get; set; }

        /// <summary>用于 select/switch 类型的选项索引</summary>
        [JsonProperty("index")]
        public int? Index { get; set; }

        /// <summary>用于 checkbox 类型的多选 case 名称列表</summary>
        [JsonProperty("selected_cases")]
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
        public List<string>? SelectedCases { get; set; }

        /// <summary>用于 input 类型的字段数据（key: 字段名, value: 用户输入值）</summary>
        [JsonProperty("data")]
        public Dictionary<string, string?>? Data { get; set; }

        /// <summary>子配置项列表（当选中某个 case 时会展开的选项）</summary>
        [JsonProperty("sub_options")]
        public List<MaaInterfaceSelectOption>? SubOptions { get; set; }

        /// <summary>input 类型生成的 pipeline override（运行时使用）</summary>
        [JsonIgnore]
        public string PipelineOverride { get; set; } = "{}";

        /// <summary>
        /// 获取显示名称（从对应的 MaaInterfaceOption 复制），用于 UI 显示
        /// </summary>
        [JsonIgnore]
        public string DisplayName
        {
            get
            {
                if (string.IsNullOrEmpty(Name))
                    return string.Empty;

                // 从 MaaProcessor.Interface.Option 中查找对应的 MaaInterfaceOption
                if (MaaProcessor.Interface?.Option?.TryGetValue(Name, out var interfaceOption) == true)
                {
                    return interfaceOption.DisplayName;
                }

                return Name;
            }
        }

        public override string? ToString()
        {
            return Name ?? string.Empty;
        }
    }
}
