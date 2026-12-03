using MFAAvalonia.Extensions;
using Newtonsoft.Json.Linq;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Net;
using System.Net.Http.Headers;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using System.Threading.Tasks;

namespace MFAAvalonia.Helper;

public static partial class VersionChecker
{
    public static async Task<(string url, string latestVersion, string sha256)> GetLatestVersionAndDownloadUrlFromGithubAsync(
        string owner = "MaaXYZ",
        string repo = "MFAAvalonia",
        bool onlyCheck = false,
        string targetVersion = "",
        string currentVersion = "v0.0.0")
    {
        var versionType = repo.Equals("MFAAvalonia", StringComparison.OrdinalIgnoreCase)
            ? Instances.VersionUpdateSettingsUserControlModel.UIUpdateChannelIndex.ToVersionType()
            : Instances.VersionUpdateSettingsUserControlModel.ResourceUpdateChannelIndex.ToVersionType();
        string url = string.Empty;
        string latestVersion = string.Empty;
        string sha256 = string.Empty;
        if (string.IsNullOrWhiteSpace(owner) || string.IsNullOrWhiteSpace(repo))
            return (url, latestVersion, sha256);

        var releaseUrl = $"https://api.github.com/repos/{owner}/{repo}/releases";
        int page = 1;
        const int perPage = 30;
        using var httpClient = CreateHttpClientWithProxy();

        if (!string.IsNullOrWhiteSpace(Instances.VersionUpdateSettingsUserControlModel.GitHubToken))
        {
            httpClient.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue(
                "Bearer",
                Instances.VersionUpdateSettingsUserControlModel.GitHubToken);
        }

        httpClient.DefaultRequestHeaders.UserAgent.TryParseAdd("request");
        httpClient.DefaultRequestHeaders.Accept.TryParseAdd("application/json");

        // 用于存储找到的最佳版本
        JToken? bestRelease = null;
        string bestVersion = string.Empty;

        while (page < 101)
        {
            var urlWithParams = $"{releaseUrl}?per_page={perPage}&page={page}";
            try
            {
                var response = await httpClient.GetAsync(urlWithParams).ConfigureAwait(false);
                if (response.IsSuccessStatusCode)
                {
                    string json = await response.Content.ReadAsStringAsync().ConfigureAwait(false);
                    var tags = JArray.Parse(json);
                    if (tags.Count == 0)
                    {
                        break;
                    }
                    foreach (var tag in tags.OfType<JObject>())
                    {
                        // 检查是否为预发布版本
                        if ((bool)tag["prerelease"] && versionType == VersionType.Stable)
                        {
                            continue;
                        }

                        var tagVersion = tag["tag_name"]?.ToString() ?? string.Empty;
                        if (string.IsNullOrEmpty(tagVersion)) continue;
                        // 检查版本类型是否符合更新渠道
                        var isAlpha = tagVersion.Contains("alpha", StringComparison.OrdinalIgnoreCase);
                        var isBeta = tagVersion.Contains("beta", StringComparison.OrdinalIgnoreCase);

                        // Alpha渠道：接受所有版本（alpha、beta、stable）
                        // Beta渠道：接受beta和stable版本，不接受alpha
                        // Stable渠道：只接受stable版本，不接受alpha和beta
                        if (isAlpha && versionType != VersionType.Alpha)
                        {
                            continue;
                        }
                        if (isBeta && versionType == VersionType.Stable)
                        {
                            continue;
                        }

                        // 如果指定了目标版本，直接查找该版本
                        if (!string.IsNullOrEmpty(targetVersion) && tagVersion.Trim().Equals(targetVersion.Trim(), StringComparison.OrdinalIgnoreCase))
                        {
                            latestVersion = tagVersion;
                            if (IsNewVersionAvailable(latestVersion, currentVersion))
                            {
                                if (onlyCheck && repo != "MFAAvalonia")
                                    SaveRelease(tag, "body");
                                if (!onlyCheck && repo != "MFAAvalonia")
                                    SaveChangelog(tag, "body");
                            }
                            (url, sha256) = await GetDownloadUrlFromGitHubReleaseAsync(latestVersion, owner, repo).ConfigureAwait(false);
                            return (url, latestVersion, sha256);
                        }

                        // 比较版本，找到符合条件的最新版本
                        if (string.IsNullOrEmpty(targetVersion))
                        {
                            if (string.IsNullOrEmpty(bestVersion) || IsNewVersionAvailable(tagVersion, bestVersion))
                            {
                                bestVersion = tagVersion;
                                bestRelease = tag;
                            }
                        }
                    }
                }
                else if (response.StatusCode == HttpStatusCode.Forbidden && response.ReasonPhrase?.Contains("403") == true)
                {
                    LoggerHelper.Error("GitHub API 速率限制已超出，请稍后再试。");
                    throw new Exception("GitHub API速率限制已超出，请稍后再试。");
                }
                else
                {
                    LoggerHelper.Error($"请求 GitHub 失败：状态码={(int)response.StatusCode} {response.StatusCode}，原因={response.ReasonPhrase}");
                    throw new Exception($"请求 GitHub 失败：状态码={(int)response.StatusCode} {response.StatusCode}，原因={response.ReasonPhrase}");
                }
            }
            catch (Exception e) when (e is not OperationCanceledException)
            {
                LoggerHelper.Error($"处理 GitHub 响应失败：原因={e.Message}", e);
                throw new Exception($"处理 GitHub 响应失败：原因={e.Message}");
            }
            page++;
        }

        // 如果找到了最佳版本，返回它
        if (!string.IsNullOrEmpty(bestVersion) && bestRelease != null)
        {
            latestVersion = bestVersion;
            if (IsNewVersionAvailable(latestVersion, currentVersion))
            {
                if (onlyCheck && repo != "MFAAvalonia")
                    SaveRelease(bestRelease, "body");
                if (!onlyCheck && repo != "MFAAvalonia")
                    SaveChangelog(bestRelease, "body");
            }
            (url, sha256) = await GetDownloadUrlFromGitHubReleaseAsync(latestVersion, owner, repo).ConfigureAwait(false);
        }
        return (url, latestVersion, sha256);
    }

