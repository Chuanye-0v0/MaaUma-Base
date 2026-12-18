# 凯旋门策略

策略注册、参数、训练决策和示例位于 `pacer/backend/core/auto_trainer/larc_open/`。桌面端内嵌同一份 `catalog.json`。普通启动不需要令牌、激活码或额外启动器。原有版本选择保留，默认仍为 2.3。可在「育成配置 → 目标与策略」选择新增版本。

## 内容

- 19 个可见版本。兼容历史别名。别名对应的三速固定分支和自动分支分开处理。
- 6 份评分权重或公式、11 份育成模板、5 份筛选示例、10 份技能梯队。川崎与阪神示例针对特定赛场，请按自己的角色、因子、借卡和库存调整。
- 使用模板新建方案时，默认沿用游戏卡组。示例按单局设置，不自动使用体力药或萝卜，通知关闭。已有用户方案不自动套用这些默认值。
- 其他剧本、账号数据、批量运营工具、服务密钥和内部加载器均不在凯旋门策略目录内。

## 离线检查

在源码根目录执行以下命令。第一组使用合成训练菜单，只验证选择和行为，不评估胜率。

```text
python -B -m pytest -q tests/test_larc_open.py tests/test_strategy_extension_spi.py tests/test_phase2_strategy_scoring.py
python -B scripts/check_source.py
dotnet run -c Release --project tests/community_gui_probe
```

使用带有技能数据库的候选运行目录，执行 `python -B scripts/check_larc_workflows.py <候选目录>/pacer/backend`，可将 11 套模板逐一编译到五种模式，检查启动参数与预算。测试不会连接模拟器。发行时需要同步放入四个内置文件并重新编译 GUI。源码不含运行时数据、模型或立绘。

请使用对应版本的程序包更新。源码压缩包不能直接覆盖安装目录。
