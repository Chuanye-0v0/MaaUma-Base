using Lang.Avalonia;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using MFAAvalonia.ViewModels.Other;
using Newtonsoft.Json.Linq;
using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using System.Threading;

namespace MFAAvalonia.Extensions;

public static partial class MFAExtensions
{
    public static string GetFallbackCommand()
    {
        return RuntimeInformation.IsOSPlatform(OSPlatform.Windows)
            ? "cmd.exe"
            : "/bin/bash";
    }

    public static MaaToken ToMaaToken(
        this Dictionary<string, JToken>? taskModels)
    {
        // 空安全处理：输入为 null 时返回空字典，避免空引用异常
        var nonNullModels = taskModels ?? new Dictionary<string, JToken>();

        // 转换逻辑：遍历集合，将每个 JToken 转为 MaaToken，构建字典
        return MaaToken.FromDictionary(nonNullModels);
    }


    // public static Dictionary<TKey, JToken> MergeJTokens<TKey>(
    //     this IEnumerable<KeyValuePair<TKey, JToken>>? taskModels,
    //     IEnumerable<KeyValuePair<TKey, JToken>>? additionalModels) where TKey : notnull
    // {
    //
    //     if (additionalModels == null)
    //         return taskModels?.ToDictionary() ?? new Dictionary<TKey, JToken>();
    //     return taskModels?
    //             .Concat(additionalModels)
    //             .GroupBy(pair => pair.Key)
    //             .ToDictionary(
    //                 group => group.Key,
    //                 group =>
    //                 {
    //                     var mergedModel = group.First().Value;
    //                     foreach (var taskModel in group.Skip(1))
    //                     {
    //                         mergedModel.Merge(taskModel.Value);
    //                     }
    //                     return mergedModel;
    //                 }
    //             )
    //         ?? new Dictionary<TKey, JToken>();
    // }

