using MFAAvalonia.Extensions;
using MFAAvalonia.Extensions.MaaFW;
using Newtonsoft.Json.Linq;
using System;
using System.Net;
using System.Net.Http;
using System.Runtime.InteropServices;

namespace MFAAvalonia.Helper;

public static partial class VersionChecker
{
    private static void GetDownloadUrlFromMirror(string version,
        string resId,
        string cdk,
        out string url,
        out string latestVersion,
        out string sha256,
        out bool isFull,
        string userAgent = "MFA",
        bool isUI = false,
        bool onlyCheck = false,
        string currentVersion = "v0.0.0",
        bool showResponse = false,
        bool saveAnnouncement = true
    )
    {
        var versionType = isUI ? Instances.VersionUpdateSettingsUserControlModel.UIUpdateChannelIndex.ToVersionType() : Instances.VersionUpdateSettingsUserControlModel.ResourceUpdateChannelIndex.ToVersionType();
        if (string.IsNullOrWhiteSpace(resId))
        {
            throw new Exception(LangKeys.CurrentResourcesNotSupportMirror.ToLocalization());
        }
        if (string.IsNullOrWhiteSpace(cdk) && !onlyCheck)
        {
            throw new Exception(LangKeys.MirrorCdkEmpty.ToLocalization());
        }
        var cdkD = onlyCheck ? string.Empty : $"cdk={cdk}&";
        var multiplatform = MaaProcessor.Interface?.Multiplatform == true;
        var os = OperatingSystem.IsAndroid() ? "android" :
            RuntimeInformation.IsOSPlatform(OSPlatform.Windows) ? "windows" :
            RuntimeInformation.IsOSPlatform(OSPlatform.Linux) ? "linux" :
            RuntimeInformation.IsOSPlatform(OSPlatform.OSX) ? "darwin" : "unknown";

        var arch = RuntimeInformation.ProcessArchitecture switch
        {
            Architecture.X86 => "386",
            Architecture.X64 => "amd64",
            Architecture.Arm => "arm",
            Architecture.Arm64 => "arm64",
            _ => "unknown"
        };
        var channel = versionType.GetName();
        var multiplatformString = multiplatform ? $"os={os}&arch={arch}&" : "";
        var current_version = version == "v0.0.0" ? "" : $"&current_version={version}";
        var releaseUrl = isUI
            ? $"https://mirrorchyan.com/api/resources/{resId}/latest?channel={channel}{current_version}&{cdkD}os={os}&arch={arch}&user_agent={userAgent}"
            : $"https://mirrorchyan.com/api/resources/{resId}/latest?channel={channel}{current_version}&{cdkD}{multiplatformString}user_agent={userAgent}";
        using var httpClient = CreateHttpClientWithProxy();
        httpClient.DefaultRequestHeaders.UserAgent.TryParseAdd("request");
        httpClient.DefaultRequestHeaders.Accept.TryParseAdd("application/json");

        try
        {

            var response = httpClient.GetAsync(releaseUrl).Result;
            var jsonResponse = response.Content.ReadAsStringAsync().Result;
            var responseData = JObject.Parse(jsonResponse);
            if (!onlyCheck)
                LoggerHelper.Info($"镜像接口原始响应摘要：长度={jsonResponse.Length}");
            Exception? exception = null;
            // 处理 HTTP 状态码
            if (!response.IsSuccessStatusCode)
            {
                exception = HandleHttpError(response.StatusCode, responseData);
            }

            // 处理业务错误码
            var responseCode = (int)responseData["code"]!;
            if (responseCode != 0)
            {
                HandleBusinessError(responseCode, responseData);
            }

            // 成功处理
            var data = responseData.RequireObj("data");


            url = data["url"]?.ToString() ?? string.Empty;
            latestVersion = data["version_name"]?.ToString() ?? string.Empty;
            sha256 = data["sha256"]?.ToString() ?? string.Empty;
            var updateType = data["update_type"]?.ToString() ?? string.Empty;
            isFull = updateType.Equals("full", StringComparison.OrdinalIgnoreCase);
            LoggerHelper.Info($"Mirror 更新响应：rid={resId}，平台={os}，架构={arch}，版本={latestVersion}，类型={updateType}，返回平台={data["os"]}，返回架构={data["arch"]}，APK={url.EndsWith(".apk", StringComparison.OrdinalIgnoreCase)}，SHA256={(string.IsNullOrWhiteSpace(sha256) ? "缺失" : "存在")}");

            if (OperatingSystem.IsAndroid() && isUI && !url.EndsWith(".apk", StringComparison.OrdinalIgnoreCase))
                throw new Exception("Android Mirror 更新资产不是 APK，已拒绝下载。");

            // 解析并存储 CDK 过期时间戳
            if (data["cdk_expired_time"] != null && long.TryParse(data["cdk_expired_time"]?.ToString(), out var cdkExpiredTime))
            {
                Instances.VersionUpdateSettingsUserControlModel.CdkExpiredTime = cdkExpiredTime;
                LoggerHelper.Info($"CDK 过期时间戳：{cdkExpiredTime}");
            }

            if (showResponse)
            {
                // 记录从 mirror 返回的关键信息
                LoggerHelper.Info($"镜像返回信息摘要：长度={jsonResponse.Length}");
                LoggerHelper.Info($"更新类型：类型={updateType}，是否全量更新={isFull}");
            }

            if (IsNewVersionAvailable(latestVersion, currentVersion) && saveAnnouncement)
            {
                if (onlyCheck && !isUI && data != null)
                {
                    SaveRelease(data, "release_note");
                }
                if (!onlyCheck && !isUI && data != null)
                {
                    SaveChangelog(data, "release_note");
                }
            }
            if (exception != null)
                throw exception;
        }
        catch (AggregateException ex) when (ex.InnerException is HttpRequestException httpEx)
        {
            throw new Exception($"NetworkError: {httpEx.Message}".ToLocalization());
        }
        catch (Exception ex)
        {
            throw new Exception(ex.Message);
        }
    }
    #region 错误处理逻辑

