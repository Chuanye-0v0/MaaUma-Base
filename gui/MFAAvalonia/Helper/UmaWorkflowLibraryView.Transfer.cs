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
        var msg=$"已导出配置「{displayName}」（不含本地种马指定，已清零体力药与萝卜消耗上限）。";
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
            if(outcome.ImportedBuilds.Count>0)
                return await AppendImportedBuildsAsync(outcome.ImportedBuilds);
            throw new InvalidOperationException("压缩包内未找到培养方案 JSON。");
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
        if(HasPolishUnsavedChanges&&!await ConfirmSelectionChangeAsync())throw new OperationCanceledException("已取消导入，保留原草稿。");
        var candidate=(JObject)savedLibrary.DeepClone();
        var arr=candidate.RequireArr("builds");
        var existingNames=new HashSet<string>(
            ScenarioBuilds.Concat(arr.OfType<JObject>().Where(b=>ScenarioOf(b)==ScenarioId))
                .Select(b=>PurposeOf(b)+"/"+((string?)b["name"]??"").Trim())
                .Where(n=>n.Length>0),
            StringComparer.OrdinalIgnoreCase);

        var importedNames=new List<string>();
        string? lastCreatedId=null;
        foreach(var tpl in importedBuilds)
        {
            if(ScenarioOf(tpl)!=ScenarioId)
                throw new InvalidOperationException("导入配置与所选剧本不同，请先切换剧本。未标注剧本的旧配置按凯旋门处理。");
            var purpose=UmaWorkflowLibraryModel.ImportedPurpose(tpl);
            if(!CanPickPurpose(purpose))throw new InvalidOperationException("当前无法导入此类方案，请选择其他方案。");
            var stem=((string?)tpl["name"]??"导入的配置").Trim();
            if(stem.Length==0)stem="导入的配置";
            var name=stem;
            for(var idx=2;!existingNames.Add(purpose+"/"+name);idx++)name=stem+" "+idx;
            if(ScenarioId=="uaf" && tpl.SelectToken("recipe.extra_options") is JObject advancedOptions)
                _=UafAdvancedSettings.Read(advancedOptions);
            var created=UmaWorkflowLibraryModel.CreateBuildFromTemplate(tpl,name,null);
            UmaWorkflowLibraryModel.SetPlanType(created,ScenarioId,purpose);
            lastCreatedId=(string)created["id"]!;
            arr.Add(created);
            importedNames.Add(name);
        }
        if(lastCreatedId==null)
            throw new InvalidOperationException("未导入任何有效配置。");

        candidate["selected_build_id"]=lastCreatedId;
        candidate["selected_mode_id"]=PurposeOf(arr.Last as JObject);
        SetBusy(true);
        try {
            var saved=await PersistLibrary(candidate,"pre-config-import");
            savedLibrary=(JObject)saved.DeepClone();
            library=(JObject)saved.DeepClone();
            profileId=buildId=lastCreatedId;needsPurpose=false;modeId=PurposeOf(Build(buildId));
            LoadSelection();
            var msg=importedNames.Count==1
                ?$"已导入配置「{importedNames[0]}」并切换（原方案已自动备份并保留）。"
                :$"已批量导入 {importedNames.Count} 套配置（含「{importedNames[0]}」等），原方案已自动备份并保留。";
            msg+="开局补给和因子重抽需重新授权，种马请重新选择本机因子方案。";
            status.Text=msg;
            ToastRequested?.Invoke(msg,false,"ok");
            return msg;
        } finally{SetBusy(false);}
    }
}
