using MFAAvalonia.Helper;
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;

namespace MFAAvalonia;

public partial class App
{
    private static readonly string[] WindowsMaaNativeLibraryManifest =
    [
        "fastdeploy_ppocr_maa.dll",
        "MaaAdbControlUnit.dll",
        "MaaAgentClient.dll",
        "MaaAgentServer.dll",
        "MaaCustomControlUnit.dll",
        "MaaFramework.dll",
        "MaaGamepadControlUnit.dll",
        "MaaRecordControlUnit.dll",
        "MaaReplayControlUnit.dll",
        "MaaToolkit.dll",
        "MaaUtils.dll",
        "MaaWin32ControlUnit.dll",
        "onnxruntime_maa.dll",
        "opencv_world4_maa.dll",
        "MaaFramework.Binding.Native.dll",
    ];

    private static readonly string[] LinuxMaaNativeLibraryManifest =
    [
        "libMaaAdbControlUnit.so",
        "libMaaAgentClient.so",
        "libMaaAgentServer.so",
        "libMaaCustomControlUnit.so",
        "libMaaFramework.so",
        "libMaaKWinControlUnit.so",
        "libMaaRecordControlUnit.so",
        "libMaaReplayControlUnit.so",
        "libMaaToolkit.so",
        "libMaaUtils.so",
        "libMaaWlRootsControlUnit.so",
    ];

    private static readonly string[] MacOsMaaNativeLibraryManifest =
    [
        "libMaaAdbControlUnit.dylib",
        "libMaaAgentClient.dylib",
        "libMaaAgentServer.dylib",
        "libMaaCustomControlUnit.dylib",
        "libMaaFramework.dylib",
        "libMaaMacOSControlUnit.dylib",
        "libMaaPlayCoverControlUnit.dylib",
        "libMaaRecordControlUnit.dylib",
        "libMaaReplayControlUnit.dylib",
        "libMaaToolkit.dylib",
        "libMaaUtils.dylib",
    ];

    private static readonly IReadOnlyDictionary<string, string[]> MaaNativeLibraryManifestByRuntimeIdentifier =
        new Dictionary<string, string[]>(StringComparer.OrdinalIgnoreCase)
        {
            ["win-x64"] = WindowsMaaNativeLibraryManifest,
            ["win-arm64"] = WindowsMaaNativeLibraryManifest,
            ["linux-x64"] = LinuxMaaNativeLibraryManifest,
            ["linux-arm64"] = LinuxMaaNativeLibraryManifest,
            ["osx-x64"] = MacOsMaaNativeLibraryManifest,
            ["osx-arm64"] = MacOsMaaNativeLibraryManifest,
        };

    private sealed class StartupDependencyDiagnosis
    {
        public bool IsMaaNativeLibraryMissing { get; init; }
        public bool IsVisualCppRuntimeMissing { get; init; }
        public string MissingLibrarySummary { get; init; } = string.Empty;
        public string ExpectedRuntimeDirectory { get; init; } = string.Empty;
        public IReadOnlyList<string> ExpectedMaaLibraries { get; init; } = Array.Empty<string>();
    }

    private static StartupDependencyDiagnosis DiagnoseWindowsStartupDependencyIssue(Exception exception)
    {
        var expectedRuntimeDirectory = GetExpectedMaaNativeRuntimeDirectory();
        var expectedMaaLibraries = GetExpectedMaaNativeLibraries();
        var primaryMaaLibrary = GetPrimaryMaaNativeLibraryName();

        var allExceptions = EnumerateExceptions(exception).ToList();
        var joinedText = string.Join(Environment.NewLine, allExceptions.Select(ex => ex.ToString()));
        var isLikelyMaaLoadFailure = allExceptions.Any(IsLikelyMaaLoadFailure);

        var missingLibraryNames = allExceptions
            .SelectMany(ExtractReferencedLibraryNames)
            .Where(name => IsMaaRelatedLibraryName(name, expectedMaaLibraries))
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .ToList();

        if (isLikelyMaaLoadFailure)
        {
            missingLibraryNames.AddRange(expectedMaaLibraries
                .Where(name => !LibraryExistsInKnownSearchPaths(name, expectedRuntimeDirectory)));
        }

        var actuallyMissingLibraries = missingLibraryNames
            .Where(name => !LibraryExistsInKnownSearchPaths(name, expectedRuntimeDirectory))
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .ToList();

        var isVisualCppRuntimeMissing =
            isLikelyMaaLoadFailure &&
            actuallyMissingLibraries.Count == 0 &&
            !string.IsNullOrWhiteSpace(primaryMaaLibrary) &&
            LibraryExistsInKnownSearchPaths(primaryMaaLibrary, expectedRuntimeDirectory) &&
            allExceptions.Any(ex => ex is DllNotFoundException or BadImageFormatException or TypeInitializationException || ex.ToString().Contains("DllNotFoundException", StringComparison.OrdinalIgnoreCase));

        if (isLikelyMaaLoadFailure)
        {
            LoggerHelper.Warning(
                $"启动依赖诊断：Maa加载异常={isLikelyMaaLoadFailure}, 预期MAA文件数量={expectedMaaLibraries.Count}, 缺失MAA文件数量={actuallyMissingLibraries.Count}, 判定缺VC运行库={isVisualCppRuntimeMissing}, 预期目录={expectedRuntimeDirectory}, 异常摘要={joinedText}");
        }

        return new StartupDependencyDiagnosis
        {
            IsMaaNativeLibraryMissing = actuallyMissingLibraries.Count > 0,
            IsVisualCppRuntimeMissing = isVisualCppRuntimeMissing,
            MissingLibrarySummary = actuallyMissingLibraries.Count > 0
                ? string.Join(", ", actuallyMissingLibraries)
                : string.Join(", ", missingLibraryNames),
            ExpectedRuntimeDirectory = expectedRuntimeDirectory,
            ExpectedMaaLibraries = expectedMaaLibraries,
        };
    }

