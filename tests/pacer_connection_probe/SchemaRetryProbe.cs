using System.Reflection;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;

// The real view and refresh loop, with transport failures confined to a fake bridge.
internal sealed class SchemaRetryProbe : IUmaPacerBridge
{
    private const string Endpoint = "127.0.0.1:16416";
    private const BindingFlags Flags = BindingFlags.Instance | BindingFlags.NonPublic;
    private readonly Dictionary<string,int> calls = new();
    private readonly string scenario;

    private SchemaRetryProbe(string scenario) => this.scenario = scenario;

    public Task<JObject> Request(JObject request)
    {
        var action = (string)request["action"]!;
        var count = calls[action] = calls.GetValueOrDefault(action) + 1;
        if(action == "snapshot")
            return Task.FromResult(new JObject { ["mode"]=request["mode"], ["endpoint"]=request["endpoint"],
                ["control"]=new JObject { ["state"]="idle", ["tap_in_flight"]=false } });
        if(!action.EndsWith("_schema",StringComparison.Ordinal))
            throw new InvalidOperationException("Unexpected request "+action);
        if(scenario=="timeout" || (scenario=="transient" && count==1))
            return Task.FromException<JObject>(new TimeoutException("offline transport timeout"));
        if(scenario=="mixed" && action=="ai_schema" && count==1)
            return Task.FromResult(new JObject());
        return Task.FromResult(new JObject { ["available"]=scenario!="unavailable" });
    }

    internal static void Run()
    {
        foreach(var scenario in new[]{"transient","mixed","unavailable","timeout"})
        {
            var bridge = new SchemaRetryProbe(scenario);
            var view = new UmaPacerView(bridge,()=>new UmaPacerContext(Endpoint,false,false),
                                        standaloneCutProfiles:true,pacerCenter:true);
            FieldInfo Field(string name) => typeof(UmaPacerView).GetField(name,Flags)!;
            Field("listedEndpoint").SetValue(view,Endpoint);
            Field("listedMode").SetValue(view,typeof(UmaPacerView).GetProperty("Mode",Flags)!.GetValue(view));
            for(int i=0;i<5;i++) view.Refresh().GetAwaiter().GetResult();
            foreach(var (key,field) in new[]{("decision_preferences_schema","decisionPreferencesAvailable"),
                                             ("ai_schema","aiAvailable"),("continuation_schema","continuationAvailable")})
            {
                int expected = scenario is "timeout" or "transient" || (scenario=="mixed" && key=="ai_schema") ? 2 : 1;
                bool expectedAvailable = scenario is "transient" or "mixed";
                if(bridge.calls.GetValueOrDefault(key)!=expected ||
                   (bool)Field(field).GetValue(view)! != expectedAvailable || bridge.calls.GetValueOrDefault("snapshot")!=5)
                    throw new InvalidOperationException($"{scenario}: {key} count or availability mismatch");
            }
            Console.WriteLine("PASS independent schema refresh "+scenario);
        }
    }
}
