# 凯旋门策略

策略注册、参数、训练决策和示例位于 `pacer/backend/core/auto_trainer/larc_open/`。桌面端内嵌同一份 `catalog.json`。普通启动不需要令牌、激活码或额外启动器。原有版本选择保留，默认仍为 2.3。可在「育成配置 → 目标与策略」选择新增版本。

## 内容

- 19 个可见版本。兼容历史别名。别名对应的三速固定分支和自动分支分开处理。
- 6 份评分权重或公式、11 份育成模板、5 份筛选示例、10 份技能梯队。川崎与阪神示例针对特定赛场，请按自己的角色、因子、借卡和库存调整。
- 使用模板新建方案时，默认沿用游戏卡组。示例按单局设置，黄帽解锁选择稳妥路线，不自动使用体力药或萝卜，通知关闭。已有方案沿用原设置。
- 这里的模板适用于凯旋门。切换模板后，请核对马娘、支援卡、赛程、学技和资源设置。

## 离线检查

在源码根目录执行以下命令。第一组使用合成训练菜单，只验证选择和行为，不评估胜率。

```text
python -B -m pytest -q tests/test_larc_open.py tests/test_strategy_extension_spi.py tests/test_phase2_strategy_scoring.py
python -B scripts/check_source.py
dotnet run -c Release --project tests/community_gui_probe
```

在已准备技能数据库的隔离构建目录中，执行 `python -B scripts/check_larc_workflows.py <候选目录>/pacer/backend`，可检查 11 套模板的常规育成与历战种马设置、启动参数和资源预算。测试不连接模拟器。

请使用对应版本的程序包更新。源码压缩包不能直接覆盖安装目录。
