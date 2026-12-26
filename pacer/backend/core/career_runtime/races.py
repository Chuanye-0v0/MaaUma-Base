"""Common CN race calendar controls. No optional race is selected without an ID."""
from .screen import Hold, vivid, norm, bright_green


def race_home(p):
    return (p.has('^养成$',0,65) and p.has('比赛日|目标赛事|决赛',41,137) and
            p.has('赛事|比赛|出赛',1015,1174,360,715) and p.has('技能',979,1175,55,353)
            and not p.has('取消|确认|关闭|选项效果|参赛计划'))


def post_race_visible(p):
    """Recognize zero-cost post-race lineup, ranking, and table screens for safe takeover."""
    if p.has('取消|使用闹钟|重赛确认|道具不足|是否重赛|回溯时间|重试比赛'):
        return False
    if p.has('查看结果|观看结果|直接显示结果', 1090) and p.has('前往赛事|参赛优俊少女|前往比赛'):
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


class RaceControls:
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
            self.tap('goal-continue',pos)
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
                    self.tap('rank-next',pos,limit=3)
                    return True
                return False
            pos=p.point('^下一页$',1100,1240,300,420)
            if pos and bright_green(p.im,*pos) and bright_green(p.im,360,pos[1]):
                if r is not None:
                    self.log.shot(p.im,f"rank-{r['turn']:02d}")
                    self.save(race={**r,'phase':'ranked'})
                self.tap('rank-next',pos,limit=3)
                return True
        if p.has('^排名表$|^排名一览$') and p.has('粉丝数|前往演出|获得道具'):
            if p.has('重赛|再战|闹钟|重新挑战'):
                raise Hold('重赛需单独确认')
            next_x=360 if p.has('URA总决赛',400,610) and not p.has('前往演出') else 515
            if (p.has('前往演出|获得道具|粉丝数') and not p.has('取消|确认重来')
                    and vivid(p.im,(next_x-89,1198,next_x+87,1240),28,83)>.35):
                if r is not None:
                    self.log.shot(p.im,f"result-{r['turn']:02d}")
                self.tap('result-next',(next_x,1215),limit=3)
                return True
        if (p.has('查看结果|观看结果|直接显示结果',1090) and p.has('前往赛事|参赛优俊少女|前往比赛')
                and (r is None or r.get('phase') in ('submitted','result'))):
            if r is not None:
                self.log.shot(p.im,f"lineup-{r['turn']:02d}")
            self.tap('view-race-result',p.point('查看结果|观看结果|直接显示结果',1090))
            if r is not None:
                self.save(race={**r,'phase':'result'})
            return True
        if (p.has('^点击[!！]?$|^点击画面$',938,1150,200,521) and not p.has('取消|确认')
                and ((r is not None and r.get('phase') in ('submitted','result'))
                     or p.has('第[0-9一二三四五六七八九十]+名|初级|经典|高级|资深|URA|总决赛|锦标|杯|奖|赏|赛'))):
            self.tap('show-rank',(360,1055))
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
