"""Stopped and orphaned UAF series are retired locally, never replayed."""
from contextlib import contextmanager
import json
import os
from pathlib import Path

import pytest

from _backend_isolation import backend_imports


BACKEND = Path(__file__).resolve().parents[1] / 'pacer/backend'
SERIAL = '127.0.0.1:16384'
NAME = '16384-20261229-114530-004'


@pytest.fixture
def case(tmp_path, monkeypatch):
    with backend_imports(BACKEND):
        from scripts import archive_uaf_run as archive
        from core.career_runtime import series
        from core.career_runtime.device import Device, Log
        monkeypatch.setattr(archive, 'PACER', tmp_path)
        monkeypatch.setattr(archive, 'BACKEND', tmp_path/'backend')
        monkeypatch.setenv('UMA_PUBLIC_LOCK_ROOT', str(tmp_path/'locks'))
        for key in ('UMA_PUBLIC_ENDPOINT','UMA_CUT_PORTABLE_ROOT','UMA_ADB_PORT'):
            monkeypatch.setenv(key, '')
        def forbidden(*args, **kwargs):
            raise AssertionError('archive must not create a device or prune screenshots')
        monkeypatch.setattr(Device, '__init__', forbidden)
        monkeypatch.setattr(Log, '__init__', forbidden)
        root = tmp_path/'runs/uaf-cn'/NAME
        root.mkdir(parents=True)
        plan = dict(career_batch=dict(max_careers=2))
        key = series.plan_key(plan, SERIAL)
        batch = series.make_batch(root, 2)
        batch['runs'][0]['status'] = 'stopped'
        state = dict(schema='maauma.career.series.v1', endpoint=SERIAL, plan_key=key, career_batch=batch)
        (root/'series.json').write_text(json.dumps(state), encoding='utf8')
        (root/'plan.json').write_text(json.dumps(plan), encoding='utf8')
        (root/'state.json').write_text(json.dumps({'pending': {'turn': 29}}), encoding='utf8')
        for flag in ('pause.flag', 'stop-after.flag', 'trace.jsonl'):
            (root/flag).write_bytes(b'user')
        args=['--serial',SERIAL,'--run',NAME,'--round','1','--plan-key',key]
        if os.name != 'nt':
            monkeypatch.setattr(archive, '_lock', lambda *a, **kw: None)
            @contextmanager
            def hold(*a):
                yield
            monkeypatch.setattr(archive, 'hold', hold)
        yield archive, root, args


@pytest.mark.parametrize('status', ['stopped','created','running'])
def test_archive_keeps_all_existing_files_and_no_completion(case, status):
    api, root, args = case
    journal=root/'series.json'
    journal.write_text(journal.read_text().replace('"stopped"',json.dumps(status)))
    before={f.name:f.read_bytes() for f in root.iterdir()}
    assert api.unfinished(root)
    assert api.main(args)==0 and not api.unfinished(root)
    marker=root/'discarded.flag'
    assert marker.is_file()
    assert set(f.name for f in root.iterdir())==before.keys()|{'discarded.flag'}
    assert all((root/n).read_bytes()==data for n,data in before.items())
    original=marker.read_bytes()
    assert api.main(args)==2 and marker.read_bytes()==original


@pytest.mark.parametrize('pos,value', [(1,'127.0.0.1:16416'), (3,'../'+NAME),
                                       (3,'16416-20261229-114530-004'),(5,'2'),(7,'0'*64)])
def test_wrong_target_is_rejected(case, pos, value):
    api, root, args = case
    args[pos]=value
    assert api.main(args)==2 and not (root/'discarded.flag').exists()


@pytest.mark.parametrize('flag', ['completed','wrong_plan','broken','stopped_after'])
def test_non_pending_or_unverifiable_is_rejected(case, flag):
    api, root, args=case
    path=root/'series.json'
    j=json.loads(path.read_bytes())
    if flag=='wrong_plan':
        j['plan_key']='a'*64
    elif flag=='completed':
        j['career_batch']['completed']=2
    elif flag=='stopped_after':
        j['career_batch']['runs'][0]['status']='completed'
        j['career_batch'].update(completed=1,stopped_after=1)
    path.write_text('{' if flag=='broken' else json.dumps(j))
    assert api.main(args)==2 and not (root/'discarded.flag').exists()


@pytest.mark.skipif(os.name!='nt', reason='Windows controller locks')
@pytest.mark.parametrize('domain', ['portrait','shared'])
def test_locked_run_cannot_be_archived(case, domain):
    api, root, args=case
    from core.cut_portable_lease import _path
    os.environ.update(UMA_CUT_PORTABLE_ROOT=str(api.BACKEND),UMA_ADB_PORT='16384')
    path=api._owner_path(root.parent,SERIAL) if domain=='portrait' else _path(root.parent,SERIAL)
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a+b') as f:
        f.write(b'0')
        f.flush()
        api._lock(f)
        try:
            assert api.main(args)==2 and not (root/'discarded.flag').exists()
        finally:
            api._lock(f,unlock=True)


def test_pause_during_capture_does_not_start_ocr(case):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from core.career_runtime.portrait import PortraitCareer
    from core.career_runtime.screen import Halt

    runner = SimpleNamespace(dev=Mock(), log=Mock(), eyes=Mock())
    runner.log.check.side_effect = Halt('已按要求暂停')
    with pytest.raises(Halt):
        PortraitCareer.page(runner)
    runner.eyes.scan.assert_not_called()


def test_pause_received_during_recognition_has_priority(case):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from core.career_runtime.portrait import PortraitCareer
    from core.career_runtime.screen import Halt

    runner = SimpleNamespace(dev=Mock(), log=Mock(), eyes=Mock())
    runner.eyes.scan.return_value = dict(tokens=[])
    runner.log.check.side_effect = [None, Halt('已按要求暂停')]
    with pytest.raises(Halt, match='已按要求暂停'):
        PortraitCareer.page(runner)
    runner.eyes.scan.assert_called_once()
    runner.dev.tap.assert_not_called()


def test_manual_abandon_prompt_preserves_game_and_separates_event_text(case):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from core.career_runtime.portrait import PortraitCareer
    from core.career_runtime.screen import Hold

    def token(text,x,y):
        return dict(text=text, confidence=.97, bbox=[x-10,y-10,x+10,y+10])
    h = SimpleNamespace(dev=Mock(), log=Mock(), eyes=Mock())
    title=token('放弃',360,411)
    warning=token('当前数据会被删除',360,740)
    for body in ([warning],[token('即将放弃养成',360,584)],
                 [token('取消',205,835),token('放弃',518,835)]):
        h.eyes.scan.return_value=dict(tokens=[title,*body])
        with pytest.raises(Hold, match='结束本轮'):
            PortraitCareer.page(h)
    h.eyes.scan.return_value=dict(tokens=[token('不能放弃',360,400), token('放弃',535,835)])
    assert PortraitCareer.page(h).text=='不能放弃|放弃'
    h.dev.tap.assert_not_called()
