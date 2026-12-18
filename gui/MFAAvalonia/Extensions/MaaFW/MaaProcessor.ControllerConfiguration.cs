using MaaFramework.Binding;
using MFAAvalonia.Configuration;
using MFAAvalonia.Helper;
using MFAAvalonia.Helper.Converters;
using System;
using System.IO;
using System.Linq;
using MaaController = MaaFramework.Binding.MaaController;

namespace MFAAvalonia.Extensions.MaaFW;

public partial class MaaProcessor
{
    #region MaaTasker初始化

    private MaaController InitializeController(MaaControllerTypes controllerType, bool logConfig)
    {
        ConnectToMAA(logConfig);

        var platformController = PlatformControllerFactory.TryCreate(controllerType);
        if (platformController != null)
        {
            if (logConfig)
                LoggerHelper.Info($"当前平台已接管控制器：{platformController.GetType().Name}");
            return platformController;
        }

        // 对于 Win32 和 Gamepad 控制器，检查管理员权限
        if (OperatingSystem.IsWindows() && (controllerType == MaaControllerTypes.Win32 || controllerType == MaaControllerTypes.Gamepad))
        {
            if (!CheckTargetProcessAdminPermission())
            {
                throw new MaaException("目标进程以管理员权限运行，需要以管理员身份运行本程序");
            }
        }

        switch (controllerType)
        {
            case MaaControllerTypes.Adb:
                var serial = Config.AdbDevice.AdbSerial;
                if (string.IsNullOrWhiteSpace(serial))
                    throw new MaaException("尚未选定 ADB 设备，请刷新后选择模拟器。");
                if (logConfig)
                {
                    LoggerHelper.Info($"设备名称：{Config.AdbDevice.Name}");
                    LoggerHelper.Info($"ADB 路径：{Config.AdbDevice.AdbPath}");
                    LoggerHelper.Info($"ADB 序列号：{serial}");
                    LoggerHelper.Info($"截图模式：{Config.AdbDevice.ScreenCap}");
                    LoggerHelper.Info($"输入模式：{Config.AdbDevice.Input}");
                    LoggerHelper.Info($"控制器配置：{Config.AdbDevice.Config}");
                }

                return new MaaAdbController(
                    Config.AdbDevice.AdbPath,
                    serial,
                    Config.AdbDevice.ScreenCap, Config.AdbDevice.Input,
                    !string.IsNullOrWhiteSpace(Config.AdbDevice.Config) ? Config.AdbDevice.Config : "{}",
                    Path.Combine(AppPaths.InstallRoot, "libs", "MaaAgentBinary")
                );

            case MaaControllerTypes.PlayCover:
                if (logConfig)
                {
                    LoggerHelper.Info($"PlayCover 地址：{Config.PlayCover.PlayCoverAddress}");
                    LoggerHelper.Info($"PlayCover BundleId：{Config.PlayCover.UUID}");
                }

                return new MaaPlayCoverController(Config.PlayCover.PlayCoverAddress, Config.PlayCover.UUID);

            case MaaControllerTypes.MacOS:
                if (logConfig)
                {
                    LoggerHelper.Info("当前控制器类型：MacOS");
                    LoggerHelper.Info($"窗口名称：{Config.MacOSWindow.Name}");
                    LoggerHelper.Info($"窗口 ID：{Config.MacOSWindow.WindowId}");
                    LoggerHelper.Info($"截图模式：{Config.MacOSWindow.ScreenCap}");
                    LoggerHelper.Info($"输入模式：{Config.MacOSWindow.Input}");
                }

                return new MaaMacOSController(
                    Config.MacOSWindow.WindowId,
                    Config.MacOSWindow.ScreenCap,
                    Config.MacOSWindow.Input,
                    Config.MacOSWindow.Link,
                    Config.MacOSWindow.Check);

            case MaaControllerTypes.WlRoots:
                if (logConfig)
                {
                    LoggerHelper.Info("当前控制器类型：WlRoots");
                    LoggerHelper.Info($"Wayland Socket：{Config.WlRoots.SocketPath}");
                    LoggerHelper.Info($"使用 Win32 VK 键码：{Config.WlRoots.UseWin32VirtualKeyCodes}");
                }

                return new MaaWlRootsController(
                    Config.WlRoots.SocketPath,
                    Config.WlRoots.UseWin32VirtualKeyCodes,
                    Config.WlRoots.Link,
                    Config.WlRoots.Check);

            case MaaControllerTypes.Gamepad:
                if (logConfig)
                {
                    LoggerHelper.Info("当前控制器类型：Gamepad");
                    LoggerHelper.Info($"窗口名称：{Config.DesktopWindow.Name}");
                    LoggerHelper.Info($"窗口句柄：{Config.DesktopWindow.HWnd}");
                    LoggerHelper.Info($"截图模式：{Config.Gamepad.ScreenCap}");
                    LoggerHelper.Info($"手柄类型：{Config.Gamepad.Type}");
                }

                return new MaaGamepadController(Config.DesktopWindow.HWnd, Config.Gamepad.Type,
                    Config.Gamepad.ScreenCap, Config.DesktopWindow.Link, Config.DesktopWindow.Check);

            case MaaControllerTypes.Win32:
            default:
                if (logConfig)
                {
                    LoggerHelper.Info($"窗口名称：{Config.DesktopWindow.Name}");
                    LoggerHelper.Info($"窗口句柄：{Config.DesktopWindow.HWnd}");
                    LoggerHelper.Info($"截图模式：{Config.DesktopWindow.ScreenCap}");
                    LoggerHelper.Info($"鼠标输入：{Config.DesktopWindow.Mouse}");
                    LoggerHelper.Info($"键盘输入：{Config.DesktopWindow.KeyBoard}");
                    LoggerHelper.Info($"连接方式：{Config.DesktopWindow.Link}");
                    LoggerHelper.Info($"检查方式：{Config.DesktopWindow.Check}");
                }

                return new MaaWin32Controller(
                    Config.DesktopWindow.HWnd,
                    Config.DesktopWindow.ScreenCap, Config.DesktopWindow.Mouse, Config.DesktopWindow.KeyBoard,
                    Config.DesktopWindow.Link,
                    Config.DesktopWindow.Check);
        }
    }

