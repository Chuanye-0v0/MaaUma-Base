# 育成框架与剧本接入

## 调用路径

育成配置和运行总览都先调用 `UmaWorkflowLibraryView.StartSelectedAsync`。先提交控件输入并确认保存，再冻结技能清单和因子方案。内置剧本通过 `RegisterScenario` 注册启动处理器。凯旋门保留原来的工作流、暂停控制和旧局恢复入口，UAF 使用同一份方案，经 `CareerRunSettings` 将当前轮次的设置交给 `scripts/career_session.py`。旧的 UAF 命令入口转发到同一执行器。

连续局数通过 `core.career_batch.normalize` 校验，批次生命周期由 `core.career_runtime.series.drive_series` 推进。原工作流由 `scripts.career_batch_runtime._LarcSeries` 适配，竖屏剧本由 `PortraitSeries` 适配。两者共用批次创建、完成计数和下一局调度。各自验证原有结算回执，未确认的操作不计数。每一局的技能、重抽、监控记录独立。启动后的设置修改从下一轮生效。

## UAF 开局补给

在「育成配置」的「育成条件」或「育成条件与因子」中，连续育成局数下方可分别允许使用 TP 药和萝卜。两项默认关闭，初始上限分别为 3 瓶和 0 个。填 0 不消耗该资源。仅有现成 TP 不足时才会尝试补给。若只开萝卜，则不会先用药。两项同时开启时先用 30 TP 药，药品额度用完或确认没有库存后才可使用萝卜。额度不足或未看清价格、库存和结果时暂停。不会购买药品。

补给上限按整轮计算。例如连续育成 3 局、TP 药上限 2 瓶，前两局各使用 1 瓶后第三局不能再用药。继续原轮时保留用量与原预算，新开一轮才重新计算。因子重抽有独立开关和预算，开局补体权限不适用于因子重抽。

方案通过 `career_options.tp_refill` 传递两个开关和上限，老方案缺省关闭。`core/career_runtime/tp.py` 复用已有训练值回复识别，在提交前记录本局用量，收到一致的结果后标为已核对。每次开局最多补一次。回到最终确认后重新核实普通养成、当前角色和消费金额。未收到结果时不重试消费。回归用例见 `tests/test_career_tp_budget.py` 和 `tests/test_tp_refill_rows.py`。

## 新增剧本

1. 在剧本目录实现 `compile_request`、`preflight` 和 `build`，在 `scripts/career_session.py` 的内置表登记标识与数据目录。配置文件只传结构化数据。界面登记名称和启动处理器，使用公共局数、学技、因子和检查点控件。
2. 竖屏剧本继承 `PortraitCareer`，提供页面识别、当日时间、固定目标与分支、资源确认、训练和比赛选择等剧本规则。映射到统一的年、月、上半月或下半月。UAF 的场内比赛和普通日技能按钮位置不同，可参照 `core/uaf_cn/turn_hooks.py`。
3. 剧本确认首页或比赛日后先调用 `advance` 和 `visit_turn`。人工交接优先，检查点随后，最后才是指定日期学技。任何访问改变页面后都重新观察，避免用旧坐标推进。监控沿用条件组合和继承判定，未知值暂停，不虚构数值。新剧本只显示能提供可靠依据的条件。
4. `core/career_runtime/mid_skills.py` 使用 `skill_schedule` 的日期清单、`larc_support_skill_startup` 的预算规则及现有 D1 学技执行器。每次学技检查剩余 Pt、购买数量和当日回执。未确认的购买交还人工处理，不能重放。终局学技和进化另行处理。
5. 历战种马只有在开启自动收尾且明确设置本轮因子计划时才传入重抽授权。沿用 D1 的比较、来源、次数和扣费回执。只看已验证的零价或明确授权的价格。白因子需要跨页时先核对重叠行、滚动条和返回原页的内容。
6. 结算返回主页后写入完成回执。新局由批次管理建立并重新核对，禁止由剧本自行重入开局。若新剧本有新的屏幕布局或资源提示，应先补离线样本和拦截测试，再进行获准的实机验收。

## 回归入口

`tests/test_career_series_services.py` 验证批次恢复、计数、监控、日期预算和异常回执。其他测试见 `test_common_career_runtime.py`、`test_shared_factor_pacer.py`、`test_mid_skill_limits.py`、`test_shared_pacer_skills.py` 和 `test_uaf_w2_career.py`。涉及技能图鉴的测试需在含运行数据的隔离目录执行。真实实机操作和公开发布另行授权。
