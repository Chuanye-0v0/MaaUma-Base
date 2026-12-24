# 育成运行框架

一局只有一个设备、一份冻结的方案和一个行动记录。新剧本提供画面识别、日历、策略和专属页面。控制器保留读屏与执行之间的界限，技能模块只负责学技，结算模块只负责收尾。

## 两个已经接入的剧本

| 能力 | 公共实现 | 凯旋门 | UAF |
| --- | --- | --- | --- |
| 页面分流 | `core/career_runtime/flow.py` 的 `PageRoute` | 使用既有 `PAGE_HANDLERS` | `PortraitCareer.run` 按读屏、开局、收尾、主界面、特有弹窗、事件、剧情顺序分流 |
| 回合与回执 | `first_result`、`run_attempts`、`save_consumption` | 保留远征、适应性、SS、成长和既有断点格式 | 按日期或比赛日核实下一手，写动作回执后更新状态 |
| 支援卡 | `career_runtime/support.py` 复用卡面识别、过滤、借卡与翻页 | 原有选卡流程通过公共工厂创建 | 先核对卡组，再交给同一工厂找指定好友卡 |
| 事件 | `career_runtime/choices.py` 与原有 `event_options` | 保留已验证的选项和策略规则 | 调用相同的选项检测，长效果页滚动拼接。另处理凉花和竞技剧情 |
| 训练 | 共用当前数值、两行收益识别和设备占用保护 | 凯旋门本地策略 | 竞技等级、头像、商量、F 分支推理归 UAF |
| 普通比赛 | 新竖屏适配器可用 `career_runtime/races.py` | 保留已有比赛执行器与原储存记录 | 接入标准选赛、结果和下一页，另处理五届大赛 |
| 终局学技 | `scripts/skill_learning_session.py` 与 D1 | 旧函数适配到共用会话 | 按当前方案传入清单及目标，交回后再收尾 |
| 因子与进化 | 新竖屏适配器可用 `career_runtime/finish.py` | 沿用原结算执行器 | 不指定、不重抽、保留初次结果。剧情进化由 UAF 决定 |

现有凯旋门入口和历史目录保留。UAF 适配源码在配套 UAF 工作树的 `pacer/backend/core/uaf_cn`。组合预览通过装配脚本复用本仓的公共模块。正式启动入口仍要按交付范围单独启用。

## 接入一个新剧本

1. 在新模块定义场景 ID、允许的模式、起止回合、训练日与比赛日解析。明确哪些界面能确认剧本和角色，哪些只表示加载或过场。
2. 新的国服竖屏入口可以继承 `PortraitCareer`，在构造时把本局方案、实测画面读数、策略快照、日志和指定控制器传给 `bind`。实现下表中的处理方法。已有独立执行器也可以直接复用下层组件。
3. 给开局接入本剧本的确认凭据。只有明确允许开局且普通开局费用、剧本、角色和卡组都核对通过才提交。重开程序先读原目录，未确认的提交留在原步骤处理。
4. 给决策器传入已确认的候选动作。识别失败的值保留未知，代理估算必须另记来源。禁止把模型编号直接解释为点击坐标。
5. 由调用方持有同一个设备锁，按游戏当前阶段调用终局学技。新剧本的进化、下一步返回位置和额外奖励由适配器处理。

| 入口 | 约定 |
| --- | --- |
| `scenario`、`run_label` | 运行身份与用户可见名称 |
| `setup_action`、`ready_to_spend` | 分开普通导航和最终开局确认 |
| `home_visible`、`home`、`race_day` | 确认当前日期，接收上一手结果，然后作本回合决定 |
| `route`、`handle_options`、`story` | 先处理专属弹窗及选择，再处理可跳过的剧情 |
| `mark_action`、`advance` | 前者保存待确认意图，后者只接受同局的下一回合。页面不变不能再点一次 |
| `before_settlement` | 在写回之前更新剧本专属状态，如已完成的友人外出次数 |
| `terminal`、`can_finish`、`evolve` | 验证终局、执行剧本进化并检查收尾结果 |

### 分流示例

```python
from core.career_runtime.flow import NEXT_HANDLER, REOBSERVE, PageRoute

def handle_event(ctx, page):
    if not ctx.is_event(page):
        return NEXT_HANDLER
    ctx.choose_visible_option(page)
    return REOBSERVE

def main_menu(ctx, page):
    if ctx.is_home(page):
        return page, "ready"
    return NEXT_HANDLER

route = PageRoute(
    observe=lambda ctx, index: ctx.read_screen(),
    handlers=(handle_event, main_menu),
    checkpoint=lambda ctx: ctx.check_pause(),
    limit=40,
    on_unknown=lambda ctx, page: (page, "manual_review"),
    on_limit=lambda ctx: (None, "route_limit"),
)
```

只有 `NEXT_HANDLER` 允许下个处理器继续看当前帧。`REOBSERVE` 立即丢弃旧帧。其他返回值原样交还上层，包括 `None` 和 `False`。不要把三种结果混用。一次预览、打开详情、相谈或返回主菜单都不能直接记作消耗回合。

### 学技与收尾

新入口调用 `scripts.skill_learning_session.run_listed_terminal`。传入独立的技能会话目录、真实剧本 ID、设备、回合、清单快照和目标。清单中的 `through` 按数组位置从 1 开始，排除项优先。空清单在开启子进程前返回跳过。连续购买由同一会话处理，每批次校验剩余点数、当前角色和回执。已有回执的会话先恢复，不能另建目录绕过未确认的购买。

共同的 D1 子进程保留原脚本名，便于旧配置继续调用。清单和阶段参数中的旧字段也由适配层翻译。旧凯旋门的中途学技和赛前特殊设置仍使用原来的触发器。当前公共入口负责终局，不能据此假定任意剧本已支持中途学技。

## 离线验收

从仓库根目录运行 `python -B -m pytest -q tests/test_common_career_runtime.py tests/test_pacer_terminal_list_only.py tests/test_terminal_resume_integrity.py tests/test_w8_larc_scripts_routes_compat.py`，解释器搜索路径需要包含 `pacer/backend`。

新剧本另测同一动作不重复执行、切换账号或剧本时拒绝错局、计时与日历、弹窗优先级、训练切栏过渡、结算中断和消费边界。识别覆盖率、策略收益、完整局实测分开报告。
