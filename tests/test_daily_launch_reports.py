"""Public daily failures, real agent boundary with no native Maa, process, screen or network."""
import importlib.util
import io
import json
import sys
from contextlib import nullcontext
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]
A, B = "a"*32, "b"*32
PRIVATE = "private-login-do-not-send"
BF = "BF-12345678-1234-1234-1234-1234567890ab"


def agent_module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "agent" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def lab(tmp_path, monkeypatch):
    with backend_imports(ROOT / "backend"):
        from desktop import maauma_error_feedback as f
        monkeypatch.setenv("PATH", "")
        monkeypatch.syspath_prepend(str(ROOT / "agent"))
        monkeypatch.setitem(sys.modules, "maa", ModuleType("maa"))
        fake = ModuleType("maa.custom_action")
        fake.CustomAction = object
        monkeypatch.setitem(sys.modules, "maa.custom_action", fake)
        monkeypatch.setitem(sys.modules, "harvest_adapter", agent_module("harvest_adapter"))
        agent = agent_module("main")
        agent.PACKAGE = tmp_path
        action = agent_module("mfa_action").BackendTaskAction(agent.ProcessBackend(), "plant")
        ctx = SimpleNamespace(tasker=SimpleNamespace(stopping=False, post_stop=Mock()), run_task=Mock(return_value=object()))
        (tmp_path / "runs").mkdir()
        (tmp_path / "runs/queue-generation.txt").write_text(B)
        (tmp_path / "config").mkdir()
        (tmp_path / "config/public-connection.json").write_text("{}")
        with patch.object(agent.subprocess, "Popen", side_effect=PermissionError(PRIVATE)) as start, \
                patch.object(f, "build_opener", side_effect=AssertionError("unexpected network")) as connect:
            yield SimpleNamespace(f=f,root=tmp_path,start=start,connect=connect,ctx=ctx,
                                  run=lambda p="{}":action.run(ctx, SimpleNamespace(custom_action_param=p)))


def context(lab, reason, queue=B):
    return dict(schema_version=lab.f.TASK_LAUNCH_FAILURE_SCHEMA,stage="launch",reason=reason,
                queue_id=queue,failed_at="2026-12-26T07:02:17Z",error_kind="io",
                diagnostic=PRIVATE,error=PRIVATE,task=PRIVATE)


def preview(lab, **kw):
    return lab.f.dispatch(lab.root,dict(action="prepare_task_failure",app_version="0.8.18",**kw))


def test_worker_spawn_after_previous_failure_has_own_one_click_preview(lab):
    lab.f.record_task_failure(lab.root,"harvest",dict(ok=False,reason="previous_failure"),"job-old")
    assert not lab.run()
    reply=preview(lab)
    assert reply["task"]=="plant" and reply["job_id"] is None
    text=reply["preview_text"]
    assert "worker_start_failed" in text and "开种" in text
    assert "previous_failure" not in text and PRIVATE not in text and str(lab.root) not in text
    assert reply["image"] is None and not reply["include_screenshot_default"]
    assert lab.ctx.tasker.post_stop.call_count==1 and lab.start.call_count==1 and lab.connect.call_count==0
    ptr=json.loads((lab.root/lab.f.TASK_LAUNCH_FAILURE_POINTER).read_text(encoding="utf8"))
    assert ptr["queue_id"]==B and PRIVATE not in json.dumps(ptr)
    assert preview(lab)["report_id"]==reply["report_id"]
    calls=[]
    def receive(req,timeout):
        calls.append(json.loads(req.data))
        return io.BytesIO(json.dumps(dict(ok=True,feedback_id=BF,status="open")).encode())
    submit=dict(action="submit",report_id=reply["report_id"],preview_sha256=reply["preview_sha256"],include_screenshot=False)
    with patch.object(lab.f,"build_opener",return_value=SimpleNamespace(open=receive)):
        assert lab.f.dispatch(lab.root,submit)["feedback_id"]==BF
        assert lab.f.dispatch(lab.root,submit)["idempotent"]
    assert len(calls)==1 and calls[0]["area"]=="日活停机报告"
    assert "attachment" not in calls[0] and PRIVATE not in json.dumps(calls[0]) and B not in json.dumps(calls[0])
    assert preview(lab)["acknowledgement"]["feedback_id"]==BF


@pytest.mark.parametrize("case,code",[
    ("param","agent_parameters_invalid"),("receipt","agent_receipt_failed"),
    ("connection","connection_config_failed"),("malformed","worker_result_invalid")])
def test_pre_result_errors(lab,case,code):
    if case=="receipt":lab.ctx.run_task.return_value=None
    if case=="connection":(lab.root/"config/public-connection.json").write_text("{")
    if case=="malformed":
        def spawn(command,**kw):
            Path(command[-1]).with_name("result.json").write_text("{")
            return nullcontext(SimpleNamespace(poll=lambda:1))
        lab.start.side_effect=spawn
    assert not lab.run("{" if case=="param" else "{}")
    res=preview(lab)
    assert code in res["preview_text"] and not res["image"]
    assert res["job_id"] is None
    if case!="malformed":assert not lab.start.called


def test_operator_stop_does_not_create_a_report(lab):
    lab.ctx.tasker.stopping=True
    assert not lab.run()
    assert not (lab.root/lab.f.TASK_LAUNCH_FAILURE_POINTER).exists()
    assert not (lab.root/lab.f.TASK_FAILURE_POINTER).exists()
    lab.start.assert_not_called()


