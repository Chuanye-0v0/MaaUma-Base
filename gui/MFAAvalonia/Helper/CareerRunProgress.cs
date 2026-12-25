using System;
using System.IO;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

/// <summary>Read only the batch owner's journal, never a path supplied by an imported plan.</summary>
internal static class CareerRunProgress
{
    private static JObject? Batch(string root)
    {
        var file=Path.Combine(root,"series.json");
        if(!File.Exists(file))return null;
        var json=JObject.Parse(File.ReadAllText(file));
        if((string?)json["schema"]!="maauma.career.series.v1" || json["career_batch"] is not JObject batch)
            throw new InvalidDataException("本轮育成记录格式不正确。");
        return batch;
    }

    internal static (string Directory,int Index,int Total) Location(string root)
    {
        var batch=Batch(root);
        if(batch==null)return (root,1,1);
        int n=(int?)batch["started"]??0,total=(int?)batch["max_careers"]??0;
        if(n<1||n>total||total>1000)throw new InvalidDataException("本轮局数记录不一致。");
        return (n==1?root:Path.Combine(root,$"round-{n:0000}"),n,total);
    }

    internal static bool Pending(string root)
    {
        if(File.Exists(Path.Combine(root,"discarded.flag")))
            return false;
        if(Batch(root) is JObject batch)
            return (int?)batch["completed"]!=(int?)batch["max_careers"]
                && (batch["stopped_after"]==null || (int?)batch["stopped_after"]!=(int?)batch["completed"]);
        var file=Path.Combine(root,"state.json");
        return File.Exists(file)&&JObject.Parse(File.ReadAllText(file)).Value<bool>("done")!=true;
    }
}
