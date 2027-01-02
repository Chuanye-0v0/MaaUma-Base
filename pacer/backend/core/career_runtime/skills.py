"""Read a terminal identity in the current UI, then invoke D1 through the shared session."""
from __future__ import annotations

import hashlib
from itertools import islice
import json
from pathlib import Path
import re
import time

from .screen import Hold, Page, read_pair


def terminal_identity(eyes, p, name):
    """The same visible HUD can supply D1's optional prior-identity cross-check."""
    boxes=[(471,723,582,756),(590,723,699,756),(471,756,582,790),(590,755,699,790)]
    crops=boxes+[(r-37,y+1,r-7,b-2) for _,y,r,b in boxes]
    values=eyes.read(p.im,crops,.77)
    grades={}
    for i,style in enumerate(('领跑','跟前','居中','后追')):
        line=values[i]
        if not line:
            # A clipped style + rank can fall just below the OCR threshold.
            # Keep both the full label and the independent grade check.
            x,y,r,b=boxes[i]
            line=read_pair(eyes,p.im,[(x-2,y-3,r+2,b+3),(x-3,y-3,r+3,b+3)],.90)
            if not line:
                return None
        full=re.fullmatch(style+r'(SS|[SABCDEFG])',line)
        if not full:
            return None
        grade=values[i+4]
        if not grade:
            # The grade sits left of the label box's right edge. Tighten only
            # an unreadable crop, never vote away a conflicting grade.
            _,y,r,b=boxes[i]
            cy=(y+b)//2
            narrow=eyes.read(p.im,[(r-d-12,cy-14,r-d+12,cy+14) for d in (31,33)],.82)
            if narrow!=[full[1],full[1]]:
                return None
        elif grade!=full[1]:
            return None
        grades[style]=full[1]
    if not p.has(re.escape(name),691,1000,0,345):
        return None
    return dict(name=name,run_styles=grades)


def _previous_pt_reading_only(report):
    """The last verified batch is authoritative over earlier HUD readings."""
    notes = report.get('diagnostics')
    left = report.get('remaining_skill_points')
    after = report.get('after')
    return (isinstance(notes, list) and bool(notes)
            and all(isinstance(item, dict) and set(item) == {'previous_points_reading'} for item in notes)
            and type(left) is int and left >= 0 and isinstance(after, dict)
            and after.get('current_skill_points') == left)


def _probe_record(path):
    """Read only a small, regular receipt under an already bound run."""
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError('invalid probe receipt')
    with path.open('rb') as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError('oversize probe receipt')
    return json.loads(raw)


