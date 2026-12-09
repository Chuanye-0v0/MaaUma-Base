using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading.Tasks;
using Avalonia.Controls;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public sealed partial class UmaParentPlannerBrowser
{
    internal void SetToolboxBackground(System.Drawing.Color color)
    {
        toolboxBackground = color;
        if (IsToolbox && controller != null)
            try { controller.DefaultBackgroundColor = color; }
            catch (Exception ignored) when (ignored is COMException or InvalidOperationException or ArgumentException)
            {
                // The native controller may have detached before its optional background update.
                return;
            }
            catch (Exception failure)
            {
                LoggerHelper.Warning($"Could not update the toolbox background: {failure.GetType().Name}");
            }
    }

    internal async Task TryApplyToolboxUiAsync(string? theme = null, string? page = null, string? contextId = null)
    {
        if (!IsToolbox || disposed || controller == null || !documentReady) return;
        try
        {
            var current = controller;
            if (!IsAllowedUrl(allowedOrigin, current.CoreWebView2.Source)) return;
            var script = new StringBuilder();
            if (theme is "dark" or "light")
                script.Append("window.__maaumaSetTheme?.(").Append(JsonConvert.SerializeObject(theme)).Append(");");
            if (page is "search" or "parents" or "box" or "umas" or "sp" or "simulation" or "inventory")
                script.Append("window.__maaumaSetPage?.(").Append(JsonConvert.SerializeObject(page)).Append(");");
            if (!string.IsNullOrWhiteSpace(contextId) && contextId.Length <= 128 && IsSafeContextId(contextId))
                script.Append("window.__maaumaLoadContext?.(").Append(JsonConvert.SerializeObject(contextId)).Append(");");
            if (script.Length == 0) return;
            // Check again in the document in case navigation races script execution.
            await current.CoreWebView2.ExecuteScriptAsync("(() => { if (location.origin !== " +
                JsonConvert.SerializeObject(allowedOrigin.GetLeftPart(UriPartial.Authority)) +
                ") return; " + script + " })()");
        }
        catch (Exception failure)
        {
            LoggerHelper.Warning($"Could not apply toolbox settings to the embedded browser: {failure.GetType().Name}");
        }
    }

    internal static async Task TryReloadSupportBoxAsync(Control? browser)
    {
        if (browser is not UmaParentPlannerBrowser planner) return;
        if (!planner.IsToolbox || planner.disposed || planner.controller == null || !planner.documentReady) return;
        try
        {
            var current = planner.controller;
            if (!IsAllowedUrl(planner.allowedOrigin, current.CoreWebView2.Source)) return;
            await current.CoreWebView2.ExecuteScriptAsync("(() => { if (location.origin !== " +
                JsonConvert.SerializeObject(planner.allowedOrigin.GetLeftPart(UriPartial.Authority)) +
                ") return; window.__maaumaReloadSupportBox?.(); })()");
        }
        catch (Exception failure)
        {
            LoggerHelper.Warning($"Could not reload support box in the embedded browser: {failure.GetType().Name}");
        }
    }

    internal static async Task TryReloadAccountAssetsAsync(Control? browser)
    {
        if (browser is not UmaParentPlannerBrowser planner) return;
        if (!planner.IsToolbox || planner.disposed || planner.controller == null || !planner.documentReady) return;
        try
        {
            var current = planner.controller;
            if (!IsAllowedUrl(planner.allowedOrigin, current.CoreWebView2.Source)) return;
            await current.CoreWebView2.ExecuteScriptAsync("(() => { if (location.origin !== " +
                JsonConvert.SerializeObject(planner.allowedOrigin.GetLeftPart(UriPartial.Authority)) +
                ") return; window.__maaumaReloadAccountAssets?.(); })()");
        }
        catch (Exception failure)
        {
            LoggerHelper.Warning($"Could not reload account assets in the embedded browser: {failure.GetType().Name}");
        }
    }

    private static bool IsSafeContextId(string value)
    {
        foreach (var ch in value)
            if (!char.IsLetterOrDigit(ch) && ch is not ('-' or '_'))
                return false;
        return true;
    }

    // The caller supplies a fixed, reviewed C# script, never website/user text.
    // This is deliberately internal and is not exposed through a web bridge.
    internal async Task<JArray> EvaluateReadOnlyTargetsAsync(string trustedScript)
    {
        VerifyUsable();
        if (allowedOrigin.Scheme != "https" || allowedOrigin.Host != "umadna.com")
            throw new InvalidOperationException("当前工具不支持读取规划目标。");
        if (string.IsNullOrWhiteSpace(trustedScript)) throw new ArgumentException("缺少目标读取脚本。", nameof(trustedScript));
        var current = controller;
        if (current == null || !documentReady || !IsAllowedUrl(allowedOrigin, current.CoreWebView2.Source))
            throw new InvalidOperationException("请先等待种马规划网页加载完成。");
        var version = navigationVersion;
        var source = current.CoreWebView2.Source;
        // Recheck inside the document as ExecuteScriptAsync may run after a navigation.
        var script = "(() => { if (location.origin !== " +
            JsonConvert.SerializeObject(allowedOrigin.GetLeftPart(UriPartial.Authority)) +
            ") return null; return (" + trustedScript + "); })()";
        string json;
        try { json = await current.CoreWebView2.ExecuteScriptAsync(script).WaitAsync(TimeSpan.FromSeconds(10)); }
        catch (TimeoutException)
        {
            throw new InvalidOperationException("读取网页目标超时，请等待页面恢复后再试。");
        }
        if (disposed || controller != current || version != navigationVersion || !documentReady ||
            !string.Equals(source, current.CoreWebView2.Source, StringComparison.Ordinal))
            throw new InvalidOperationException("读取时网页发生了切换，请在当前页面重新读取目标。");
        return ParseTargets(json);
    }

    internal async Task<JObject> ExecuteMaliJobAsync(string trustedAsyncFunctionJs, JObject payload, TimeSpan timeout)
    {
        VerifyUsable();
        if (!IsMali)
            throw new InvalidOperationException("当前浏览器实例未处于吗哩吗哩模式。");
        if (string.IsNullOrWhiteSpace(trustedAsyncFunctionJs))
            throw new ArgumentException("缺少检索执行脚本。", nameof(trustedAsyncFunctionJs));
        var current = controller;
        if (current == null && !string.IsNullOrWhiteSpace(lastInitError))
            throw new InvalidOperationException($"内嵌浏览器未就绪（{lastInitError}）。可点上方“系统浏览器打开 ↗”并在下方备选导入框粘贴结果。");
        if (current == null || !documentReady || !IsAllowedUrl(allowedOrigin, current.CoreWebView2.Source))
            throw new InvalidOperationException("请先回到吗哩吗哩官网（game.bilibili.com/tool/pd/）并等待页面加载完成。");

        var clamped = timeout < TimeSpan.FromSeconds(3) ? TimeSpan.FromSeconds(3)
            : timeout > TimeSpan.FromSeconds(25) ? TimeSpan.FromSeconds(25)
            : timeout;
        var version = navigationVersion;
        var source = current.CoreWebView2.Source;
        var jobId = Guid.NewGuid().ToString("N");
        var payloadJsonLiteral = JsonConvert.SerializeObject(payload.ToString(Formatting.None));
        var jobIdLiteral = JsonConvert.SerializeObject(jobId);

        var kickScript = $$"""
        (() => {
            if (location.origin !== "https://game.bilibili.com") {
                return { started: false, rejected: "wrong_origin" };
            }
            const jobs = window.__maaumaMaliJobs || (window.__maaumaMaliJobs = Object.create(null));
            const id = {{jobIdLiteral}};
            const payload = JSON.parse({{payloadJsonLiteral}});
            const fn = ({{trustedAsyncFunctionJs}});
            jobs[id] = { done: false, ok: false, data: null, error: null };
            Promise.resolve().then(() => fn(payload)).then(
                (data) => {
                    jobs[id] = { done: true, ok: true, data: data ?? null, error: null };
                },
                (err) => {
                    const errObj = err && typeof err === "object"
                        ? {
                            message: String(err.message || err),
                            status: Number(err.status) || 0,
                            code: Number(err.code) || 0,
                            riskControl: err.riskControl === true
                          }
                        : { message: String(err || "未知错误"), status: 0, code: 0, riskControl: false };
                    jobs[id] = { done: true, ok: false, data: null, error: errObj };
                }
            );
            return { started: true, jobId: id };
        })()
        """;

        string kickJson;
        try
        {
            kickJson = await current.CoreWebView2.ExecuteScriptAsync(kickScript).WaitAsync(TimeSpan.FromSeconds(5));
        }
        catch (TimeoutException)
        {
            throw new InvalidOperationException("向吗哩吗哩页面发起检索超时，请确认页面未卡死后重试。");
        }
        catch (Exception ex) when (ex is COMException or InvalidOperationException)
        {
            throw new InvalidOperationException("向吗哩吗哩页面发起检索失败，请重新加载页面后重试。");
        }

        if (string.IsNullOrWhiteSpace(kickJson) || kickJson == "null")
            throw new InvalidOperationException("吗哩吗哩页面尚未就绪，请等待页面加载完成后重试。");
        var kickToken = JToken.Parse(kickJson) as JObject;
        if (kickToken?["rejected"] != null)
            throw new InvalidOperationException("当前页面不是吗哩吗哩官网（game.bilibili.com），请先点『回到吗哩页面』。");

        var pollScript = $$"""
        (() => {
            const jobs = window.__maaumaMaliJobs;
            const id = {{jobIdLiteral}};
            const rec = jobs && jobs[id];
            if (!rec) return { missing: true };
            if (!rec.done) return { done: false };
            delete jobs[id];
            return rec;
        })()
        """;

        var sw = Stopwatch.StartNew();
        while (sw.Elapsed < clamped)
        {
            await Task.Delay(250);
            if (disposed || controller != current || version != navigationVersion || !documentReady ||
                !string.Equals(source, current.CoreWebView2.Source, StringComparison.Ordinal))
                throw new InvalidOperationException("检索期间页面发生跳转，请留在吗哩页面后重试。");

            string pollJson;
            try
            {
                pollJson = await current.CoreWebView2.ExecuteScriptAsync(pollScript).WaitAsync(TimeSpan.FromSeconds(5));
            }
            catch (TimeoutException)
            {
                continue;
            }
            catch (Exception ex) when (ex is COMException or InvalidOperationException)
            {
                throw new InvalidOperationException("检索期间页面连接中断，请留在吗哩页面后重试。");
            }

            if (string.IsNullOrWhiteSpace(pollJson) || pollJson == "null") continue;
            if (pollJson.Length > 2_000_000)
                throw new InvalidOperationException("吗哩吗哩返回数据过大，请减少页数后重试。");

            if (JToken.Parse(pollJson) is not JObject pollObj) continue;
            if ((bool?)pollObj["missing"] == true)
                throw new InvalidOperationException("检索状态在页面刷新后丢失，请重新点击检索。");
            if ((bool?)pollObj["done"] == true)
                return pollObj;
        }

        _ = ReleaseTimedOutJobAsync();
        throw new InvalidOperationException("吗哩吗哩接口检索超时，请稍后重试。");

        async Task ReleaseTimedOutJobAsync()
        {
            try
            {
                await current.CoreWebView2.ExecuteScriptAsync($"(() => {{ if (window.__maaumaMaliJobs) delete window.__maaumaMaliJobs[{jobIdLiteral}]; }})()");
            }
            catch (Exception failure)
            {
                LoggerHelper.Warning($"Could not release the timed-out browser search job: {failure.GetType().Name}");
            }
        }
    }

    internal static JArray ParseTargets(string json)
    {
        if (string.IsNullOrWhiteSpace(json) || json.Length > 65536)
            throw new InvalidOperationException("网页目标内容为空或过大，请检查作者原站。");
        try
        {
            var value=JToken.Parse(json);
            if(value is JObject unsupported && (string?)unsupported["unsupported"]=="target_selector_missing")
                throw new InvalidOperationException("网站已改版，当前网页不支持读取目标。请复制名称到本地规划添加。");
            if (value is JArray rows && rows.Count <= 256) return rows;
        }
        catch (JsonException failure)
        {
            LoggerHelper.Warning($"Could not parse the embedded browser target list: {failure.GetType().Name}");
        }
        throw new InvalidOperationException("暂时无法识别网页中的目标，请检查页面或手动填写。");
    }
}
