"""Original portrait controls, extracted without changing action policy."""
from .screen import bright_green, vivid


def race_home(p):
    return (p.has('^养成$',0,65) and p.has('比赛日|目标赛事|决赛',41,137) and
            p.has('赛事|比赛|出赛',1015,1174,360,715) and p.has('技能',979,1175,55,353)
            and not p.has('取消|确认|关闭|选项效果|参赛计划'))


def _view_result_point(p):
    """The lineup can reappear after the player retries an already ranked race."""
    point = p.point('查看结果|观看结果|直接显示结果', 1090)
    if (point and p.has('前往赛事|参赛优俊少女|前往比赛')
            and not p.has('取消|确认购买|使用闹钟|重赛确认|道具不足|是否重赛|回溯时间|重试比赛')):
        return point
    return None


def result_advance_point(p, race=None):
    """Free presentation only; never infer a placing or decide a retry here."""
    if p.has('取消|确认|确定|支付|消费|消耗|购买|充值|使用道具|闹钟|重新挑战|继续挑战|再挑战|重赛|重试|下一页|排名表|排名一览|查看结果|^参赛$|^出赛$'):
        return None
    playing = (race or {}).get('phase') in ('submitted', 'result')
    prompt = p.point('^点击(?:画面)?[!！]?$', 938, 1150, 200, 521)
    if prompt:
        # A story can mention races. A race title belongs in the header,
        # and dialogue controls take precedence over mentions in the body.
        if p.has('跳过|缩短版|记录', 1180):
            return None
        if (playing or p.has('第[0-9一二三四五六七八九十]+名|人气第')
                or p.has('初级|经典|高级|资深|URA|总决赛|锦标|杯|奖|赏|赛', 0, 310)):
            return prompt

    # The placement and its blinking caption are drawn independently. The
    # central badge can OCR as "1 | 第 | 名", "第 | 2名" or just "第 | 名".
    # Use the same medal detector as L'Arc, without turning a navigation
    # cue into a result receipt. Never use the color of an arbitrary page.
    if p.im is None:
        return None
    badge = ''.join(s for s,x,y in p.labels if 100 <= x <= 620 and 660 <= y <= 935)
    if not ('第' in badge or '名' in badge):
        return None
    from ..auto_trainer.race_route import RaceRoutePlanner
    return RaceRoutePlanner._pending_rank_overlay_point(p.im, badge)


def post_race_visible(p):
    """Recognize zero-cost post-race lineup, ranking, and table screens for safe takeover."""
    if p.has('取消|使用闹钟|重赛确认|道具不足|是否重赛|回溯时间|重试比赛'):
        return False
    if _view_result_point(p) or result_advance_point(p):
        return True
    if p.has('人气第|身位|差距') and (
        p.point('^下一页$', 1100, 1240, 366, 680) is not None
        or p.point('^下一页$', 1100, 1240, 300, 420) is not None
    ):
        return True
    if p.has('^排名表$|^排名一览$') and p.has('粉丝数|前往演出|获得道具'):
        return True
    return False


def training_visible(p):
    return (p.has('^训练$',0,59,0,160) and p.has('^返回$',1165,1279,0,179)
            and (p.has('失败率',880,1004) or p.has('决定|连携',1090,1190)))


def visible_uaf_home(p):
    """The header ribbon fades in after the UAF action grid."""
    if (not p.has('^训练$',955,1065,270,454) or not p.has('^技能$',955,1065,520,710)
            or not p.has('比赛|出赛|赛事',1080,1210,510,710)
            or p.has('取消|确定|关闭|大赛开始|可商量!|外出确认|选择训练|是否消耗')):
        return False
    return p.has('^养成$',0,54,0,140) or (
        p.has('^商量$',1080,1210,356,514)
        and p.has('^外出$|^医务室$|^保健室$',1080,1210,20,353)
        and p.has('^休息$|^休养$|^外出$',955,1065,0,240))
