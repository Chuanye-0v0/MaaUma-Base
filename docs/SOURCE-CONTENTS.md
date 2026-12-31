# 源码范围

本仓库提供 MaaUma 社区客户端及配套的构建、离线验证工具。[来源说明](PROVENANCE.md)和 [SOURCE-ORIGIN.json](../SOURCE-ORIGIN.json) 记录来源与上游许可。当前文件清单见 [SOURCE-CONTENTS.json](../SOURCE-CONTENTS.json)。

| 部分 | 位置与用途 |
| --- | --- |
| 桌面界面 | `gui/MFAAvalonia/` 与其引用的界面项目 |
| 育成中心 | `pacer/backend/`，包括常规育成、历战种马、方案兼容和[凯旋门策略](LARC-OPEN.md) |
| 日常任务 | `backend/` 与 `agent/`，包括技能清单、收菜和社团任务 |
| 启动与检查 | `gui/MaaUma.Entry/`、`tools/` 和 `scripts/` |
| 更新分发 | `backend/desktop/` 和 [Mirror 酱完整包预检与联调](MIRRORCHYAN.md) |
| 运行输入 | `config/`、`resource/` 和 [外部资源清单](../resources/required-inputs.json) |
| 许可与署名 | [LICENSE](../LICENSE)、[NOTICE.md](../NOTICE.md)、[DISCLAIMER.md](../DISCLAIMER.md) 和 `licenses/` |

旧配置的字段会为迁移和查看历史记录保留。当前能启动的育成方案是常规育成和历战种马。UAF 支持常规育成、历战种马与连续育成。详见[剧本接入说明](CAREER_RUNTIME.md)。

请先运行 `python scripts/check_source.py` 检查文件和项目引用，再按[构建指南](BUILD.md)编译。运行功能还需按[资源说明](RESOURCES.md)准备相关输入。

核对干净的源码快照时，加上 `--verify-inventory` 可检查文件清单是否有遗漏、多余或重复项。请在加入本地资源之前执行这项检查。

本版随源码提供 W2 与 W2-Parent 的规则文件、UAF 训练参数和支援卡索引，校验值见 `pacer/backend/core/uaf_cn/assets.py`。界面包含七张奇宝状态图。其他游戏运行资源仍由完整包提供。
