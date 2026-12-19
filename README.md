# MaaUma

面向赛马娘（国服）的桌面自动化工具，整合**日常任务管理**与 **Pacer 育成中心**，开箱即用。

[下载 Windows x64 完整包](https://github.com/Chuanye-0v0/MaaUma-Base/releases/download/v0.8.7/maauma-community-0.8.7-windows-x64.zip) · [国内镜像下载](https://maauma-downloads-1508966578.cos.ap-guangzhou.myqcloud.com/public/0.8.7/maauma-community-0.8.7-windows-x64.zip) · [v0.8.7 更新说明](https://github.com/Chuanye-0v0/MaaUma-Base/releases/tag/v0.8.7) · [问题反馈](https://github.com/Chuanye-0v0/MaaUma-Base/issues)

---

## 核心功能

- **日常自动化**：覆盖当前登录账号的日常收菜、活动领奖／转盘、竞技场、社团捐赠、日常传奇与限时传奇赛事。
- **Pacer 育成中心**：默认使用凯旋门 2.3，源码另含 [19 个可选策略版本](docs/LARC-OPEN.md)，支持自动育成、刷切、断线续养、开局筛选与成品连养。
- **高度可定制**：支持可视化策略权重调整、技能学习偏好、进化分支选择，以及本地 JSON 方案的导入与分享。
- **种马与因子辅助**：支持选择成品种马、查看两代因子与预估开局适性。
- **持续演进**：UAF 自动育成与大师杯完整流程正在开发中，将在后续版本陆续支持。

---

## 快速上手

1. 前往 [Releases](https://github.com/Chuanye-0v0/MaaUma-Base/releases/tag/v0.8.7) 下载最新 `windows-x64.zip` 完整包，解压至独立的英文或中文可写目录。
2. 双击目录内的 `打开MaaUma.cmd` 启动主界面，选择并连接你的模拟器。
3. 核对当前登录的游戏账号、模拟器设备及任务选项，按需勾选启动。
4. **从旧版迁移**：在「**系统设置 → 更新与反馈**」中点击「**从旧版导入本地设置…**」，选择原安装目录，预览确认后即可迁移常用配置（迁移后请重新核对体力补给与刷切上限设置）。

旧社区版如遇到“查询增量更新失败”，可下载 [0.8.7 国内更新工具](https://maauma-downloads-1508966578.cos.ap-guangzhou.myqcloud.com/public/0.8.7/MaaUma-CN-Update-0.8.7.zip)。退出面板和任务后，将工具包内的 CMD 和文件夹一起解压到含有 MFAAvalonia.exe 的目录，双击 MaaUma-Update-0.8.7.cmd。该工具适用于官方 0.8.0 至 0.8.6 社区版。

> 本软件完全开源免费；自动化运行仍遵循游戏内正常联网与资源消耗规则，开始任务前请核对好对应配置。

---

## 问题反馈

如遇到识别异常或流程问题，可通过界面内反馈工具保留本地诊断记录，或直接前往 [Issues](https://github.com/Chuanye-0v0/MaaUma-Base/issues) 提交复现步骤与日志（提交前请注意移除账号等个人隐私信息）。

---

## 源码构建与许可

- **开发环境**：Windows x64、Python 3.11、.NET 10 SDK；可运行 `scripts/check_source.py` 校验源码目录结构。预编译运行环境与游戏识别资源随发行完整包提供，不包含在源码仓库内。
- **开源协议**：本仓库代码基于 **GNU GPL v3** 协议开源，保留 MFAAvalonia 等上游版权及第三方独立许可，详见 [LICENSE](LICENSE) 与 [NOTICE.md](NOTICE.md)。
- **资源边界**：游戏识别图、头像、技能／因子数据库、OCR 模型及预编译运行环境不随 Git 源码分发，也不因源码的 GPL 声明获得额外授权。使用发行整包时请保留包内许可说明。

延伸文档：
- [运行资源与许可边界](docs/RESOURCES.md)
- [许可证与第三方说明](docs/LICENSING.md)
- [来源与修改记录](docs/PROVENANCE.md)
- [源码交付范围](docs/SOURCE-CONTENTS.md)
