using System;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Platform.Storage;
using Avalonia.Styling;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

using UmaCutPanel;

namespace MFAAvalonia.Helper;

public sealed partial class UmaParentLibraryView
{
    private static string DeviceLabel(JObject? value)=>value==null?"请选择本次扫描设备":
        Value(value,"name","本机模拟器")+" · "+Value(value,"endpoint","端口未配置")+((bool?)value["busy"]==true?"（任务运行中）":"");
    private void UpdateSelectedTarget()
    {
        var selected=devices.SelectedItem as JObject;
        selectedTarget.Text=selected==null?"请选择本次扫描设备；没有看到目标时点“刷新设备”。":"本次选择："+DeviceLabel(selected);
        targetPath.Text=selected==null?"尚未选择设备":"ADB："+Value(selected,"adb_path","未配置")+"\n来源："+Value(selected,"source","面板设备列表");
    }
    public async Task RefreshDevices(bool discover=false)
    {
        if(!explicitDeviceSelection||loadingDevices||scanRunning)return;
        var generation=accountGeneration;
        var prior=Value(devices.SelectedItem as JObject,"id","");loadingDevices=true;Lock(busy);
        try{
            var response=await request(new JObject{["action"]="parent_library_devices",["refresh"]=discover});
            if(generation!=accountGeneration)return;
            var choices=(response["devices"] as JArray??new()).OfType<JObject>().ToArray();
            devices.ItemsSource=choices;
            var selectedId=prior.Length>0?prior:Value(response,"selected_id","");
            devices.SelectedItem=choices.FirstOrDefault(x=>Value(x,"id","")==selectedId&&selectedId.Length>0);
            devicesLoaded=true;UpdateSelectedTarget();
            if(choices.Length==0)selectedTarget.Text="未找到已配置的模拟器，请先配置设备或点“刷新设备”。";
        }catch(InvalidOperationException error){if(generation==accountGeneration)selectedTarget.Text=error.Message;}
        catch(Exception){if(generation==accountGeneration)selectedTarget.Text="设备列表暂未读取成功，请刷新设备后再试。";}
        finally{if(generation==accountGeneration){loadingDevices=false;Lock(busy);}}
    }

    private void ShowScan(JObject response)
    {
        var raw=response["scan_status"];
        scanPill.IsVisible = raw?.Type is JTokenType.Object or JTokenType.String;
        if(raw is JObject job){
            var wasRunning=scanRunning;
            scanAvailable=(bool?)job["available"]==true;scanRunning=(bool?)job["running"]==true;
            scanId=Value(job,"scan_id","");
            var endpoint=Value(job,"endpoint","");
            actualTarget.IsVisible=endpoint.Length>0;
            actualTarget.Text=(scanRunning?"本次扫描实际目标：":"最近扫描目标：")+endpoint;
            var progress = job["scanned"]?.Type == JTokenType.Integer
                ? $" · {job["scanned"]}" + (job["total"]?.Type == JTokenType.Integer ? $" / {job["total"]}" : "") + " 匹" : "";
            var state = Value(job, "state", "");
            scan.Text = scanRunning ? "扫描中" + progress : state switch
            {
                "idle" => "待扫描", "stopped" => "已停止" + progress, "error" => "扫描中断" + progress,
                "completed" => "扫描结束" + progress, _ => Value(job, "message", "扫描状态待确认")
            };
            scanMessage.Text = Value(job, "message", "扫描状态待确认") + ((bool?)job["complete"] == true ? " · 已完成当前库" : "");
            if (scanRunning && !wasRunning) scannerPanel.IsExpanded = true;
            Lock(busy);return;
        }
        scanAvailable=scanRunning=false;scanId=null;
        actualTarget.IsVisible=false;
        scan.Text = (string?)raw switch
        {
            "awaiting_calibration" => "扫描待校准", "ready" => "扫描已就绪",
            "scanning" => "正在采集", _ => "扫描状态待确认"
        };
        scanMessage.Text = scan.Text;
        Lock(busy);
    }

