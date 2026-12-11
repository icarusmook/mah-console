# 역할 배정(P2b) 상태 읽기·저장·하네스 거부 시 되돌림·충돌·오케스트레이터 모델을 실제 하네스 검사기로 검사한다.
import importlib.util
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from mah_console import assign
from mah_console.params import Conflict, Invalid

HARNESS = Path(os.environ.get("MAH_TEST_HARNESS", r"D:\AI\multiagent-harness"))  # 하네스 브랜치와 비교할 때 바꾼다
NOW = datetime(2026, 11, 30, tzinfo=timezone.utc)
MODELS = {"collected_at": "2026-11-30T00:00:00Z", "models": [
    {"vendor": "claude", "via": "claude", "id": "opus", "levels": ["low", "medium", "high"], "default_level": "medium",
     "assignable": True, "first_seen": "2026-11-01T00:00:00Z", "gone_since": None, "resolves_to": "claude-opus-5-5",
     "seen": {"id": "claude-opus-5-6", "at": "2026-12-04T00:00:00Z"}, "newer_seen": True},
    {"vendor": "claude", "via": "agy", "id": "claude-opus-4-6-thinking", "levels": [], "assignable": False,
     "first_seen": "2026-11-01T00:00:00Z", "gone_since": None},
    {"vendor": "codex", "via": "codex", "id": "gpt-6.2-sol", "levels": ["low", "medium"], "default_level": "low",
     "assignable": True, "first_seen": "2026-11-28T00:00:00Z", "gone_since": None},
    {"vendor": "codex", "via": "codex", "id": "gpt-5.6-luna", "levels": ["low"], "assignable": True,
     "first_seen": "2026-11-01T00:00:00Z", "gone_since": None},
    {"vendor": "gemini", "via": "agy", "id": "gemini-3.1-pro", "levels": [], "assignable": True,
     "first_seen": "2026-11-01T00:00:00Z", "gone_since": "2026-11-20T00:00:00Z"}]}


