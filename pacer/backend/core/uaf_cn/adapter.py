"""UAF configuration and recognition hooks for the common host."""
from .plan import compile_request
from .assets import DATA, checked
from .policy import Policy
from .pilot import Pilot
from ..career_batch import normalize


def _owned(plan):
    from ..auto_trainer.cut_support_selection import owned_plan
    declared=dict(apply_owned_cards=True,source={'kind':'user_declared'},
                  cards=[dict(slot=i,card_id=n) for i,n in enumerate(plan['owned_ids'])])
    return owned_plan(declared,dict(plan,character_id=plan['uma_id']))


def preflight(plan):
    if plan.get('schema')!='maauma.uaf.plan.v1':
        raise ValueError('方案剧本与当前入口不匹配')
    checked(DATA/'jp_character_avatar_bank_v1.json')
    policy=Policy(DATA,plan)
    if plan.get('owned_ids'):
        _owned(plan)
    identity = dict(strategy_version=policy.local_version) if policy.local_version else {}
    summary = dict(**identity,character=plan['name'],strategy=policy.version,strategy_id=policy.strategy_id,
                   variant=policy.variant,fixed=plan['goals'],schedule=plan['schedule'],
                   careers=normalize(plan.get('career_batch'))['max_careers'],
                   mid_dates=len((plan.get('mid_skill_learning') or {}).get('dates',[])),
                   monitor=bool((plan.get('continuation') or {}).get('enabled')),
                   factor=bool(plan.get('factor_plan')))
    if plan.get('skill_learning_notice'):
        summary['skill_learning_notice'] = plan['skill_learning_notice']
    return summary


def build(plan,log,device,*,fresh):
    return Pilot(plan,DATA,log,device,fresh=fresh)