def _failed_points_frame(runner, report, batch, started):
    """Recover the last observation of this pre-input probe, never a prior batch."""
    import cv2
    import numpy as np
    try:
        root = runner.log.root.resolve() / 'learn'
        turn, serial = runner.state['turn'], runner.dev.serial
        reports = report.get('batches')
        if (not isinstance(reports, list) or not reports or batch != f'batch_{len(reports):03d}'
                or report.get('scenario') != 'uaf' or report.get('device') != serial
                or report.get('run_session_id') != root.name or report.get('turn_index') != turn
                or report.get('ready_to_finish') is not False):
            return None
        path = Path(reports[-1])
        folder = path.parent
        if (path.name != 'worker_report.json' or folder.name != batch or folder.parent.parent != root
                or not re.fullmatch(r'skills|s[0-9]{0,4}', folder.parent.name)):
            return None
        session = _probe_record(root / 'session' / 'terminal_skills.json')
        if (session.get('status') != 'pending' or session.get('worker_report_path') != str(path)
                or session.get('report_path') != str(folder.parent / 'report.json')
                or session.get('device') != serial or session.get('turn_index') != turn
                or session.get('run_session_id') != root.name):
            return None
        worker = _probe_record(path)
        if (worker.get('schema_version') != 'larc_d1_skill_batch.v1' or worker.get('ok') is not False
                or worker.get('stage') != 'loading' or worker.get('input_may_have_occurred') is not False
                or worker.get('reason') != 'ValueError:fresh_terminal_not_verified'
                or worker.get('endpoint') != serial or worker.get('turn_index') != turn
                or worker.get('run_session_id') != root.name or worker.get('run_root') != str(root)
                or worker.get('output_dir') != str(folder) or (folder / 'transaction').exists()
                or any(k in worker for k in ('before', 'learning_result', 'purchase_executed', 'confirmation_opened'))
                or worker.get('turn_id') != f'{root.name}_turn{turn}_terminal_{batch}'):
            return None
        capture = folder / 'capture'
        if capture.resolve(strict=True) != capture:
            return None
        files = list(islice(capture.iterdir(), 13))
        # Exactly six read-only attempts with paired observations and frames.
        records = sorted(p for p in files if re.fullmatch(r'[0-9]{19}\.json', p.name))
        if len(records) != 6 or set(files) != set(records) | {p.with_suffix('.png') for p in records}:
            return None
        obs = _probe_record(records[-1])
        path = records[-1].with_suffix('.png')
        stamp = obs.get('captured_at_unix_ms')
        if (obs.get('endpoint') != serial or obs.get('page') != 'finish_ready'
                or obs.get('screenshot_path') != str(path) or path.resolve(strict=True) != path
                or not path.is_file() or type(stamp) is not int or stamp < started
                or not 0 <= int(time.time()*1000) - stamp <= 30000
                or obs.get('current_skill_points') is not None or obs.get('dangerous_resource_flags')
                or set(obs['actions']) != {'open_skills', 'finish_training'}
                or obs['finish_summary'].get('name') != runner.plan['name']):
            return None
        with path.open('rb') as stream:
            raw = stream.read(4*1024*1024 + 1)
        if (len(raw) > 4*1024*1024 or not raw.startswith(b'\x89PNG\r\n\x1a\n')
                or raw[16:24] != b'\x00\x00\x02\xd0\x00\x00\x05\x00'
                or hashlib.sha256(raw).hexdigest() != obs.get('frame_sha256')):
            return None
        image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        if image is None or image.shape != (1280, 720, 3):
            return None
        page = Page(image, runner.eyes.scan(image))
        if (page.has('^养成结束确认$',0,89) and page.has('养成结束',954,1165,341,697)
                and page.has('^技能$',900,1220,40,350)
                and page.has(re.escape(runner.plan['name']),691,1000,0,345)
                and not page.has('账号|登录|密码|验证码|充值|支付|购买|重试|协议|聊天|昵称|其他设备')):
            return image
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, RecursionError, cv2.error):
        pass  # Diagnostic evidence cannot authorize input or replace the original failure.
    return None


def _latest_worker_frame(runner, report, started, *, batch=None):
    """Best-effort recovery of the newest safe 720x1280 PNG inside the last skill batch."""
    import cv2
    import numpy as np
    try:
        root = (runner.log.root / 'learn').resolve()
        # A later failed worker is appended to batches while final_worker_report_path
        # still points to the previous successful purchase.
        batches = report.get('batches')
        worker_report = batches[-1] if isinstance(batches, list) and batches else report.get('final_worker_report_path')
        if not worker_report:
            return None
        folder = Path(worker_report).parent.resolve(strict=True)
        if (not re.fullmatch(r'batch_[0-9]{3,4}', folder.name) or not folder.is_relative_to(root)
                or (batch is not None and folder.name != batch)):
            return None
        min_mtime = (started / 1000.0 - 5.0) if type(started) in (int, float) and started > 0 else 0.0
        candidates = []
        for idx, path in enumerate(folder.rglob('*.png')):
            if idx >= 200:
                break
            try:
                if path.resolve(strict=True) != path or not path.is_file():
                    continue
                stat = path.stat()
                if stat.st_size > 4 * 1024 * 1024 or (min_mtime and stat.st_mtime < min_mtime):
                    continue
                candidates.append((stat.st_mtime, path))
            except OSError:
                continue
        for _, path in sorted(candidates, key=lambda item: item[0], reverse=True):
            with path.open('rb') as stream:
                raw = stream.read(4 * 1024 * 1024 + 1)
            if (len(raw) > 4 * 1024 * 1024 or not raw.startswith(b'\x89PNG\r\n\x1a\n')
                    or raw[16:24] != b'\x00\x00\x02\xd0\x00\x00\x05\x00'):
                continue
            image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
            if image is None or image.shape != (1280, 720, 3):
                continue
            page = Page(image, runner.eyes.scan(image))
            if page.has('账号|登录|密码|验证码|充值|支付|购买|协议|聊天|昵称|其他设备'):
                continue
            return image
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, RecursionError, cv2.error):
        pass
    return None


