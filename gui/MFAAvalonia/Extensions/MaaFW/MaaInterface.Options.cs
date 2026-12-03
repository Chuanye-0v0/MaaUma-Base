using CommunityToolkit.Mvvm.ComponentModel;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.Converters;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class MaaInterface
{
    public partial class MaaInterfaceOption : ObservableObject
    {
        /// <summary>配置项唯一名称标识符</summary>
        [JsonIgnore]
        public string? Name { get; set; } = string.Empty;

        /// <summary>配置项类型: "select"(默认), "input", "switch", "checkbox"</summary>
        [JsonProperty("type")]
        public string? Type { get; set; }

        /// <summary>
        /// 可选。指定该配置项适用的控制器类型列表。
        /// 数组元素应与 controller 配置中的 name 字段对应。
        /// 若不指定，则表示该配置项在所有控制器类型中都可用。
        /// </summary>
        [JsonProperty("controller")]
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
        public List<string>? Controller { get; set; }

        /// <summary>
        /// 可选。指定该配置项适用的资源包列表。
        /// 数组元素应与 resource 配置中的 name 字段对应。
        /// 若不指定，则表示该配置项在所有资源包中都可用。
        /// </summary>
        [JsonProperty("resource")]
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
        public List<string>? Resource { get; set; }

        /// <summary>配置项显示标签，支持国际化（以$开头）</summary>
        [JsonProperty("label")]
        public string? Label { get; set; }

        /// <summary>配置项详细描述，支持文件路径/URL/Markdown文本</summary>
        [JsonProperty("description")]
        public string? Description { get; set; }

        /// <summary>配置项图标文件路径</summary>
        [JsonProperty("icon")]
        public string? Icon { get; set; }

        /// <summary>可选项列表（用于 select/switch/checkbox 类型）</summary>
        [JsonProperty("cases")]
        public List<MaaInterfaceOptionCase>? Cases { get; set; }

        /// <summary>输入字段列表（用于 input 类型）</summary>
        [JsonProperty("inputs")]
        public List<MaaInterfaceOptionInput>? Inputs { get; set; }

        [JsonProperty("hotkeys")]
        public List<MaaInterfaceOptionHotkey>? Hotkeys { get; set; }

        /// <summary>input 类型的管道覆盖配置（支持 {名称} 变量替换）</summary>
        [JsonProperty("pipeline_override")]
        public Dictionary<string, Dictionary<string, JToken>>? PipelineOverride { get; set; }

        /// <summary>
        /// 默认选项名称。
        /// select/switch 类型为单个字符串；checkbox 类型为字符串数组。
        /// 使用 GenericSingleOrListConverter 统一反序列化为 List&lt;string&gt;。
        /// </summary>
        [JsonProperty("default_case")]
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
        public List<string>? DefaultCases { get; set; }

        /// <summary>获取 select/switch 类型的默认 case 名称（取 DefaultCases 第一项）</summary>
        [JsonIgnore]
        public string? DefaultCase => DefaultCases?.FirstOrDefault();

        /// <summary>文档说明（旧版兼容）</summary>
        [JsonProperty("doc")]
        [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
        public List<string>? Document { get; set; }

        /// <summary>获取显示名称（优先 Label，否则 Name）</summary>
        [JsonIgnore]
        public string DisplayName => Label ?? Name ?? string.Empty;

        /// <summary>获取配置项类型（默认为 select）</summary>
        [JsonIgnore]
        public string OptionType => Type?.ToLower() ?? "select";

        /// <summary>是否为 select 类型</summary>
        [JsonIgnore]
        public bool IsSelect => OptionType == "select";

        /// <summary>是否为 input 类型</summary>
        [JsonIgnore]
        public bool IsInput => OptionType == "input";

        /// <summary>是否为 switch 类型</summary>
        [JsonIgnore]
        public bool IsSwitch => OptionType == "switch";

        /// <summary>是否为 checkbox 多选类型</summary>
        [JsonIgnore]
        public bool IsCheckbox => OptionType == "checkbox";

        [JsonIgnore]
        public bool IsHotkey => OptionType == "hotkey";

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

        /// <summary>
        /// 根据用户输入生成处理后的 pipeline override（用于 input 类型）
        /// </summary>
        /// <param name="inputValues">用户输入的值字典（key: 输入字段名，value: 用户输入值）</param>
        /// <returns>处理后的 JSON 字符串</returns>
        public string GenerateProcessedPipeline(Dictionary<string, string> inputValues)
        {
            if (PipelineOverride == null || (!IsInput && !IsHotkey)) return "{}";

            if (IsHotkey)
            {
                var converted = new Dictionary<string, string>();
                foreach (var hotkey in Hotkeys ?? [])
                {
                    if (string.IsNullOrEmpty(hotkey.Name)) continue;
                    var gesture = inputValues.GetValueOrDefault(hotkey.Name) ?? hotkey.Default ?? string.Empty;
                    AddHotkeyValues(converted, hotkey.Name, gesture);
                }
                inputValues = converted;
            }

            // 深拷贝原始数据
            var cloned = JsonConvert.DeserializeObject<Dictionary<string, Dictionary<string, JToken>>>(
                JsonConvert.SerializeObject(PipelineOverride)
            );

            if (cloned == null) return "{}";

            var typeMap = GetTypeMap();
            var regex = new Regex(@"\{([^{}]+)\}", RegexOptions.Compiled);

            foreach (var preset in cloned.Values)
            {
                foreach (var key in preset.Keys.ToList())
                {
                    var jToken = preset[key];
                    var newToken = ProcessToken(jToken, regex, inputValues, typeMap);
                    if (newToken != null)
                    {
                        preset[key] = newToken;
                    }
                }
            }

            return JsonConvert.SerializeObject(cloned, Formatting.Indented);
        }

        /// <summary>
        /// 获取输入字段的类型映射
        /// </summary>
        private Dictionary<string, Type> GetTypeMap()
        {
            var typeMap = new Dictionary<string, Type>();
            if (IsHotkey)
            {
                foreach (var hotkey in Hotkeys ?? [])
                {
                    if (string.IsNullOrEmpty(hotkey.Name)) continue;
                    typeMap[hotkey.Name] = typeof(long);
                    typeMap[$"{hotkey.Name}.primary"] = typeof(long);
                    typeMap[$"{hotkey.Name}.modifier1"] = typeof(long);
                    typeMap[$"{hotkey.Name}.modifier2"] = typeof(long);
                }
                return typeMap;
            }
            if (Inputs == null) return typeMap;

            foreach (var input in Inputs)
            {
                if (string.IsNullOrEmpty(input.Name)) continue;
                var typeName = (input.PipelineType ?? "string").ToLower();
                typeMap[input.Name] = typeName switch
                {
                    "int" => typeof(long),
                    "bool" => typeof(bool),
                    _ => typeof(string)
                };
            }
            return typeMap;
        }

        /// <summary>
        /// 获取输入字段的默认值映射
        /// </summary>
        private Dictionary<string, string> GetDefaultValues()
        {
            var defaults = new Dictionary<string, string>();
            if (IsHotkey)
            {
                foreach (var hotkey in Hotkeys ?? [])
                    if (!string.IsNullOrEmpty(hotkey.Name) && !string.IsNullOrEmpty(hotkey.Default))
                        AddHotkeyValues(defaults, hotkey.Name, hotkey.Default);
                return defaults;
            }
            if (Inputs == null) return defaults;

            foreach (var input in Inputs)
            {
                if (!string.IsNullOrEmpty(input.Name) && !string.IsNullOrEmpty(input.Default))
                {
                    defaults[input.Name] = input.Default;
                }
            }
            return defaults;
        }

        public static void AddHotkeyValues(Dictionary<string, string> values, string name, string gesture)
        {
            var keys = gesture.Split('+', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries);
            var primary = keys.LastOrDefault() ?? string.Empty;
            var modifiers = keys.Take(Math.Max(0, keys.Length - 1)).ToList();
            values[name] = HotkeyToVirtualKey(primary).ToString();
            values[$"{name}.primary"] = values[name];
            values[$"{name}.modifier1"] = modifiers.Count > 0 ? HotkeyToVirtualKey(modifiers[0]).ToString() : "0";
            values[$"{name}.modifier2"] = modifiers.Count > 1 ? HotkeyToVirtualKey(modifiers[1]).ToString() : "0";
        }

        private static int HotkeyToVirtualKey(string key)
        {
            if (key.Length == 1)
            {
                var ch = char.ToUpperInvariant(key[0]);
                if (char.IsLetterOrDigit(ch)) return ch;
            }
            if (key.StartsWith('F') && int.TryParse(key[1..], out var f) && f is >= 1 and <= 24) return 0x6F + f;
            return key.ToUpperInvariant() switch
            {
                "CTRL" or "CONTROL" => 0x11, "SHIFT" => 0x10, "ALT" => 0x12,
                "ENTER" => 0x0D, "ESC" or "ESCAPE" => 0x1B, "SPACE" => 0x20,
                "TAB" => 0x09, "BACKSPACE" => 0x08, "DELETE" => 0x2E,
                "UP" => 0x26, "DOWN" => 0x28, "LEFT" => 0x25, "RIGHT" => 0x27,
                _ => 0
            };
        }

        /// <summary>
        /// 处理 JToken 进行变量替换
        /// </summary>
        private JToken? ProcessToken(JToken? token, Regex regex, Dictionary<string, string> inputValues, Dictionary<string, Type> typeMap)
        {
            if (token == null) return null;

            return token.Type switch
            {
                JTokenType.String => ProcessStringToken(token, regex, inputValues, typeMap),
                JTokenType.Array => ProcessArrayToken(token, regex, inputValues, typeMap),
                JTokenType.Object => ProcessObjectToken(token, regex, inputValues, typeMap),
                _ => token
            };
        }

        /// <summary>
        /// 特殊标记，表示用户显式输入的 null 值
        /// </summary>
        public const string ExplicitNullMarker = "\0null";

        private JToken? ProcessStringToken(JToken token, Regex regex, Dictionary<string, string> inputValues, Dictionary<string, Type> typeMap)
        {
            var strVal = token.Value<string>();
            if (string.IsNullOrEmpty(strVal)) return token;

            string? currentPlaceholder = null;
            var defaults = GetDefaultValues();
            bool isExplicitNull = false;

            var newVal = regex.Replace(strVal, match =>
            {
                currentPlaceholder = match.Groups[1].Value;

                // 首先尝试从输入值获取
                if (inputValues.TryGetValue(currentPlaceholder, out var inputStr))
                {
                    // 检查是否是显式 null 标记
                    if (inputStr == ExplicitNullMarker)
                    {
                        isExplicitNull = true;
                        return string.Empty; // 临时返回空字符串，后面会处理
                    }
                    return inputStr;
                }

                // 尝试从默认值获取
                if (defaults.TryGetValue(currentPlaceholder, out var defaultStr))
                {
                    return defaultStr;
                }

                // 保持占位符
                return match.Value;
            });

            // 如果是显式 null，返回 JValue.CreateNull()
            if (isExplicitNull)
            {
                return JValue.CreateNull();
            }

            if (newVal != strVal && currentPlaceholder != null && typeMap.TryGetValue(currentPlaceholder, out var targetType))
            {
                try
                {
                    if (targetType != typeof(string))
                    {
                        var convertedValue = Convert.ChangeType(newVal, targetType);
                        return JToken.FromObject(convertedValue);
                    }
                }
                catch (Exception ex)
                {
                    LoggerHelper.Error($"Option 类型转换失败: {ex.Message}");
                }
            }

            return newVal != strVal ? JToken.FromObject(newVal) : token;
        }

        private JToken ProcessArrayToken(JToken token, Regex regex, Dictionary<string, string> inputValues, Dictionary<string, Type> typeMap)
        {
            var arr = (JArray)token;
            var newArr = new JArray();
            foreach (var item in arr)
            {
                var processedItem = ProcessToken(item, regex, inputValues, typeMap);
                if (processedItem != null)
                {
                    newArr.Add(processedItem);
                }
            }
            return newArr;
        }

        private JToken ProcessObjectToken(JToken token, Regex regex, Dictionary<string, string> inputValues, Dictionary<string, Type> typeMap)
        {
            var obj = (JObject)token;
            var newObj = new JObject();
            foreach (var property in obj.Properties())
            {
                var processedValue = ProcessToken(property.Value, regex, inputValues, typeMap);
                if (processedValue != null)
                {
                    newObj[property.Name] = processedValue;
                }
            }
            return newObj;
        }

        /// <summary>
        /// 验证用户输入是否合法
        /// </summary>
        /// <param name="inputName">输入字段名</param>
        /// <param name="value">用户输入值</param>
        /// <returns>验证结果和错误消息</returns>
        public (bool IsValid, string? ErrorMessage) ValidateInput(string inputName, string value)
        {
            var input = Inputs?.FirstOrDefault(i => i.Name == inputName);
            if (input == null) return (true, null);

            if (string.IsNullOrEmpty(input.Verify))
                return (true, null);

            try
            {
                var regex = new Regex(input.Verify);
                if (!regex.IsMatch(value))
                {
                    return (false, input.PatternMsg ?? $"输入格式不正确");
                }
            }
            catch (Exception ex)
            {
                LoggerHelper.Error($"正则表达式验证失败: {ex.Message}");
                return (true, null); // 正则出错时放行
            }

            return (true, null);
        }

        /// <summary>
        /// 验证所有输入字段
        /// </summary>
        public (bool IsValid, string? ErrorMessage) ValidateAllInputs(Dictionary<string, string?>? data)
        {
            if (!IsInput || Inputs == null) return (true, null);

            foreach (var input in Inputs)
            {
                if (string.IsNullOrEmpty(input.Name)) continue;
                var value = data != null && data.TryGetValue(input.Name, out var v) ? v ?? string.Empty : string.Empty;
                var result = ValidateInput(input.Name, value);
                if (!result.IsValid) return result;
            }
            return (true, null);
        }

        public void Merge(MaaInterfaceOption other)
        {
             if (other == null) return;
             if (!string.IsNullOrEmpty(other.Label)) Label = other.Label;
             if (!string.IsNullOrEmpty(other.Description)) Description = other.Description;
             if (!string.IsNullOrEmpty(other.Icon)) Icon = other.Icon;
             if (other.Cases != null) Cases = other.Cases;
             if (other.Inputs != null) Inputs = other.Inputs;
             if (other.Hotkeys != null) Hotkeys = other.Hotkeys;
             if (other.PipelineOverride != null) PipelineOverride = other.PipelineOverride;
             if (other.DefaultCases != null && other.DefaultCases.Count > 0) DefaultCases = other.DefaultCases;
             if (other.Controller != null) Controller = other.Controller;
             if (other.Resource != null) Resource = other.Resource;
        }
    }
}