    // public static JToken Merge(this JToken? target, JToken? source)
    // {
    //     if (target == null) return source;
    //     if (source == null) return target;
    //
    //     // 确保目标和源都是 JObject 类型
    //     if (target.Type != JTokenType.Object || source.Type != JTokenType.Object)
    //         return target;
    //
    //     var targetObj = (JObject)target;
    //     var sourceObj = (JObject)source;
    //
    //     // 遍历源对象的所有属性
    //     foreach (var property in sourceObj.Properties())
    //     {
    //         string propName = property.Name;
    //         JToken? targetProp = targetObj.Property(propName)?.Value;
    //         JToken sourceProp = property.Value;
    //         if (propName == "attach")
    //         {
    //             // 仅当双方都是对象类型时才进行第一层字段合并
    //             if (targetProp != null && targetProp.Type == JTokenType.Object && sourceProp.Type == JTokenType.Object)
    //             {
    //                 JObject targetAttach = (JObject)targetProp;
    //                 JObject sourceAttach = (JObject)sourceProp;
    //
    //                 // 遍历sourceAttach的所有第一层字段，直接覆盖或添加（不递归）
    //                 foreach (var attachProp in sourceAttach.Properties())
    //                 {
    //                     string attachPropName = attachProp.Name;
    //                     JToken sourceAttachValue = attachProp.Value;
    //
    //                     // 目标存在该字段则直接用源覆盖（不递归），否则添加
    //                     targetAttach[attachPropName] = sourceAttachValue.DeepClone();
    //                 }
    //
    //                 targetObj[propName] = targetAttach;
    //             }
    //             // 目标不存在attach字段时，直接克隆源的attach
    //             else if (targetProp == null)
    //             {
    //                 targetObj[propName] = sourceProp.DeepClone();
    //             }
    //             // 若类型不匹配（如一方不是对象），则用源覆盖目标
    //             else
    //             {
    //                 targetObj[propName] = sourceProp.DeepClone();
    //             }
    //             continue;
    //         }
    //         // if (propName == "attach")
    //         // {
    //         //     // 仅当双方都是对象类型时才进行字段合并
    //         //     if (targetProp != null && targetProp.Type == JTokenType.Object && sourceProp.Type == JTokenType.Object)
    //         //     {
    //         //         JObject targetAttach = (JObject)targetProp;
    //         //         JObject sourceAttach = (JObject)sourceProp;
    //         //
    //         //         // 遍历sourceAttach的所有字段，逐个合并到targetAttach
    //         //         foreach (var attachProp in sourceAttach.Properties())
    //         //         {
    //         //             string attachPropName = attachProp.Name;
    //         //             JToken sourceAttachValue = attachProp.Value;
    //         //
    //         //             // 目标存在该字段则递归合并，否则直接添加
    //         //             if (targetAttach.ContainsKey(attachPropName))
    //         //             {
    //         //                 targetAttach[attachPropName] = Merge(targetAttach[attachPropName], sourceAttachValue);
    //         //             }
    //         //             else
    //         //             {
    //         //                 targetAttach[attachPropName] = sourceAttachValue.DeepClone();
    //         //             }
    //         //         }
    //         //
    //         //         targetObj[propName] = targetAttach;
    //         //     }
    //         //     // 目标不存在attach字段时，直接克隆源的attach
    //         //     else if (targetProp == null)
    //         //     {
    //         //         targetObj[propName] = sourceProp.DeepClone();
    //         //     }
    //         //     // 若类型不匹配（如一方不是对象），则用源覆盖目标
    //         //     else
    //         //     {
    //         //         targetObj[propName] = sourceProp.DeepClone();
    //         //     }
    //         //     continue;
    //         // }
    //         //
    //         // 处理 recognition 相关合并逻辑
    //         if (propName == "recognition")
    //         {
    //             if (targetProp != null && targetProp.Type == JTokenType.Object && sourceProp.Type == JTokenType.Object)
    //             {
    //                 JObject targetRecognition = (JObject)targetProp;
    //                 JObject sourceRecognition = (JObject)sourceProp;
    //
    //                 // 覆盖 type 属性
    //                 if (sourceRecognition.ContainsKey("type"))
    //                 {
    //                     targetRecognition["type"] = sourceRecognition["type"]?.DeepClone() ?? new JValue((string)null);
    //                 }
    //
    //                 // 处理 recognition 内部的 param 属性，递归合并
    //                 if (sourceRecognition.ContainsKey("param") && targetRecognition.ContainsKey("param") && targetRecognition["param"]?.Type == JTokenType.Object && sourceRecognition["param"]?.Type == JTokenType.Object)
    //                 {
    //                     targetRecognition["param"] = Merge(targetRecognition["param"], sourceRecognition["param"]);
    //                 }
    //                 else if (sourceRecognition.ContainsKey("param") && targetRecognition["param"] == null)
    //                 {
    //                     targetRecognition["param"] = sourceRecognition["param"]?.DeepClone();
    //                 }
    //
    //                 targetObj[propName] = targetRecognition;
    //             }
    //             else if (targetProp == null)
    //             {
    //                 targetObj[propName] = sourceProp.DeepClone();
    //             }
    //             continue;
    //         }
    //
    //         // 处理 action 相关合并逻辑
    //         if (propName == "action")
    //         {
    //             if (targetProp != null && targetProp.Type == JTokenType.Object && sourceProp.Type == JTokenType.Object)
    //             {
    //                 JObject targetAction = (JObject)targetProp;
    //                 JObject sourceAction = (JObject)sourceProp;
    //
    //                 // 覆盖 type 属性
    //                 if (sourceAction.ContainsKey("type"))
    //                 {
    //                     targetAction["type"] = sourceAction["type"]?.DeepClone() ?? new JValue((string)null);
    //                 }
    //
    //                 // 处理 action 内部的 param 属性，递归合并
    //                 if (sourceAction.ContainsKey("param") && targetAction.ContainsKey("param") && targetAction["param"]?.Type == JTokenType.Object && sourceAction["param"]?.Type == JTokenType.Object)
    //                 {
    //                     targetAction["param"] = Merge(targetAction["param"], sourceAction["param"]);
    //                 }
    //                 else if (sourceAction.ContainsKey("param") && targetAction["param"] == null)
    //                 {
    //                     targetAction["param"] = sourceAction["param"]?.DeepClone();
    //                 }
    //
    //                 targetObj[propName] = targetAction;
    //             }
    //             else if (targetProp == null)
    //             {
    //                 targetObj[propName] = sourceProp.DeepClone();
    //             }
    //             continue;
    //         }
    //
    //         // 其他普通属性直接替换或添加
    //         targetObj[propName] = sourceProp.DeepClone();
    //     }
    //
    //     return target;
    // }

    public static string FormatWith(this string format, params object[] args)
    {
        return string.Format(format, args);
    }

    public static void AddRange<T>(this ICollection<T>? collection, IEnumerable<T> newItems)
    {
        if (collection == null)
            return;
        if (collection is List<T> objList)
        {
            objList.AddRange(newItems);
        }
        else
        {
            foreach (T newItem in newItems)
                collection.Add(newItem);
        }
    }

    extension(string? key)
    {
        public string ToLocalization()
        {
            if (string.IsNullOrWhiteSpace(key))
                return string.Empty;

            return I18nManager.Instance.GetResource(key) ?? key;
        }

