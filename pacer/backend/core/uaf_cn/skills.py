"""Use only the selected terminal skill list for this career."""
from copy import deepcopy

from ..career_runtime.skills import TerminalSkills


def terminal_list(plan):
    return deepcopy(plan.get('skill_list')) if plan.get('finish')=='list' else None


class Skills(TerminalSkills):
    def terminal_list(self):
        return terminal_list(self.plan)

    def skill_target(self):
        return self.plan.get('skill_target') or {}
