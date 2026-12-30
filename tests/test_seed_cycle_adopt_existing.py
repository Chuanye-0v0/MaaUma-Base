# Public synthetic regression; no device, account, real report or installation access.
import importlib.util
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch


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

    def run_cycle(self, count, adopt, steps, *, harvest_after_single=None, retry=False):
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
            cycle=dict(max_cycles=count,integrated=True,adopt_existing=adopt)
            if harvest_after_single is not None:
                cycle['harvest_after_single']=harvest_after_single
            options={'cycle':mod.settings(cycle, {'factors':[]}), 'plant':{}, 'harvest':{'preset':{}}}
            report=engine._run(options, lambda _:None, threading.Event())
            if retry:
                self.assertFalse(report['ok'])
                self.assertEqual(report['completed_cycles'], 0)
                directory=Path(report['output_dir'])
                if harvest_after_single is None:
                    legacy=json.loads((directory/'state.json').read_text(encoding='utf8'))
                    legacy['config']['cycle'].pop('harvest_after_single', None)
                    mod._save(directory/'state.json', legacy)
                options['cycle']['resume']=True
                options['resume_target']=dict(endpoint=ENDPOINT,batch_id=directory.name)
                frozen=dict(options['cycle'],harvest_after_single=not options['cycle']['harvest_after_single'])
                with self.assertRaises(ValueError):
                    engine._run(dict(options,cycle=frozen),lambda _:None,threading.Event())
                self.assertEqual(actions,['plant','harvest'])
                report=engine._run(options, lambda _:None, threading.Event())
                self.assertEqual(Path(report['output_dir']),directory)
            manifest=json.loads((Path(report['output_dir'])/'state.json').read_text())
            return report,actions,waits,manifest

    def test_single_harvest_editor_defaults_off_and_preserves_limits(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(mod, 'SETTINGS', Path(temp)/'settings.json'), \
                patch.object(mod, 'catalog', return_value={'factors':[]}):
            old=dict(integrated=True, max_cycles=1, total_tp_budget=15, total_jewel_budget=0)
            mod._save(mod.SETTINGS, old)
            draft=mod.editor_request({'action':'load'})['results'][0]['settings']
            self.assertIs(draft['harvest_after_single'],False)
            for value in (True,False):
                draft['harvest_after_single']=value
                mod.editor_request({'action':'save','settings':draft})
                saved=mod.editor_request({'action':'load'})['results'][0]['settings']
                self.assertIs(saved['harvest_after_single'],value)
                self.assertIs(saved['adopt_existing'],False)
                self.assertEqual((saved['total_tp_budget'],saved['total_jewel_budget']),(15,0))
            for invalid in (None,0,1,'true','false'):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    mod.settings(dict(old,harvest_after_single=invalid),{'factors':[]})

    def test_single_harvest_is_independent_of_adopting_existing(self):
        from desktop.receipts import receipt_text
        for adopt,existing in ((False,False),(True,False),(True,True)):
            with self.subTest(adopt=adopt,existing=existing):
                steps=[('plant',plant(existing)),('harvest',waiting(20)),('harvest',harvest())]
                r,a,w,s=self.run_cycle(1,adopt,steps,harvest_after_single=True)
                self.assertTrue(r['ok'])
                self.assertEqual((a,sum(w),r['completed_cycles']),(['plant','harvest','harvest'],20,1))
                self.assertFalse(r['stop_queue'])
                self.assertIn('已完成 1 局并收菜', receipt_text({'type':'finished','message':r}))
                self.assertEqual(s['current'].get('adopted_existing',False),existing)
        r,a,w,s=self.run_cycle(1,False,[('plant',plant(True))],harvest_after_single=True)
        self.assertTrue(r['ok'])
        self.assertEqual(r['reason'],'single_plant_complete')
        self.assertEqual((a,w,r['completed_cycles']),(['plant'],[],0))
        self.assertFalse(s['current'].get('adopted_existing',False))

    def test_single_harvest_retry_does_not_replant_or_double_charge(self):
        for legacy in (False,True):
            with self.subTest(legacy=legacy):
                failed=dict(ok=False,reason='interrupted',factor_selection=dict(tp_spent=10,jewel_spent=0))
                completed=harvest()
                completed['factor_selection'].update(tp_spent=10,jewel_spent=0)
                steps=[('plant',plant(legacy)),('harvest',failed),('harvest',completed)]
                r,a,_,s=self.run_cycle(1,legacy,steps,harvest_after_single=None if legacy else True,retry=True)
                self.assertTrue(r['ok'])
                self.assertEqual(a,['plant','harvest','harvest'])
                self.assertEqual((r['completed_cycles'],r['tp_spent'],r['jewel_spent']),(1,10,0))
                self.assertEqual(len(s['history']),1)

    def test_single_switch_does_not_skip_last_harvest_in_multi_cycle(self):
        for value in (False,True):
            with self.subTest(value=value):
                steps=[('plant',plant()),('harvest',harvest())]*2
                r,a,_,_=self.run_cycle(2,False,steps,harvest_after_single=value)
                self.assertEqual(a,['plant','harvest']*2)
                self.assertEqual(r['completed_cycles'],2)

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
