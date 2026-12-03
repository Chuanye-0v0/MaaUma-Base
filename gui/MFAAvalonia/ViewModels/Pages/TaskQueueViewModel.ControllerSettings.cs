using MaaFramework.Binding;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;
using System;
using System.Linq;

namespace MFAAvalonia.ViewModels.Pages;

public partial class TaskQueueViewModel
{
    /// <summary>
    /// 记录已应用过 interface.json 控制器设置的控制器类型和名称，
    /// 避免每次刷新设备时都用 interface.json 的值覆盖用户配置
    /// </summary>
    private (MaaControllerTypes Type, string? Name)? _lastAppliedControllerSettingsKey;

    private void HandleControllerSettings(MaaControllerTypes controllerType)
    {
        if (controllerType == MaaControllerTypes.PlayCover)
            return;

        // 同一控制器只应用一次 interface.json 的设置，避免每次刷新都覆盖用户配置
        var controllerName = NormalizeControllerName(GetCurrentControllerName());
        var controller = MaaProcessor.Interface?.Controller?
            .FirstOrDefault(c => !string.IsNullOrWhiteSpace(controllerName)
                && c.Name?.Equals(controllerName, StringComparison.OrdinalIgnoreCase) == true)
            ?? MaaProcessor.Interface?.Controller?
                .FirstOrDefault(c => c.Type?.Equals(controllerType.ToJsonKey(), StringComparison.OrdinalIgnoreCase) == true);
        var settingsKey = (controllerType, controllerName);
        if (_lastAppliedControllerSettingsKey == settingsKey)
            return;

        if (controller == null) return;
        _lastAppliedControllerSettingsKey = settingsKey;

        if (controllerType == MaaControllerTypes.WlRoots)
        {
            Processor.Config.WlRoots.UseWin32VirtualKeyCodes = controller.WlRoots?.UseWin32VkCode ?? false;
            return;
        }

        var isAdb = controllerType == MaaControllerTypes.Adb;
        HandleInputSettings(controller, isAdb);
        HandleScreenCapSettings(controller, isAdb);
    }

    private static string? NormalizeControllerName(string? name) =>
        string.IsNullOrWhiteSpace(name) ? null : name.Trim();

    private void HandleInputSettings(MaaInterface.MaaResourceController controller, bool isAdb)
    {
        if (isAdb)
        {
            var input = controller.Adb?.Input;
            if (input == null) return;
            Instances.ConnectSettingsUserControlModel.AdbControlInputType = input switch
            {
                1 => AdbInputMethods.AdbShell,
                2 => AdbInputMethods.MinitouchAndAdbKey,
                4 => AdbInputMethods.Maatouch,
                8 => AdbInputMethods.EmulatorExtras,
                _ => Instances.ConnectSettingsUserControlModel.AdbControlInputType
            };
        }
        else
        {
            if (controller.ControllerType == MaaControllerTypes.MacOS)
            {
                var macOSInput = ParseMacOSInputMethod(controller.MacOS?.Input);
                if (macOSInput != null)
                    Instances.ConnectSettingsUserControlModel.MacOSControlInputType = macOSInput.Value;
                return;
            }

            if (controller.ControllerType == MaaControllerTypes.Gamepad)
            {
                var gamepadType = ParseGamepadType(controller.Gamepad?.GamepadType);
                if (gamepadType != null)
                    Instances.ConnectSettingsUserControlModel.GamepadType = gamepadType.Value;
                return;
            }

            var mouse = controller.Win32?.Mouse;
            if (mouse != null)
            {
                var parsed = ParseWin32InputMethod(mouse);
                if (parsed != null)
                    Instances.ConnectSettingsUserControlModel.Win32ControlMouseType = parsed.Value;
            }
            var keyboard = controller.Win32?.Keyboard;
            if (keyboard != null)
            {
                var parsed = ParseWin32InputMethod(keyboard);
                if (parsed != null)
                    Instances.ConnectSettingsUserControlModel.Win32ControlKeyboardType = parsed.Value;
            }
            var input = controller.Win32?.Input;
            if (keyboard == null && mouse == null && input != null)
            {
                var parsed = ParseWin32InputMethod(input);
                if (parsed != null)
                {
                    Instances.ConnectSettingsUserControlModel.Win32ControlKeyboardType = parsed.Value;
                    Instances.ConnectSettingsUserControlModel.Win32ControlMouseType = parsed.Value;
                }
            }
        }
    }

