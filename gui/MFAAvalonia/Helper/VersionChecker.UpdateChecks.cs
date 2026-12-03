using MFAAvalonia.Configuration;
using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.ViewModels.Windows;
using MFAAvalonia.Views.UserControls;
using Newtonsoft.Json.Linq;
using Semver;
using SukiUI.Dialogs;
using SukiUI.Enums;
using SukiUI.Toasts;
using System;
using System.IO;
using System.Numerics;
using System.Text.RegularExpressions;
using System.Threading.Tasks;

namespace MFAAvalonia.Helper;

public static partial class VersionChecker
{
    private static object CreateUpdateToastContent(string subject, string latestVersion)
    {
        var summary = subject + LangKeys.NewVersionAvailableLatestVersion.ToLocalization() + latestVersion;
        var releasePath = Path.Combine(AppPaths.ResourceDirectory, ChangelogViewModel.ReleaseFileName);

        try
        {
            if (File.Exists(releasePath))
            {
                var release = File.ReadAllText(releasePath);
                if (!string.IsNullOrWhiteSpace(release) && !release.Trim().Equals("placeholder", StringComparison.OrdinalIgnoreCase))
                    return new UpdateToastContentView($"{summary}\n\n{release}");
            }
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"读取更新说明失败：{ex.Message}");
        }