    private static string ExtractSha256FromDigest(string? digest)
    {
        if (string.IsNullOrEmpty(digest))
            return string.Empty;

        if (digest.StartsWith("sha256:", StringComparison.OrdinalIgnoreCase))
        {
            // 提取冒号后的部分
            return digest.Substring(7);
        }

        return digest;
    }

    // 标准化操作系统标识
    private static (string os, string family) GetNormalizedOSInfo()
    {
        if (OperatingSystem.IsAndroid())
            return ("android", "android");

        if (RuntimeInformation.IsOSPlatform(OSPlatform.Windows))
            return ("win", "windows");

        if (RuntimeInformation.IsOSPlatform(OSPlatform.OSX))
            // macOS/OS X 既属于"osx"具体系统，也属于"unix"家族
            return ("osx", "unix");

        if (RuntimeInformation.IsOSPlatform(OSPlatform.Linux))
            // Linux 属于"linux"具体系统，也属于"unix"家族
            return ("linux", "unix");

        // 其他类Unix系统（如FreeBSD）
        if (IsUnixLike())
            return ("unix", "unix");

        return ("unknown", "unknown");
    }

    // 辅助判断：是否为类Unix系统（非Windows）
    private static bool IsUnixLike()
    {
        var platform = RuntimeInformation.IsOSPlatform(OSPlatform.Windows)
            ? "windows"
            : RuntimeInformation.IsOSPlatform(OSPlatform.OSX)
                ? "osx"
                : RuntimeInformation.IsOSPlatform(OSPlatform.Linux)
                    ? "linux"
                    : "unknown";
        return platform != "windows" && platform != "unknown";
    }

