# MaaUma 桌面启动入口

`MaaUma.exe` 将启动参数原样传给同目录的 `MFAAvalonia.exe`，工作目录设为程序目录。启动器使用随包的 `dotnet/`，启动主程序后退出。单实例检测和更新重启均由主程序处理。

部署时请同时保留 `MaaUma.Entry.dll`、`MaaUma.Entry.deps.json`、`MaaUma.Entry.runtimeconfig.json`、`MFAAvalonia.exe`、`MFAAvalonia.dll`、`libs/` 与 `dotnet/`。只移动或改名某个可执行文件会导致依赖缺失，遇到这种情况请将完整包重新解压到新目录。

入口项目为 [MaaUma.Entry.csproj](MaaUma.Entry.csproj)。图标和第三方资源的使用范围见[资源说明](../../docs/RESOURCES.md)与[版权声明](../../NOTICE.md)。
