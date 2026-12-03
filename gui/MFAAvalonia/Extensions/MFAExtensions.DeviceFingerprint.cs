using MFAAvalonia.Helper.Converters;
using System;
using System.Linq;
using System.Text.RegularExpressions;

namespace MFAAvalonia.Extensions;

public static partial class MFAExtensions
{
    /// <summary>
    /// 生成ADB设备的指纹字符串，用于设备匹配
    /// 指纹由 Name + Index + Address + Port 组成
    /// </summary>
    /// <param name="device">ADB设备信息</param>
    /// <returns>设备指纹字符串</returns>
    public static string GenerateDeviceFingerprint(this MaaFramework.Binding.AdbDeviceInfo device)
    {
        var index = DeviceDisplayConverter.GetFirstEmulatorIndex(device.Config);
        var (address, port) = ParseAdbSerial(device.AdbSerial);
        return GenerateDeviceFingerprint(device.Name, index, address, port);
    }

    /// <summary>
    /// 生成ADB设备的指纹字符串
    /// </summary>
    /// <param name="name">设备名称</param>
    /// <param name="adbSerial">ADB序列号</param>
    /// <param name="index">模拟器索引（-1表示无索引）</param>
    /// <returns>设备指纹字符串</returns>
    public static string GenerateDeviceFingerprint(string name, string adbSerial, int index)
    {
        var (address, port) = ParseAdbSerial(adbSerial);
        return GenerateDeviceFingerprint(name, index, address, port);
    }

    /// <summary>
    /// 生成ADB设备的指纹字符串
    /// </summary>
    public static string GenerateDeviceFingerprint(string name, int index, string? address, int? port)
    {
        var namePart = string.IsNullOrWhiteSpace(name) ? "?" : name;
        var indexPart = index >= 0 ? index.ToString() : "?";
        var addressPart = string.IsNullOrWhiteSpace(address) ? "?" : address;
        var portPart = port.HasValue && port.Value > 0 ? port.Value.ToString() : "?";
        return $"{namePart}|{indexPart}|{addressPart}|{portPart}";
    }

    private static (string? address, int? port) ParseAdbSerial(string? adbSerial)
    {
        if (string.IsNullOrWhiteSpace(adbSerial))
            return (null, null);

        var token = adbSerial.Trim();
        var splitIndex = token.IndexOfAny([' ', '\t', '\r', '\n']);
        if (splitIndex >= 0)
        {
            token = token[..splitIndex];
        }

        if (string.IsNullOrWhiteSpace(token))
            return (null, null);

        var lastColon = token.LastIndexOf(':');
        if (lastColon > 0 && lastColon < token.Length - 1)
        {
            var addressPart = token[..lastColon];
            var portPart = token[(lastColon + 1)..];
            if (int.TryParse(portPart, out var port))
            {
                return (NormalizeAddress(addressPart), port);
            }
        }

        var separatorMatch = Regex.Match(token, @"^(?<address>.+?)[-_](?<port>\d+)$");
        if (separatorMatch.Success && int.TryParse(separatorMatch.Groups["port"].Value, out var portFromSeparator))
        {
            return (NormalizeAddress(separatorMatch.Groups["address"].Value), portFromSeparator);
        }

        var prefixMatch = Regex.Match(token, @"^(?<address>[A-Za-z][A-Za-z0-9_-]*?)(?<port>\d+)$");
        if (prefixMatch.Success && !prefixMatch.Groups["address"].Value.Contains('.', StringComparison.Ordinal)
            && int.TryParse(prefixMatch.Groups["port"].Value, out var portFromPrefix))
        {
            return (NormalizeAddress(prefixMatch.Groups["address"].Value), portFromPrefix);
        }

        return (NormalizeAddress(token), null);
    }

    private static string NormalizeAddress(string address)
    {
        return address.Trim().TrimEnd(':', '-', '_');
    }

    /// <summary>
    /// 比较两个设备是否匹配（基于指纹）
    /// Name / Index / Address / Port 满足至少 3 项匹配
    /// </summary>
    /// <param name="device">当前设备</param>
    /// <param name="savedDevice">保存的设备</param>
    /// <returns>是否匹配</returns>
    public static bool MatchesFingerprint(this MaaFramework.Binding.AdbDeviceInfo device, MaaFramework.Binding.AdbDeviceInfo savedDevice)
    {
        var deviceIndex = DeviceDisplayConverter.GetFirstEmulatorIndex(device.Config);
        var savedIndex = DeviceDisplayConverter.GetFirstEmulatorIndex(savedDevice.Config);

        var (deviceAddress, devicePort) = ParseAdbSerial(device.AdbSerial);
        var (savedAddress, savedPort) = ParseAdbSerial(savedDevice.AdbSerial);

        var matches = 0;
        var comparable = 0;

        if (!string.IsNullOrWhiteSpace(device.Name) && !string.IsNullOrWhiteSpace(savedDevice.Name))
        {
            comparable++;
            if (string.Equals(device.Name, savedDevice.Name, StringComparison.OrdinalIgnoreCase))
            {
                matches++;
            }
        }

        if (deviceIndex >= 0 && savedIndex >= 0)
        {
            comparable++;
            if (deviceIndex == savedIndex)
            {
                matches++;
            }
        }

        if (!string.IsNullOrWhiteSpace(deviceAddress) && !string.IsNullOrWhiteSpace(savedAddress))
        {
            comparable++;
            if (string.Equals(deviceAddress, savedAddress, StringComparison.OrdinalIgnoreCase))
            {
                matches++;
            }
        }

        if (devicePort.HasValue && savedPort.HasValue)
        {
            comparable++;
            if (devicePort.Value == savedPort.Value)
            {
                matches++;
            }
        }

        if (comparable < 3)
        {
            return false;
        }

        return matches >= 3;
    }
}
