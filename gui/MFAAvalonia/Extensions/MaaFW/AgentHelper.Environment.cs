using MaaFramework.Binding;
using MFAAvalonia.Helper;
using MFAAvalonia.ViewModels.Pages;
using MFAAvalonia.ViewModels.Windows;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;

namespace MFAAvalonia.Extensions.MaaFW;

public static partial class AgentHelper
{
    private static void ApplyPiEnvironmentVariables(ProcessStartInfo startInfo, MaaProcessor processor)
    {
        SetEnvironmentVariable(startInfo, "PI_INTERFACE_VERSION", PiInterfaceVersion);
        SetEnvironmentVariable(startInfo, "PI_CLIENT_NAME", PiClientName);
        SetEnvironmentVariable(startInfo, "PI_CLIENT_VERSION", RootViewModel.Version);
        SetEnvironmentVariable(startInfo, "PI_CLIENT_LANGUAGE", NormalizePiLanguageCode(LanguageHelper.CurrentLanguage));
        SetEnvironmentVariable(startInfo, "PI_CLIENT_MAAFW_VERSION", GetPiClientMaaFwVersion());
        SetEnvironmentVariable(startInfo, "PI_VERSION", MaaProcessor.Interface?.Version);

        var viewModel = processor.ViewModel;
        SetEnvironmentVariable(startInfo, "PI_CONTROLLER", BuildControllerSnapshotJson(viewModel));
        SetEnvironmentVariable(startInfo, "PI_RESOURCE", BuildResourceSnapshotJson(viewModel));
    }

    private static void SetEnvironmentVariable(ProcessStartInfo startInfo, string key, string? value)
    {
        if (string.IsNullOrWhiteSpace(value))
            return;

        startInfo.Environment[key] = value;
    }

    private static void ApplyChildProcessEncodingEnvironmentVariables(ProcessStartInfo startInfo, bool isPythonProcess)
    {
        if (!OperatingSystem.IsWindows())
        {
            SetEnvironmentVariable(startInfo, "LANG", "C.UTF-8");
            SetEnvironmentVariable(startInfo, "LC_ALL", "C.UTF-8");
        }

        if (!isPythonProcess)
            return;

        // Force Python and pip to emit UTF-8 regardless of the host system locale.
        SetEnvironmentVariable(startInfo, "PYTHONIOENCODING", "utf-8");
        SetEnvironmentVariable(startInfo, "PYTHONUTF8", "1");
    }

    private static bool IsPythonProcess(string? program, string executablePath, IReadOnlyCollection<string> args)
    {
        if (!string.IsNullOrWhiteSpace(program)
            && program.Contains("python", StringComparison.OrdinalIgnoreCase))
            return true;

        if (!string.IsNullOrWhiteSpace(executablePath)
            && Path.GetFileName(executablePath).Contains("python", StringComparison.OrdinalIgnoreCase))
            return true;

        return args.Any(arg => arg.EndsWith(".py", StringComparison.OrdinalIgnoreCase));
    }

    private static string NormalizePiLanguageCode(string? language)
    {
        if (string.IsNullOrWhiteSpace(language))
            return string.Empty;

        return language.Replace('-', '_').ToLowerInvariant();
    }

    private static string GetPiClientMaaFwVersion()
    {
        try
        {
            return NativeBindingContext.LibraryVersion ?? string.Empty;
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"读取 MaaFramework 版本失败：{ex.Message}");
            return string.Empty;
        }
    }

    private static string? BuildControllerSnapshotJson(TaskQueueViewModel? viewModel)
    {
        var controller = viewModel?.SelectedController;
        if (controller == null)
            return null;

        var snapshot = JObject.FromObject(controller, JsonSerializer.CreateDefault(CompactJsonSettings));
        ApplyLocalizedUiFields(snapshot, controller.Label, controller.Name, controller.Description);
        return snapshot.ToString(Formatting.None);
    }

    private static string? BuildResourceSnapshotJson(TaskQueueViewModel? viewModel)
    {
        var resource = viewModel?.CurrentResources.FirstOrDefault(r =>
            string.Equals(r.Name, viewModel.CurrentResource, StringComparison.Ordinal));
        if (resource == null)
            return null;

        var snapshot = JObject.FromObject(resource, JsonSerializer.CreateDefault(CompactJsonSettings));
        ApplyLocalizedUiFields(snapshot, resource.Label, resource.Name, resource.Description);
        return snapshot.ToString(Formatting.None);
    }

    private static void ApplyLocalizedUiFields(JObject snapshot, string? label, string? fallbackName, string? description)
    {
        var finalLabel = LanguageHelper.GetLocalizedDisplayName(label, fallbackName ?? string.Empty);
        if (!string.IsNullOrWhiteSpace(finalLabel))
            snapshot["label"] = finalLabel;

        var finalDescription = ResolveLocalizedDescription(description);
        if (!string.IsNullOrWhiteSpace(finalDescription))
            snapshot["description"] = finalDescription;
        else
            snapshot.Remove("description");
    }

    private static string ResolveLocalizedDescription(string? description)
    {
        if (string.IsNullOrWhiteSpace(description))
            return string.Empty;

        try
        {
            return LanguageHelper.GetLocalizedString(description.ResolveContentAsync().GetAwaiter().GetResult());
        }
        catch (Exception ex)
        {
            LoggerHelper.Warning($"解析 Agent 环境变量描述文本失败：{ex.Message}");
            return string.Empty;
        }
    }
}
