"""The picker and initial result have different final confirmation titles."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.mark.parametrize("backend", ["backend", "pacer/backend/bridges/skills/backend"])
@pytest.mark.parametrize("title,question,approved", [
    ("确定因子确认", "是否确定获得该因子", True),
    ("选择因子确认", "是否确定获得该因子", True),
    ("选择因子", "是否确定获得该因子", False),
    ("选择因子确认", "是否重新获得因子", False),
    ("指定因子确认", "是否确定获得该因子", False),
])
def test_final_factor_confirmation(backend, title, question, approved, monkeypatch):
    monkeypatch.setenv("UMA_PUBLIC_ENDPOINT", "127.0.0.1:65535")
    with backend_imports(Path(__file__).resolve().parents[1] / backend):
        from core.autonomous_training.harvest_observer import observe_harvest, PageIdentity
        monkeypatch.setattr(PageIdentity, 'find', lambda *_args, **_kwargs: None)
        im = np.full((1280, 720, 3), 248, np.uint8)
        im[1145:1220, 376:659] = (30, 215, 114)
        tokens = [
            dict(text=text, bbox=box, confidence=.99)
            for text, box in [(title, [265, 50, 456, 83]), (question, [252, 1048, 469, 1074]),
                              ("取消", [162, 1164, 242, 1202]), ("确定", [477, 1164, 559, 1202])]
        ]
        result = observe_harvest(cv2.imencode(".png", im)[1].tobytes(), tokens, allow_navigation=True)
        if approved:
            assert result["page"] == "factor_confirm"
            assert result["actions"]["confirm_factor_choice"]["point"] == [518, 1183]
        else:
            assert "confirm_factor_choice" not in (result or {}).get("actions", {})


@pytest.mark.parametrize("root", ["backend", "pacer/backend/bridges/skills/backend"])
@pytest.mark.parametrize("case", ["clean", "lower", "rewind", "unreadable", "other", "stars", "price"])
def test_picker_rereads_same_card_only(root, case, monkeypatch):
    import time
    with backend_imports(Path(__file__).resolve().parents[1] / root):
        from core import factor_pages as fp
        monkeypatch.setattr(fp.time, "sleep", lambda *_: None)
        def frame(lower=False, bad=False, card=0, stars=3):
            keys = ["white:b","white:c"] if lower else ["blue:a","white:b"]
            rows = [dict(key=k, stars=stars) for k in keys]
            rail = dict(top=430,bottom=880) if lower else dict(top=205,bottom=655)
            rail.update(start=204,end=880)
            return dict(endpoint="local", page="factor_result", actions={"confirm_factors":{}},
                        captured_monotonic=time.monotonic(), factor_sheet_kind="picker",
                        factor_card=card, factor_last_card=3,
                        factor_observation=dict(rail=rail, coverage=not bad, complete=False,
                                                rows=rows[:1] if bad else rows))
        frames = ([frame(True,True)] if case=="lower" else []) + [frame(True)]
        if case not in ("clean","lower"):
            frames.append(frame(bad=True))
        if case=="unreadable":
            frames.extend([frame(bad=True),frame(bad=True)])
        elif case=="other":
            frames.append(frame(card=1))
        elif case=="price":
            frames.append(dict(frame(),factor_reroll_cost=dict(resource="tp",amount=30)))
        else:
            frames.append(frame(stars=1 if case=="stars" else 3))
        calls=[]
        class Reader:
            endpoint="local"
            def command(self,*args):
                assert args[2:5]==("shell","input","swipe")
                calls.append(args)
            def capture(self):
                return frames.pop(0)
        result=fp.whole_list(Reader(),frame(),picker=True)
        assert not frames and len(calls)==2
        obs=result["factor_observation"]
        assert obs["complete"] is (case in ("clean","lower","rewind"))
        if obs["complete"]:
            assert fp.signature(obs)==[("blue:a",3),("white:b",3),("white:c",3)]


@pytest.mark.parametrize("root", ["backend", "pacer/backend/bridges/skills/backend"])
@pytest.mark.parametrize("title,second,confidence,accepted", [
    ("东京赛场○","东京赛场",.84967,True), ("中距离直线◎","中距离直线",.79,True),
    ("东京赛场○","京都赛场",.84967,False), ("东京赛场○","东京赛场",.8504,False),
    ("不在库中○","不在库中",.78,False), ("东京赛场","东京赛场",.8,False),
])
def test_white_factor_circle_needs_two_exact_reads(root,title,second,confidence,accepted,monkeypatch):
    with backend_imports(Path(__file__).resolve().parents[1]/root):
        from core import factor_pages as fp, harvest_factors as hf
        monkeypatch.setattr(hf, "_row_kind", lambda *_: "white")
        library = {"factors":[dict(key="white:"+s,name=s) for s in ("东京赛场","中距离直线")]}
        token = dict(text=title, confidence=confidence, bbox=[66,702,188,732])
        reads = []
        def ocr(image, **opts):
            reads.append(image.shape)
            return [(hf.normalize(title) if len(reads)==1 else second, .98)], None
        out, = fp.factor_tokens(np.zeros((1280,720,3),np.uint8),[token],ocr,library)
        assert (out.get("source")=="factor_label_recheck") == accepted
        if accepted:
            assert len(reads)==2 and reads[0]!=reads[1] and out["confidence"]>=.95
        else:
            assert out == token
        if confidence>=.85 or title=="不在库中○" or not title.endswith(("○","◎")):
            assert not reads


@pytest.mark.parametrize("root", ["backend","pacer/backend/bridges/skills/backend"])
@pytest.mark.parametrize("kind,name", [
    ("white","弯道恢复"), ("green","胜利凯歌，嘿呦！"), ("blue","毅力"), ("pink","英里")
])
def test_recheck_ordinary_factor_names_requires_unique_full_row(root,kind,name,monkeypatch):
    with backend_imports(Path(__file__).resolve().parents[1]/root):
        from core import factor_pages as fp, harvest_factors as hf
        image=np.zeros((1280,720,3),np.uint8)
        monkeypatch.setattr(hf, "_row_kind", lambda *_: kind)
        library={"factors":[dict(name=name,key=kind+":"+name)]}
        token=dict(text=name,confidence=.84,bbox=[83,471,298,500])
        calls=[]
        def ocr(crop,**kw):
            calls.append(crop.shape)
            return [(name,.98)],None
        def lookup(row):
            return fp.factor_tokens(image,[row],ocr,library)[0]
        assert lookup(token)==token and not calls  # no stars
        image[477:494,555:572]=(20,191,251)
        certain=dict(token,confidence=.85)
        assert lookup(certain)==certain and not calls
        result=lookup(token)
        assert result['source']=='factor_label_recheck' and len(calls)==2
        assert hf.read_factors(image,[result],library)['rows'][0]['stars']==1
        library["factors"].append(dict(name=name,key=kind+":同名异项"))
        assert lookup(token)==token and len(calls)==2


@pytest.mark.parametrize("root",["backend","pacer/backend/bridges/skills/backend"])
def test_factor_catalog_cache_is_not_a_cache_of_the_profile_or_frame(root,monkeypatch):
    with backend_imports(Path(__file__).resolve().parents[1]/root):
        from core import harvest_factors as hf
        image=np.zeros((1280,720,3),np.uint8)
        monkeypatch.setattr(hf, "_row_kind", lambda *_: "white")
        library={"factors":[dict(name="直线恢复",key="white:直线恢复")]}
        token=dict(text="直线恢复",confidence=.91,bbox=[83,471,298,500])
        custom={"weights":[dict(key="custom:直线恢复")]}
        def row(profile=None):
            return hf.read_factors(image,[token],library,profile)["rows"][0]
        image[477:494,555:572]=(20,191,251)
        assert row(custom)["key"]=="custom:直线恢复"
        image[477:494,588:605]=(20,191,251)
        assert row()["key"]=="white:直线恢复" and row()["stars"]==2
        library["factors"][0]["key"]="white:另一项"
        assert row()["key"]=="white:另一项"
