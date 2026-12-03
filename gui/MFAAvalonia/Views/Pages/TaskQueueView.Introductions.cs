using MFAAvalonia.Extensions;
using MFAAvalonia.Helper;
using MFAAvalonia.ViewModels.Pages;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using Avalonia.Threading;

namespace MFAAvalonia.Views.Pages;

public partial class TaskQueueView
{
    internal static string? GetTooltipText(string? description, List<string>? document)
    {
        // 优先使用 Description
        if (!string.IsNullOrWhiteSpace(description))
        {
            // 先按 interface 协议解析 $i18n、路径和 URL，确保 task.description 与其它 desc 行为一致。
            var result = description.ResolveContentAsync().GetAwaiter().GetResult();
            // 如果结果与输入相同（未被解析），尝试通过 resx i18n 系统解析（支持特殊任务描述等）
            if (result == description)
            {
                var localized = description.ToLocalization();
                if (localized != description)
                    return localized;
            }
            return result;
        }

        // 没有 Description 则使用 Document
        if (document is { Count: > 0 })
        {
            try
            {
                var input = Regex.Unescape(string.Join("\\n", document));
                return LanguageHelper.GetLocalizedString(input);
            }
            catch
            {
                return string.Join("\n", document);
            }
        }

        return null;
    }

    public static string ConvertCustomMarkup(string input, string outputFormat = "html")
    {
        // 定义简单替换规则（不需要动态逻辑的规则）
        var simpleRules = new Dictionary<string, Dictionary<string, string>>
        {
            // 颜色标记 [color:red]
            {
                @"\[color:(.*?)\]", new Dictionary<string, string>
                {
                    {
                        "markdown", "%{color:$1}"
                    },
                    {
                        "html", "<span style='color: $1;'>"
                    }
                }
            },
            // 字号标记 [size:20]
            {
                @"\[size:(\d+)\]", new Dictionary<string, string>
                {
                    {
                        "markdown", "<span style='font-size: $1px;'>"
                    },
                    {
                        "html", "<span style='font-size: $1px;'>"
                    }
                }
            },
            // 对齐标记 [align:center]
            {
                @"\[align:(left|center|right)\]", new Dictionary<string, string>
                {
                    {
                        "markdown", "<div style='text-align: $1;'>"
                    },
                    {
                        "html", "<div align='$1'>"
                    }
                }
            },
            // 关闭颜色标记 [/color]
            {
                @"\[/color\]", new Dictionary<string, string>
                {
                    {
                        "markdown", "%"
                    },
                    {
                        "html", "</span>"
                    }
                }
            },
            // 关闭字号标记 [/size]
            {
                @"\[/size\]", new Dictionary<string, string>
                {
                    {
                        "markdown", "</span>"
                    },
                    {
                        "html", "</span>"
                    }
                }
            },
            // 关闭对齐标记 [/align]
            {
                @"\[/align\]", new Dictionary<string, string>
                {
                    {
                        "markdown", "</div>"
                    },
                    {
                        "html", "</div>"
                    }
                }
            }
        };

        // 执行简单规则替换
        foreach (var rule in simpleRules)
        {
            input = Regex.Replace(
                input,
                rule.Key,
                m => rule.Value[outputFormat].Replace("$1", m.Groups.Count > 1 ? m.Groups[1].Value : ""),
                RegexOptions.IgnoreCase
            );
        }

        // 粗体、斜体等需要动态逻辑的标记 - 开始标记
        input = Regex.Replace(
            input,
            @"\[(b|i|u|s)\]",
            m =>
            {
                var tag = m.Groups[1].Value.ToLower();
                return outputFormat switch
                {
                    "markdown" => tag switch
                    {
                        "b" => "**",
                        "i" => "*",
                        "u" => "<u>",
                        "s" => "~~",
                        _ => ""
                    },
                    "html" => tag switch
                    {
                        "b" => "<strong>",
                        "i" => "<em>",
                        "u" => "<u>",
                        "s" => "<s>",
                        _ => ""
                    },
                    _ => ""
                };
            },
            RegexOptions.IgnoreCase
        );

        // 粗体、斜体等需要动态逻辑的标记 - 结束标记
        input = Regex.Replace(
            input,
            @"\[/(b|i|u|s)\]",
            m =>
            {
                var tag = m.Groups[1].Value.ToLower();
                return outputFormat switch
                {
                    "markdown" => tag switch
                    {
                        "b" => "**",
                        "i" => "*",
                        "u" => "</u>",
                        "s" => "~~",
                        _ => ""
                    },
                    "html" => tag switch
                    {
                        "b" => "</strong>",
                        "i" => "</em>",
                        "u" => "</u>",
                        "s" => "</s>",
                        _ => ""
                    },
                    _ => ""
                };
            },
            RegexOptions.IgnoreCase
        );


        input = outputFormat switch
        {
            "markdown" => ConvertLineBreaksForMarkdown(input), // Markdown换行需两个空格，但表格行除外
            "html" => ConvertLineBreaksForMarkdown(input.Replace("</br>", "<br/>")), // HTML换行，但表格行除外
            _ => input
        };
        return input;
    }

