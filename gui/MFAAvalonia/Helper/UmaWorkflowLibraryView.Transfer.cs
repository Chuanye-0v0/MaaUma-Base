using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWorkflowLibraryView
{
    public async Task<string> ExportCurrentBuildToPathAsync(string filePath)
    {
        if(busy||!initialized||!v2BuiltinMode)
            throw new InvalidOperationException("当前状态暂不支持导出配置。");
        if(!CommitOrdinary())
            throw new InvalidOperationException("请先修正当前页面中的未保存输入后再导出。");
        CaptureEditor();
        var active=ActiveBuild()??throw new InvalidOperationException("未找到当前培养方案。");
        var envelope=PacerConfigTransfer.CreateExportEnvelope(active);
        var dir=Path.GetDirectoryName(filePath);
        if(!string.IsNullOrWhiteSpace(dir))Directory.CreateDirectory(dir);
        File.WriteAllText(filePath,envelope.ToString(Newtonsoft.Json.Formatting.Indented),Encoding.UTF8);
        var displayName=(string?)envelope["name"]??SelectedConfigurationLabel;
        var msg=$"已导出配置「{displayName}」（已自动清零体力药与萝卜消耗上限）。";
        status.Text=msg;
        ToastRequested?.Invoke(msg,false,"ok");
        return msg;
    }
    public async Task<string> ImportConfigFromPathAsync(string filePath)
    {
        if(busy||!initialized||!v2BuiltinMode)
            throw new InvalidOperationException("当前状态暂不支持导入配置。");
        if(string.IsNullOrWhiteSpace(filePath)||!File.Exists(filePath))
            throw new InvalidOperationException("找不到指定的配置文件。");
        if(!CommitOrdinary())
            throw new InvalidOperationException("请先修正当前页面中的未保存输入后再导入配置。");

        var isZip=string.Equals(Path.GetExtension(filePath),".zip",StringComparison.OrdinalIgnoreCase)||LooksLikeZip(filePath);
        if(isZip)
        {
            var outcome=PacerConfigTransfer.ImportZip(filePath,ResolvePacerRoot());
            if(outcome.InstalledPacks.Count>0)
            {
                StrategyPackCatalog.RegisterPackRoot(Path.Combine(ResolvePacerRoot(),"strategy_pack"),reloadIfAdded:false);
                StrategyPackCatalog.Reload();
                try { await request(new JObject{["action"]="reload_strategy_packs"}); }
                catch (Exception failure)
                {
                    LoggerHelper.Warning($"Could not reload strategy packs in the backend after importing a configuration: {failure.GetType().Name}");
                }
                RefreshPickers();
                LoadSelection();
                var packNames=string.Join("、",outcome.InstalledPacks.Select(p=>p.DisplayName));
                var presetTotal=outcome.InstalledPacks.Sum(p=>p.BuildPresetCount);
                var msg=presetTotal>0
                    ?$"已导入配置包「{packNames}」（含 {presetTotal} 套预设模板），可在下方选择并一键新建方案。"
                    :$"已导入配置包「{packNames}」，策略与配置目录已立即刷新。";
                status.Text=msg;
                ToastRequested?.Invoke(msg,false,"ok");
                return msg;
            }
            if(outcome.ImportedBuilds.Count>0)
                return await AppendImportedBuildsAsync(outcome.ImportedBuilds);
            throw new InvalidOperationException("压缩包内未找到有效的配置文件或配置包清单。");
        }

        var jsonText=File.ReadAllText(filePath,Encoding.UTF8);
        var builds=PacerConfigTransfer.ExtractBuildsFromJson(jsonText,Path.GetFileNameWithoutExtension(filePath));
        return await AppendImportedBuildsAsync(builds);
    }
    private static bool LooksLikeZip(string filePath)
    {
        try
        {
            using var fs=File.OpenRead(filePath);
            return fs.ReadByte()=='P'&&fs.ReadByte()=='K';
        }
        catch { return false; }
    }
    private async Task<string> AppendImportedBuildsAsync(IReadOnlyList<JObject> importedBuilds)
    {
        var candidate=(JObject)savedLibrary.DeepClone();
        var arr=candidate.RequireArr("builds");
        var existingNames=new HashSet<string>(
            Builds.Concat(arr.OfType<JObject>())
                .Select(b=>((string?)b["name"]??"").Trim())
                .Where(n=>n.Length>0),
            StringComparer.OrdinalIgnoreCase);

        var importedNames=new List<string>();
        string? lastCreatedId=null;
        foreach(var tpl in importedBuilds)
        {
            var stem=((string?)tpl["name"]??"导入的配置").Trim();
            if(stem.Length==0)stem="导入的配置";
            var name=stem;
            for(var idx=2;!existingNames.Add(name);idx++)name=stem+" "+idx;
            var created=UmaWorkflowLibraryModel.CreateBuildFromTemplate(tpl,name,null);
            lastCreatedId=(string)created["id"]!;
            arr.Add(created);
            importedNames.Add(name);
        }
        if(lastCreatedId==null)
            throw new InvalidOperationException("未导入任何有效配置。");

        candidate["selected_build_id"]=lastCreatedId;
        candidate["selected_mode_id"]=modeId;
        SetBusy(true);
        try {
            var saved=await PersistLibrary(candidate,"pre-config-import");
            savedLibrary=(JObject)saved.DeepClone();
            library=(JObject)saved.DeepClone();
            buildId=lastCreatedId;
            LoadSelection();
            var msg=importedNames.Count==1
                ?$"已导入配置「{importedNames[0]}」并切换（原方案已自动备份并保留）。"
                :$"已批量导入 {importedNames.Count} 套配置（含「{importedNames[0]}」等），原方案已自动备份并保留。";
            status.Text=msg;
            ToastRequested?.Invoke(msg,false,"ok");
            return msg;
        } finally{SetBusy(false);}
    }
}