    public static string GetNormalizedArchitecture()
    {
        return RuntimeInformation.ProcessArchitecture switch
        {
            Architecture.X64 => "x64", // 保持x64，不强制转为x86_64
            Architecture.Arm64 => "arm64", // 保持arm64，不强制转为aarch64
            Architecture.X86 => "x86",
            Architecture.Arm => "arm",
            _ => "unknown"
        };
    }

    private static int GetAssetPriority(string fileName, string targetOS, string targetFamily, string targetArch)
    {
        if (string.IsNullOrEmpty(fileName)) return 0;
        fileName = fileName.ToLower();

        // 系统别名映射（保留原有定义）
        var osAliases = new Dictionary<string, List<string>>
        {
            {
                "osx", new List<string>
                {
                    "osx",
                    "macos",
                    "mac"
                }
            },
            {
                "linux", new List<string>
                {
                    "linux",
                    "debian",
                    "ubuntu"
                }
            },
            {
                "unix", new List<string>
                {
                    "unix",
                    "bsd",
                    "freebsd"
                }
            },
            {
                "win", new List<string>
                {
                    "win",
                    "windows"
                } // 补充Windows别名，避免遗漏
            }
        };

        // 处理架构别名：将目标架构转为包含所有别名的正则模式（如x64→x64|x86_64）
        string archWithAliases = ArchitectureAliases.TryGetValue(targetArch, out var archAliases)
            ? string.Join("|", archAliases)
            : targetArch;

        // 优先级规则：全部通过GetPattern生成，确保复用逻辑
        var patterns = new List<(string pattern, int priority)>
        {
            // 1. 具体系统+架构（含别名）完全匹配（如win-x64、win-x86_64）
            (GetPattern(targetOS, archWithAliases, osAliases), 100),
            // 2. 具体系统匹配（任意架构，用.*表示通配符）
            (GetPattern(targetOS, ".*", osAliases), 80),
            // 3. 家族+架构（含别名）匹配（如unix-arm64、unix-aarch64）
            (GetPattern(targetFamily, archWithAliases, osAliases), 60),
            // 4. 家族匹配（任意架构，用.*表示通配符）
            (GetPattern(targetFamily, ".*", osAliases), 40),
            // 5. 仅架构（含别名）匹配（如-x64、-x86_64）
            ($"-(?:{archWithAliases})", 20)
        };

        // 遍历规则计算优先级
        int basePriority = 0;
        foreach (var (pattern, priority) in patterns)
        {
            if (pattern != null && Regex.IsMatch(fileName, pattern, RegexOptions.IgnoreCase))
            {
                basePriority = priority;
                break;
            }
        }

        // 文件名包含 "MFA" 时，额外加最高档分数（100）
        if (fileName.Contains("MFA"))
        {
            basePriority += 100;
        }

        return basePriority;
    }

    // 辅助方法：生成匹配模式（支持别名）
    private static string GetPattern(string osOrFamily, string arch, Dictionary<string, List<string>> aliases)
    {
        if (aliases.TryGetValue(osOrFamily, out var aliasList))
        {
            var allIdentifiers = new HashSet<string>(aliasList)
            {
                osOrFamily
            };
            var identifiersPattern = string.Join("|", allIdentifiers);
            // 关键：用 \b 或 ^ 限定系统标识在开头或 - 之后，避免跨系统匹配
            return $@"\b(?:{identifiersPattern})-(?:{arch})\b";
        }
        return $@"\b{osOrFamily}-{arch}\b";
    }

