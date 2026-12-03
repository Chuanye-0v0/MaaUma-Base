using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class MaaInterface
{
    /// <summary>
    /// 替换单个字符串中的 {PROJECT_DIR} 占位符，并标准化为当前系统的路径格式
    /// </summary>
    /// <param name="input">待处理的字符串（可能包含路径片段）</param>
    /// <param name="replacement">占位符替换值（项目目录路径）</param>
    /// <param name="checkIfPath">是否检查 input 是否为路径。
    /// - 为 false（默认）：无 {PROJECT_DIR} 时直接 Path.Combine 拼接
    /// - 为 true：无 {PROJECT_DIR} 时，仅当 input 是路径才拼接，否则原样返回</param>
    /// <returns>替换后并标准化路径格式的字符串</returns>
    public static string? ReplacePlaceholder(string? input, string? replacement, bool checkIfPath = false)
    {
        // 处理输入为空的情况，保持原有行为
        if (string.IsNullOrEmpty(input))
            return string.Empty;

        // 处理替换值为 null 的情况（避免 Replace 抛出空引用异常）
        string safeReplacement = replacement ?? string.Empty;

        string result;
        // 步骤1：检查是否包含 {PROJECT_DIR} 占位符
        if (input.Contains("{PROJECT_DIR}"))
        {
            // 有占位符，直接替换
            result = input.Replace("{PROJECT_DIR}", safeReplacement);
        }
        else
        {
            var path = Path.Combine(safeReplacement, input);
            // 无占位符
            if (checkIfPath)
            {
                if (File.Exists(path))
                    return path;
                result = input;
            }
            else
            {
                // 未开启路径检查：直接拼接
                result = path;
            }
        }

        // 步骤2：标准化路径分隔符（适配当前操作系统，不检查文件是否存在）
        return NormalizePathSeparators(result);
    }

    /// <summary>
    /// 判断字符串是否看起来像路径（相对路径或绝对路径）
    /// </summary>
    private static bool IsPathLike(string input)
    {
        if (string.IsNullOrWhiteSpace(input))
            return false;

        // 包含路径分隔符
        if (input.Contains('/') || input.Contains('\\'))
            return true;

        // 绝对路径（Windows 盘符 或 Unix 根目录）
        if (Path.IsPathRooted(input))
            return true;

        // 以 . 或 .. 开头的相对路径
        if (input.StartsWith("./") || input.StartsWith(".\\") || input.StartsWith("../") || input.StartsWith("..\\") || input == "." || input == "..")
            return true;

        // 包含常见的文件扩展名
        var ext = Path.GetExtension(input);
        if (!string.IsNullOrEmpty(ext))
            return true;

        return false;
    }

    /// <summary>
    /// 替换字符串列表中所有元素的 {PROJECT_DIR} 占位符，并标准化路径格式
    /// </summary>
    /// <param name="inputs">待处理的字符串列表（可能包含路径片段）</param>
    /// <param name="replacement">占位符替换值（项目目录路径）</param>
    /// <param name="checkIfPath">是否检查每个元素是否为路径（详见单个字符串版本的说明）</param>
    /// <returns>处理后的字符串列表</returns>
    public static List<string> ReplacePlaceholder(IEnumerable<string>? inputs, string? replacement, bool checkIfPath = false)
    {
        if (inputs == null)
            return new List<string>();

        // 复用单个字符串的处理逻辑（自动包含占位符替换和路径标准化）
        return inputs.ToList().ConvertAll(input => ReplacePlaceholder(input, replacement, checkIfPath)!);
    }

    /// <summary>
    /// 辅助方法：标准化路径分隔符（核心逻辑）
    /// - 将所有 / 和 \ 统一替换为当前系统的路径分隔符
    /// - 移除连续的重复分隔符（避免 "a//b" 这类无效格式）
    /// - 不改变路径结构、不补全路径、不检查文件存在性
    /// </summary>
    private static string NormalizePathSeparators(string path)
    {
        if (string.IsNullOrEmpty(path))
            return path;

        // 1. 获取当前系统的路径分隔符（Windows 是 \，Linux/macOS 是 /）
        char targetSeparator = Path.DirectorySeparatorChar;

        // 2. 将所有 / 和 \ 统一替换为目标分隔符
        string normalized = path.Replace('/', targetSeparator).Replace('\\', targetSeparator);

        // 3. 移除连续的重复分隔符（例如 "a//b\\\c" → "a/b/c" 或 "a\b\c"）
        StringBuilder sb = new StringBuilder(normalized.Length);
        char lastChar = '\0';
        foreach (char c in normalized)
        {
            // 跳过与上一个字符相同的分隔符
            if (c == targetSeparator && lastChar == targetSeparator)
                continue;

            sb.Append(c);
            lastChar = c;
        }
        return sb.ToString();
    }
}
