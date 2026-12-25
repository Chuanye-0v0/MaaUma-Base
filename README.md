# MaaUma

MaaUma 是面向《闪耀！优俊少女》国服的 Windows 桌面工具，支持日常任务、常规育成和历战种马。

**UAF 育成**　日活「开种」可选 UAF，使用游戏内自主训练。需要 W2 时请使用育成中心。

**社区版 v0.8.15**　[国内完整包](https://maauma-downloads-1508966578.cos.ap-guangzhou.myqcloud.com/public/0.8.15/maauma-community-0.8.15-windows-x64.zip) · [GitHub 完整包](https://github.com/Chuanye-0v0/MaaUma-Base/releases/download/v0.8.15/maauma-community-0.8.15-windows-x64.zip) · [更新说明](https://github.com/Chuanye-0v0/MaaUma-Base/releases/tag/v0.8.15) · [SHA-256 校验](https://github.com/Chuanye-0v0/MaaUma-Base/releases/download/v0.8.15/SHA256SUMS.txt)

## 安装与更新

GitHub 和国内下载继续免费提供。Mirror 酱下载加速为可选项（[前往 Mirror 酱项目页高速下载](https://mirrorchyan.com/zh/projects?rid=MaaUma-Base) · [接入说明](docs/MIRRORCHYAN.md)），CDK 可单次输入或加密保存至当前 Windows 账户。镜像未同步时会自动回退到免费渠道。

| 当前情况 | 操作 |
| --- | --- |
| 第一次使用，或版本早于 0.8.0 | 下载 Windows x64 完整包，解压到新的可写目录，双击 `打开MaaUma.cmd`。迁移前请保留旧目录。 |
| 已安装 0.8 系列社区版 | 停止任务，在「系统设置 → 更新与反馈」检查更新，再点「安装并重开」。可先检查目标版本和本次下载方式。 |
| 无法在线更新 | 请从上方下载相同版本的 Windows 完整包，解压到新目录后导入本地设置。 |

从旧目录迁移时，在「系统设置 → 更新与反馈」选择「从旧版导入本地设置…」，先预览再导入。升级后核对模拟器、当前方案和资源使用设置。请勿将源码包或增量包直接解压覆盖安装目录。

## 使用指南

- **日常任务**　按当前登录账号选择收菜、社团捐赠、竞技场、日常传奇和活动任务。
- **育成配置**　选择剧本与方案，设置马娘、卡组、继承、赛程和目标。凯旋门支持[内置策略与权重](docs/LARC-OPEN.md)。旧方案如暂时不可用，原数据会保留，可切换或新建方案。
- **学技与收尾**　先保存技能清单，再按日期选择档位、折扣、数量和 Pt 预算。终局学习单独设置。没有可用清单时跳过购买。
- **历战种马**　可与日活收菜共用因子方案。免费、体力和萝卜重抽分别设置，开局前请核对授权。详见[技能清单与因子方案](docs/pacer-skill-routes.md)。
- **UAF**　选好方案后点击「核对并启动 UAF」。常规育成使用 W2（`uaf.w2.regular`），历战种马使用 W2-Parent（`uaf.w2.parent`）。可指定五维目标、最高失败率、马娘和衣装，并按个人目标添加赛程。
  - 缺 TP 时可按需启用 TP 药或萝卜。两项默认关闭，开局补给上限按整轮累计，续跑不重置，独立于因子重抽。
  - 「育成条件」可设连续局数、人工交接和条件检查点。监控不达标或关键证据不足时保留本局，等待手动确认。只有结算返回主页才计入完成数。暂停时保留当前局，也可选择本局结束后不再开下一局。
  - 「学技与收尾」可按育成日期指定技能清单、最低折扣、数量和每次预算。人工交接优先，同一天不重复购买。终局清单单独设置。
  - 历战种马在「育成条件与因子」单独选择因子方案和每局允许的重抽来源。常规方案保留初次结果。重抽不会自动补给或购买通行证，未确认价格不执行重抽。

## 问题反馈

可使用面板的问题反馈功能，或在 [GitHub Issues](https://github.com/Chuanye-0v0/MaaUma-Base/issues) 提交版本号、复现步骤和相关日志。公开提交前请移除账号、访问令牌及其他个人信息。

## 开发与许可

源码面向 Windows x64，使用 Python 3.11 和 .NET 10 SDK。请先阅读[源码范围](docs/SOURCE-CONTENTS.md)、[构建指南](docs/BUILD.md)及[资源说明](docs/RESOURCES.md)。发行版的游戏素材、识别数据和运行环境需要单独准备。当前分支在已发布版本基础上持续维护，查阅指定版本时请使用对应的 Git 标签。

代码采用 [GNU GPL v3](LICENSE) 许可。MFAAvalonia 等上游组件及第三方资源的版权与许可说明见 [NOTICE.md](NOTICE.md) 和[第三方许可](docs/LICENSING.md)。