    /// <summary>
    /// 解析 Win32InputMethod，支持旧版 long 格式和新版 string 格式
    /// </summary>
    private static Win32InputMethod? ParseWin32InputMethod(object? value)
    {
        if (value == null) return null;

        // 新版 string 格式（枚举名）
        if (value is string strValue)
        {
            if (Enum.TryParse<Win32InputMethod>(strValue, ignoreCase: true, out var result))
                return result;
            return null;
        }

        // 旧版 long 格式
        var longValue = Convert.ToInt64(value);
        return longValue switch
        {
            1 => Win32InputMethod.Seize,
            2 => Win32InputMethod.SendMessage,
            4 => Win32InputMethod.PostMessage,
            8 => Win32InputMethod.LegacyEvent,
            16 => Win32InputMethod.PostThreadMessage,
            32 => Win32InputMethod.SendMessageWithCursorPos,
            64 => Win32InputMethod.PostMessageWithCursorPos,
            128 => Win32InputMethod.SendMessageWithWindowPos,
            256 => Win32InputMethod.PostMessageWithWindowPos,
            _ => null
        };
    }

    /// <summary>
    /// 解析 Win32ScreencapMethods，支持旧版 long 格式和新版 string 格式
    /// </summary>
    private static Win32ScreencapMethods? ParseWin32ScreencapMethods(object? value)
    {
        if (value == null) return null;

        // 新版 string 格式（枚举名）
        if (value is string strValue)
        {
            if (Enum.TryParse<Win32ScreencapMethods>(strValue, ignoreCase: true, out var result))
                return result;
            return null;
        }

        // 旧版 long 格式
        var longValue = Convert.ToInt64(value);
        return longValue switch
        {
            1 => Win32ScreencapMethods.GDI,
            2 => Win32ScreencapMethods.FramePool,
            4 => Win32ScreencapMethods.DXGI_DesktopDup,
            8 => Win32ScreencapMethods.DXGI_DesktopDup_Window,
            16 => Win32ScreencapMethods.PrintWindow,
            32 => Win32ScreencapMethods.ScreenDC,
            _ => null
        };
    }

    private static MacOSInputMethod? ParseMacOSInputMethod(object? value)
    {
        if (value == null) return null;

        if (value is string strValue)
        {
            if (Enum.TryParse<MacOSInputMethod>(strValue, ignoreCase: true, out var result))
                return result;
            return null;
        }

        var longValue = Convert.ToUInt64(value);
        return longValue switch
        {
            1 => MacOSInputMethod.GlobalEvent,
            2 => MacOSInputMethod.PostToPid,
            _ => null
        };
    }

    private static MacOSScreencapMethod? ParseMacOSScreencapMethod(object? value)
    {
        if (value == null) return null;

        if (value is string strValue)
        {
            if (Enum.TryParse<MacOSScreencapMethod>(strValue, ignoreCase: true, out var result))
                return result;
            return null;
        }

        return Convert.ToUInt64(value) == 1 ? MacOSScreencapMethod.ScreenCaptureKit : null;
    }

    private static GamepadType? ParseGamepadType(string? value)
    {
        if (string.IsNullOrWhiteSpace(value))
            return null;
        if (value == "0")
            return GamepadType.Xbox360;
        if (value == "1")
            return GamepadType.DualShock4;
        if (value.Equals("DS4", StringComparison.OrdinalIgnoreCase))
            return GamepadType.DualShock4;
        return Enum.TryParse<GamepadType>(value, true, out var result) && Enum.IsDefined(result) ? result : null;
    }

    private void HandleScreenCapSettings(MaaInterface.MaaResourceController controller, bool isAdb)
    {
        if (isAdb)
        {
            var screenCap = controller.Adb?.ScreenCap;
            if (screenCap == null) return;
            Instances.ConnectSettingsUserControlModel.AdbControlScreenCapType = screenCap switch
            {
                1 => AdbScreencapMethods.EncodeToFileAndPull,
                2 => AdbScreencapMethods.Encode,
                4 => AdbScreencapMethods.RawWithGzip,
                8 => AdbScreencapMethods.RawByNetcat,
                16 => AdbScreencapMethods.MinicapDirect,
                32 => AdbScreencapMethods.MinicapStream,
                64 => AdbScreencapMethods.EmulatorExtras,
                _ => Instances.ConnectSettingsUserControlModel.AdbControlScreenCapType
            };
        }
        else
        {
            if (controller.ControllerType == MaaControllerTypes.MacOS)
            {
                var macOSScreencap = ParseMacOSScreencapMethod(controller.MacOS?.ScreenCap);
                if (macOSScreencap != null)
                    Instances.ConnectSettingsUserControlModel.MacOSControlScreenCapType = macOSScreencap.Value;
                return;
            }

            if (controller.ControllerType == MaaControllerTypes.Gamepad)
            {
                var gamepadScreencap = ParseWin32ScreencapMethods(controller.Gamepad?.ScreenCap);
                if (gamepadScreencap != null)
                    Instances.ConnectSettingsUserControlModel.GamepadControlScreenCapType = gamepadScreencap.Value;
                return;
            }

            var screenCap = controller.Win32?.ScreenCap;
            if (screenCap == null) return;
            var parsed = ParseWin32ScreencapMethods(screenCap);
            if (parsed != null)
                Instances.ConnectSettingsUserControlModel.Win32ControlScreenCapType = parsed.Value;
        }
    }
}
