"""CN race-day and UAF meet routes. Clock handling belongs to the common race host."""
import re

import cv2
import numpy as np

from ..career_runtime.races import RaceControls, race_home, target_visible, title_cluster, _race_title
from .device import Hold
from .opening import bright_green
from .vision import parse_turn, CLOCKS


def meet_skip_button(image, *, center_x=655, tolerance=5):
    """White disk, two right-facing triangles and a vertical bar, not the menu."""
    if image.shape != (1280,720,3):
        return None
    # The introductory movie and the meet camera place this glyph a few
    # pixels apart. Locate it first, then check the white disc around it.
    top = 1177
    left = center_x - 38
    tile = image[top:top+76, left:left+76]
    h,s,v=cv2.split(cv2.cvtColor(tile,cv2.COLOR_BGR2HSV))
    brown=(h>=3)&(h<=27)&(s>=96)&(v>72)&(v<233)
    for dx,dy,w,hgt,area in cv2.connectedComponentsWithStats(brown.astype(np.uint8))[2][1:]:
        if not (28<=w<=36 and 25<=hgt<=34 and 490<=area<=801 and
                abs(dx+w/2-38)<tolerance and abs(dy+hgt/2-39)<tolerance):
            continue
        x, y = int(left+dx+w//2), int(top+dy+hgt//2)
        disk = image[y-38:y+38, x-38:x+38]
        if disk.shape[:2] != (76,76) or (disk.min(axis=2)>220).mean()<.50:
            continue
        glyph=cv2.resize(brown[dy:dy+hgt,dx:dx+w].astype('uint8'),(32,30),
                         interpolation=cv2.INTER_NEAREST)
        if glyph[2:28,26:31].mean()<.87:
            continue
        if all(glyph[4:26,k+1:k+3].mean()>.76 and
               glyph[12:18,k+4:k+9].mean()>.74 and
               glyph[:6,k+7:k+11].mean()<.28 and glyph[-6:,k+7:k+11].mean()<.28
               for k in (0,12)):
            return x, y
    return None


def _open_grade(text):
    return re.fullmatch(r'(?:PRE[-·.]?)?OP|(?:准|预)?公开赛', text.upper()) is not None


def _badge_grade(label):
    if _open_grade(label):
        return 'Pre-OP'
    return {'GI':'G1','G1':'G1','GII':'G2','G2':'G2','GIII':'G3','G3':'G3'}.get(label)


def _blue_grade_badge(image):
    if image is None or image.shape[:2] != (1280,720):
        return False
    h,s,v = cv2.split(cv2.cvtColor(image[372:406, 16:120], cv2.COLOR_BGR2HSV))
    return float(((h>=96)&(h<=121)&(s>=78)&(v>=135)).mean()) > .47


def _same_open_course(text, row):
    return all(k in text for k in (row['venue_zh'], row['surface_zh'], str(row['distance_m'])+'米'))


def races_for_plan(plan):
    goals = {int(t) for t in plan['goals']}
    raw = plan.get('schedule') or {}
    schedule={}
    from .plan import race_map
    by_id = {rid: row for rid, (_, row) in race_map().items()}
    for k,v in raw.items():
        turn=int(k)
        if turn in goals:
            continue
        race=by_id.get(str(v).removeprefix('race:'))
        if race is None:
            raise ValueError('缺少国服比赛名称，不能执行赛程 '+str(v))
        schedule[turn]=race['name_zh_cn']
    return schedule


def due_race(plan, hud, p):
    turn=hud['turn']
    planned=races_for_plan(plan).get(turn)
    if planned:
        return planned
    return None


def adapt_goal_day(plan,state,turn):
    """A confirmed race-day HUD overrides a projected branch on the same date."""
    fixed=set(state.get('uaf_fixed',plan['goals']))
    schedule=dict(state.get('uaf_schedule',plan['schedule']))
    if type(turn)is not int or not 11<=turn<78:
        raise Hold('目标赛日期未确认')
    schedule.pop(str(turn),None)
    fixed.add(turn)
    return sorted(fixed),schedule


class Races(RaceControls):
    def _clock_category(self):
        from ..auto_trainer.race_retry_budget import classify_race
        race = self.state.get('race') or {}
        name, turn = race.get('name'), race.get('turn')
        event = self._planned_race_row(name) if name and name != '零胜战' else None
        return classify_race(debut=turn==11 and race.get('goal') is True,
                             maiden=name=='零胜战', final=turn in (73,75,77),
                             goal=race.get('goal') is True, grade=(event or {}).get('grade'))

    def race_screen(self,p):
        from ..auto_trainer.larc_first_win import first_win_required
        current = self.state.get('race') or {}
        if (current.get('phase')=='menu' and current.get('turn')==self.state['turn']
                and current.get('name') and current['name']!='零胜战'
                and p.has('赛事一览|比赛一览|赛事列表',0,100)
                and first_win_required(''.join(s for s,_,y in p.labels if y<152))
                and p.has('零胜战',245,473)):
            if not (self.plan.get('race_retry') or {}).get('rescue_maiden'):
                raise Hold('尚未取得首胜，本场无法报名。请先完成零胜战，再核对粉丝要求')
            self.log.event('maiden-required',turn=self.state['turn'],blocked=current['name'],
                           message='目前只能参加零胜战，改为核对推荐补赛')
            self.save(race={**current, 'name':'零胜战','goal':False,'scroll':0})
        if p.has('^连续参赛$',280,510):
            r=self.state.get('race') or {}
            turn=self.state['turn']
            day=re.search(r'连续参赛次数将达到([3-9])次',p.text)
            pos=p.point('^确定$',748,957,410,650)
            if (r.get('phase')!='menu'
                    or r.get('turn')!=turn or r.get('streak_ack')
                    or self.state.get('pending') or not day
                    or not p.has('连续参赛|干劲',480,770)
                    or not p.has('^取消$',748,957,60,319)
                    or p.has('消耗|购买|使用|闹钟|支付|宝石|道具|恢复|训练值')
                    or not pos or not bright_green(p.im,*pos)):
                raise Hold('未确认连战次数或本次赛程，未继续')
            actual=dict(self.plan,goals=self.state.get('uaf_fixed',self.plan['goals']),
                        schedule=self.state.get('uaf_schedule',self.plan['schedule']))
            bound_goal=(r.get('goal') is True and r.get('name') is None and turn in actual['goals']
                        and turn not in races_for_plan(actual))
            bound_named=(not r.get('goal') and bool(r.get('name')) and
                         races_for_plan(actual).get(turn)==r['name'])
            if not (bound_goal or bound_named):
                raise Hold('连战不在本次计划内')
            self.log.shot(p.im,f'consecutive-{turn:02d}')
            self.save(race={**r,'streak_ack':True},race_streak=int(day[1])-1)
            self.tap('planned-consecutive',pos,limit=1)
            return True
        return super().race_screen(p)

    def _planned_race_row(self, name):
        calendar = self.state.get('uaf_schedule', self.plan.get('schedule', {}))
        rid = calendar.get(str(self.state.get('turn')))
        if not rid:
            return None
        rid = str(rid).removeprefix('race:')
        from .plan import race_map
        day, row = race_map().get(rid, (None, None))
        if day == self.state.get('turn') and row and row['name_zh_cn'] == name:
            return row
        return None

    def selected_race_visible(self, p, name):
        if name=='零胜战':
            from ..auto_trainer.larc_first_win import selected_first_win_candidate
            title=''.join(s for s,_,y in p.labels if y<152)
            if (p.has('零胜战',245,474) and p.has('零胜',675,853)
                    and selected_first_win_candidate(p.im,title)):
                return True
            raise Hold('请核对已选零胜战的场地和距离适性，不随意替换赛事')
        if super().selected_race_visible(p, name):
            return True
        row = self._planned_race_row(name)
        if row and row['grade'] == 'Pre-OP':
            return any(target_visible(p, alias, 210, 493) for alias in row['ocr_names'])
        if row and row.get('apk_code') == '1110':
            return bool(p.has('英里冠军', 240, 430, 380, 640))
        return False

    def find_race_in_list(self, p, name):
        pos = super().find_race_in_list(p, name)
        if pos is not None:
            return pos
        row = self._planned_race_row(name)
        if row and row['grade'] == 'Pre-OP':
            for alias in row['ocr_names']:
                pos = title_cluster(p, alias, 687, 1016, 141)
                if pos is not None:
                    return pos
            # These six courses are unique by date, venue, surface and distance.
            for label, x, y in p.labels:
                if 670 <= y <= 991 and 245 <= x <= 358 and _open_grade(label):
                    details = ''.join(t for t, xx, yy in p.labels if xx >= 320 and abs(yy-y) <= 18)
                    if _same_open_course(details, row):
                        return (144, min(992, y+28))
            return None
        if not row or row.get('grade') != 'G1':
            return None
        venue = {'oi': '大井'}.get(row['venue_zh'], row['venue_zh'])
        need = (venue, row['surface_zh'], f"{row['distance_m']}米")
        for s, x, y in p.labels:
            if not (672 <= y <= 1005 and x >= 260):
                continue
            row_text = ''.join(s2 for s2, xx, yy in p.labels if xx >= 260 and abs(yy - y) <= 18)
            if all(tok in row_text for tok in need):
                bad_grade = any(
                    g in s2
                    for s2, xx, yy in p.labels
                    if abs(yy - y) <= 25 and 250 <= xx <= 355
                    for g in ('OP', 'GII', 'GIII', 'G2', 'G3')
                )
                if not bad_grade:
                    return (144, min(992, max(705, int(y) + 28)))
        return None

    def confirmed_race_title(self,p,race):
        if race.get('name')=='零胜战':
            return (race.get('phase')=='ready' and race.get('turn')==self.state.get('turn')
                    and p.has('零胜战',340,665,100,640))
        if race.get('phase')!='ready' or race.get('turn')!=self.state.get('turn'):
            return False
        row = self._planned_race_row(race['name'])
        exact = super().confirmed_race_title(p,race)
        if not row:
            return exact
        # A confirmed selection and a unique course identify the event even
        # when its ornamental lettering is unreadable or has a stray stroke.
        course = ''.join(s for s,x,y in p.labels if 638 <= y <= 731 and x < 495)
        distances = {int(n) for n in re.findall(r'([0-9]{3,4})米', course)}
        if distances and distances != {row['distance_m']}:
            return False
        surfaces = {s for s in ('泥地', '草地') if s in course}
        if surfaces and surfaces != {row['surface_zh']}:
            return False
        badges = {label for label,x,y in p.labels if 340 <= y <= 494 and x < 151}
        grades = {_badge_grade(label) for label in badges} - {None}
        if grades and grades != {row['grade']}:
            return False
        if exact or any(target_visible(p, alias) for alias in row.get('ocr_names', ())):
            return True
        venue = {'oi':'大井'}.get(row['venue_zh'], row['venue_zh'])
        if not (venue in course and distances and surfaces):
            return False
        if not grades and not (row['grade']=='G1' and _blue_grade_badge(p.im)):
            return False
        from .plan import race_map
        matches = [item for day, item in race_map().values()
                   if day==race['turn'] and item['grade']==row['grade']
                   and item['venue']==row['venue'] and item['surface']==row['surface']
                   and item['distance_m']==row['distance_m']]
        return len(matches)==1 and matches[0]['race_id']==row['race_id']

    def race_day(self,p):
        date=''.join(s for s,x,y in p.labels if 25 < y < 132)
        turn=parse_turn(date,None,expected=self.state['turn']+int(bool(self.state.get('pending'))))
        if '出道前' in date and '比赛日' in date:
            turn=11
        if turn not in self.state.get('uaf_fixed',self.plan['goals']):
            if (turn==self.state['turn']+int(bool(self.state.get('pending')))
                    and p.has('比赛日|目标赛事',40,140)):
                # Only the actual goal screen can override the advance schedule.
                fixed,elective=adapt_goal_day(self.plan,self.state,turn)
                self.save(uaf_fixed=fixed,uaf_schedule=elective)
                self.log.event('goal-variant',turn=turn,fixed=fixed,elective=elective)
            else:
                raise Hold('未能核对目标赛日期 '+date[:32])
        self.advance(turn)
        if self.state.get('pending'):
            return False
        if self.state.get('race'):
            return False
        if self.before_action(p,turn):
            return True
        self.open_race(p,turn)
        return True

    def meet_screen(self,p):
        turn=self.state['turn']
        if turn+1 not in CLOCKS:
            return False
        if (self.state.get('meet_playing')==turn and self.state.get('meet_skipped')!=turn
                and not p.has('取消|确认|进入商量|大赛结束|大赛成绩|结果详情|优胜数')
                and (pos:=meet_skip_button(p.im))):
            self.log.shot(p.im,f'meet-skip-{turn:02d}')
            self.save(meet_skipped=turn)
            self.tap('skip-uaf-intro',pos,limit=1)
            return True
        if (turn==71 and p.has('最终决赛',0,120) and p.has('最终决赛',490,814)
                and p.has('获得!?',948,1136) and not p.has('取消|确认|宝石')):
            self.log.shot(p.im,'meet-71')
            self.save(meet_playing=turn)
            self.tap('final-meet',(360,1052),limit=1)
            return True
        if (p.has('实战',898,1158) and (p.has('大赛期待值') or p.has('选拔赛|摸底测试|最终决赛',0,790))
                and not p.has('赛事|^比赛$',1010)):
            self.log.shot(p.im,f'meet-{turn:02d}')
            self.save(meet_playing=turn)
            self.tap('compete-meet',(360,1084))
            return True
        if p.has('^大赛结束$|^大赛成绩$|^优胜数[0-9]+$') or (p.has('总冠军') and p.has('结果详情')):
            if p.has('^关闭$',1000):
                self.tap('meet-details-close',p.point('^关闭$',1000))
                return True
            pos=p.point('^继续$',1020,1270,195,530)
            if not pos:
                return False
            wins=p.info.get('fields',{}).get('大赛获胜项目')
            self.log.shot(p.im,f'meet-result-{turn:02d}')
            stage=CLOCKS.index(turn+1)
            values=list(self.state.get('wins',[]))
            if wins is not None and len(values)==stage:
                values.append(wins)
                self.save(wins=values,meet_playing=None)
                self.log.event('meet-result',stage=stage,wins=wins,message=f'第 {stage+1} 届 UAF 获胜 {wins} 项')
            self.tap('meet-continue',pos,limit=3)
            return True
        if p.has('选拔赛第1轮|选拔赛第2轮') and p.has('高级12月下半月|最终决赛|摸底测试') and p.has('举办|获胜'):
            self.tap('meet-overview',(364,1128))
            return True
        return False
