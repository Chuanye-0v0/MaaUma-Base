using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Threading;
using System.Threading.Tasks;
using MFAAvalonia.Helper;
using Newtonsoft.Json.Linq;
namespace UmaCutPanel;

internal sealed record CutPackageProfile(string Channel,bool ContinuationAssessment,bool DecisionPreferences=false,bool PacerCenter=false)
{
    public static CutPackageProfile Read(string root)
    {
        try {
            var data=JObject.Parse(File.ReadAllText(Path.Combine(root,"product-package-manifest.json")));
            var channel=(string?)data["release_channel"];
            channel=channel is "stable" or "preview" ? channel : (string?)data["distribution"]=="private-preview" ? "preview" : "stable";
            var enabled=data.Obj("features").Bool("continuation_assessment") ?? (string?)data["version"]=="10.20.0-preview.11";
            return new(channel,channel=="preview" && enabled,
                channel=="preview" && data.Obj("features").Bool("decision_preferences")==true,
                (string?)data["product_id"]=="uma-cut" && channel=="preview" && data.Obj("features").Bool("pacer_center")==true);
        } catch {return new("stable",false);}
    }
}
