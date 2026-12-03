using MFAAvalonia.Helper.Converters;
using Newtonsoft.Json;
using System;
using System.Collections.Generic;
using System.Linq;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class MaaInterface
{
    [JsonProperty("interface_version")]
    public int? InterfaceVersion { get; set; }

    [JsonProperty("import")]
    [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
    public List<string>? Import { get; set; }

    [JsonProperty("pretask")]
    [JsonConverter(typeof(GenericSingleOrListConverter<MaaInterfacePreTask>))]
    public List<MaaInterfacePreTask>? PreTask { get; set; }

    /// <summary>
    /// 多语言支持配置，键为语言代码，值为对应的翻译文件路径（相对于 interface.json 同目录）
    /// 示例: { "zh_cn": "interface_zh.json", "en_us": "interface_en.json" }
    /// </summary>
    [JsonProperty("languages")]
    public Dictionary<string, string>? Languages { get; set; }

    [JsonProperty("mirrorchyan_rid")]
    public string? RID { get; set; }

    [JsonProperty("mirrorchyan_multiplatform")]
    public bool? Multiplatform { get; set; }

    [JsonProperty("name")]
    public string? Name { get; set; }

    [JsonProperty("label")]
    public string? Label { get; set; }

    [JsonProperty("version")]
    public string? Version { get; set; }

    [JsonProperty("telemetry")]
    public MaaInterfaceTelemetry? Telemetry { get; set; }

    public class MaaInterfaceTelemetry
    {
        [JsonProperty("sentry")]
        public MaaInterfaceSentryTelemetry? Sentry { get; set; }
    }

    public class MaaInterfaceSentryTelemetry
    {
        [JsonProperty("dsn")]
        public string? Dsn { get; set; }

        [JsonProperty("tracing")]
        public bool? Tracing { get; set; }

        [JsonProperty("traces_sample_rate")]
        public double? TracesSampleRate { get; set; }

        [JsonProperty("failure_attachments_sample_rate")]
        public double? FailureAttachmentsSampleRate { get; set; }

        [JsonProperty("environment")]
        public string? Environment { get; set; }
    }

    [JsonProperty("__mfa_max_version")]
    public string? MFAMaxVersion { get; set; }

    [JsonProperty("__mfa_min_version")]
    public string? MFAMinVersion { get; set; }

    [JsonProperty("welcome")]
    [JsonConverter(typeof(MaaWelcomeConverter))]
    public List<MaaInterfaceWelcome>? Welcome { get; set; }

    public class MaaInterfaceWelcome
    {
        [JsonProperty("label")]
        public string? Label { get; set; }

        [JsonProperty("content")]
        public string? Content { get; set; }

        [JsonIgnore]
        public bool IsLegacyString { get; set; }
    }

    [JsonProperty("message")]
    public string? Message { get; set; }

    [JsonProperty("github")]
    public string? Github { get; set; }

    [JsonProperty("url")]
    public string? Url { get; set; }

    [JsonProperty("title")]
    public string? Title { get; set; }

    [JsonProperty("custom_title")]
    public string? CustomTitle { get; set; }

    [JsonProperty("default_controller")]
    public string? DefaultController { get; set; }

    [JsonProperty("lock_controller")]
    public bool LockController { get; set; }

    [JsonProperty("controller")]
    public List<MaaResourceController>? Controller { get; set; }
    [JsonProperty("resource")]
    public List<MaaInterfaceResource>? Resource { get; set; }
    [JsonProperty("group")]
    public List<MaaInterfaceTaskGroup>? Group { get; set; }
    [JsonProperty("task")]
    public List<MaaInterfaceTask>? Task { get; set; }

    [JsonProperty("agent")]
    [JsonConverter(typeof(GenericSingleOrListConverter<MaaInterfaceAgent>))]
    public List<MaaInterfaceAgent>? Agent { get; set; }

    [JsonProperty("advanced")]
    public Dictionary<string, MaaInterfaceAdvancedOption>? Advanced { get; set; }

    [JsonProperty("option")]
    public Dictionary<string, MaaInterfaceOption>? Option { get; set; }

    /// <summary>
    /// 全局选项配置，为一个字符串数组，数组元素应与 option 配置中的键名对应。
    /// 该选项生成的参数会参与到所有任务的 pipeline override 中，优先级最低。
    /// 覆盖顺序：global_option &lt; resource.option &lt; controller.option &lt; task.option
    /// </summary>
    [JsonProperty("global_option")]
    [JsonConverter(typeof(GenericSingleOrListConverter<string>))]
    public List<string>? GlobalOption { get; set; }

    [JsonProperty("setting")]
    public List<MaaInterfaceSetting>? Setting { get; set; }

    /// <summary>运行时使用的全局选项配置（与 MaaInterfaceTask.Option 类似）</summary>
    [JsonIgnore]
    public List<MaaInterfaceSelectOption>? GlobalSelectOptions { get; set; }

    /// <summary>
    /// 预设配置，为一个对象数组。每个预设是一套预定义的任务勾选状态与选项值的快照。
    /// </summary>
    [JsonProperty("preset")]
    public List<MaaInterfacePreset>? Preset { get; set; }

    [JsonExtensionData]
    public Dictionary<string, object> AdditionalData { get; set; } = new();

    [JsonIgnore]
    public Dictionary<string, MaaInterfaceResource> Resources { get; } = new();

    /// <summary>联系方式信息，显示在"关于"页面。支持文件路径、URL或直接文本，内容支持Markdown格式。支持国际化（以$开头）</summary>
    [JsonProperty("contact")]
    public string? Contact { get; set; }

    /// <summary>项目描述信息，显示在"关于"页面。支持文件路径、URL或直接文本，内容支持Markdown格式。支持国际化（以$开头）</summary>
    [JsonProperty("description")]
    public string? Description { get; set; }

    /// <summary>项目许可证信息，显示在"关于"页面。支持文件路径、URL或直接文本，内容支持Markdown格式。支持国际化（以$开头）</summary>
    [JsonProperty("license")]
    public string? License { get; set; }

    /// <summary>
    /// 将另一个 MaaInterface 合并到当前实例中 (传入的 other 实例优先级更高，会覆盖当前实例的同名字段)
    /// </summary>
    public void Merge(MaaInterface? other)
    {
        if (other == null) return;

        if (other.InterfaceVersion != null) InterfaceVersion = other.InterfaceVersion;
        if (!string.IsNullOrEmpty(other.RID)) RID = other.RID;
        if (other.Multiplatform != null) Multiplatform = other.Multiplatform;
        if (!string.IsNullOrEmpty(other.Name)) Name = other.Name;
        if (!string.IsNullOrEmpty(other.Label)) Label = other.Label;
        if (!string.IsNullOrEmpty(other.Version)) Version = other.Version;
        if (other.Telemetry != null) Telemetry = other.Telemetry;
        if (!string.IsNullOrEmpty(other.MFAMaxVersion)) MFAMaxVersion = other.MFAMaxVersion;
        if (!string.IsNullOrEmpty(other.MFAMinVersion)) MFAMinVersion = other.MFAMinVersion;
        if (other.Welcome != null)
        {
            Welcome = other.Welcome.Select(item => new MaaInterfaceWelcome
            {
                Label = item.Label,
                Content = item.Content,
                IsLegacyString = item.IsLegacyString,
            }).ToList();
        }
        if (!string.IsNullOrEmpty(other.Message)) Message = other.Message;
        if (!string.IsNullOrEmpty(other.Github)) Github = other.Github;
        if (!string.IsNullOrEmpty(other.Url)) Url = other.Url;
        if (!string.IsNullOrEmpty(other.Title)) Title = other.Title;
        if (!string.IsNullOrEmpty(other.CustomTitle)) CustomTitle = other.CustomTitle;
        if (!string.IsNullOrEmpty(other.DefaultController)) DefaultController = other.DefaultController;
        if (other.LockController) LockController = other.LockController;
        if (!string.IsNullOrEmpty(other.Contact)) Contact = other.Contact;
        if (!string.IsNullOrEmpty(other.Description)) Description = other.Description;
        if (!string.IsNullOrEmpty(other.License)) License = other.License;
        if (other.Agent is { Count: > 0 }) Agent = other.Agent;

        Advanced = MergeDictionaries(Advanced, other.Advanced);
        Option = MergeDictionaries(Option, other.Option);
        Languages = MergeDictionaries(Languages, other.Languages);

        // Merge AdditionalData
        if (other.AdditionalData != null)
        {
            foreach (var kvp in other.AdditionalData)
            {
                AdditionalData[kvp.Key] = kvp.Value;
            }
        }

        Controller = MergeLists(Controller, other.Controller, c => c.Name);
        Resource = MergeLists(Resource, other.Resource, r => r.Name);
        Group = MergeLists(Group, other.Group, g => g.Name);
        Task = MergeTasks(Task, other.Task);
        Preset = MergeLists(Preset, other.Preset, p => p.Name);
        PreTask = AppendLists(PreTask, other.PreTask);
        Setting = AppendLists(Setting, other.Setting);
        GlobalOption = AppendDistinct(GlobalOption, other.GlobalOption);
    }

    private static Dictionary<TK, TV>? MergeDictionaries<TK, TV>(Dictionary<TK, TV>? first, Dictionary<TK, TV>? second) where TK : notnull
    {
        if (first == null && second == null) return null;
        if (first == null) return new Dictionary<TK, TV>(second!);
        if (second == null) return new Dictionary<TK, TV>(first);

        var result = new Dictionary<TK, TV>(first);
        foreach (var kvp in second)
        {
            if (typeof(TV) == typeof(MaaInterfaceOption) && result.TryGetValue(kvp.Key, out var existingVal) && existingVal is MaaInterfaceOption opt1 && kvp.Value is MaaInterfaceOption opt2)
            {
                opt1.Merge(opt2);
            }
            else
            {
                result[kvp.Key] = kvp.Value;
            }
        }
        return result;
    }

    private static List<MaaInterfaceTask>? MergeTasks(List<MaaInterfaceTask>? first, List<MaaInterfaceTask>? second)
    {
        if (first == null && second == null) return null;
        if (first == null) return new List<MaaInterfaceTask>(second!);
        if (second == null) return new List<MaaInterfaceTask>(first);

        // 深拷贝一份 first
        var result = first.Select(t => t.Clone()).ToList();

        foreach (var item in second)
        {
            var key = item.Name;
            if (!string.IsNullOrEmpty(key))
            {
                var existingItem = result.FirstOrDefault(i => i.Name == key);
                if (existingItem != null)
                {
                    existingItem.Merge(item);
                }
                else
                {
                    result.Add(item);
                }
            }
            else
            {
                result.Add(item);
            }
        }
        return result;
    }

    private static List<T>? MergeLists<T>(List<T>? first, List<T>? second, Func<T, string?> keySelector)
    {
        if (first == null && second == null) return null;
        if (first == null) return new List<T>(second!);
        if (second == null) return new List<T>(first);

        var result = new List<T>(first);

        foreach (var item in second)
        {
            var key = keySelector(item);
            if (!string.IsNullOrEmpty(key))
            {
                var index = result.FindIndex(i => keySelector(i) == key);
                if (index >= 0)
                {
                    result[index] = item;
                }
                else
                {
                    result.Add(item);
                }
            }
            else
            {
                result.Add(item);
            }
        }
        return result;
    }

    private static List<T>? AppendLists<T>(List<T>? first, List<T>? second)
    {
        if (first == null && second == null) return null;
        return [.. first ?? [], .. second ?? []];
    }

    private static List<string>? AppendDistinct(List<string>? first, List<string>? second)
    {
        if (first == null && second == null) return null;
        return (first ?? []).Concat(second ?? []).Distinct().ToList();
    }

    public override string? ToString()
    {
        var settings = new JsonSerializerSettings
        {
            Formatting = Formatting.Indented,
            NullValueHandling = NullValueHandling.Ignore,
            DefaultValueHandling = DefaultValueHandling.Ignore
        };

        return JsonConvert.SerializeObject(this, settings);
    }
}
