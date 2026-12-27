"""Common CN race calendar controls. No optional race is selected without an ID."""
import re

from .screen import Hold, vivid, norm, bright_green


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


def manual_retry_prompt(p, race):
    """The player opened a clock dialog after Next, or before takeover."""
    if ((not race or race.get('phase') == 'ranked')
            and p.has('^重新挑战$|^继续挑战$', 230, 410, 180, 540)
            and p.has('^取消$', 700, 1030, 38, 368)):
        from ..auto_trainer.race_clock_retry import retry_prompt_visible
        return retry_prompt_visible(''.join(label for label, _, _ in p.labels))
    return False


def race_transition_wait(p, race):
    # In the medal flash the standings and course are readable before the
    # footer is painted. Do not spend the unknown-page allowance on it.
    if (p.has('人气第', 625, 785, 500)
            and p.has('人气第|身位|差距', 790, 1100, 500)
            and p.has('草地|泥地|[0-9]{3,4}米', 490, 610)
            and not p.has('下一页|重新挑战|点击|查看结果|取消|继续|关闭|确认|参赛!', 0, 1280)):
        return '等待比赛排名动画结束，请在结果页继续'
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


def _race_title(s):
    # Logos omit punctuation around a season. Keep the season itself:
    # spring and autumn occupy different races and must never match.
    return (norm(s).replace('皐','皋').replace('臯','皋').replace('赏','奖')
            .replace('锦标塞','锦标赛').replace('(','').replace(')',''))


def target_visible(p,target,lo=230,hi=677):
    # Tall race names wrap around the centre line of the race plaque.
    center = 510 if hi<=493 else 360
    return title_cluster(p,target,lo,hi,center) is not None


def title_cluster(p,target,lo,hi,center):
    title=_race_title(target)
    lines=sorted((y,x,_race_title(s)) for s,x,y in p.labels if lo<=y<hi and abs(x-center)<100)
    for y,x,start in lines:
        if start==title:
            return x,y
        if len(start)<1 or not title.startswith(start):
            continue
        word=start
        for yy,xx,s in lines:
            if yy<=y or yy-y>110 or abs(xx-x)>38:
                continue
            word+=s
            if word==title:
                return x,(y+yy)//2
    return None


def fan_warning_button(p):
    """Use the L'Arc warning vocabulary and the current free navigation button."""
    if not p.has('目标粉丝数不足|粉丝数未达到', 220, 500):
        return None
    from ..auto_trainer.race_route import RaceRoutePlanner
    evidence = {'screen_text': {'normalized_text': p.text.replace('|','')}}
    point = p.point('^前往赛事$', 740, 1080, 368, 680)
    if (point and p.has('^取消$', 740, 1080, 36, 360)
            and not p.has('支付|购买|消耗|充值|闹钟')
            and (RaceRoutePlanner._has_fan_goal_shortfall_warning_text(evidence)
                 or p.has('通过参赛获得粉丝|距离目标期限还剩|距离目标赛事剩余',350,855))
            and bright_green(p.im,*point)):
        return point
    return None


def _placement_requirement(text):
    """Game wording includes both '三级赛事赛事1次进入第3' and 'GⅢ中1次进入前3'."""
    match = re.search(
        r'(?:在)?(一级|二级|三级|GIII|GII|GI|G[123]|重赏)'
        r'((?:赛事|比赛|及以上|以上|及更高|中|里|内|级)*)'
        r'([1-9]\d?)次(?:进入|取得|获得)(?:第|前)([1-9]\d?)', text)
    if not match:
        return None
    term, qualifier, count, rank = match.groups()
    grade = {'一级': 'G1', '二级': 'G2', '三级': 'G3', '重赏': 'graded'}.get(term)
    return dict(grade=grade or _race_grade(term[1:]), count=int(count), rank=int(rank),
                higher='以上' in qualifier or '更高' in qualifier)


