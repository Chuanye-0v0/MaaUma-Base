using System.Reflection;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

// Pure release-boundary check. No files, application, agent, license or device.
internal static class PublicSelfTestProbe
{
    public static void Run()
    {
        var check = typeof(UmaPublicRuntime)
            .GetMethod("CheckPublicExtensions", BindingFlags.NonPublic | BindingFlags.Static)!
            .CreateDelegate<Action<IEnumerable<Type>, JObject?, JObject>>();
        var types = typeof(UmaPublicRuntime).Assembly.GetTypes();
        var suite = new JObject
        {
            ["schema_version"] = "maauma.suite.v1",
            ["base_product_id"] = "umaa-public",
            ["component_id"] = "pacer",
            ["component_product_id"] = "uma-cut"
        };
        var task = new JObject { ["task"] = new JArray(new JObject { ["entry"] = "UmaPlant" }) };
        check(types, suite, task);
        check(new[] { typeof(UmaPublicRuntime) }, null, task);
        Console.WriteLine("PASS registered public Pacer assembly and legacy subset");

        void Reject(string reason, IEnumerable<Type> inventory, JObject? metadata, JObject input)
        {
            try { check(inventory, metadata, input); }
            catch (Exception error) when (error.Message.Contains(reason, StringComparison.Ordinal))
            {
                Console.WriteLine("PASS rejected " + reason);
                return;
            }
            throw new InvalidOperationException("Unexpected acceptance: " + reason);
        }

        Reject("UmaUnregistered", types.Append(typeof(UmaUnregistered)), suite, task);
        Reject("UmaPacerView", types.Append(typeof(Impostor.UmaPacerView)), suite, task);
        Reject("未登记", types, null, task);
        foreach (var key in new[] { "schema_version", "base_product_id", "component_id", "component_product_id" })
        {
            var wrong = (JObject)suite.DeepClone();
            wrong[key] = "unregistered";
            Reject("未登记", types, wrong, task);
        }
        var batch = (JObject)task.DeepClone();
        ((JArray)batch["task"]!).Add(new JObject { ["entry"] = "UmaBatch" });
        Reject("多账号", types, suite, batch);
        Reject("task", types, suite, new JObject());
    }

    private sealed class UmaUnregistered { }
    private static class Impostor { public sealed class UmaPacerView { } }
}
