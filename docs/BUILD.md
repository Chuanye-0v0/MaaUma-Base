# 构建与组装

以下命令均从仓库根目录执行，不依赖原开发机的工作树、历史包目录或绝对路径。

## 工具

- Windows x64；本仓库当前面向该目标整理。
- Python 3.11。
- .NET 10 SDK。
- 构建时可访问项目声明的 NuGet 源，或已准备兼容的本地缓存。

`requirements.txt` 固定了普通 Python 运行环境的直接依赖版本。构建 GUI 不会因此自动取得游戏识别图、数据库或运行模型；这些文件另见[资源说明](RESOURCES.md)。

## 检查源码

```text
python scripts/build.py check
```

该入口检查源码布局和公开范围，不连接设备或执行游戏任务。

## 构建客户端

准备技能清单的 `catalog.json` 和其中图标编号对应的 PNG 文件，放在同一目录。构建时用 `--skill-assets` 指向这个目录。省略该参数时默认读取 `gui/MFAAvalonia/Assets/SkillLibrary`。请自行确认资源来源和使用授权，详见[资源说明](RESOURCES.md)。目标赛道数据由构建脚本从仓库中的赛道表复制。

```text
python scripts/build.py build --dotnet <dotnet可执行文件> --work .build --skill-assets <技能清单资源目录>
```

`--work` 必须指向尚不存在的新目录。构建工具把 `gui/`、`tools/` 源码复制到该目录，执行还原和发布，不把 `obj/` 从开发环境复制到源码中。成功后生成：

- `.build/build-result.json`：本次构建结果。
- `.build/publish/gui/`：普通桌面 GUI。
- `.build/publish/identity/`：Identity 辅助工具。
- `.build/publish/check/`：PublicCheck。

再次构建时请使用另一个新的工作目录；组装时则指定刚构建成功的同一 `--work`。源码仓本身不应保存生成的 `bin/`、`obj/` 或临时工作目录。

已有完整 NuGet 缓存时可显式使用离线还原：

```text
python scripts/build.py build --dotnet <dotnet可执行文件> --work .build-offline --offline --skill-assets <技能清单资源目录>
```

离线模式不会从网络补齐缺失依赖；缓存不完整时构建会失败。

Identity 是客户端本机身份与凭据保护辅助程序，不包含用户的账号、密码、密钥或个人信息。PublicCheck 是客户端离线检查工具，不替代真实设备验收。

## 组装运行目录

仅编译的 GUI 不含完整运行资源。若另行取得版本匹配、来源合适的完整普通运行环境，可组装到一个新目录：

```text
python scripts/build.py assemble --work .build --runtime-base <外部普通运行环境目录> --output <新的应用目录>
```

`--runtime-base` 需要与 `maauma-suite.json` 中的基础版本一致，且目录中不能含 `pacer/` 或个人运行记录。这个命令只组装基础运行环境。若要直接使用育成中心，请下载 [Windows 完整包](../README.md#安装与更新)。不要把现用安装目录、运行环境、个人配置或生成物提交到 Git。

## 后端环境

需要单独安装 Python 依赖时，可在自己的隔离环境中使用：

```text
python -m pip install -r requirements.txt
```

还需按 `resources/required-inputs.json` 准备相应运行输入。该清单只定义相对路径与接口位置，不分发数据本身，也不表示取得了这些输入的再分发许可。

不同 SDK 补丁、NuGet 版本解析或系统环境可能产生不同二进制。本仓库不承诺与历史发行 ZIP 字节重现；发布状态与真实设备验收应分别记录。
