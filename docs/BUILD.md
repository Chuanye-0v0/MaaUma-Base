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

## 社区版空目录组装与草稿发版

- **提取运行时底座与技能图标包**：使用 `scripts/extract_runtime_inputs.py` 生成哈希锁定的 `maauma-runtime-base-<origin>-r1.zip` 与 `maauma-skill-assets-v1.zip`，并更新 `release/runtime-inputs.json`。
- **空目录组装**：`python -IB scripts/build.py build --skill-assets <skill-assets.zip> --work .build/compile` 后执行 `python -IB scripts/build.py assemble-release --work .build/compile --runtime-base <runtime-base.zip> --output .build/assembled --zip-output ... --source-zip-output ...`。
- **增量补丁与离线门禁**：使用 `scripts/build_release_patches.py build-and-rehearse` 基于 `release/baselines.json` 生成近 12 版双通道增量包，并用上一版完整包实演升级、保留用户数据、回滚与窗口外全包回退。
- **小尺寸 PNG 审核准入**：受白名单目录约束的小型 `.png` 资产需在 `release/approved-png-assets.json` 登记来源、尺寸、字节数与 SHA-256；`gui/MFAAvalonia/Assets/SkillLibrary/` 图标库继续独立打包注入。

### 正式版下载入口

GitHub 正式版公开和 main 分支更新 release/baselines.json 时，readme_release.yml 都会检查最新正式版。两步顺序不限。只有完整包摘要与基线相符、校验文件已上传且国内包大小一致，才会更新 README 的 stable-downloads 区域。请保留两行注释，使用说明写在区域外。

如国内镜像尚未就绪，待文件可用后在 Actions 中重新运行「Sync release downloads in README」。同一版本链接未变时不会产生提交。下次发版前先同步 main，以带上自动生成的下载入口。
