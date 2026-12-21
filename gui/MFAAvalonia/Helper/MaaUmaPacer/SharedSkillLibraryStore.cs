using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

/// <summary>Only a saved named list is shared. Each launch gets its own complete snapshot.</summary>
public static class SharedSkillLibraryStore
{
    private static readonly object Gate = new();
    private static string FilePath => Path.Combine(UmaPublicRuntime.BackendRoot, "runs", "shared-skill-lists.json");
    public static event Action? Changed;
    public static string? LoadError { get; private set; }

    public static JArray Lists()
    {
        lock (Gate)
        {
            try
            {
                var lists = Read();
                LoadError = null;
                return lists;
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException or InvalidDataException)
            {
                LoadError = "技能清单读取失败，原文件已保留。" + ex.Message;
                return new JArray();
            }
        }
    }

    public static JObject? Snapshot(string id, int through)
    {
        var saved = Lists().OfType<JObject>().FirstOrDefault(x => (string?)x["id"] == id);
        if (saved?["tiers"] is not JArray tiers || through < 1 || through > tiers.Count) return null;
        var copy = (JObject)saved.DeepClone();
        copy["through"] = through;
        return copy;
    }

    private static JArray Read() => (JArray)ReadDocument()["lists"]!;

    private static JObject ReadDocument()
    {
        if (!File.Exists(FilePath)) return new JObject { ["version"]=1, ["lists"]=new JArray() };
        var doc = JObject.Parse(File.ReadAllText(FilePath, Encoding.UTF8));
        if (doc["version"]?.Type != JTokenType.Integer || (int)doc["version"]! != 1 || doc["lists"] is not JArray lists)
            throw new InvalidDataException("无法识别技能清单文件版本。");
        Validate(lists);
        return doc;
    }

    internal static JArray PreviousVersions()
    {
        lock(Gate) return ReadDocument()["history"] as JArray ?? new JArray();
    }

    private static void Validate(JArray lists)
    {
        var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var ids = new HashSet<string>(StringComparer.Ordinal);
        foreach (var token in lists)
        {
            if (token is not JObject item || item["name"]?.Type != JTokenType.String
                || string.IsNullOrWhiteSpace((string?)item["name"]) || item["id"]?.Type != JTokenType.String
                || string.IsNullOrWhiteSpace((string?)item["id"]) || !ids.Add((string)item["id"]!)
                || item["tiers"] is not JArray { Count: >= 1 and <= 8 } tiers || item["avoid"] is not JArray avoid)
                throw new InvalidDataException("清单名称或档位无效。");
            if (!names.Add(((string)item["name"]!).Trim()))
                throw new InvalidDataException("已有同名清单，请换个名称。");
            var used = new HashSet<string>(StringComparer.Ordinal);
            void CheckSkills(JArray skills)
            {
                if (skills.Any(s => s.Type != JTokenType.String || string.IsNullOrWhiteSpace((string?)s) || !used.Add((string)s!)))
                    throw new InvalidDataException("技能编号重复或为空。");
            }
            CheckSkills(avoid);
            foreach (var tier in tiers)
            {
                if (tier is not JObject row || row["skills"] is not JArray skills
                    || row["id"]?.Type != JTokenType.String || row["label"]?.Type != JTokenType.String)
                    throw new InvalidDataException("清单档位无效。");
                CheckSkills(skills);
            }
        }
    }

    // Compare only the edited row. Other lists may have changed in a second panel.
    internal static void Write(JObject? previous, params JObject[] replacements)
    {
        lock (Gate)
        {
            var doc = ReadDocument();
            var lists = (JArray)doc["lists"]!;
            var original = previous == null ? null : lists.OfType<JObject>()
                .FirstOrDefault(x => (string?)x["id"] == (string?)previous["id"]);
            if (previous != null && !JToken.DeepEquals(previous, original))
                throw new InvalidDataException("该清单已在其他窗口修改，请重新载入或另存副本。");
            var index = original == null ? lists.Count : lists.IndexOf(original);
            original?.Remove();
            foreach (var row in replacements) lists.Insert(index++, row.DeepClone());
            Validate(lists);
            if (original != null && replacements.Length > 0 && !JToken.DeepEquals(original, replacements[0]))
            {
                var history = doc["history"] as JArray ?? new JArray();
                var copy = (JObject)original.DeepClone();
                copy["id"] = Guid.NewGuid().ToString("N");
                copy["source"] = $"保存历史 · {DateTime.Now:MM-dd HH:mm}";
                history.Insert(0,copy);
                if (doc["history"] == null) doc["history"] = history;
            }
            var path = FilePath;
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            var temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
            try
            {
                File.WriteAllText(temp, doc.ToString(Formatting.Indented), new UTF8Encoding(false));
                File.Move(temp, path, true);
            }
            finally
            {
                if (File.Exists(temp)) File.Delete(temp);
            }
            LoadError = null;
        }
        Changed?.Invoke();
    }

    internal static string Unused(string name, IEnumerable<string> taken)
    {
        var names = new HashSet<string>(taken, StringComparer.OrdinalIgnoreCase);
        var result = name;
        for (var n = 2; names.Contains(result); n++) result = $"{name} ({n})";
        return result;
    }

    internal static JObject Blank(string name, int count = 4)
    {
        string[] labels = ["必学", "优先", "备选", "补充"];
        return new JObject
        {
            ["id"] = Guid.NewGuid().ToString("N"), ["name"] = name, ["avoid"] = new JArray(),
            ["tiers"] = new JArray(Enumerable.Range(0, count).Select(i => new JObject
            {
                ["id"] = $"T{i}", ["label"] = i < labels.Length ? labels[i] : $"第 {i+1} 档",
                ["skills"] = new JArray()
            }))
        };
    }
}