    private static async Task<(string downloadUrl, string sha256)> GetDownloadUrlFromGitHubReleaseAsync(string version, string owner, string repo)
    {
        string downloadUrl = string.Empty;
        string sha256 = string.Empty;
        // 获取系统信息（具体系统 + 家族）
        var (osPlatform, osFamily) = GetNormalizedOSInfo();
        var cpuArch = GetNormalizedArchitecture();
        LoggerHelper.Info($"目标系统：平台={osPlatform}，系统家族={osFamily}，架构={cpuArch}");

        var releaseUrl = $"https://api.github.com/repos/{owner}/{repo}/releases/tags/{version}";
        using var httpClient = CreateHttpClientWithProxy();
        httpClient.DefaultRequestHeaders.UserAgent.TryParseAdd("MFAComponentUpdater/1.0");
        httpClient.DefaultRequestHeaders.Accept.Add(new MediaTypeWithQualityHeaderValue("application/vnd.github+json"));

        if (!string.IsNullOrWhiteSpace(Instances.VersionUpdateSettingsUserControlModel.GitHubToken))
        {
            httpClient.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue(
                "Bearer",
                Instances.VersionUpdateSettingsUserControlModel.GitHubToken);
        }

        try
        {
            var response = await httpClient.GetAsync(releaseUrl).ConfigureAwait(false);
            if (response.IsSuccessStatusCode)
            {
                var jsonResponse = await response.Content.ReadAsStringAsync().ConfigureAwait(false);
                var releaseData = JObject.Parse(jsonResponse);

                if (releaseData["assets"] is JArray { Count: > 0 } assets)
                {
                    var orderedAssets = assets.OfType<JObject>()
                        .Select(asset => new
                        {
                            // The API asset URL supports authenticated downloads for private repositories.
                            // Keep browser_download_url as a fallback for older/non-standard API responses.
                            Url = asset["url"]?.ToString() ?? asset["browser_download_url"]?.ToString(),
                            Name = asset["name"]?.ToString().ToLower(),
                            Sha256 = ExtractSha256FromDigest(asset["digest"]?.ToString())
                        })
                        // 使用新的优先级计算方法（传入系统家族）
                        .OrderByDescending(a => GetAssetPriority(a.Name, osPlatform, osFamily, cpuArch))
                        .ToList();

                    // 输出调试日志（查看每个资产的优先级）
                    foreach (var asset in orderedAssets)
                    {
                        int priority = GetAssetPriority(asset.Name, osPlatform, osFamily, cpuArch);
                        LoggerHelper.Info($"候选资产优先级：名称={asset.Name}，优先级={priority}");
                    }

                    var bestAsset = OperatingSystem.IsAndroid()
                        ? orderedAssets.FirstOrDefault(a =>
                            a.Url != null
                            && a.Name?.EndsWith(".apk", StringComparison.OrdinalIgnoreCase) == true
                            && GetAssetPriority(a.Name, osPlatform, osFamily, cpuArch) > 0)
                        : orderedAssets.FirstOrDefault(a => a.Url != null);
                    downloadUrl = bestAsset?.Url ?? string.Empty;
                    sha256 = bestAsset?.Sha256 ?? string.Empty;
                }
            }
            else
            {
                LoggerHelper.Error($"请求 GitHub 失败：状态码={(int)response.StatusCode} {response.StatusCode}，原因={response.ReasonPhrase}");
                throw new Exception($"{response.StatusCode} - {response.ReasonPhrase}");
            }
        }
        catch (Exception e) when (e is not OperationCanceledException)
        {
            LoggerHelper.Error($"处理 GitHub 响应失败：原因={e.Message}", e);
            throw;
        }
        return (downloadUrl, sha256);
    }

    private static string[] GetRepoFromUrl(string githubUrl)
    {
        var pattern = @"^https://github\.com/(?<owner>[^/]+)/(?<repo>[^/]+)$";
        var match = Regex.Match(githubUrl, pattern);

        if (match.Success)
        {
            string owner = match.Groups["owner"].Value;
            string repo = match.Groups["repo"].Value;

            return
            [
                owner,
                repo
            ];
        }

        throw new FormatException("输入的 GitHub URL 格式不正确: " + githubUrl);
    }
}