def placement_warning(p):
    """Return this dialog's free race-list entry and the actual remaining objective."""
    if not p.has('目标达成次数不足', 220, 495):
        return None
    point = p.point('^前往赛事$', 740, 1080, 368, 680)
    if (not point or not p.has('^取消$', 740, 1080, 36, 360)
            or p.has('支付|购买|消耗|充值|闹钟') or not bright_green(p.im, *point)):
        return None
    body = ''.join(s for s,x,y in p.labels if 485 <= y < point[1]-30)
    need = _placement_requirement(body)
    if need:
        return point, need
    return None


def placement_gap(p):
    """A generic race schedule or a completed quota is not a new race request."""
    banner = ''.join(s for s,x,y in p.labels if 135 <= x < 711 and 60 <= y < 141)
    if '已达成' in banner or '目标达成' in banner:
        return None
    missing = re.search(r'(?:达成条件剩余|还需|还差|剩余)([1-9]\d?)次',banner)
    goal = _placement_requirement(banner)
    if goal and missing:
        return dict(goal,count=int(missing[1]))
    return None


def matches_placement(card, need):
    grade = card.get('grade')
    if grade not in ('G1', 'G2', 'G3'):
        return False
    return (need['grade'] in ('graded', grade)
            or (need['higher'] and int(grade[1]) < int(need['grade'][1])))


def fan_gap(p, *, from_warning=False):
    """Only the goal banner contains the shortfall. The total below is earned fans."""
    banner = ''.join(s for s,x,y in p.labels if 135 <= x < 711 and 60 <= y < 141)
    if '已达成' in banner or '目标达成' in banner:
        return None
    if not from_warning and not re.search(r'获得[0-9,]+名?粉丝|粉丝(?:达到|数达到|数目标)',banner):
        return None
    matched = re.search(r'(?:达成|参赛)条件剩余([1-9][0-9,]*)人', banner)
    return int(matched[1].replace(',','')) if matched else None


def fan_list_visible(p):
    return (p.has('赛事一览|比赛一览|赛事列表|赛事选择',0,96)
            and p.has('^参赛$|^出赛$',1000,1134,220,500)
            and not p.has('参赛确认|出赛确认|^取消$|购买|支付|参赛计划确认'))


def fan_candidates(p, *, placement=False):
    """Read even Pre-OP races and split titles from the current list viewport."""
    from ..auto_trainer.larc_first_win import has_aptitude_stars
    from ..auto_trainer.race_route import RaceRoutePlanner
    rewards = [(y, RaceRoutePlanner._positive_rewards(label)[0]) for label,x,y in p.labels
               if 274 <= x < 514 and 729 <= y <= 1007 and re.fullmatch(r'\+[1-9][0-9,]*人',label)]
    if placement:
        # For placings, the course line can anchor a row even when the fan
        # reward did not OCR. It does not grant a predicted fan reward.
        for label,x,y in p.labels:
            if (247 <= x <= 620 and 682 <= y <= 950
                    and re.search(r'(?:草地|泥地)[0-9]{3,4}米',label)
                    and not any(abs(yy-y-57)<40 for yy,_ in rewards)):
                rewards.append((y+57,None))
    for y,reward in sorted(rewards,key=lambda item:item[0]):
        row = [(t,xx,yy) for t,xx,yy in p.labels if 684 <= yy < 1022 and y-96 <= yy <= y+43]
        if any(re.search('不足|不满足|未达到|不可参赛|无法参赛|未解锁',t) for t,_,_ in row):
            continue
        name = ''.join(t for yy,xx,t in sorted((yy,xx,t) for t,xx,yy in row
                       if 35 <= xx <= 243 and abs(yy-y+18) <= 54 and '推荐' not in t))
        course = ''.join(t for t,xx,yy in row if xx>=247 and y-82<=yy<=y-27)
        distance = re.search(r'(草地|泥地)([0-9]{3,4})米.*?(短距离|英里|中距离|长距离)',course)
        if not name or not distance:
            continue
        marks = ''.join(t for t,xx,yy in sorted(row,key=lambda v:v[2]) if xx>=545 and y-36<=yy<=y+37)
        both = (all('★'+item in marks for item in (distance[1],distance[3]))
                or has_aptitude_stars(p.im,y))
        grade = re.search(r'G(III|II|I|[123])(?![I0-9])',course)
        recommended = any('推荐' in t and xx>480 and yy<y-25 for t,xx,yy in row)
        yield dict(name=name, reward=reward, suitable=both, recommended=recommended,
                   grade=_race_grade(grade[1]) if grade else 'other',
                   open_grade=bool(re.search('OP|公开赛',course)),
                   surface=distance[1], meters=int(distance[2]), y=y-18)