    public async Task ImportDocument(JObject library)
    {
        if(busy||scanRunning||!revision.HasValue||libraryAccountId==null)return;
        var generation=accountGeneration;
        Lock(true);
        try {
            var result=await RequestBound(new JObject{["action"]="parent_library_import",["library"]=library.DeepClone(),["expected_revision"]=revision},generation);
            if(generation!=accountGeneration)return;
            revision=(int?)result.Obj("library").Val("revision")??revision;
        }
        catch(Exception error){if(generation==accountGeneration)status.Text=MutationFailure(error);return;}
        finally{if(generation==accountGeneration)Lock(false);}
        await Refresh();
        if(generation==accountGeneration)status.Text="共享库已替换为导入文件中的记录。";
    }
    public async Task<JObject> ExportDocument(bool planningSnapshot=false)
    {
        var response=await RequestBound(planningSnapshot?FilterRequest("parent_library_planner_snapshot"):new JObject{["action"]="parent_library_export"},accountGeneration);
        return (JObject)(response[planningSnapshot?"snapshot":"library"] as JObject??throw new InvalidOperationException("导出内容未读完整")).DeepClone();
    }
    private async Task ImportFile()
    {
        if(busy||TopLevel.GetTopLevel(this) is not TopLevel owner)return;
        var generation=accountGeneration;var account=libraryAccountId;var version=revision;
        try {
            var files=await owner.StorageProvider.OpenFilePickerAsync(new FilePickerOpenOptions{Title="导入并替换共享种马库（建议先导出备份）",AllowMultiple=false,
                FileTypeFilter=new[]{new FilePickerFileType("种马库 JSON"){Patterns=new[]{"*.json"}}}});
            if(files.Count==0)return;
            await using var stream=await files[0].OpenReadAsync();
            if(stream.CanSeek&&stream.Length>16*1024*1024)throw new InvalidDataException();
            using var reader=new StreamReader(stream);var document=JObject.Parse(await reader.ReadToEndAsync());
            if(generation!=accountGeneration||account!=libraryAccountId||version!=revision)return;
            await ImportDocument(document);
        }catch(Exception){if(generation==accountGeneration)status.Text="文件未导入，请选择有效的种马库 JSON。";}
    }
    private async Task ExportFile(bool planningSnapshot)
    {
        if(busy||TopLevel.GetTopLevel(this) is not TopLevel owner)return;
        var generation=accountGeneration;var account=libraryAccountId;
        var locked=false;
        try {
            var file=await owner.StorageProvider.SaveFilePickerAsync(new FilePickerSaveOptions{Title=planningSnapshot?"导出规划快照":"导出本地种马库",
                SuggestedFileName=planningSnapshot?"MaaUma-种马规划快照.json":"MaaUma-种马库.json",DefaultExtension="json",
                FileTypeChoices=new[]{new FilePickerFileType("JSON"){Patterns=new[]{"*.json"}}}});
            if(file==null||generation!=accountGeneration||account!=libraryAccountId||busy)return;
            Lock(true);locked=true;
            var document=await ExportDocument(planningSnapshot);
            if(generation!=accountGeneration)return;
            await using var stream=await file.OpenWriteAsync();
            if(generation!=accountGeneration)return;
            stream.SetLength(0);await using var writer=new StreamWriter(stream);
            await writer.WriteAsync(document.ToString(Formatting.Indented));
            if(generation==accountGeneration)status.Text=planningSnapshot?"规划快照已导出。":"本地种马库已导出。";
        }catch(Exception){if(generation==accountGeneration)status.Text="导出未完成，请重试。";}
        finally{if(locked&&generation==accountGeneration)Lock(false);}
    }