        return summary;
    }

    public static async Task CheckForResourceUpdatesAsync(
        bool isGithub = true,
        bool notifyWhenUpToDate = true,
        bool notifyOnError = true)
    {
        Instances.RootViewModel.SetUpdating(true);
        var url = MaaProcessor.Interface?.Github ?? MaaProcessor.Interface?.Url ?? string.Empty;

        string[] strings = [];
        try
        {
            if (isGithub)
            {
                if (string.IsNullOrWhiteSpace(url))
                {
                    ToastHelper.Info(LangKeys.CurrentResourcesNotSupportGitHub.ToLocalization());
                    Instances.RootViewModel.SetUpdating(false);
                    return;
                }
                strings = GetRepoFromUrl(url);
            }
            var resourceVersion = GetResourceVersion();
            if (string.IsNullOrWhiteSpace(resourceVersion))
            {
                Instances.RootViewModel.SetUpdating(false);
                return;
            }

            string latestVersion = string.Empty;
            string sha256 = string.Empty;
            if (isGithub)
            {
                var result = await GetLatestVersionAndDownloadUrlFromGithubAsync(strings[0], strings[1], true, currentVersion: resourceVersion).ConfigureAwait(false);
                latestVersion = result.latestVersion;
                sha256 = result.sha256;
            }
            else
                GetDownloadUrlFromMirror(resourceVersion, GetResourceID(), CDK(), out _, out latestVersion, out sha256, out _, onlyCheck: true, currentVersion: resourceVersion);

            if (string.IsNullOrWhiteSpace(latestVersion))
            {
                Instances.RootViewModel.SetUpdating(false);
                return;
            }

            if (IsNewVersionAvailable(latestVersion, resourceVersion))
            {
                DispatcherHelper.PostOnMainThread(() =>
                {
                    Instances.RootViewModel.WindowUpdateInfo = LangKeys.MirrorChyanResourceUpdateShortTip.ToLocalizationFormatted(false, latestVersion);

                    Instances.ToastManager.CreateToast().WithTitle(LangKeys.UpdateResource.ToLocalization())
                        .WithContent(CreateUpdateToastContent(
                            LangKeys.ResourceOption.ToLocalization(), latestVersion)).Dismiss().After(TimeSpan.FromSeconds(6))
                        .WithActionButton(LangKeys.Later.ToLocalization(), _ => { }, true, SukiButtonStyles.Basic)
                        .WithActionButton(LangKeys.Update.ToLocalization(), _ =>
                        {
                            if (!Instances.RootViewModel.IsUpdating)
                                UpdateResourceAsync();
                            else
                                ToastHelper.Warn(LangKeys.Warning.ToLocalization(), LangKeys.CurrentOtherUpdatingTask.ToLocalization());
                        }, true).Queue();
                });
                Instances.RootViewModel.TempResourceUpdateAction = () =>
                    DispatcherHelper.PostOnMainThread(() =>
                    {
                        Instances.ToastManager.CreateToast().WithTitle(LangKeys.UpdateResource.ToLocalization())
                            .WithContent(CreateUpdateToastContent(
                                LangKeys.ResourceOption.ToLocalization(), latestVersion)).Dismiss().After(TimeSpan.FromSeconds(6))
                            .WithActionButton(LangKeys.Later.ToLocalization(), _ => { }, true, SukiButtonStyles.Basic)
                            .WithActionButton(LangKeys.Update.ToLocalization(), _ =>
                            {
                                if (!Instances.RootViewModel.IsUpdating)
                                    UpdateResourceAsync();
                                else
                                    ToastHelper.Warn(LangKeys.Warning.ToLocalization(), LangKeys.CurrentOtherUpdatingTask.ToLocalization());
                            }, true).Queue();
                    });
            }
            else
            {
                if (notifyWhenUpToDate)
                    ToastHelper.Info(LangKeys.ResourcesAreLatestVersion.ToLocalization());
            }
            Instances.RootViewModel.SetUpdating(false);
        }
        catch (Exception ex)
        {
            Instances.RootViewModel.SetUpdating(false);
            if (notifyOnError)
            {
                if (ex.Message.Contains("resource not found"))
                    ToastHelper.Error(LangKeys.CurrentResourcesNotSupportMirror.ToLocalization());
                else
                    ToastHelper.Error(LangKeys.ErrorWhenCheck.ToLocalizationFormatted(true, "Resource"), ex.Message, -1);
            }
            LoggerHelper.Error($"检查资源更新失败：来源={(isGithub ? "GitHub" : "Mirror")}，原因={ex.Message}", ex);
        }
    }

    public static async Task CheckForMFAUpdatesAsync(bool isGithub = true)
    {
        try
        {
            Instances.RootViewModel.SetUpdating(true);
            var localVersion = GetLocalVersion();
            string latestVersion = string.Empty;
            string sha256 = string.Empty;
            if (isGithub)
            {
                var result = await GetLatestVersionAndDownloadUrlFromGithubAsync().ConfigureAwait(false);
                latestVersion = result.latestVersion;
                sha256 = result.sha256;
            }
            else
                GetDownloadUrlFromMirror(localVersion, "MFAAvalonia", CDK(), out _, out latestVersion, out sha256, out _, isUI: true, onlyCheck: true);
            var mirrocS = false;
            if (IsNewVersionAvailable(latestVersion, GetMaxVersion()))
            {
                latestVersion = GetMaxVersion();
                if (!isGithub) mirrocS = true;
            }
            if (mirrocS)
            {
                ToastHelper.Warn(LangKeys.Warning.ToLocalization(), LangKeys.SwitchUiUpdateSourceToGithub.ToLocalization());
            }
            else if (IsNewVersionAvailable(latestVersion, localVersion))
            {
                DispatcherHelper.PostOnMainThread(() =>
                {
                    Instances.ToastManager.CreateToast().WithTitle(LangKeys.SoftwareUpdate.ToLocalization())
                        .WithContent(CreateUpdateToastContent("MFA", latestVersion)).Dismiss().After(TimeSpan.FromSeconds(6))
                        .WithActionButton(LangKeys.Later.ToLocalization(), _ => { }, true, SukiButtonStyles.Basic)
                        .WithActionButton(LangKeys.Update.ToLocalization(), _ =>
                        {
                            if (!Instances.RootViewModel.IsUpdating)
                                UpdateMFAAsync();
                            else
                                ToastHelper.Warn(LangKeys.Warning.ToLocalization(), LangKeys.CurrentOtherUpdatingTask.ToLocalization());
                        }, true).Queue();
                });
            }
            else
            {
                ToastHelper.Info(LangKeys.MFAIsLatestVersion.ToLocalization());
            }

            Instances.RootViewModel.SetUpdating(false);
        }
        catch (Exception ex)
        {
            if (ex.Message.Contains("resource not found"))
                ToastHelper.Error(LangKeys.CurrentResourcesNotSupportMirror.ToLocalization());
            else
                ToastHelper.Error(LangKeys.ErrorWhenCheck.ToLocalizationFormatted(false, "MFA"), ex.Message);
            Instances.RootViewModel.SetUpdating(false);
            LoggerHelper.Error($"检查 MFA 更新失败：来源={(isGithub ? "GitHub" : "Mirror")}，原因={ex.Message}", ex);
        }
    }


    private static string GetLocalVersion()
    {
        return RootViewModel.Version;
    }

    private static string GetResourceVersion()
    {
        return Instances.VersionUpdateSettingsUserControlModel.ResourceVersion;
    }


    private static string GetResourceID()
    {
        return MaaProcessor.Interface?.RID ?? string.Empty;
    }

    private static string GetMaxVersion()
    {
        return MaaProcessor.Interface?.MFAMaxVersion ?? string.Empty;
    }

    private static string GetMinVersion()
    {
        return MaaProcessor.Interface?.MFAMinVersion ?? string.Empty;
    }

    private static bool IsNewVersionAvailable(string latestVersion, string localVersion)
    {
        if (string.IsNullOrEmpty(latestVersion) || string.IsNullOrEmpty(localVersion))
            return false;
        try
        {
            var normalizedLatest = ParseAndNormalizeVersion(latestVersion);
            var normalizedLocal = ParseAndNormalizeVersion(localVersion);
            return normalizedLatest.ComparePrecedenceTo(normalizedLocal) > 0;
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"比较版本号失败：latest={latestVersion}, local={localVersion}, reason={ex.Message}", ex);
            return false;
        }
    }

    private static SemVersion ParseAndNormalizeVersion(string version)
    {
        if (!version.StartsWith("v", StringComparison.OrdinalIgnoreCase))
            version = $"v{version}";
        var pattern = @"^[vV]?(?<major>\d+)(\.(?<minor>\d+))?(\.(?<patch>\d+))?(?:-(?<prerelease>[0-9a-zA-Z\-\.]+))?(?:\+(?<build>[0-9a-zA-Z\-\.]+))?$";
        var match = Regex.Match(version.Trim(), pattern);

        var major = match.Groups["major"].Success ? int.Parse(match.Groups["major"].Value) : 0;
        var minor = match.Groups["minor"].Success ? int.Parse(match.Groups["minor"].Value) : 0;
        var patch = match.Groups["patch"].Success ? int.Parse(match.Groups["patch"].Value) : 0;
        var prerelease = match.Groups["prerelease"].Success
            ? match.Groups["prerelease"].Value.Split('.')
            : null;

        var build = match.Groups["build"].Success
            ? match.Groups["build"].Value.Split('.')
            : null;

        return new SemVersion(new BigInteger(major), new BigInteger(minor), new BigInteger(patch), prerelease, build);
    }

    private static void SaveRelease(JToken? releaseData, string from)
    {
        try
        {
            var bodyContent = releaseData.Val(from)?.ToString();
            if (!string.IsNullOrWhiteSpace(bodyContent) && bodyContent != "placeholder")
            {
                var resourceDirectory = AppPaths.ResourceDirectory;
                Directory.CreateDirectory(resourceDirectory);
                var filePath = Path.Combine(resourceDirectory, ChangelogViewModel.ReleaseFileName);
                File.WriteAllText(filePath, bodyContent);
                LoggerHelper.Info($"已保存发布说明文件：文件={filePath}，长度={bodyContent.Length}");
            }
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"保存发布说明文件失败：文件={ChangelogViewModel.ReleaseFileName}，原因={ex.Message}", ex);
        }
    }

    private static void SaveChangelog(JToken? releaseData, string from)
    {
        try
        {
            var bodyContent = releaseData.Val(from)?.ToString();
            if (!string.IsNullOrWhiteSpace(bodyContent) && bodyContent != "placeholder")
            {
                var resourceDirectory = AppPaths.ResourceDirectory;
                Directory.CreateDirectory(resourceDirectory);
                var filePath = Path.Combine(resourceDirectory, ChangelogViewModel.ChangelogFileName);
                File.WriteAllText(filePath, bodyContent);
                LoggerHelper.Info($"已保存更新日志文件：文件={filePath}，长度={bodyContent.Length}");
                GlobalConfiguration.SetValue(ConfigurationKeys.DoNotShowChangelogAgain, bool.FalseString);
            }
        }
        catch (Exception ex)
        {
            LoggerHelper.Error($"保存更新日志文件失败：文件={ChangelogViewModel.ChangelogFileName}，原因={ex.Message}", ex);
        }
    }
}