    private static Exception HandleHttpError(HttpStatusCode statusCode, JObject responseData)
    {
        var errorMsg = responseData["msg"]?.ToString() ?? LangKeys.UnknownError.ToLocalization();

        switch (statusCode)
        {
            case HttpStatusCode.BadRequest: // 400
                return new Exception($"InvalidRequest: {errorMsg}".ToLocalization());

            case HttpStatusCode.Forbidden: // 403
                return new Exception($"AccessDenied: {errorMsg}".ToLocalization());

            case HttpStatusCode.NotFound: // 404
                return new Exception($"ResourceNotFound: {errorMsg}".ToLocalization());

            default:
                return new Exception($"ServerError: [{(int)statusCode}] {errorMsg}".ToLocalization());
        }
    }

    private static void HandleBusinessError(int code, JObject responseData)
    {
        var errorMsg = responseData["msg"]?.ToString() ?? LangKeys.UndefinedError.ToLocalization();

        switch (code)
        {
            // 参数错误系列 (400)
            case 1001:
                throw new Exception($"InvalidParams: {errorMsg}".ToLocalization());

            // CDK 相关错误 (403)
            case 7001:
                throw new Exception("MirrorCdkExpired".ToLocalization());
            case 7002:
                throw new Exception("MirrorCdkInvalid".ToLocalization());
            case 7003:
                throw new Exception("MirrorUseLimitReached".ToLocalization());
            case 7004:
                throw new Exception("MirrorCdkMismatch".ToLocalization());
            case 7005:
                throw new Exception("MirrorCDKBanned".ToLocalization());
            // 资源相关错误 (404)
            case 8001:
                throw new Exception("CurrentResourcesNotSupportMirror".ToLocalization());

            // 参数校验错误 (400)
            case 8002:
                throw new Exception($"InvalidOS: {errorMsg}".ToLocalization());
            case 8003:
                throw new Exception($"InvalidArch: {errorMsg}".ToLocalization());
            case 8004:
                throw new Exception($"InvalidChannel: {errorMsg}".ToLocalization());

            // 未分类错误
            case 1:
                throw new Exception($"BusinessError: {errorMsg}".ToLocalization());

            default:
                throw new Exception($"UnknownErrorCode: [{code}] {errorMsg}".ToLocalization());
        }
    }

    #endregion

    private static string CDK()
    {
        return Instances.VersionUpdateSettingsUserControlModel.CdkPassword;
    }
}
