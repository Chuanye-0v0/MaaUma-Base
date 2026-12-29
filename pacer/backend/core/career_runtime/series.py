"""Shared career-series lifecycle. No ADB calls or scenario-specific page names."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

from core.career_batch import normalize


def make_batch(root, limit):
    limit=normalize({'max_careers':limit})['max_careers']
    root=Path(root).resolve()
    return dict(max_careers=limit,started=1,completed=0,current_run_id=root.name,
                runs=[dict(run_id=root.name,run_root=str(root),status='created')],
                tp_items_used=0,carrots_used=0,refill_policy='ordinary_opening_no_automatic_refill')


def completed_once(batch, report):
    row=batch['runs'][-1]
    if row['run_id']!=report.get('run_session_id'):
        raise ValueError('结算记录与当前育成不匹配')
    if row['status']!='completed':
        row.update(status='completed',completion={'reason':report.get('stop_reason'),
                    'output':report.get('output'),'run_id':row['run_id']})
        batch['completed']+=1


def stopped_early(batch):
    return (type(batch.get('stopped_after')) is int and 0<batch['stopped_after']==batch['completed']
            and batch['runs'][-1]['status']=='completed')


def drive_series(owner):
    """A stop, a technical failure and an acknowledged completion are distinct."""
    report={}
    while True:
        batch=owner.current()
        if batch['completed']==batch['max_careers'] or stopped_early(batch):
            return {**report,'status':'completed','career_complete':True,
                    'stop_reason':'stop_after_current' if stopped_early(batch) else 'career_batch_completed',
                    'career_batch':deepcopy(batch)},0
        owner.checkpoint(batch)
        before=batch['completed']
        owner.prepare()
        batch=owner.current()
        if batch['completed']==batch['max_careers'] or stopped_early(batch):
            continue
        row=batch['runs'][-1]
        if row['status']=='completed':
            if batch['completed']<=before:
                raise ValueError('下一局的开局记录尚未建立')
            continue
        run_id=row['run_id']
        owner.mark('running')
        try:
            report,code=owner.run(Path(row['run_root']))
        except Exception:
            if owner.current()['runs'][-1]['status']!='completed':
                owner.mark('stopped')
            raise
        if code or not (report.get('career_complete') is True or report.get('status')=='completed'):
            if owner.current()['runs'][-1]['status']!='completed':
                owner.mark('stopped')
            return {**report,'career_batch':deepcopy(owner.current())},code
        if report.get('run_session_id')!=run_id:
            raise ValueError('育成结果不属于当前局')
        owner.finish(report)
        if owner.current()['completed']<=before:
            raise ValueError('育成完成凭据没有写入，禁止重复开局')


def plan_key(plan,serial):
    body=json.dumps([serial,plan],sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False)
    return sha256(body.encode()).hexdigest()


class PortraitSeries:
    """Adapter for scenarios using the portrait runtime. A plan is immutable per series."""
    def __init__(self,log,serial,plan,play,*,resume):
        self.log,self.serial,self.play=log,serial,play
        self.root=log.root.resolve()
        self.plan=deepcopy(plan)
        self.key=plan_key(plan,serial)
        self.limit=normalize(plan.get('career_batch'))['max_careers']
        exists=(self.root/'series.json').exists()
        if not resume:
            if exists or (self.root/'state.json').exists():
                raise ValueError('请通过继续按钮恢复当前育成')
            self.batch=make_batch(self.root,self.limit)
            log.save('plan.json',self.plan)
            self._save()
        elif exists:
            state=log.load('series.json')
            if (state.get('schema')!='maauma.career.series.v1' or state.get('endpoint')!=serial
                    or state.get('plan_key')!=self.key):
                raise ValueError('原局与控制器或本轮方案不匹配')
            self.batch=state['career_batch']
            self._verify()
        elif self.limit==1 and (self.root/'state.json').exists():
            # Old single-career snapshots remain single. Never recompile from the new UI.
            self.batch=make_batch(self.root,1)
            self.batch['runs'][0]['status']='stopped'
        else:
            raise ValueError('没有本轮运行记录')

    def _folder(self,index):
        return self.root if index==1 else self.root/f'round-{index:04d}'

    def _verify(self):
        batch=self.batch
        rows=batch.get('runs') or []
        if (not 1<=len(rows)<=self.limit or batch.get('started')!=len(rows)
                or batch.get('max_careers')!=self.limit or batch.get('current_run_id')!=rows[-1].get('run_id')
                or batch.get('completed')!=sum(row.get('status')=='completed' for row in rows)):
            raise ValueError('连续育成进度不一致，已保留本轮')
        for i,row in enumerate(rows,1):
            root=self._folder(i)
            if (root.resolve()!=root or row.get('run_id')!=root.name
                    or row.get('status') not in ('running','created','stopped','completed')
                    or (i<len(rows) and row['status']!='completed')):
                raise ValueError('连续育成目录或状态不一致')
            # Run identity is stable when the enclosing installation moves.
            # Never follow a saved path into a different installation.
            row['run_root']=str(root)
            if row['status']=='completed':
                if self._receipt(root) is None:
                    raise ValueError('找不到本轮已完成的结算回执')
                if isinstance(row.get('completion'),dict):
                    row['completion']['output']=str(root/'complete.json')

    def _save(self):
        if any((self.plan.get('tp_budget') or {}).values()):
            self.batch['refill_policy']='budgeted_opening'
            used={'tp_items':0,'carrots':0}
            for index in range(1,self.batch['started']+1):
                state=self._folder(index)/'state.json'
                if not state.is_file():
                    continue
                debit=json.loads(state.read_bytes()).get('entry_refill')
                if debit and debit.get('verified') is True:
                    used[debit['kind']]+=debit['amount']
            self.batch.update(tp_items_used=used['tp_items'],carrots_used=used['carrots'])
        self.log.save('series.json',dict(schema='maauma.career.series.v1',endpoint=self.serial,
                      plan_key=self.key,career_batch=self.batch))

    def _receipt(self,root):
        marker=root/'complete.json'
        if not marker.exists():
            return None
        doc=json.loads(marker.read_bytes())
        state=json.loads((root/'state.json').read_bytes())
        if (doc.get('plan_key')!=self.key or doc.get('run_session_id')!=root.name
                or doc.get('endpoint')!=self.serial or doc.get('final_page')!='home'
                or doc.get('career_complete') is not True or state.get('done') is not True
                or state.get('pending') or not state.get('key') or doc.get('state_key')!=state['key']
                or state.get('owner_plan_key')!=self.key or state.get('endpoint')!=self.serial or state.get('final_page')!='home'):
            raise ValueError('本次结算未确认，停止连开')
        return dict(doc,output=str(marker))

    def current(self):
        return self.batch

    def checkpoint(self,batch):
        self.log.check()

    def confirm_manual_finish(self,index,state_key,verify_home):
        """Commit one stopped final round under the controller lock, before drive_series."""
        self.log.check()
        root=self._folder(index)
        row=self.batch['runs'][-1]
        state_path=root/'state.json'
        if (index!=self.batch['started'] or index!=self.batch['completed']+1
                or row['status']!='stopped' or row['run_id']!=root.name
                or not state_path.is_file() or state_path.resolve()!=state_path):
            raise ValueError('手动收尾只适用于当前已停止的一局，请刷新本轮记录')

        def read_current():
            # The same plan and policy legitimately yield the same state key
            # across rounds. Check the original series and folder as well.
            saved=self.log.load('series.json')
            if ((self.root/'discarded.flag').exists() or (root/'complete.json').exists()
                    or saved.get('career_batch')!=self.batch or saved.get('endpoint')!=self.serial
                    or saved.get('plan_key')!=self.key or self.log.load('plan.json')!=self.plan
                    or (root/'plan.json').is_file() and json.loads((root/'plan.json').read_bytes())!=self.plan):
                raise ValueError('本轮目录、进度或方案已变化，未登记手动收尾')
            return json.loads(state_path.read_bytes())

        state=read_current()
        if (state.get('key')!=state_key or state.get('entered') is not True
                or state.get('finishing') is not True or state.get('done') or state.get('manual_finish')
                or state.get('owner_plan_key',self.key)!=self.key or state.get('endpoint',self.serial)!=self.serial):
            raise ValueError('本局记录不匹配或尚未到终局，未登记手动收尾')
        verify_home(root,deepcopy(self.plan),state)
        if state!=read_current():
            raise ValueError('核对主页时本局记录已变化，请刷新后重试')
        self.log.check()
        # Retain the last submitted action as historical evidence only. No
        # simulated advance, skill ledger, factor choice, or resource receipt.
        prior=dict(source='user_confirmed_home',series_id=self.root.name,round=index,
                   previous_pending=state.get('pending'))
        state.update(manual_finish=prior,pending=None,done=True,final_page='home',
                     endpoint=self.serial,owner_plan_key=self.key)
        from .device import atomic_write,dumps
        atomic_write(state_path,dumps(state).encode('utf8'))
        self.finish(self._seal(root,state))

    def prepare(self):
        batch=self.batch
        n=batch['started']
        root=self._folder(n)
        if batch['runs'][-1]['status']!='completed':
            receipt=self._receipt(root)
            if receipt:
                self.finish(receipt)
            elif (root/'state.json').exists():
                state=json.loads((root/'state.json').read_bytes())
                if state.get('done'):
                    # A crash between returning home and writing complete.json.
                    if (state.get('endpoint')!=self.serial or state.get('owner_plan_key')!=self.key
                            or state.get('final_page')!='home' or state.get('pending')):
                        raise ValueError('上局结算证据不足，已停止连开')
                    self.finish(self._seal(root,state))
        if self._stop_after_current() or batch['completed']>=self.limit or batch['runs'][-1]['status']!='completed':
            return
        self.log.check()
        root=self._folder(n+1)
        if root.exists():
            raise ValueError('下一局目录已存在，不会覆盖或重复执行')
        batch.update(started=n+1,current_run_id=root.name)
        batch['runs'].append(dict(run_id=root.name,run_root=str(root),status='created'))
        self._save()

    def mark(self,status):
        self.batch['runs'][-1]['status']=status
        self._save()

    def _seal(self,root,state):
        if (state.get('done') is not True or state.get('pending') or not state.get('key')
                or state.get('final_page')!='home' or state.get('endpoint')!=self.serial
                or state.get('owner_plan_key')!=self.key):
            raise ValueError('尚未确认结算并返回主页，不计入已完成局数')
        from .device import atomic_write,dumps
        doc=dict(schema='maauma.career.completed.v1',run_session_id=root.name,endpoint=self.serial,plan_key=self.key,
                 state_key=state['key'],final_page='home',career_complete=True,stop_reason='home_verified',
                 output=str(root/'complete.json'))
        if state.get('manual_finish'):
            doc.update(stop_reason='manual_finish_home_verified',manual_finish=state['manual_finish'])
        atomic_write(root/'complete.json',dumps(doc).encode('utf-8'))
        return doc

    def run(self,root):
        self.log.check()
        n=self.batch['started']
        if root!=self._folder(n) or root.resolve()!=root:
            raise ValueError('运行目录与本轮不一致')
        self.log.event('career-start',index=n,total=self.limit,message=f'第 {n}/{self.limit} 局 · 核对本局进度')
        state=self.play(root,deepcopy(self.plan),not (root/'state.json').exists(),n)
        return self._seal(root,state),0

    def _stop_after_current(self):
        if self.batch['runs'][-1]['status']!='completed' or not (self.root/'stop-after.flag').is_file():
            return False
        self.batch['stopped_after']=self.batch['completed']
        self._save()
        return True

    def finish(self,report):
        previous=self.batch['completed']
        completed_once(self.batch,report)
        self._stop_after_current()
        self._save()
        prefix='已登记手动收尾 · ' if report.get('manual_finish') else ''
        self.log.event('career-complete',completed=self.batch['completed'],total=self.limit,
                       message=prefix+f"已完成 {self.batch['completed']}/{self.limit} 局")
        if self.batch['completed'] != previous and not report.get('manual_finish'):
            self._notify_completion(report)

    def _notify_completion(self, report):
        # The series has already committed the home receipt. A notification
        # cannot retry a game action or make the next career conditional on I/O.
        try:
            from .notices import send_outcome
            index = self.batch['completed']
            root = self._folder(index)
            state = json.loads((root/'state.json').read_bytes())
            has_plan = bool(self.plan.get('factor_plan'))
            if ((has_plan and not state.get('factor_submitted')) or not state.get('done') or state.get('pending')
                    or state.get('key') != report.get('state_key') or state.get('final_page') != 'home'
                    or report.get('career_complete') is not True or report.get('final_page') != 'home'):
                return
            result = send_outcome('career_completed', scenario=state.get('scenario'),
                selection=state.get('factor_result') if has_plan else None, require_factors=has_plan,
                index=index, total=self.limit, finished_at=(root/'complete.json').stat().st_mtime,
                dedupe_key=f'career:{self.root.name}:{index}:factor-results')
            if result:
                self.log.event('factor-notification' if has_plan else 'career-notification',
                               index=index, status=result['status'],
                               message=('因子明细 · ' if has_plan else '育成完成通知 · ')+result['message'])
        except Exception:
            return


def unfinished(folder):
    """Used before acquiring a new run on an already locked endpoint."""
    folder=Path(folder)
    if (folder/'discarded.flag').is_file():
        return False
    def read(name):return json.loads((folder/name).read_bytes())
    if (folder/'series.json').is_file():
        batch=read('series.json')['career_batch']
        return not stopped_early(batch) and batch['completed']!=batch['max_careers']
    return (folder/'state.json').is_file() and read('state.json').get('done') is not True
