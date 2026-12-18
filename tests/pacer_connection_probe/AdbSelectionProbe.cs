using System.Reflection;
using MFAAvalonia.Extensions.MaaFW;
using MFAAvalonia.Helper;

// Exercise real selection helpers without constructing MaaProcessor, finding
// devices or opening an ADB connection. The fake executable is never run.
internal static class AdbSelectionProbe
{
    private static void Check(bool ok, string label)
    {
        if (!ok) throw new InvalidOperationException("FAILED " + label);
        Console.WriteLine("PASS " + label);
    }

    public static void Run()
    {
        var temp = Directory.CreateTempSubdirectory("uma-adb-selection-");
        var previousPath = Environment.GetEnvironmentVariable("PATH");
        try
        {
            var adbPath = Path.Combine(temp.FullName, OperatingSystem.IsWindows() ? "adb.exe" : "adb");
            File.WriteAllBytes(adbPath, []);
            Environment.SetEnvironmentVariable("PATH", temp.FullName);
            var selected = MaaUmaSharedConnection.FromValues("adb", "emulator-5554");
            Check(selected.AdbPath == adbPath && selected.Endpoint == "127.0.0.1:5555", "bare ADB on PATH and console alias");
            Check(MaaUmaSharedConnection.FromValues(adbPath, "127.0.0.1:5555") == selected,
                "same TCP alias without reconnecting");
            Check(MaaUmaSharedConnection.FromValues(adbPath, "127.0.0.1:16416").Endpoint == "127.0.0.1:16416",
                "MuMu TCP port preserved");
            foreach (var (path, serial) in new[] { (Path.Combine(temp.FullName,"missing","adb.exe"), "emulator-5554"),
                        (adbPath, ""), (adbPath, "emulator-5555") })
            {
                bool rejected = false;
                try { MaaUmaSharedConnection.FromValues(path, serial); }
                catch (InvalidOperationException) { rejected = true; }
                Check(rejected, "do not guess missing path or serial: " + serial);
            }

            // Reflection keeps this probe compatible with the prebuilt-GUI
            // option which does not directly reference MaaFramework.Binding.
            var queue = typeof(MaaUmaSharedConnection).Assembly.GetType("MFAAvalonia.ViewModels.Pages.TaskQueueViewModel",true)!;
            var config = new AdbDeviceCoreConfig();
            var info = typeof(AdbDeviceCoreConfig).GetProperty("Info")!;
            var ctor = info.PropertyType.GetConstructors().Single(c => c.GetParameters().Length == 7);
            var args = ctor.GetParameters();
            object Device(string serial) => ctor.Invoke(["Sample", "adb", serial,
                Activator.CreateInstance(args[3].ParameterType), Activator.CreateInstance(args[4].ParameterType), "{}", Type.Missing]);
            Array Devices(params object[] devices)
            {
                var list = Array.CreateInstance(info.PropertyType, devices.Length);
                Array.Copy(devices, list, devices.Length);
                return list;
            }
            object? Call(string name, params object[] inputs) =>
                queue.GetMethod(name, BindingFlags.Static | BindingFlags.NonPublic)!.Invoke(null,inputs);
            int Single(params object[] devices) => (int)Call("SingleAdbTargetIndex",Devices(devices))!;
            object? Match(object target, params object[] devices) =>
                Call("FindBestFingerprintMatchedAdbDevice", Devices(devices), target);

            var console = Device("emulator-5554");
            var twin = Device("127.0.0.1:5555");
            var other = Device("emulator-5556");
            Check(Single(console,twin)==0 && Single(twin,console)==0,"two aliases represent one target");
            Check(Single(console,other)==-1 && Single()==-1, "multiple instances or empty discovery require selection");
            Check(ReferenceEquals(Match(console,other,twin,console),console), "prefer the selected serial over an alias");
            Check(ReferenceEquals(Match(console,other,twin),twin) && ReferenceEquals(Match(twin,other,console),console),
                "recover the selected device across serial representations");
            Check(Match(console,other)==null, "never replace an absent selected device with the first instance");
            Call("CommitAdbTarget", config, console);
            Check(config.AdbSerial=="emulator-5554" && ReferenceEquals(info.GetValue(config), console),
                "commit the raw controller serial synchronously");
            var bridge = new MaaUmaSharedConnectionBridge(temp.FullName, new NoDevice(),
                () => MaaUmaSharedConnection.FromValues(config.AdbPath,config.AdbSerial));
            Check(bridge.ReadContext().Endpoint==selected.Endpoint,"Pacer sees the selected endpoint before a connection probe");
            Call("CommitAdbTarget", config, other);
            Check(bridge.ReadContext().Endpoint=="127.0.0.1:5557","refresh picks up an explicit selection change");
        }
        finally
        {
            Environment.SetEnvironmentVariable("PATH", previousPath);
            temp.Delete(recursive:true);
        }
    }
}