    private async Task ConfirmScan()
    {
        if(!scanAvailable||scanRunning||busy||TopLevel.GetTopLevel(this) is not Window owner)return;
        var generation=accountGeneration;var account=libraryAccountId;var version=revision;
        var confirmed=devices.SelectedItem as JObject;
        if(explicitDeviceSelection&&confirmed==null){status.Text="请先选择本次扫描设备。";return;}
        var confirmedId=explicitDeviceSelection?Value(confirmed,"id",""):null;
        var dialog=new Window{Title="开始只读扫描",Width=510,SizeToContent=SizeToContent.Height,CanResize=false,WindowStartupLocation=WindowStartupLocation.CenterOwner};
        PacerPolishTheme.Install(dialog);PacerPolishTheme.Bind(dialog,Window.BackgroundProperty,PacerPolishTheme.Bg);
        var body=new StackPanel{Margin=new Thickness(22),Spacing=14};
        if(explicitDeviceSelection)body.Children.Add(Text("本次固定扫描："+DeviceLabel(confirmed)+"\nADB："+Value(confirmed,"adb_path","未配置"),14));
        body.Children.Add(Text(explicitDeviceSelection?"请先把以上设备停在名人堂列表，关闭筛选，并回到列表顶部。":"请先把当前选中的设备停在名人堂列表，关闭筛选，并回到列表顶部。",16));
        body.Children.Add(Text("本次只打开详情、翻页和返回读取因子；不会切换账号、消费资源或修改育成。停止时保留已经扫描的成品。",13));
        var buttons=new StackPanel{Orientation=Orientation.Horizontal,Spacing=8};var yes=new Button{Content="已准备好，开始扫描"};var cancel=new Button{Content="取消"};PacerPolishTheme.Primary(yes);PacerPolishTheme.Secondary(cancel);
        yes.Click+=(_,_)=>dialog.Close(true);cancel.Click+=(_,_)=>dialog.Close(false);buttons.Children.Add(yes);buttons.Children.Add(cancel);body.Children.Add(buttons);dialog.Content=body;
        if(await dialog.ShowDialog<bool>(owner)&&generation==accountGeneration&&account==libraryAccountId&&version==revision)await BeginScan(confirmedId);
    }
    public async Task BeginScan(string? confirmedDeviceId=null)
    {
        if(busy||scanPolling||loadingDevices||scanRunning||!scanAvailable||!revision.HasValue)return;
        var generation=accountGeneration;
        var command=new JObject{["action"]="parent_library_scan_start",["expected_revision"]=revision};
        if(explicitDeviceSelection){
            var id=confirmedDeviceId??Value(devices.SelectedItem as JObject,"id","");
            if(string.IsNullOrEmpty(id)){status.Text="请先选择本次扫描设备。";return;}
            command["device_id"]=id;
        }
        if(!string.IsNullOrWhiteSpace(scanLimit.Text)){
            if(!int.TryParse(scanLimit.Text,out var limit)||limit is <1 or >2000){status.Text="扫描上限请填写 1～2000，或留空扫描全库。";return;}
            command["limit"]=limit;
        }
        Lock(true);
        try{var result=await RequestBound(command,generation);if(generation!=accountGeneration)return;ShowScan(result);status.Text="已请求只读扫描，进度以上方后台状态为准。";}
        catch(InvalidOperationException error){if(generation==accountGeneration)status.Text="扫描未开始："+error.Message;}
        catch(Exception){if(generation==accountGeneration)status.Text="扫描尚未开始，请核对选中的设备和名人堂列表后重试。";}
        finally{if(generation==accountGeneration)Lock(false);}
    }
    public async Task RefreshScan()
    {
        if(scanPolling||busy||libraryAccountId==null)return;
        var generation=accountGeneration;
        scanPolling=true;Lock(busy);var wasRunning=scanRunning;
        try{
            var result=await RequestBound(new JObject{["action"]="parent_library_scan_status",["scan_id"]=scanId},generation);
            if(generation!=accountGeneration)return;
            ShowScan(result);
        }
        catch(Exception){if(generation==accountGeneration){scanPill.IsVisible=true;scan.Text="进度待读取";scanMessage.Text="扫描进度暂未读到，可点击刷新重试。";}}
        finally{if(generation==accountGeneration){scanPolling=false;Lock(busy);}}
        if(generation==accountGeneration&&wasRunning&&!scanRunning)await Refresh();
    }
    public async Task StopScan()
    {
        if(busy||scanPolling||!scanRunning||string.IsNullOrEmpty(scanId))return;Lock(true);
        var generation=accountGeneration;
        try{
            var result=await RequestBound(new JObject{["action"]="parent_library_scan_stop",["scan_id"]=scanId},generation);
            if(generation!=accountGeneration)return;
            ShowScan(result);status.Text="已请求停止扫描，已读取的记录会保留。";
        }
        catch(Exception){if(generation==accountGeneration)status.Text="停止请求未确认，请刷新进度核对；不会停止其他扫描。";}
        finally{if(generation==accountGeneration)Lock(false);}
        if(generation==accountGeneration&&!scanRunning)await Refresh();
    }
}
