"""Private standalone Pacer host; legacy packages remain cut-only."""
import argparse
from copy import deepcopy
import json
import logging
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))


from scripts.larc_cut_standalone_host_parts.diagnostics import (
    capture_probe, runtime_capture_info, runtime_race_error,
)


def configure(path):
    path=Path(path).resolve()
    data=json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {}
    if not isinstance(data,dict):raise ValueError('连接配置必须是JSON对象。')
    port=data.get('adb_port',16384)
    if type(port) is not int or not 1<=port<=65535:raise ValueError('ADB端口请填写1～65535的整数。')
    backend=data.get('capture_backend','auto')
    # R1-R5 only supported adb, so that old default was not an explicit
    # choice against a native reader. Schema2 can still force ADB if needed.
    if data.get('schema_version',1)==1 and backend=='adb':backend='auto'
    if backend not in {'auto','adb','ldplayer','mumu'}:raise ValueError('截图模式应为auto、adb、ldplayer或mumu。')
    adb=data.get('adb_path','')
    if not isinstance(adb,str):raise ValueError('ADB路径应为文本。')
    if adb:
        value=Path(adb).expanduser()
        adb=str((path.parent/value).resolve() if not value.is_absolute() else value.resolve())
    os.environ.update(UMA_CUT_PORTABLE_ROOT=str(ROOT),UMA_CUT_CAPTURE_BACKEND=backend,
        UMA_ADB_PORT=str(port),UMA_ADB_PATH=adb,UMA_CUT_CONFIG_PATH=str(path),PYTHONDONTWRITEBYTECODE='1')
    # Legacy action/coordinate readers use config/... relative to cwd. This is
    # a dedicated child process, so anchor it once before loading the runner.
    os.chdir(ROOT)
    scratch=ROOT/'runs/runtime-temp';scratch.mkdir(parents=True,exist_ok=True)
    os.environ['TEMP']=os.environ['TMP']=str(scratch)
    from core.cut_portable_runtime import enable_unicode_image_paths
    enable_unicode_image_paths()
    return {'adb_path':adb,'adb_port':port,'capture_backend':backend}


def make_host(config):
    from core.cut_panel_presets import CutPanelPresets
    from scripts.larc_cut_standalone_host_parts.host import StandaloneHost
    from scripts.larc_umaa_cut import create_cut_control_service
    from core.auto_trainer.cut_runtime_license import LicensedRunControl
    from core import cut_portable_lease
    from desktop.cut_package_profile import pacer_center_enabled
    center_enabled=pacer_center_enabled(ROOT)
    endpoint=f"127.0.0.1:{config['adb_port']}"
    # Installed Python code lives under <application>/backend. Public builds run
    # open-source without online runtime gating via LicensedRunControl.
    application_root=ROOT.parent.resolve()
    # One restart retry for ready reports from an already-ended career.
    # Pending handoff pauses remain local; the client never uploads them.
    try:
        from core.auto_trainer.recognition_failure_archive import installed_application_root
        from desktop.recognition_failure_feedback import flush_async
        feedback_root=installed_application_root(application_root)
        if feedback_root is not None:
            flush_async(feedback_root)
    except Exception:
        logging.getLogger(__name__).warning("Could not flush queued feedback", exc_info=True)
    def licensed_service(*args,**kwargs):
        return create_cut_control_service(*args,**kwargs,
            control_factory=lambda **control_kwargs:LicensedRunControl(application_root,**control_kwargs))
    def licensed_career_service(*args,**kwargs):
        from scripts.larc_panel_runner import create_larc_control_service
        return create_larc_control_service(*args,**kwargs,lease=cut_portable_lease,
            control_factory=lambda **control_kwargs:LicensedRunControl(application_root,**control_kwargs))

    class CutHost(StandaloneHost):
        def __init__(self, *args, **kwargs):
            super().__init__(*args,**kwargs)
            self._connection = config
            self._center_enabled = center_enabled
            self._connection_endpoint = endpoint
            self._panel_presets=CutPanelPresets(self.root,endpoint,lambda:self.records(endpoint,'cut'))
            self._successful_batch=None
            self._successful_career=None
            self._view_mode=self.mode='cut'
            self.pacer_center=center_enabled
            self._career_presets=None
            self._realtime_luck=None
            if center_enabled:
                from core.career_panel_presets import CareerPanelPresets
                self._career_presets=CareerPanelPresets(self.root,endpoint,self._panel_presets)
                try:
                    from core.pacer_luck_session import RealtimeLuckSession
                    self._realtime_luck=RealtimeLuckSession(self.root/'runs')
                except ImportError:
                    logging.getLogger(__name__).debug("Realtime luck display adapter is unavailable", exc_info=True)

    return CutHost(ROOT.parent.parent/"backend",root=ROOT,lease=cut_portable_lease,cut_service_factory=licensed_service,
        service_factory=licensed_career_service,immutable_career_settings=center_enabled)


