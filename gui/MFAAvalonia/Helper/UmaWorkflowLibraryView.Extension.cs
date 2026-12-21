using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Layout;
using Avalonia.Platform.Storage;
using Newtonsoft.Json.Linq;

namespace MFAAvalonia.Helper;

public sealed partial class UmaWorkflowLibraryView
{
    internal Control BuildExtensionSettings()
    {
        if(!PersonalPanel) return new Border { IsVisible=false };
        var info=Note("正在读取本地扩展状态…");
        var export=new Button {Name="CareerRequest",Content="导出设备申请",IsEnabled=false};
        var install=new Button {Name="CareerImport",Content="导入签发包…",IsEnabled=false};
        var controls=new WrapPanel {Orientation=Orientation.Horizontal, Children={export,install}};
        export.Margin=new Thickness(0,0,10,0);
        var section=new StackPanel {Spacing=14,Margin=new Thickness(16),Children={
            new TextBlock {Text="本地育成扩展",FontSize=19},info,
            Note("导出本机的设备申请，取得签发包后在同一设备导入。"),controls
        }};
        async Task Run(Func<Task> task)
        {
            if(!controls.IsEnabled)return;
            controls.IsEnabled=false;
            try{await task();}
            catch(Exception e){info.Text=e.Message;}
            finally{controls.IsEnabled=true;}
        }
        section.Loaded+=async(_,_)=>await Run(async()=>{
            var s=await request(new JObject {["action"]="career_extension_status"});
            var enabled=(bool?)s["configured"]==true;
            install.IsEnabled=export.IsEnabled=enabled;
            info.Text=(bool?)s["available"]==true?$"已启用 · {s["version"]}":
                !enabled?"当前构建尚未配置签发公钥。":(string?)s["reason"]??"未安装扩展。";
        });
        export.Click+=async(_,_)=>await Run(async()=>{
            if(TopLevel.GetTopLevel(section) is not { } top)return;
            var file=await top.StorageProvider.SaveFilePickerAsync(new FilePickerSaveOptions {
                Title="导出设备公钥申请",DefaultExtension="json",SuggestedFileName="career-device.json"});
            if(file==null)return;
            var reply=await request(new JObject {["action"]="career_extension_request"});
            var data=new JObject();
            foreach(var key in new[]{"schema","device_id","public_key"})
                data[key]=(string?)reply[key]??throw new InvalidOperationException("设备公钥申请不完整。");
            await using var stream=await file.OpenWriteAsync();
            stream.SetLength(0);
            await stream.WriteAsync(Encoding.UTF8.GetBytes(data.ToString()));
            info.Text="设备公钥申请已导出。请将申请交给扩展维护者。";
        });
        install.Click+=async(_,_)=>await Run(async()=>{
            if(TopLevel.GetTopLevel(section) is not { } top)return;
            var result=await top.StorageProvider.OpenFilePickerAsync(new FilePickerOpenOptions {
                Title="选择本机签发包",AllowMultiple=false,
                FileTypeFilter=new[]{new FilePickerFileType("育成扩展") { Patterns=new[]{"*.maacareer"} }}});
            if(result.FirstOrDefault()?.TryGetLocalPath() is not string path)return;
            var s=await request(new JObject {["action"]="career_extension_install",["path"]=path});
            if((bool?)s["restart_required"]==true){info.Text="已更新扩展，请保存草稿并重开面板。";return;}
            if((bool?)s["available"]!=true)throw new InvalidOperationException((string?)s["reason"]??"扩展未启用。");
            advancedAvailable=true;
            RefreshPickers();
            SelectionChanged?.Invoke();
            info.Text=$"已启用 · {s["version"]}。可在凯旋门的用途列表选择高级流程。";
        });
        return section;
    }
}