    /// <summary>
    /// 智能转换换行符，为非表格行添加 Markdown 换行所需的两个空格
    /// 表格行（以 | 结尾）不添加空格，以保持表格格式正确
    /// </summary>
    private static string ConvertLineBreaksForMarkdown(string input)
    {
        // 先将转义的 \n 转换为实际换行符
        return input;
        // 按行分割
        // var lines = input.Split('\n');
        //
        // for (int i = 0; i < lines.Length - 1; i++) // 最后一行不需要处理
        // {
        //     var line = lines[i].TrimEnd();
        //
        //     // 检查是否是表格行（以 | 结尾）或表格分隔行（包含 :---: 或 --- 等模式）
        //     bool isTableLine = line.EndsWith("|") || Regex.IsMatch(line, @"^\s*\|[\s\-:|]+\|\s*$");
        //
        //     // 非表格行添加两个空格以实现 Markdown 换行
        //     if (!isTableLine && !lines[i].EndsWith("  "))
        //     {
        //         lines[i] += "  ";
        //     }
        // }
        //
        // return string.Join("\n", lines);
    }


    private void OnLanguageChanged(object? sender, EventArgs e)
    {
        DispatcherHelper.PostOnMainThread(RefreshCurrentIntroduction, DispatcherPriority.Render);
    }

    private void RefreshCurrentIntroduction()
    {
        if (DataContext is not TaskQueueViewModel vm) return;

        var dragItem = vm.TaskItemViewModels.FirstOrDefault(item => item.EnableSetting);
        if (dragItem == null)
        {
            return;
        }

        IntroductionsCache.Clear();

        var cacheKey = dragItem.IsResourceOptionItem
            ? $"ResourceOption_{dragItem.ResourceItem?.Name}_{dragItem.ResourceItem?.GetHashCode()}"
            : $"{dragItem.Name}_{dragItem.InterfaceItem?.Entry}_{dragItem.InterfaceItem?.GetHashCode()}";

        var introduction = dragItem.IsResourceOptionItem
            ? ConvertCustomMarkup(dragItem.ResourceItem?.Description ?? string.Empty)
            : ConvertCustomMarkup(GetTooltipText(dragItem.InterfaceItem?.Description, dragItem.InterfaceItem?.Document) ?? string.Empty);

        IntroductionsCache.AddOrUpdate(cacheKey, introduction, (_, _) => introduction);
        SetMarkDown(introduction);

        var hasIntroduction = !string.IsNullOrWhiteSpace(introduction);
        if (!hasIntroduction)
        {
            SetSettingOnlyMode();
        }
        else
        {
            SetNormalMode();
        }
    }
}