def self_test():
    """CPU/import/data checks only. No ADB process or game input."""
    import cv2
    import numpy as np
    from core.auto_trainer.frame_safety import LocalRapidOCRScreenTextReader
    from core.auto_trainer.cut_farming import CutFarmingConfig,load_event_references
    from core.native_capture_adb import native_instance_id
    from core.training_parser import TrainingParser
    from scripts.larc_umaa_host import ENDPOINTS
    from core.main_menu_state import _load_assets
    from core.event_knowledge_lookup import load_reviewed_events
    from core.support_card_knowledge import default_library
    from core.lightweight_gain_reader import LightweightGainReader
    from core.coordinates import CoordinateConfig
    from core.auto_trainer.action_table import ActionTable
    from core.auto_trainer.screen_graph import ScreenGraph
    coordinates=CoordinateConfig()
    assert 'main_menu' in coordinates.data and ActionTable().data and ScreenGraph.load().nodes
    from core.auto_trainer.career_goal_perception import match_main_menu_named_goal
    catalog_goal=match_main_menu_named_goal('广播协会英里杯中进入前5')
    assert catalog_goal and catalog_goal['target_race_id']=='race.1007.classic.05.first'
    assert match_main_menu_named_goal('参加初级新人战') is None
    verified=0
    for section,items in coordinates.data.items():
        if not isinstance(items,dict):continue
        for name,row in items.items():
            if isinstance(row,dict) and row.get('verification',{}).get('status')=='verified':
                coordinates.require_verified(section,name);verified+=1
    assert native_instance_id(int(os.environ['UMA_ADB_PORT'])) is None
    assert ENDPOINTS=={f"127.0.0.1:{os.environ['UMA_ADB_PORT']}"}
    for char in ('101001','103102','106501'):
        load_event_references(CutFarmingConfig(char,device_port=int(os.environ['UMA_ADB_PORT'])))
    _load_assets();TrainingParser(use_mimo=False,recognition_mode='lightweight')
    LightweightGainReader();default_library();events=load_reviewed_events()
    import struct
    from core.adb_raw_capture import parse_adb_raw_screencap
    raw_frame,raw_info=parse_adb_raw_screencap(struct.pack('<IIII',1,1,1,1)+bytes((12,24,36,255)),header_bytes=16)
    assert raw_frame[0,0].tolist()==[36,24,12] and raw_info['header_bytes']==16
    from core.auto_trainer.larc_event_library import normalize_preferences
    assert normalize_preferences({})['mei_unlock_policy']=={'mode':'safe','below_vitality_percent':50.0}
    assert normalize_preferences({'mei_unlock_policy':{'mode':'gamble_when_low','below_vitality_percent':45}})['mei_unlock_policy']['below_vitality_percent']==45
    image=np.full((120,360,3),255,np.uint8)
    cv2.putText(image,'123456',(15,85),cv2.FONT_HERSHEY_SIMPLEX,2,(0,0,0),3)
    text=LocalRapidOCRScreenTextReader().read_regions(image)
    if not text:raise RuntimeError('OCR自检没有读到合成数字。')
    from core.auto_trainer.larc_policy import BALANCED_BASELINE,BALANCED_EXPERIMENTAL
    packaged=(ROOT.parent/'runtime/python.exe').is_file()
    if packaged:
        import onnxruntime
        from core.auto_trainer.cut_support_selection import support_api,support_options
        assert support_options(CutFarmingConfig('103102',device_port=int(os.environ['UMA_ADB_PORT']),support_deck=1))=={'support_deck':1}
        borrowed=support_options(CutFarmingConfig('103102',device_port=int(os.environ['UMA_ADB_PORT']),
            support_deck=1,borrow_card_id=30160,borrow_min_level=50,borrow_min_break=4))
        assert borrowed['borrow_card_id']==30160 and borrowed['borrow_min_level']==50
        assert len(support_api().matcher().templates)>0
        from core.auto_trainer.larc_event_library import resolve_library_event,score_library_event
        from core.auto_trainer.state import TrainingTurnState
        from core.auto_trainer.config import UGParentGoal
        state=TrainingTurnState.from_dict({'screen':'event_choice','turn':5,'vitality':20,
            'current_stats':dict(speed=150,stamina=150,power=150,guts=150,wisdom=150,skill_pt=100),
            'scenario_state':{'larc_period':{'status':'verified','value':{'year_index':1,'pre_debut':True}}}})
        from core.auto_trainer.larc_outing_session import _mei_unlock_event
        from core.auto_trainer.larc_mei_unlock_policy import select_mei_unlock
        gamble=select_mei_unlock(_mei_unlock_event(),('有时也要忘记工作',),state,
            {'cut_farming_active':True,'next_action_turn':5},
            {'mei_unlock_policy':{'mode':'gamble_when_low','below_vitality_percent':50}})
        assert gamble['choice_index']==2 and gamble['mei_unlock_decision']['gamble_selected']
        context={'trainee_variant_id':'103102','max_vitality':100,'event_preferences':{
            'target_skills':['斗志高昂'],'ignored_skills':['777','准备突围'],'conserve_energy':True}}
        for title,index in [('真的......没办法吗',2),('应该传达的话语是——',2),('尽管交给姐姐吧！',2),('Oh!今晚是派对☆',2)]:
            matched=resolve_library_event(title,2,context)
            selected=score_library_event(matched,state,UGParentGoal.default(),context,2)
            assert selected['status']=='selected' and selected['choice_index']==index
        from core.auto_trainer.larc_event_catalog import search_events,manual_event_choice
        found=search_events('根城 第二段')
        assert found['total']==1
        key=found['events'][0]['key']
        override=manual_event_choice('真的......没办法吗',2,context,{'manual_choices':{key:1}})
        assert override['choice_index']==1 and override['reason']=='user_event_choice'
        from dataclasses import replace
        from core.auto_trainer.larc_charge_unlock import charge_unlock_window
        opening=replace(state,scenario_state={**state.scenario_state,'scenario':'larc','larc_remaining_turns':10})
        assert charge_unlock_window(opening,replace(UGParentGoal.default(),scenario='larc'))['actions_until_unlock']==1
        extra=resolve_library_event('额外的自主训练',2,context)
        assert extra is not None
        selected=score_library_event(extra,state,UGParentGoal.default(),context,2)
        assert selected['choice_index']==2 and selected['event_policy_version']=='larc_events_v5'
        for module in (cv2,np,onnxruntime):
            assert Path(module.__file__).resolve().is_relative_to(ROOT.parent)
        assert Path(sys.executable).resolve().is_relative_to(ROOT.parent)
    return {'ok':True,'python':sys.version.split()[0],'opencv':cv2.__version__,
        'alpha':BALANCED_BASELINE,'beta':BALANCED_EXPERIMENTAL,'event_presets':3,'reviewed_events':len(events),
        'ocr':'ready','packaged_imports':packaged,'verified_coordinates':verified,
        'support_selection':'ready' if packaged else 'not_packaged',
        'event_library_decisions':'ready' if packaged else 'not_packaged','career_goal_catalog':'ready',
        'raw_frame_decoder':'ready','mei_unlock_policy':'ready','device_actions':0}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,required=True)
    check=parser.add_mutually_exclusive_group()
    check.add_argument('--self-test',action='store_true')
    check.add_argument('--capture-diagnostics',action='store_true')
    args=parser.parse_args();config=configure(args.config)
    from scripts.larc_umaa_host import protocol_output
    with protocol_output() as protocol:
        if args.self_test:
            protocol.write(json.dumps(self_test(),ensure_ascii=False)+'\n');return 0
        if args.capture_diagnostics:
            result=capture_probe(config)
            target=ROOT/'runs/capture-diagnostics.json'
            target.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
            protocol.write(json.dumps({**result,'report':str(target)},ensure_ascii=False)+'\n')
            return 0 if result['ok'] else 2
        host=make_host(config)
        try:
            for line in sys.stdin:
                identifier=None
                try:
                    request=json.loads(line);identifier=request.get('request_id')
                    result={'ok':True,'request_id':identifier,'result':host.dispatch(request)}
                except Exception as error:
                    result={'ok':False,'request_id':identifier,'error':str(error),'error_type':type(error).__name__}
                protocol.write(json.dumps(result,ensure_ascii=False)+'\n');protocol.flush()
        finally:host.close()
    return 0


if __name__=='__main__':raise SystemExit(main())