    public void ConnectToMAA(bool logConfig)
    {
        if (logConfig)
        {
            LoggerHelper.Info("正在加载 MAA 控制器配置...");
        }
        ConfigureMaaProcessorForADB(logConfig);
        ConfigureMaaProcessorForWin32(logConfig);
        ConfigureMaaProcessorForMacOS(logConfig);
        ConfigureMaaProcessorForGamepad(logConfig);
        ConfigureMaaProcessorForPlayCover();
    }

    private void ConfigureMaaProcessorForADB(bool logConfig)
    {
        if (ViewModel?.CurrentController == MaaControllerTypes.Adb)
        {
            var adbInputType = ConfigureAdbInputTypes();
            var adbScreenCapType = ConfigureAdbScreenCapTypes();

            Config.AdbDevice.Input = adbInputType;
            Config.AdbDevice.ScreenCap = adbScreenCapType;
            if (logConfig)
            {
                LoggerHelper.Info(
                    $"{LangKeys.AdbInputMode.ToLocalization()}{adbInputType},{LangKeys.AdbCaptureMode.ToLocalization()}{adbScreenCapType}");
            }
        }
    }

    public string ScreenshotType()
    {
        if (ViewModel?.CurrentController == MaaControllerTypes.Adb)
            return ConfigureAdbScreenCapTypes().ToString();
        return ConfigureWin32ScreenCapTypes().ToString();
    }


    private AdbInputMethods ConfigureAdbInputTypes()
    {
        var inputType = InstanceConfiguration.GetValue(ConfigurationKeys.AdbControlInputType,
            AdbInputMethods.None, [AdbInputMethods.All, AdbInputMethods.Default],
            new UniversalEnumConverter<AdbInputMethods>());
        return inputType switch
        {
            AdbInputMethods.None => Config.AdbDevice.Info?.InputMethods ?? AdbInputMethods.Default,
            _ => inputType
        };
    }

    private AdbScreencapMethods ConfigureAdbScreenCapTypes()
    {
        var screenCapType = InstanceConfiguration.GetValue(ConfigurationKeys.AdbControlScreenCapType,
            AdbScreencapMethods.None, [AdbScreencapMethods.All, AdbScreencapMethods.Default],
            new UniversalEnumConverter<AdbScreencapMethods>());
        return screenCapType switch
        {
            AdbScreencapMethods.None => Config.AdbDevice.Info?.ScreencapMethods ?? AdbScreencapMethods.Default,
            _ => screenCapType
        };
    }