def test_memory_fallback_replaces_stale_evidence_and_drops_unknown_fields(lab):
    lab.f.record_task_failure(lab.root,"harvest",dict(ok=False,reason="previous_failure"),"job-old")
    snapshot=context(lab,"agent_start_failed")
    res=preview(lab,launch_context=snapshot)
    assert res["job_id"] is None and res["image"] is None
    assert "Agent" in res["preview_text"] and "previous_failure" not in res["preview_text"]
    assert PRIVATE not in str(res) and "agent_start_failed" in res["preview_text"]
    assert "basePath" in res["preview_text"] and "文件不存在" in res["preview_text"]
    assert preview(lab,launch_context=snapshot)["report_id"]==res["report_id"]
    with pytest.raises(lab.f.FeedbackError):
        preview(lab,launch_context=context(lab,PRIVATE))


def test_queue_binding_prefers_current_job_only(lab):
    lab.f.record_task_failure(lab.root,"harvest",dict(ok=False,reason="prior_result"),"job-old",queue_id=A)
    ctx=context(lab,"task_dispatch_failed")
    assert "prior_result" not in preview(lab,launch_context=ctx)["preview_text"]
    lab.f.record_task_failure(lab.root,"plant",dict(ok=False,reason="true_worker_result"),"job-real",queue_id=B)
    reply=preview(lab,launch_context=ctx)
    assert reply["job_id"]=="job-real" and "true_worker_result" in reply["preview_text"]
    assert "task_dispatch_failed" not in reply["preview_text"]


def test_write_problem_does_not_replace_failure_or_repeat_action(lab):
    with patch.object(lab.f,"write_json",side_effect=PermissionError(PRIVATE)):
        assert not lab.run()
    assert lab.start.call_count==1 and lab.ctx.tasker.post_stop.call_count==1
    assert "task_dispatch_failed" in preview(lab,launch_context=context(lab,"task_dispatch_failed"))["preview_text"]


def test_no_storage_text_only_is_bound_to_preview_and_user_click(lab):
    info=context(lab,"agent_start_failed")
    info.update(app_version="0.8.18",failed_at="2026-12-26T07:02:17.2942347+00:00")
    with patch.object(lab.f,"write_json",side_effect=PermissionError(PRIVATE)):
        res=preview(lab,launch_context=info)
    assert res["unsaved_launch"] and res["network_requests"]==0 and res["image"] is None
    assert PRIVATE not in res["preview_text"] and "未记录" not in res["preview_text"]
    request=dict(action="submit",report_id=res["report_id"],preview_sha256=res["preview_sha256"],
                 include_screenshot=False,unsaved_launch=info)
    for bad in (dict(include_screenshot=True),dict(preview_sha256=None),dict(preview_sha256="0"*64),
                dict(unsaved_launch=dict(info,reason="adb_not_found")),
                dict(unsaved_launch=dict(info,queue_id=A)),
                dict(unsaved_launch=dict(info,app_version="0.8.17"))):
        with pytest.raises(lab.f.FeedbackError):
            lab.f.dispatch(lab.root,{**request,**bad})
    assert lab.connect.call_count==0
    calls=[]
    def receive(req,timeout):
        calls.append(json.loads(req.data))
        return io.BytesIO(json.dumps(dict(ok=True,feedback_id=BF,status="open")).encode())
    with patch.object(lab.f,"build_opener",return_value=SimpleNamespace(open=receive)):
        result=lab.f.dispatch(lab.root,request)
    assert result["feedback_id"]==BF and result["screenshot_count"]==0
    assert len(calls)==1 and set(calls[0])==lab.f.PAYLOAD_FIELDS
    assert PRIVATE not in json.dumps(calls) and B not in json.dumps(calls)
    assert not (lab.root/lab.f.REPORT_FOLDER).is_dir()


def test_same_queue_different_node_does_not_relabel_prior_job(lab):
    lab.f.record_task_failure(lab.root,"harvest",dict(ok=False,reason="earlier_node"),"job-previous",
                              queue_id=B,failed_at="2026-12-26T07:02:15.123456+00:00")
    ctx=dict(context(lab,"task_dispatch_failed"),started_at="2026-12-26T07:02:16.1234567+00:00")
    first=preview(lab,launch_context=ctx)
    assert "task_dispatch_failed" in first["preview_text"] and "earlier_node" not in first["preview_text"]
    ctx["failed_at"]="2026-12-26T07:02:17.999999+00:00"
    assert first["report_id"]!=preview(lab,launch_context=ctx)["report_id"]


def test_dispatch_returns_real_worker_without_losing_optional_frame(lab):
    def spawn(command,**kw):
        result=Path(command[-1]).with_name("result.json")
        result.write_text(json.dumps(dict(ok=False,kind="plant",reason="live_real_result")),encoding="utf8")
        return nullcontext(SimpleNamespace(poll=lambda:1))
    lab.start.side_effect=spawn
    assert not lab.run()
    by_queue=preview(lab,launch_context=context(lab,"task_dispatch_failed"))
    assert by_queue["job_id"].startswith("job-") and "live_real_result" in by_queue["preview_text"]
    assert "task_dispatch_failed" not in by_queue["preview_text"] and not by_queue.get("launch_failure")
    assert preview(lab)["report_id"]==by_queue["report_id"]


def test_launch_record_outlives_the_window(lab):
    startup=context(lab,"controller_link_failed")
    startup["failed_at"]="2026-12-26T07:02:17.9999999+00:00"
    location=lab.root/lab.f.TASK_LAUNCH_FAILURE_POINTER
    location.parent.mkdir(parents=True)
    location.write_text(json.dumps(startup),encoding="utf8")
    disk=preview(lab)
    assert disk["report_id"]==preview(lab,launch_context=startup)["report_id"]
    assert "控制器连接失败" in disk["preview_text"] and disk["job_id"] is None
    assert "未记录" not in disk["preview_text"] and PRIVATE not in str(disk)
