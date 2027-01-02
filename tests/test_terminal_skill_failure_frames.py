"""A terminal hold must not attach an earlier successful batch's screenshot."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.mark.parametrize('case', ['interrupted', 'missing', 'sensitive', 'ordinary',
                                  'timeout', 'bottom', 'file', 'planner'])
def test_terminal_hold_keeps_only_the_active_batch(tmp_path, monkeypatch, case):
    with backend_imports(Path(__file__).resolve().parents[1] / 'pacer/backend'):
        from core.career_runtime import screen, skills
        from scripts import skill_learning_session as session

        def batch(number, color):
            folder = tmp_path / 'learn' / 's' / f'batch_{number:03d}'
            folder.mkdir(parents=True)
            data = cv2.imencode('.png', np.full((1280, 720, 3), color, np.uint8))[1]
            (folder / 'latest.png').write_bytes(data.tobytes())
            return str(folder / 'worker_report.json')

        first = batch(1, 20)
        batches = [first]
        reason = 'terminal_skill_worker_failed:in_progress'
        if case == 'missing':
            reason = 'terminal_skill_worker_missing_report:rc=2:stalled=False'
        else:
            batches.append(batch(2, 90))
        if case == 'ordinary':
            reason = 'terminal_skill_worker_failed:ValueError:race_skill_learning_failed:confirmation_capture_invalid'
        elif case in ('bottom', 'file'):
            reason = 'terminal_skill_worker_failed:RuntimeError:' + (
                'skill_bottom_settlement_unverified' if case == 'bottom' else 'skill_cart_frame_unreadable')
        elif case == 'timeout':
            reason = 'terminal_skill_worker_timeout'
        elif case == 'planner':
            reason = 'terminal_skill_worker_failed:ValueError:race_skill_prepare_failed:skill_planner_failed'

        def run(*args, on_batch, **kwargs):
            on_batch('batch_001', None)
            on_batch('batch_002', 90)
            detail = dict(failed_step='scan',failed_detail_code='harvest_reverse_overlap_unverified') if case=='planner' else {}
            return dict(ready_to_finish=False, final_worker_report_path=first, batches=batches, **detail,
                        stop_reason='terminal_skill_stopped:ValueError:' + reason), 2

        def scan(image):
            if case == 'sensitive' and image[0, 0, 0] == 90:
                return dict(tokens=[dict(text='登录', confidence=.99, bbox=[10, 10, 42, 32])])
            return dict(tokens=[])

        dispatch = Mock(side_effect=run)
        monkeypatch.setattr(session, 'run_listed_terminal', dispatch)
        monkeypatch.setattr(skills, 'terminal_identity', lambda *_: None)
        state = dict(turn=77)
        host = SimpleNamespace(plan=dict(name='测试'), scenario='uaf', state=state,
            terminal_list=dict, skill_rules=dict, skill_target=dict, eyes=SimpleNamespace(scan=scan),
            dev=SimpleNamespace(serial='offline', adb=None, last_frame=None), log=Mock(root=tmp_path),
            save=state.update)
        with pytest.raises(screen.Hold) as exc:
            skills.TerminalSkills.run_terminal_session(host, None)
        dispatch.assert_called_once()
        assert state == dict(turn=77, skills_started=True)
        if case in ('missing', 'sensitive'):
            assert host.dev.last_frame is None
        else:
            assert host.dev.last_frame[0, 0, 0] == 90
        if case == 'planner':
            host.log.event.assert_called_with('skill-block', reason='terminal_skill_stopped:ValueError:' + reason,
                                              failed_step='scan', failed_detail_code='harvest_reverse_overlap_unverified')
        elif case == 'ordinary':
            assert str(exc.value) == '共用学技暂未完成，已保留现场和购买回执'
        elif case in ('timeout', 'bottom', 'file'):
            assert '第 2 批' in str(exc.value)
            assert {'timeout':'执行超时','bottom':'到底后仍未稳定','file':'购物车截图'}[case] in str(exc.value)
        else:
            assert '第 2 批' in str(exc.value) and '未收到完整回执' in str(exc.value)
