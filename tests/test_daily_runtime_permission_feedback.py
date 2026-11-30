# Public synthetic regression; no device, account, real report or installation access.
import importlib.util,json,sys,tempfile,unittest,os
from pathlib import Path

BASE = Path(__file__).resolve().parents[1] / 'backend'
m = None

def startup(**more):
    return {'schema_version':m.TASK_LAUNCH_FAILURE_SCHEMA,'stage':'preflight','reason':'daily_runtime_access_denied','scope':'runs/queue-generation.txt','failed_at':'2030-01-01T01:00:00+00:00',**more}

def write_pointer(root,value):
    p=root/m.TASK_LAUNCH_FAILURE_POINTER;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(value),encoding='utf8')

class PermissionFeedbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global m
        cls._path = list(sys.path)
        cls._is_relevant = staticmethod(lambda name: name.split('.', 1)[0] in {'core', 'desktop', 'config', 'scripts'})
        cls._saved = {name: module for name, module in sys.modules.copy().items() if cls._is_relevant(name)}
        for name in cls._saved:
            sys.modules.pop(name, None)
        sys.path.insert(0, str(BASE))
        try:
            m = __import__('desktop.maauma_error_feedback', fromlist=['*'])
            assert Path(m.__file__).resolve() == BASE / 'desktop/maauma_error_feedback.py'
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        global m
        m = None
        for name in list(sys.modules):
            if cls._is_relevant(name):
                sys.modules.pop(name, None)
        sys.modules.update(cls._saved)
        sys.path[:] = cls._path

    def test_startup_without_runs_is_submit_ready_locally(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);write_pointer(root,startup(private_path=r'E:\Sensitive\login',token='must-not-leak'))
            self.assertFalse((root/'runs').exists())
            r=m.prepare_task_failure(root,{'app_version':'1.2.3'}); self.assertTrue(r['ok']); self.assertIsNone(r['job_id']); self.assertIn('运行目录不可写',r['preview_text']);self.assertIn('尚未启动（无任务记录）',r['preview_text']);self.assertIn('runs/queue-generation.txt',r['preview_text']);self.assertNotIn('must-not-leak',r['preview_text']);self.assertNotIn('Sensitive',r['preview_text']);self.assertFalse((root/'runs').exists())
    def test_invalid_startup_fields_never_reported(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            for extra in ({'scope':'path-to-private-config'}, {'reason':'private-path'}, {'stage':'random-stage'}):
                write_pointer(root,startup(**extra))
                with self.assertRaises(m.FeedbackError):m.prepare_task_failure(root,{'app_version':'1.2.3'})
    def test_malformed_date_dropped(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);write_pointer(root,startup(failed_at='unrelated_user_secret'));r=m.prepare_task_failure(root,{})
            self.assertIn('失败时间：未记录',r['preview_text']);self.assertNotIn('unrelated_user_secret',r['preview_text'])
    def test_real_new_worker_replaces_startup_latest_without_mixing(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);write_pointer(root,startup());first=m.prepare_task_failure(root,{})
            m.record_task_failure(root,'plant',{'ok':False,'reason':'known_worker_failure'},'job-live',failed_at='2030-01-01T01:01:00+00:00')
            later=m.prepare_task_failure(root,{});self.assertEqual(later['job_id'],'job-live');self.assertIn('known_worker_failure',later['preview_text']);self.assertNotIn('任务尚未启动',later['preview_text'])
            old=m.prepare_task_failure(root,{'report_id':first['report_id']});self.assertEqual(first['preview_text'],old['preview_text']);self.assertIsNone(old['job_id'])
    def test_launch_after_real_worker_preserves_worker_evidence(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);m.record_task_failure(root,'plant',{'ok':False,'reason':'old_worker'},'job-old',failed_at='2030-01-01T00:55:00+00:00'); old=(root/m.TASK_FAILURE_POINTER).read_bytes();write_pointer(root,startup());r=m.prepare_task_failure(root,{});self.assertIsNone(r['job_id']);self.assertEqual((root/m.TASK_FAILURE_POINTER).read_bytes(),old);self.assertNotIn('old_worker',r['preview_text'])
    def test_newer_broken_pointer_does_not_submit_old_worker(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);m.record_task_failure(root,'plant',{'ok':False,'reason':'old_worker'},'job-old',failed_at='2030-01-01T00:55:00+00:00');write_pointer(root,startup());launch=root/m.TASK_LAUNCH_FAILURE_POINTER; launch.write_text('{ broken',encoding='utf8');os.utime(launch,(1893459900,1893459900))
            with self.assertRaises(m.FeedbackError) as error:m.prepare_task_failure(root,{})
            self.assertEqual(str(error.exception),'error_feedback_unavailable')
            m.record_task_failure(root,'harvest',{'ok':False,'reason':'new_worker'},'job-new',failed_at='2030-01-02T01:00:00+00:00');r=m.prepare_task_failure(root,{});self.assertEqual(r['job_id'],'job-new');self.assertIn('new_worker',r['preview_text'])
    def test_explicit_worker_job_does_not_use_preflight_pointer(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);write_pointer(root,startup());job=root/'runs/jobs/job-explicit/result.json';job.parent.mkdir(parents=True);job.write_text(json.dumps({'ok':False,'task':'plant','reason':'real_worker'}),encoding='utf8')
            r=m.prepare_task_failure(root,{'job_id':'job-explicit'});self.assertEqual(r['job_id'],'job-explicit');self.assertIn('real_worker',r['preview_text']);self.assertNotIn('preflight',r['preview_text'])

if __name__=='__main__':unittest.main()