@pytest.fixture
def h(tmp_path, monkeypatch):
    root = tmp_path / "h"
    (root / "_shared" / "adapters").mkdir(parents=True)
    shutil.copy(HARNESS / "_shared" / "adapters" / "assignments.py", root / "_shared" / "adapters")
    (root / "cache").mkdir()
    (root / "cache" / "models.json").write_text(json.dumps(MODELS), encoding="utf-8")
    monkeypatch.setenv("MAH_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("MULTIAGENT_ROOT", str(root))
    return root


def check(h):
    return assign.check(h, sys.executable)


def test_worker_table_matches_harness():
    spec = importlib.util.spec_from_file_location("ha", HARNESS / "_shared" / "adapters" / "assignments.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert assign.WORKER == mod.WORKER and sorted(assign.SLOTS) == mod.SLOTS


def test_state_marks_new_older_gone_and_empty_record(h):
    s = assign.state(h, NOW)
    by = {m["id"]: m for m in s["models"]}
    assert by["gpt-6.2-sol"]["new"] and not by["opus"]["new"]             # 첫 수집 뒤 7일 안에 나타난 것만 NEW
    assert by["gpt-5.6-luna"]["older"] and not by["gpt-6.2-sol"]["older"]  # 같은 계열에서 주 버전이 낮으면 이전 세대
    assert by["gemini-3.1-pro"]["gone"] and not by["claude-opus-4-6-thinking"]["assignable"]
    assert (s["hash"], s["slots"], s["orchestrator"]) == ("", {}, None)
    # 별칭 버전 표시: 목록 기준·실제 호출에서 본 버전을 화면까지 넘긴다(없는 모델은 None·False)
    assert (by["opus"]["resolves_to"], by["opus"]["seen"]["id"], by["opus"]["newer_seen"]) ==         ("claude-opus-5-5", "claude-opus-5-6", True)
    assert (by["gpt-6.2-sol"]["resolves_to"], by["gpt-6.2-sol"]["seen"], by["gpt-6.2-sol"]["newer_seen"]) == (None, None, False)


def test_save_fills_worker_and_harness_accepts(h):
    s = assign.save(h, {"orchestrator": "opus", "slots": {"reviewer": {"model": "gpt-6.2-sol", "effort": "medium"}}},
                    "", check)
    assert s["slots"] == {"reviewer": {"model": "gpt-6.2-sol", "effort": "medium"}} and s["orchestrator"] == "opus"
    rec = json.loads(assign._path().read_text(encoding="utf-8"))
    assert rec["slots"]["reviewer"]["worker"] == "codex-critic"
    assert assign.orchestrator_model() == "opus" and assign.orchestrator_effort() is None


def test_orchestrator_effort_saved_and_checked(h):
    s = assign.save(h, {"orchestrator": "opus", "orchestrator_effort": "high", "slots": {}}, "", check)
    assert s["orchestrator_effort"] == "high" and assign.orchestrator_effort() == "high"
    assert assign.orchestrator_effort("codex") is None  # 다른 호스트 탭에는 주지 않는다
    with pytest.raises(assign.Invalid):
        assign.save(h, {"orchestrator": "opus", "orchestrator_effort": "ultra", "slots": {}}, s["hash"], check)


def test_harness_rejection_restores_previous_record(h):
    ok = assign.save(h, {"orchestrator": None, "slots": {"engineer": {"model": "gpt-6.2-sol", "effort": "low"}}}, "", check)
    before = assign._path().read_bytes()
    with pytest.raises(Invalid, match="하네스가 거부함"):            # 지원하지 않는 레벨은 하네스가 거부
        assign.save(h, {"orchestrator": None, "slots": {"engineer": {"model": "gpt-6.2-sol", "effort": "max"}}},
                    ok["hash"], check)
    assert assign._path().read_bytes() == before


def test_first_save_rejected_leaves_no_file(h):
    with pytest.raises(Invalid):
        assign.save(h, {"orchestrator": None, "slots": {"reviewer": {"model": "gpt-6.2-sol", "effort": "max"}}}, "", check)
    assert not assign._path().exists()


def test_conflict_and_shape_errors(h):
    assign.save(h, {"orchestrator": None, "slots": {}}, "", check)
    with pytest.raises(Conflict):
        assign.save(h, {"orchestrator": None, "slots": {}}, "", check)       # 열 때 없던 파일이 생겼음
    base = assign.state(h)["hash"]
    for body, msg in (({"orchestrator": "claude-opus-4-6-thinking", "slots": {}}, "오케스트레이터"),  # agy 경로는 아직
                      ({"orchestrator": None, "slots": {"reviewer": {"model": "opus"}}}, "둘 수 없음"),
                      ({"orchestrator": None, "slots": {"fallback": {"model": "opus"}}}, "올바르지 않음")):
        with pytest.raises(Invalid, match=msg):
            assign.save(h, body, base, check)


def test_orchestrator_model_ignores_broken_or_odd_values(h):
    assert assign.orchestrator_model() is None
    assign._path().parent.mkdir(parents=True)
    for content in ("{broken", json.dumps({"orchestrator": {"model": "opus --dangerously"}})):
        assign._path().write_text(content, encoding="utf-8")
        assert assign.orchestrator_model() is None


def test_codex_orchestrator_records_host_and_harness_accepts(h):
    # P7-D5: 모델의 실행 경로가 호스트. 하네스 검사기는 오케스트레이터와 같은 벤더 검토자를 거부한다
    s = assign.save(h, {"orchestrator": "gpt-6.2-sol", "slots": {}}, "", check)
    assert s["orchestrator"] == "gpt-6.2-sol"
    assert json.loads(assign._path().read_text(encoding="utf-8"))["orchestrator"] == {"model": "gpt-6.2-sol", "host": "codex"}
    assert (assign.orchestrator_host(), assign.orchestrator_model("codex"), assign.orchestrator_model()) == \
        ("codex", "gpt-6.2-sol", None)
    with pytest.raises(Invalid, match="하네스가 거부함"):
        assign.save(h, {"orchestrator": "gpt-6.2-sol", "slots": {"reviewer": {"model": "gpt-5.6-luna", "effort": "low"}}},
                    s["hash"], check)