def _race_grade(value):
    return {'I':'G1','II':'G2','III':'G3'}.get(value,'G'+value)


def fan_scroll_available(p):
    # Current list's grey thumb and the lighter track below it.
    if p.im is None or p.im.shape[:2] != (1280,720):
        return False
    strip = p.im[690:1010,698:703].mean(axis=(1,2))
    return bool(((strip>80)&(strip<170)).sum()>=14 and
                ((strip[-22:]>176)&(strip[-22:]<241)).sum()>=12)


class RaceControls:
    def _advance_display(self, purpose, point):
        # Let an already tapped presentation fade. Animation frames and
        # blinking labels do not represent new inputs. A different control
        # can run immediately. A missed input still has the usual retry cap.
        if getattr(self, 'prev', None) == purpose and getattr(self, '_display_reads', 0) < 3:
            self._display_reads = getattr(self, '_display_reads', 0) + 1
            self.log.wait(.25)
            return
        self._display_reads = 0
        self.tap(purpose, point)

    def confirmed_race_title(self,p,race):
        return target_visible(p,race['name'])

    def selected_race_visible(self, p, name):
        return target_visible(p, name, 210, 493)

    def find_race_in_list(self, p, name):
        return title_cluster(p, name, 687, 1016, 141)

    def open_race(self, p, turn, name=None):
        if self.state.get('pending') or self.state['turn'] != turn:
            raise Hold('上次操作结果未确认')
        point=p.point('^(赛事|比赛|出赛)$',1010,1203,356,710)
        if not point:
            raise Hold('没有识别到参赛入口')
        self.log.shot(p.im,f'raceday-{turn:02d}')
        self.save(race={'turn':turn,'name':name,'goal':name is None,'phase':'menu','scroll':0})
        self.log.event('race-start',turn=turn,name=name,message=f"第 {turn+1} 回合 · "+(name or '目标赛'))
        self.tap('open-race',point)
        self.log.wait(.35)

    def _clock_category(self):
        # Only scenario adapters with an identified race may use retry rules.
        return None

    def race_screen(self,p):
        race = self.state.get('race') or {}
        if (race.get('phase') in ('submitted', 'result')
                and ((getattr(self, 'plan', {}).get('race_retry') or {}).get('enabled')
                     or p.has('闹钟'))):
            from .retry import handle_retry
            kind = self._clock_category()
            if kind and handle_retry(self, p, kind):
                return True
        if (p.has('^演出确认$') and p.has('前往演出') and
                (skip:=p.point('^跳过$',746,1024,58,327))):
            self.tap('skip-performance',skip)
            return True
        if (p.has('目标达成|距离下一个目标|下个目标|下一个目标|目标[一览]|目标进度|目标达成数') and
                not p.has('取消|消费|消耗|使用道具|购买|重试') and
                (pos:=p.point('^继续$',1030,1245,207,517)) and bright_green(p.im,*pos)):
            self._advance_display('goal-continue', pos)
            return True
        r=self.state.get('race')
        has_retry_prompt = p.has('取消|使用闹钟|重赛确认|道具不足|是否重赛|回溯时间|重试比赛')
        if has_retry_prompt and p.has('再挑战|使用闹钟|重新挑战|道具不足|是否重赛|回溯时间|重试比赛'):
            raise Hold('比赛重试页面，请核对资源选项')
        if (not has_retry_prompt and p.has('人气第|身位|差距')
                and (r is None or r.get('phase') in ('submitted','result','ranked'))):
            if p.has('重新挑战',1060,1255,0,360):
                pos=p.point('^下一页$',1100,1240,366,680)
                if pos and bright_green(p.im,*pos):
                    if r is not None:
                        self.log.shot(p.im,f"rank-{r['turn']:02d}")
                        self.save(race={**r,'phase':'ranked'})
                    self._advance_display('rank-next', pos)
                    return True
                return False
            pos=p.point('^下一页$',1100,1240,300,420)
            if pos and bright_green(p.im,*pos) and bright_green(p.im,360,pos[1]):
                if r is not None:
                    self.log.shot(p.im,f"rank-{r['turn']:02d}")
                    self.save(race={**r,'phase':'ranked'})
                self._advance_display('rank-next', pos)
                return True
        if p.has('^排名表$|^排名一览$') and p.has('粉丝数|前往演出|获得道具'):
            if p.has('重赛|再战|闹钟|重新挑战'):
                raise Hold('重赛需单独确认')
            next_x=360 if p.has('URA总决赛',400,610) and not p.has('前往演出') else 515
            if (p.has('前往演出|获得道具|粉丝数') and not p.has('取消|确认重来')
                    and vivid(p.im,(next_x-89,1198,next_x+87,1240),28,83)>.35):
                if r is not None:
                    self.log.shot(p.im,f"result-{r['turn']:02d}")
                self._advance_display('result-next', (next_x,1215))
                return True
        if ((r is None or r.get('phase') in ('submitted','result','ranked'))
                and (view := _view_result_point(p))):
            if r is not None:
                self.log.shot(p.im,f"lineup-{r['turn']:02d}")
            self._advance_display('view-race-result', view)
            if r is not None:
                self.save(race={**r,'phase':'result'})
            return True
        if point := result_advance_point(p, r):
            self._advance_display('show-rank', point)
            return True
        if p.has('再挑战|使用闹钟|重新挑战|道具不足|是否重赛|回溯时间|重试比赛'):
            raise Hold('比赛重试页面，请核对资源选项')
        if not r:
            return False
        turn,name=r['turn'],r['name']
        if (r['phase']=='menu' and p.has('赛事推荐功能',0,140) and p.has('路线')
                and (pos:=p.point('^确定$',1080,1240,210,510)) and bright_green(p.im,*pos)):
            self.tap('race-suggestions-default',pos,limit=1)
            return True
        if p.has('^参赛确认$|^出赛确认$') and p.has('参加比赛|是否参赛|要参赛'):
            if r['phase'] not in ('menu','ready'):
                raise Hold('比赛已经提交，不重复确认')
            if name and not self.confirmed_race_title(p,r):
                raise Hold('比赛名称与赛程不一致')
            pos=p.point('^参赛$|^出赛$',742,1078,361)
            if not pos or not bright_green(p.im,*pos):
                return False
            self.log.shot(p.im,f'confirm-race-{turn:02d}')
            r['phase']='submitted'
            self.mark_action(turn,'race:'+(name or 'goal'))
            self.tap('confirm-race',pos,limit=1)
            self.log.wait(.7)
            return True
        if p.has('赛事一览|比赛一览|赛事列表|赛事选择',0,96) and p.has('参赛计划|预测|^参赛$',1000,1134):
            if r['phase']!='menu':
                return False
            if name and not self.selected_race_visible(p,name):
                candidate=self.find_race_in_list(p,name)
                if candidate:
                    self.tap('select-planned',candidate,limit=3)
                    self.log.wait(.38)
                    return True
                if r['scroll']>=12:
                    raise Hold('本页未找到指定赛事 '+name)
                going_up=r['scroll']>=6
                r['scroll']+=1
                self.save(race=r)
                swipe=(410,715,410,945,360) if going_up else (410,945,410,715,360)
                self.tap('scroll-races-up' if going_up else 'scroll-races',swipe,limit=6)
                self.log.wait(.38)
                return True
            pos=p.point('^参赛$|^出赛$',1000,1133,221,492)
            if pos and bright_green(p.im,*pos):
                self.save(race={**r,'phase':'ready'})
                self.tap('review-race',pos,limit=1)
                return True
        return False
