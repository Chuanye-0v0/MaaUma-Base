"""Read the six actual cards on the game deck page and lock them for one run."""
from ..career_runtime.screen import Hold,bright_green


def deck_page(p):
    return (p.has('协助卡编成|支援卡编成',130,218) and p.has('效果一览',1015,1130)
            and not p.has('取消|确定|复制确认|购买|支付|删除|编辑完成'))


def confirmed_team(rows,plan,catalog):
    if len(rows)!=6:
        raise Hold('未读全六张支援卡，请停在编成页')
    team=[]
    for n,card in enumerate(rows):
        match=card.get('match') or {}
        cid=card.get('card_id')
        lb=card.get('limit_break')
        level=card.get('level')
        if not cid or match.get('status')!='matched' or card.get('slot')!=n:
            if n==5 and not plan.get('borrow_card_id'):
                raise Hold('请在游戏里选好好友卡，回到编成页后点继续')
            raise Hold(f'未认出第 {n+1} 张卡，请确认卡面可见后继续')
        meta=catalog.get(str(cid))
        if not meta:
            raise Hold(f'第 {n+1} 张卡尚未收录，未消耗训练值')
        if type(lb)is not int or not 0<=lb<=4 or not meta['cardValue'][lb].get('filled'):
            raise Hold(f'未能确认第 {n+1} 张卡的突破数')
        if n==5 and plan.get('borrow_card_id'):
            if (plan['borrow_card_id']!=cid or type(level)is not int
                    or level<plan['borrow_min_level'] or lb<plan['borrow_min_break']):
                raise Hold('好友卡与指定的卡片、等级或突破要求不符')
        team.append(dict(card_id=int(cid),limit_break=lb))
    if len({c['card_id']for c in team})!=6:
        raise Hold('存在重复识别的卡片，请检查当前编成')
    if plan.get('owned_ids') and [c['card_id'] for c in team[:5]]!=plan['owned_ids']:
        raise Hold('游戏卡组与方案指定的五张自有卡不一致，请核对后继续')
    return team


class ExistingDeck:
    def bind_team(self,team):
        if not team or len(team)!=6:
            raise Hold('本局卡组没有完整记录')
        self.eyes.bind_deck([c['card_id'] for c in team],self.assets/'cardDB.json')
        self.plan=dict(self.plan,deck=team)

    def verified_deck_action(self,p):
        from ..auto_trainer.cut_support_selection import read_deck_cards
        if self.state.get('verified_variant')!=self.plan['uma_id']:
            raise Hold('请退回马娘选择页，先确认本局马娘和衣装')
        if not deck_page(p):
            return None
        rows=read_deck_cards(p.im,p.info['tokens'],self.eyes.engine)
        team=confirmed_team(rows,self.plan,self.policy.forecast.cards)
        if not bright_green(p.im,385,1080) or not p.has('开始养成',1020,1128):
            raise Hold('请确认编成页全部卡位和好友卡')
        self.bind_team(team)
        self.save(locked_deck=team)
        self.log.event('deck',deck=team,message='六张支援卡已核对，本局使用当前编成')
        return 'review-deck',(386,1080)