    private void ConfigureMaaProcessorForWin32(bool logConfig)
    {
        if (ViewModel?.CurrentController == MaaControllerTypes.Win32)
        {
            var win32MouseInputType = ConfigureWin32MouseInputTypes();
            var win32KeyboardInputType = ConfigureWin32KeyboardInputTypes();
            var winScreenCapType = ConfigureWin32ScreenCapTypes();

            Config.DesktopWindow.Mouse = win32MouseInputType;
            Config.DesktopWindow.KeyBoard = win32KeyboardInputType;
            Config.DesktopWindow.ScreenCap = winScreenCapType;

            if (logConfig)
            {
                LoggerHelper.Info(
                    $"{LangKeys.MouseInput.ToLocalization()}:{win32MouseInputType},{LangKeys.KeyboardInput.ToLocalization()}:{win32KeyboardInputType},{LangKeys.AdbCaptureMode.ToLocalization()}{winScreenCapType}");
            }
        }
    }

    private void ConfigureMaaProcessorForPlayCover()
    {
        if (ViewModel?.CurrentController != MaaControllerTypes.PlayCover)
            return;

        var controller = Interface?.Controller?.FirstOrDefault(c =>
            c.Type?.Equals("playcover", StringComparison.OrdinalIgnoreCase) == true);

        if (!string.IsNullOrWhiteSpace(controller?.PlayCover?.Uuid))
        {
            Config.PlayCover.UUID = controller.PlayCover.Uuid;
        }
    }

    private void ConfigureMaaProcessorForMacOS(bool logConfig)
    {
        if (ViewModel?.CurrentController != MaaControllerTypes.MacOS)
            return;

        Config.MacOSWindow.ScreenCap = InstanceConfiguration.GetValue(ConfigurationKeys.MacOSControlScreenCapType,
            MacOSScreencapMethod.ScreenCaptureKit, default(MacOSScreencapMethod), new UniversalEnumConverter<MacOSScreencapMethod>());
        Config.MacOSWindow.Input = InstanceConfiguration.GetValue(ConfigurationKeys.MacOSControlInputType,
            MacOSInputMethod.GlobalEvent, default(MacOSInputMethod), new UniversalEnumConverter<MacOSInputMethod>());

        if (logConfig)
            LoggerHelper.Info($"{LangKeys.CaptureModeOption.ToLocalization()}:{Config.MacOSWindow.ScreenCap},{LangKeys.InputModeOption.ToLocalization()}:{Config.MacOSWindow.Input}");
    }

    private void ConfigureMaaProcessorForGamepad(bool logConfig)
    {
        if (ViewModel?.CurrentController != MaaControllerTypes.Gamepad)
            return;

        Config.Gamepad.ScreenCap = InstanceConfiguration.GetValue(ConfigurationKeys.GamepadControlScreenCapType,
            Win32ScreencapMethods.FramePool, Win32ScreencapMethods.None, new UniversalEnumConverter<Win32ScreencapMethods>());
        Config.Gamepad.Type = InstanceConfiguration.GetValue(ConfigurationKeys.GamepadType,
            GamepadType.Xbox360, default(GamepadType), new UniversalEnumConverter<GamepadType>());

        if (logConfig)
            LoggerHelper.Info($"{LangKeys.CaptureModeOption.ToLocalization()}:{Config.Gamepad.ScreenCap},{LangKeys.VirtualGamepadType.ToLocalization()}:{Config.Gamepad.Type}");
    }

    private Win32ScreencapMethods ConfigureWin32ScreenCapTypes()
    {
        return InstanceConfiguration.GetValue(ConfigurationKeys.Win32ControlScreenCapType,
            Win32ScreencapMethods.FramePool, Win32ScreencapMethods.None,
            new UniversalEnumConverter<Win32ScreencapMethods>());
    }

    private Win32InputMethod ConfigureWin32MouseInputTypes()
    {
        return InstanceConfiguration.GetValue(ConfigurationKeys.Win32ControlMouseType,
            Win32InputMethod.SendMessage, Win32InputMethod.None,
            new UniversalEnumConverter<Win32InputMethod>());
    }

    private Win32InputMethod ConfigureWin32KeyboardInputTypes()
    {
        return InstanceConfiguration.GetValue(ConfigurationKeys.Win32ControlKeyboardType,
            Win32InputMethod.SendMessage, Win32InputMethod.None,
            new UniversalEnumConverter<Win32InputMethod>());
    }

    #endregion
}