        public string ToLocalizationFormatted(bool transformKey = true, params string[] args)
        {
            if (string.IsNullOrWhiteSpace(key)) return string.Empty;

            var localizedKey = key.ToLocalization();
            var processedArgs = transformKey
                ? Array.ConvertAll(args, a => a.ToLocalization() as object)
                : Array.ConvertAll(args, a => a as object);

            try
            {
                return Regex.Unescape(localizedKey.FormatWith(processedArgs));
            }
            catch
            {
                return localizedKey.FormatWith(processedArgs);
            }
        }
    }

    public static bool ContainsKey(this IEnumerable<LocalizationViewModel> settingViewModels, string key)
    {
        return settingViewModels.Any(vm => vm.ResourceKey == key);
    }

    public static bool ShouldSwitchButton(this List<MaaInterface.MaaInterfaceOptionCase>? cases, out int yes, out int no)
    {
        yes = -1;
        no = -1;

        if (cases == null || cases.Count != 2)
            return false;

        var yesItem = cases
            .Select((c, index) => new
            {
                c.Name,
                Index = index
            })
            .Where(x => x.Name?.Equals("yes", StringComparison.OrdinalIgnoreCase) == true).ToList();

        var noItem = cases
            .Select((c, index) => new
            {
                c.Name,
                Index = index
            })
            .Where(x => x.Name?.Equals("no", StringComparison.OrdinalIgnoreCase) == true).ToList();

        if (yesItem.Count == 0 || noItem.Count == 0)
            return false;

        yes = yesItem[0].Index;
        no = noItem[0].Index;

        return true;
    }

    public static void SafeCancel(this CancellationTokenSource? cts, bool useCancel = true)
    {
        if (cts == null || cts.IsCancellationRequested) return;

        try
        {
            if (useCancel) cts.Cancel();
            cts.Dispose();
        }
        catch (Exception e) { LoggerHelper.Error($"释放取消令牌源失败：原因={e.Message}", e); }
    }

    /// <summary>
    /// 安全移动元素的扩展方法（泛型版本）
    /// </summary>
    /// <param name="targetIndex">目标位置索引应先于实际插入位置</param>
    /// <remarks>当移动方向为向后移动时，实际插入位置会比targetIndex大1[8](@ref)</remarks>
    public static void MoveTo<T>(this IList<T> list, int sourceIndex, int targetIndex) where T : class
    {
        ValidateIndexes(list, sourceIndex, targetIndex);
        if (sourceIndex == targetIndex) return;

        var item = list[sourceIndex];

        list.RemoveAt(sourceIndex);

        list.Insert(targetIndex > sourceIndex ? targetIndex - 1 : targetIndex, item);
    }

    /// <summary>
    /// 安全移动元素的扩展方法（非泛型版本）
    /// </summary>
    public static void MoveTo(this IList list, int sourceIndex, int targetIndex)
    {
        ValidateIndexes(list, sourceIndex, targetIndex);
        if (sourceIndex == targetIndex) return;

        var item = list[sourceIndex];

        list.RemoveAt(sourceIndex);

        list.Insert(targetIndex > sourceIndex ? targetIndex - 1 : targetIndex, item);
    }

    // 扩展方法：范围判断
    public static bool Between(this double value, double min, double max)
        => value >= min && value <= max;
    private static void ValidateIndexes(IList list, int source, int target)
    {
        if (source < 0 || source >= list.Count)
            throw new ArgumentOutOfRangeException(nameof(source), "源索引越界");
        if (target < 0 || target > list.Count)
            throw new ArgumentOutOfRangeException(nameof(target), "目标索引越界");
    }
    private static void ValidateIndexes<T>(IList<T> list, int source, int target)
    {
        if (source < 0 || source >= list.Count)
            throw new ArgumentOutOfRangeException(nameof(source), "源索引越界");
        if (target < 0 || target > list.Count)
            throw new ArgumentOutOfRangeException(nameof(target), "目标索引越界");
    }

    public static string GetName(this VersionChecker.VersionType type)
    {
        return type.ToString().ToLower();
    }

    public static VersionChecker.VersionType ToVersionType(this string version)
    {
        if (version.Contains("alpha", StringComparison.OrdinalIgnoreCase))
            return VersionChecker.VersionType.Alpha;
        if (version.Contains("beta", StringComparison.OrdinalIgnoreCase)) return VersionChecker.VersionType.Beta;
        return VersionChecker.VersionType.Stable;
    }

    public static VersionChecker.VersionType ToVersionType(this int version)
    {
        if (version == 0)
            return VersionChecker.VersionType.Alpha;
        if (version == 1) return VersionChecker.VersionType.Beta;
        return VersionChecker.VersionType.Stable;
    }
}