    private static IEnumerable<Exception> EnumerateExceptions(Exception exception)
    {
        var visited = new HashSet<Exception>();
        var stack = new Stack<Exception>();
        stack.Push(exception);

        while (stack.Count > 0)
        {
            var current = stack.Pop();
            if (!visited.Add(current))
            {
                continue;
            }

            yield return current;

            if (current is AggregateException aggregateException)
            {
                foreach (var inner in aggregateException.InnerExceptions)
                {
                    stack.Push(inner);
                }
            }

            if (current.InnerException != null)
            {
                stack.Push(current.InnerException);
            }
        }
    }

    private static bool IsLikelyMaaLoadFailure(Exception exception)
    {
        var text = exception.ToString();
        var isLoadException = exception is DllNotFoundException or FileNotFoundException or BadImageFormatException or TypeInitializationException ||
                              text.Contains("DllNotFoundException", StringComparison.OrdinalIgnoreCase) ||
                              text.Contains("FileNotFoundException", StringComparison.OrdinalIgnoreCase);

        return isLoadException &&
               (text.Contains("MaaFramework", StringComparison.OrdinalIgnoreCase) ||
                text.Contains("MaaCore", StringComparison.OrdinalIgnoreCase) ||
                text.Contains("MaaToolkit", StringComparison.OrdinalIgnoreCase) ||
                text.Contains("MaaUtils", StringComparison.OrdinalIgnoreCase) ||
                text.Contains("MaaAgent", StringComparison.OrdinalIgnoreCase) ||
                text.Contains("Maa", StringComparison.OrdinalIgnoreCase));
    }

    private static IEnumerable<string> ExtractReferencedLibraryNames(Exception exception)
    {
        if (exception is FileNotFoundException fileNotFoundException && !string.IsNullOrWhiteSpace(fileNotFoundException.FileName))
        {
            yield return Path.GetFileName(fileNotFoundException.FileName);
        }

        foreach (Match match in Regex.Matches(exception.ToString(), @"(?i)\b[\w\.-]*Maa[\w\.-]*\.dll\b"))
        {
            if (!string.IsNullOrWhiteSpace(match.Value))
            {
                yield return Path.GetFileName(match.Value);
            }
        }
    }

    private static bool IsMaaRelatedLibraryName(string? libraryName, IReadOnlyCollection<string> expectedMaaLibraries)
    {
        if (string.IsNullOrWhiteSpace(libraryName))
        {
            return false;
        }

        return expectedMaaLibraries.Contains(libraryName, StringComparer.OrdinalIgnoreCase) ||
               libraryName.Contains("Maa", StringComparison.OrdinalIgnoreCase);
    }

    private static bool LibraryExistsInKnownSearchPaths(string libraryName, string expectedRuntimeDirectory)
    {
        var searchDirectories = new[]
        {
            AppContext.BaseDirectory,
            Path.Combine(AppContext.BaseDirectory, "libs"),
            expectedRuntimeDirectory,
        };

        return searchDirectories.Any(directory =>
        {
            try
            {
                return Directory.Exists(directory) &&
                       File.Exists(Path.Combine(directory, libraryName));
            }
            catch
            {
                return false;
            }
        });
    }

    private static string GetExpectedMaaNativeRuntimeDirectory()
    {
        return Path.Combine(AppContext.BaseDirectory, "runtimes", GetCurrentRuntimeIdentifier(), "native");
    }

    private static string GetCurrentRuntimeIdentifier() =>
        $"{GetCurrentRuntimeOsName()}-{VersionChecker.GetNormalizedArchitecture()}";

    private static string GetCurrentRuntimeOsName()
    {
        if (RuntimeInformation.IsOSPlatform(OSPlatform.Windows))
        {
            return "win";
        }

        if (RuntimeInformation.IsOSPlatform(OSPlatform.Linux))
        {
            return "linux";
        }

        if (RuntimeInformation.IsOSPlatform(OSPlatform.OSX))
        {
            return "osx";
        }

        return "unknown";
    }

    private static string GetPrimaryMaaNativeLibraryName() => GetCurrentRuntimeOsName() switch
    {
        "win" => "MaaFramework.dll",
        "linux" => "libMaaFramework.so",
        "osx" => "libMaaFramework.dylib",
        _ => string.Empty,
    };

    private static IReadOnlyList<string> GetExpectedMaaNativeLibraries()
    {
        if (MaaNativeLibraryManifestByRuntimeIdentifier.TryGetValue(GetCurrentRuntimeIdentifier(), out var libraries))
        {
            return libraries;
        }

        return Array.Empty<string>();
    }
}