class TerminalSkills:
    def skill_rules(self):
        return self.plan.get('skill_rules')

    def run_terminal_session(self,p, *, resume_from_skills=False):
        from scripts.skill_learning_session import run_listed_terminal
        snapshot=self.terminal_list()
        target=self.skill_target()
        self.log.check()
        identity=None if resume_from_skills else terminal_identity(self.eyes,p,self.plan['name'])
        self.log.event('skill-session',message='终局学技 · 按清单扫描全表，购买后复核剩余 Pt')
        self.save(skills_started=True)
        active_batch = None
        def retry(code,points,excluded):
            label={
                'multi_review_target_missing':'同页技能未全部核实',
                'planned_row_identity_mismatch':'技能行未对上',
                'planned_row_price_mismatch':'技能价格变化',
                'planned_row_discount_mismatch':'技能折扣变化',
                'current_skill_points_drift':'勾选后点数未对上',
                'fresh_page_capture_failed':'技能页读取失败',
                'prepare_failed':'技能列表未扫全',
            }.get(code,'技能勾选未确认')
            balance=f' · 已核实未扣点，剩余 {points} Pt' if type(points) is int else ''
            action='暂时跳过重复失败项再扫' if excluded else '重新扫表'
            self.log.event('skill-retry',code=code,message=f'{label}{balance} · {action}')
        def progress(batch,remaining):
            nonlocal active_batch
            self.log.check()
            if self.scenario == 'uaf' and isinstance(batch, str) and re.fullmatch(r'batch_[0-9]{3,4}', batch):
                active_batch = batch, int(time.time()*1000)
                # The child owns the screen now. Do not attach our entry HUD
                # to a later failure after a purchase or a page change.
                self.dev.last_frame = None
            desc=f'剩余 {remaining} Pt' if remaining is not None else '核对当前技能点'
            self.log.event('skill-batch',batch=batch,message=f'共用技能执行器 · {batch} · {desc}')
        report,code=run_listed_terminal(
            self.log.root/'learn',scenario=self.scenario,endpoint=self.dev.serial,turn=self.state['turn'],
            skill_list=snapshot,adb_path=self.dev.adb,target=target,observed_identity=identity,
            rules=self.skill_rules(),on_batch=progress,on_retry=retry,
            spend_down=self.plan.get('spend_down') is True,
            resume_from_skills=resume_from_skills,
            retry_unconfirmed=getattr(self,'retry_unconfirmed',False))
        batch, started = active_batch or (None, 0)
        if code or not report.get('ready_to_finish'):
            msg=report.get('stop_reason')
            if not isinstance(msg, str):
                msg='未收到可确认回执'
            step=report.get('failed_step')
            self.log.event('skill-block', reason=msg, failed_step=step,
                           failed_detail_code=report.get('failed_detail_code'))
            if 'race_skill_preference_failed:' in msg:
                stage = f'第 {int(active_batch[0][6:])} 批' if active_batch else '本批'
                detail = '组合计算达到上限' if msg.endswith(':optimizer_state_limit_exceeded') else '购技计划未生成'
                raise Hold(f'{stage}学技{detail}，本批未提交购买，已保留此前回执')
            if resume_from_skills and ('terminal_skill_pending_requires_review' in msg
                    or 'terminal_skill_readonly_resume_unverified' in msg):
                raise Hold('未核实本局上次学技是否仅扫描，请检查已学技能和剩余 Pt，不会重复购买')
            if active_batch and msg == ('terminal_skill_stopped:ValueError:terminal_skill_worker_failed:'
                                        'ValueError:fresh_terminal_not_verified'):
                self.dev.last_frame = _failed_points_frame(self, report, batch, started)
                detail = ('多次读取后仍未核实剩余技能点' if self.dev.last_frame is not None
                          else '未核实养成结束页或剩余技能点')
                raise Hold(f'第 {int(batch[6:])} 批学技前{detail}，已保留购买回执')
            # A malformed pre-input probe must not bypass _failed_points_frame.
            if self.dev.last_frame is None and 'fresh_terminal_not_verified' not in msg:
                self.dev.last_frame = _latest_worker_frame(self, report, started, batch=batch)
            if batch and msg == 'terminal_skill_stopped:ValueError:terminal_skill_worker_timeout':
                raise Hold(f'第 {int(batch[6:])} 批学技执行超时，请核对勾选、已学技能和剩余 Pt')
            if batch and msg.startswith('terminal_skill_stopped:ValueError:terminal_skill_worker_failed:RuntimeError:'):
                detail = {
                    'skill_bottom_settlement_unverified': '技能列表到底后仍未稳定',
                    'skill_scroll_unverified_after_adb_255': '未核实技能列表滑动结果',
                    'skill_cart_frame_unreadable': '未读到技能购物车截图',
                    'connection_wait_timeout': '游戏仍在连接中',
                }.get(msg.removeprefix('terminal_skill_stopped:ValueError:terminal_skill_worker_failed:RuntimeError:'))
                if detail:
                    raise Hold(f'第 {int(batch[6:])} 批学技暂停，{detail}，请核对当前勾选和剩余 Pt')
            if batch and (msg == 'terminal_skill_stopped:ValueError:terminal_skill_worker_failed:in_progress'
                          or msg.startswith('terminal_skill_stopped:ValueError:terminal_skill_worker_missing_report:')):
                raise Hold(f'第 {int(batch[6:])} 批学技未收到完整回执，请核对勾选、已学技能和剩余 Pt')
            raise Hold('共用学技暂未完成，已保留现场和购买回执')
        if report.get('ready_reason')=='degraded_terminal_skill_selection_skipped':
            diag = report.get('selection_diagnostics')
            if isinstance(diag, dict):
                self.log.event('skill-selection-diag', **{
                    k: diag[k] for k in ('code', 'stage', 'batch', 'skill_name',
                                         'expected_pt', 'observed_pt', 'retry_count',
                                         'undo_status', 'excluded_count', 'error_detail')
                    if k in diag
                })
            if self.dev.last_frame is None:
                self.dev.last_frame = _latest_worker_frame(self, report, started, batch=batch)
            if report.get('unconfirmed_retry_available') is True:
                raise Hold('已撤销勾选且 Pt 未扣。点「继续原局」或「继续本轮」可核对余额并重扫一次')
            if report.get('unconfirmed_recoveries'):
                raise Hold('重扫后仍未确认技能行，请人工核对，不再重扫')
            if getattr(self,'retry_unconfirmed',False) and not resume_from_skills and not identity:
                raise Hold('养成结束页的角色或跑法适性未读全，无法核对原局，未重新购技')
            raise Hold('技能行定位未通过，无法核实本批撤销与余额，请人工核对，不会重买')
        if report.get('degraded_reason') or (report.get('diagnostics') and not _previous_pt_reading_only(report)):
            raise Hold('技能结算出现不一致，留在当前页面核对，不自动作废点数')
        if report.get('diagnostics'):
            self.log.event('terminal-balance-ocr', message='先前的 Pt 读数有差异，按本次已核实的学技余额继续')
        left=report.get('remaining_skill_points')
        self.save(skills_done=True,remaining_pt=left)
        self.log.event('skill-done',message='技能核对完成'+(f' · 剩余 {left} Pt' if left is not None else ''))
        return True
