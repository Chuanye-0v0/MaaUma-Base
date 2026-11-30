# Public synthetic regression; no device, account, real report or installation access.
import importlib.util
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path


BASE = Path(__file__).resolve().parents[1] / 'backend'
mod = None

ENDPOINT = '127.0.0.1:5555'

def plant(existing=False, **kw):
    return dict(ok=True, reason='existing_training_preserved' if existing else 'started_home_verified', skipped=existing,
                last_observation={'page':'home','endpoint':ENDPOINT}, current_account_only=True, **kw)

def waiting(seconds):
    return dict(ok=True, skipped=True, reason='harvest_empty_home_verified', skip_reason='still_running',
                remaining_seconds=seconds, last_observation={'page':'home','endpoint':ENDPOINT}, current_account_only=True)

def harvest():
    return dict(ok=True, reason='harvest_home_verified', last_observation={'page':'home','endpoint':ENDPOINT},
                factor_selection={'done':True,'retained':{'rows':[{'key':'blue:耐力','stars':1}], 'frame_sha256':'f'*64}}, current_account_only=True)

class AdoptExistingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global mod
        cls._path = list(sys.path)
        cls._is_relevant = staticmethod(lambda name: name.split('.', 1)[0] in {'core', 'desktop', 'config', 'scripts'})
        cls._saved = {name: module for name, module in sys.modules.copy().items() if cls._is_relevant(name)}
        for name in cls._saved:
            sys.modules.pop(name, None)
        sys.path.insert(0, str(BASE))
        try:
            mod = __import__('desktop.umaa_seed_cycle', fromlist=['*'])
            assert Path(mod.__file__).resolve() == BASE / 'desktop/umaa_seed_cycle.py'
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        global mod
        mod = None
        for name in list(sys.modules):
            if cls._is_relevant(name):
                sys.modules.pop(name, None)
        sys.modules.update(cls._saved)
        sys.path[:] = cls._path

    def run_cycle(self, count, adopt, steps, *, resume=False):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            actions=[]; waits=[]; t=[0]
            def sleep(n):t[0]+=n; waits.append(n)
            engine=object.__new__(mod.SeedCycle)
            engine.root=root; engine.endpoint=ENDPOINT; engine.clock=lambda:t[0]; engine.sleeper=sleep
            def attempt(state,directory,task,options,source,prior,emit,stop):
                actions.append(task)
                expected,response=steps[len(actions)-1]; self.assertEqual(task,expected)
                return response
            engine._attempt=attempt
            options={'cycle':mod.settings({'max_cycles':count,'integrated':True,'adopt_existing':adopt,'resume':resume}, {'factors':[]}), 'plant':{}, 'harvest':{'preset':{}}}
            report=engine._run(options, lambda _:None, threading.Event())
            manifest=json.loads((Path(report['output_dir'])/'state.json').read_text())
            return report,actions,waits,manifest
    def test_default_preserves_existing_without_wait(self):
        r,actions,waits,state=self.run_cycle(1,False,[('plant',plant(True))]); self.assertTrue(r['ok']); self.assertEqual(r['reason'],'single_plant_complete'); self.assertFalse(r['stop_queue']); self.assertEqual(actions,['plant']); self.assertEqual(waits,[])
    def test_one_opted_existing_waits_and_harvests_then_continues_queue(self):
        r,a,w,s=self.run_cycle(1,True,[('plant',plant(True)),('harvest',waiting(120)),('harvest',harvest())]); self.assertTrue(r['ok']); self.assertEqual(r['completed_cycles'],1); self.assertEqual(sum(w),120); self.assertEqual(a,['plant','harvest','harvest']); self.assertFalse(r['stop_queue']); self.assertTrue(s['current']['adopted_existing'])
    def test_one_opted_no_existing_starts_only(self):
        r,a,w,s=self.run_cycle(1,True,[('plant',plant(False))]); self.assertTrue(r['ok']); self.assertEqual(r['reason'],'single_plant_complete'); self.assertFalse(r['stop_queue']); self.assertEqual(a,['plant']); self.assertFalse(s['current'].get('adopted_existing',False))
    def test_two_opted_existing_counts_as_first_and_seeds_next(self):
        r,a,w,s=self.run_cycle(2,True,[('plant',plant(True)),('harvest',waiting(20)),('harvest',harvest()),('plant',plant(False)),('harvest',harvest())]); self.assertTrue(r['ok']); self.assertEqual(r['completed_cycles'],2); self.assertEqual(sum(w),20); self.assertEqual(a,['plant','harvest','harvest','plant','harvest']); self.assertTrue(r['stop_queue'])
    def test_two_default_existing_pauses(self):
        r,a,w,s=self.run_cycle(2,False,[('plant',plant(True))]); self.assertFalse(r['ok']); self.assertIn('开种设置勾选等待',r['reason']); self.assertEqual(a,['plant']); self.assertEqual(s['status'],'paused')
    def test_second_crop_not_adopted(self):
        r,a,w,s=self.run_cycle(2,True,[('plant',plant(False)),('harvest',harvest()),('plant',plant(True))]); self.assertFalse(r['ok']); self.assertEqual(r['completed_cycles'],1); self.assertEqual(a,['plant','harvest','plant'])
    def test_unverified_existing_never_adopted(self):
        unverified=plant(True); unverified['last_observation']={'page':'unknown','endpoint':ENDPOINT}; r,a,w,s=self.run_cycle(1,True,[('plant',unverified)]); self.assertFalse(r['ok']); self.assertEqual(a,['plant']); self.assertFalse(s['current'].get('adopted_existing',False))
    def test_missing_after_wait_is_not_completed(self):
        absent=waiting(10); absent['skip_reason']='no_completed_training_at_entry'; r,a,w,s=self.run_cycle(1,True,[('plant',plant(True)),('harvest',absent)]); self.assertFalse(r['ok']); self.assertEqual(r['completed_cycles'],0); self.assertTrue(r['stop_queue']); self.assertEqual(r['reason'],'seed_crop_missing_not_a_completed_cycle')
    def test_account_paused_stops(self):
        blocked=plant(True, account_conflict=True); r,a,w,s=self.run_cycle(1,True,[('plant',blocked)]); self.assertFalse(r['ok']); self.assertEqual(r['reason'],'seed_account_requires_user'); self.assertEqual(a,['plant'])

if __name__=='__main__': unittest.main()
