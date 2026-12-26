"""Thin ordinary-opening adapter around the authoritative UMAA recognizer."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from core.auto_trainer.cut_restart_route import button_boxes, visible_control
from scripts.ug_parent_one_turn_pipeline import _atomic_write_json


def _read_outfit_line(crop):
    from core.auto_trainer.cut_condition_probe import _default_ocr_reader
    from core.auto_trainer.frame_safety import RapidOCRTextReaderError
    try:
        return _default_ocr_reader().read_line(crop)
    except RapidOCRTextReaderError:
        return '', 0.


class OrdinaryTraineeSelection:
    # Each pass owns its counters. Even two fully exhausted passes leave room
    # for the next setup screens under the route's 512-step outer bound.
    MAX_SWIPES = 32
    MAX_INSPECTIONS = 180

    def __init__(self, variant, d1_root, *, observer=None):
        self.variant, self.d1_root=variant,Path(d1_root)
        self.observer=observer or self.observe
        self.inspected=set()
        self.scans=0
        self.inspections=0
        self.fast_scan_complete=False
        self.full_from_top=False
        self.scroll_before=None
        self.reverse=False
        self.confirmed=False

    def submitted(self, observed):
        if not observed.get('trainee_action'):
            return
        if observed['state']=='continue_trainee':
            self.confirmed=True
        elif observed['state']=='inspect_trainee':
            self.inspections+=1
            self.inspected.add(tuple(observed['candidate_point']))
        elif observed['state']=='scroll_trainees':
            self.scans+=1
            self.scroll_before=observed['trainee_observation'].get('signature')

    def _begin_full_scan(self, *, from_top):
        self.fast_scan_complete=True
        self.full_from_top=from_top
        self.scans=self.inspections=0
        self.reverse=False
        self.inspected.clear()

    def observe(self, source, tokens):
        worker=Path(__file__).resolve().parents[2]/'scripts/larc_d1_trainee_observer.py'
        token_file=Path(source).with_suffix('.trainee-tokens.json')
        try:
            _atomic_write_json(token_file,tokens)
        except OSError:
            with tempfile.TemporaryDirectory(prefix='uma-trainee-obs-') as tmp:
                tmp_tokens=Path(tmp)/'tokens.json'
                _atomic_write_json(tmp_tokens,tokens)
                result=subprocess.run([sys.executable,str(worker),'--d1-root',str(self.d1_root),
                    '--image',str(source),'--tokens',str(tmp_tokens),'--variant',self.variant],
                    stdin=subprocess.DEVNULL,capture_output=True,text=True,encoding='utf-8',timeout=30,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                if result.returncode:
                    raise ValueError('ordinary_trainee_observer_failed')
                return json.loads(result.stdout)
        result=subprocess.run([sys.executable,str(worker),'--d1-root',str(self.d1_root),
            '--image',str(source),'--tokens',str(token_file),'--variant',self.variant],
            stdin=subprocess.DEVNULL,capture_output=True,text=True,encoding='utf-8',timeout=30,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if result.returncode:
            raise ValueError('ordinary_trainee_observer_failed')
        return json.loads(result.stdout)

    def analyze(self, source, image, tokens, scale=1):
        text=''.join(token['text'] for token in tokens)
        if not any(label in text for label in ('育成优俊少女选择','选择育成优俊少女',
                                               '养成优俊少女选择','选择养成优俊少女')):
            return None
        from core.autonomous_training.trainee import fast_portrait_keys, same_trainee_list, trainee_swipe, with_outfit_title
        if self.observer == self.observe and image is not None:
            from core.auto_trainer.cut_condition_probe import ocr_tokens
            # Supplement before the isolated worker so a missing label never
            # needs a second subprocess and portrait search on the same frame.
            tokens = with_outfit_title(image, tokens, _read_outfit_line, read_strip=ocr_tokens)
        observed = self.observer(source, tokens)
        common={'next_phase':'setup','trainee_action':True,'trainee_observation':observed}
        if observed.get('selected_variant')==self.variant:
            point=visible_control(tokens,button_boxes(image),{'继续','下一步'})
            if point is None:
                return {**common,'state':'wait','reason':'trainee_select_content_loading'}
            return {**common,'state':'continue_trainee','reason':'exact_ordinary_trainee_selected',
                'center':[round(value*scale) for value in point]}
        exhausted = {**common,'state':'unknown','reason':'ordinary_trainee_not_found_after_bounded_scan'}
        signature=observed.get('signature')
        if self.scroll_before is not None and signature:
            unchanged = same_trainee_list(self.scroll_before, signature)
            self.scroll_before=None
            if unchanged:
                if self.fast_scan_complete and (self.reverse or self.full_from_top):
                    return exhausted
                if self.reverse:
                    self._begin_full_scan(from_top=True)
                else:
                    self.reverse=True
            else:
                self.inspected.clear()
        cards=[item for item in observed.get('candidates',[]) if item.get('confidence',0)>=.90]
        if not self.fast_scan_complete and (
                self.scans >= self.MAX_SWIPES or self.inspections >= self.MAX_INSPECTIONS
                or (cards and not any('portrait_score' in item for item in cards))):
            self._begin_full_scan(from_top=False)
        if self.inspections >= self.MAX_INSPECTIONS:
            return exhausted
        if self.fast_scan_complete:
            candidate=next((item for item in cards if tuple(item['point']) not in self.inspected), None)
        else:
            hints=fast_portrait_keys(cards, range(len(cards)), inspected_points=self.inspected)
            candidate=cards[hints[0]] if hints else None
        if candidate is not None:
            return {**common,'state':'inspect_trainee','reason':'inspect_ordinary_trainee_hint',
                'candidate_point':candidate['point'],
                'center':[round(value*scale) for value in candidate['point']]}
        if self.scans>=self.MAX_SWIPES:
            return exhausted
        if not self.fast_scan_complete and self.scans>=self.MAX_SWIPES//2:
            self.reverse=True
        swipe = trainee_swipe(self.reverse)
        return {**common,'state':'scroll_trainees','reason':'search_ordinary_trainee',
            'gesture':[round(value*scale) for point in (swipe['point'],swipe['end']) for value in point], 'duration_ms':400}
