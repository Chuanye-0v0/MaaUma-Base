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

            var resolver = queue.Assembly.GetType("MFAAvalonia.Helper.MaaUmaAdbDiscovery",true)!;
            object? Discover(string name, params object?[] input) =>
                resolver.GetMethod(name, BindingFlags.Static | BindingFlags.NonPublic)!.Invoke(null, input);
            var root=Path.Combine(temp.FullName,"MuMuPlayer");
            var modern=Path.Combine(root,"nx_main","adb.exe");
            Check(Equals(Discover("MuMuRoot",Path.Combine(root,"nx_main","MuMuNxMain.exe")),root)
                && Equals(Discover("MuMuRoot",Path.Combine(root,"nx_device","12.0","shell","MuMuNxDevice.exe")),root)
                && Equals(Discover("MuMuRoot",Path.Combine(root,"shell","MuMuPlayer.exe")),root),
                "MuMu custom directory, nx_device and legacy layouts");
            Check(Equals(Discover("Resolve",null, $"\"{temp.FullName}\"",false), adbPath)
                && Discover("Resolve","adb","",false)==null, "quoted PATH and no guessed adb");
            const string port0="127.0.0.1:16384", port1="127.0.0.1:16416";
            const string json = """
                {"0":{"adb_host_ip":"127.0.0.1","adb_port":16384,"index":"0","is_android_started":true,"is_process_started":true},
                 "1":{"adb_host_ip":"127.0.0.1","adb_port":"16416","index":1,"is_android_started":true,"is_process_started":true},
                 "2":{"adb_host_ip":"127.0.0.1","adb_port":16448,"index":2,"is_android_started":false,"is_process_started":true},
                 "3":{"adb_host_ip":"192.0.2.2","adb_port":16500,"index":3,"is_android_started":true,"is_process_started":true},
                 "4":{"adb_host_ip":"127.0.0.1","adb_port":16532,"index":4,"is_android_started":true,"is_process_started":true}}
                """;
            var slots = (Dictionary<string,int>)Discover("ParseInstances", json,
                new HashSet<int>{16384,16416,16448,16500})!;
            Check(slots.Count==2 && slots[port0]==0 && slots[port1]==1,"only running loopback listeners");
            var found = ((System.Collections.IEnumerable)Discover("Merge", modern, null, slots,
                new string[]{port0,port0,port1})!).Cast<object>().ToArray();
            Check(found.Length==2 && Single(found)==-1, "ADB and MuMu deduplicated, multiple instances stay unselected");
            Check(ReferenceEquals(Match(Device(port1),found),found[1]),"restore exact second instance");
            Check(Match(found[0],found[1])==null,"a missing first instance cannot select the second");
            var same = ((System.Collections.IEnumerable)Discover("Merge", modern, found[0], slots,
                System.Array.Empty<string>())!).Cast<object>().ToArray();
            Check(ReferenceEquals(same[0],found[0]),"preserve saved device and capture options");

            const string flat = """
                {"index":"0","adb_host_ip":"127.0.0.1","adb_port":16384,"is_process_started":true,"is_android_started":true}
                """;
            Dictionary<string, int> Parse(string payload, params int[] ports) =>
                (Dictionary<string, int>)Discover("ParseInstances", payload, new HashSet<int>(ports))!;
            var only = Parse(flat, 16384);
            Check(only.Count == 1 && only[port0] == 0, "flat MuMu instance with no prior ADB connection");
            var single = ((System.Collections.IEnumerable)Discover("Merge", modern, null, only,
                Array.Empty<string>())!).Cast<object>().Single();
            using var configDoc = System.Text.Json.JsonDocument.Parse((string)info.PropertyType.GetProperty("Config")!
                .GetValue(single)!);
            var capture = configDoc.RootElement.GetProperty("extras").GetProperty("mumu");
            Check(Single(single) == 0 && capture.GetProperty("index").GetInt32() == 0
                && capture.GetProperty("path").GetString() == root.Replace('\\', '/')
                && capture.GetProperty("enable").GetBoolean(), "single instance retains native capture configuration");
            Check(Parse("[" + flat + "]", 16384).Count == 1 && Parse(flat, 16416).Count == 0
                && Parse(flat.Replace("true", "false"), 16384).Count == 0,
                "list form accepted, stopped or unbound single instance rejected");

            var nested = Path.Combine(root, "nx_device", "12.0", "shell", "adb.exe");
            string Manager(string dir) => Path.Combine(dir, "MuMuManager.exe");
            void AddManager(string dir)
            {
                Directory.CreateDirectory(dir);
                File.WriteAllBytes(Manager(dir), []);
            }
            string? FindManager() => (string?)Discover("FindMuMuManager", root, nested);
            Check(FindManager() == null, "no MuMuManager outside this installation");
            var legacyDir = Path.Combine(root, "shell");
            AddManager(legacyDir);
            Check(FindManager() == Manager(legacyDir), "nested ADB falls back to legacy manager");
            var mainDir = Path.Combine(root, "nx_main");
            AddManager(mainDir);
            Check(FindManager() == Manager(mainDir), "nested ADB prefers nx_main over legacy shell");
            var adbDir = Path.GetDirectoryName(nested)!;
            AddManager(adbDir);
            Check(FindManager() == Manager(adbDir), "manager next to configured ADB has priority");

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
