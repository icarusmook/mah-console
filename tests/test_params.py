# 파라미터 탭(params.py): 항목·범위의 하네스 일치, 기본값과 다른 값만 저장, 보존·백업, 하네스 검증 실패 시 되돌림, 충돌(P2-D1~D5) 회귀 테스트.
import json
import shutil
import sys
from pathlib import Path

import pytest

from mah_console import params
from mah_console.__main__ import git_bash

HARNESS = Path(r"D:\AI\multiagent-harness")


@pytest.fixture
def harness(tmp_path):
    """실제 _shared를 복사한 가짜 하네스(검증기는 진짜 config.sh·route_by_usage.py)."""
    h = tmp_path / "h"
    shutil.copytree(HARNESS / "_shared", h / "_shared", ignore=shutil.ignore_patterns("__pycache__", "usage.json"))
    (h / "_local").mkdir()
    (h / "_local" / "machine.json").write_text('{"profile": "laptop"}', encoding="utf-8")
    return h


def ovfile(h):
    return h / "_local" / "overrides.json"


def check(h):
    return params.validate(h, git_bash(), sys.executable)


def test_ranges_match_harness_limits():
    sys.path.insert(0, str(HARNESS / "_shared" / "adapters"))
    import route_by_usage as r
    items = {i["key"]: i for i in params.items(HARNESS)}
    for name, (lo, hi) in r.POLICY_LIMITS.items():
        assert (items[f"policy.usage.{name}"]["min"], items[f"policy.usage.{name}"]["max"]) == (lo, hi)
    for name, (lo, hi) in r.SESSIONS_LIMITS.items():
        assert (items[f"policy.sessions.{name}"]["min"], items[f"policy.sessions.{name}"]["max"]) == (lo, hi)
    timeouts = sorted(k for k in items if k.endswith(".timeout"))
    assert timeouts == ["backends.workers.claude-critic.timeout", "backends.workers.codex-critic.timeout", "backends.workers.codex-main.timeout",
                        "backends.workers.gemini.timeout", "backends.workers.local.timeout"]  # timeout이 있는 워커만(local은 하네스 8b)
    assert all((items[k]["min"], items[k]["max"]) == (60, 3600) for k in timeouts)


def test_state_reports_base_current_and_hash(harness):
    st = params.state(harness)
    v = {i["key"]: (i["base"], i["value"]) for i in st["items"]}
    assert v["policy.sessions.max_concurrent"] == (2, 2) and st["hash"] == ""
    ovfile(harness).write_text('{"policy": {"sessions": {"max_concurrent": 3}}}', encoding="utf-8")
    st = params.state(harness)
    assert {i["key"]: i["value"] for i in st["items"]}["policy.sessions.max_concurrent"] == 3 and st["hash"]


def test_save_writes_only_non_default_and_preserves_other_keys(harness):
    ovfile(harness).write_text(json.dumps({"guard": {"sensitive_paths_extra": ["**/x.key"]},
                                           "policy": {"usage": {"stale_after_minutes": 20}}}), encoding="utf-8")
    h0 = params.state(harness)["hash"]
    params.save(harness, {"policy.sessions.max_concurrent": 1, "policy.usage.stale_after_minutes": 10,
                          "backends.workers.codex-main.timeout": 1200}, h0, check)
    assert json.loads(ovfile(harness).read_text(encoding="utf-8")) == {
        "guard": {"sensitive_paths_extra": ["**/x.key"]},             # 화면이 다루지 않는 키는 보존
        "policy": {"sessions": {"max_concurrent": 1}},                 # 기본값(10)으로 돌린 키는 빠짐
        "backends": {"workers": {"codex-main": {"timeout": 1200}}}}
    assert (harness / "_local" / "overrides.json.bak").exists()


def test_all_defaults_removes_file_content(harness):
    params.save(harness, {"policy.sessions.max_concurrent": 3}, "", check)
    params.save(harness, {"policy.sessions.max_concurrent": 2}, params.state(harness)["hash"], check)
    assert json.loads(ovfile(harness).read_text(encoding="utf-8")) == {}


def test_bad_input_rejected_before_writing(harness):
    for bad in ({"policy.sessions.max_concurrent": 9}, {"policy.sessions.max_concurrent": "2"},
                {"policy.sessions.max_concurrent": True}, {"policy.sessions.max_concurrent": 1.5},
                {"nope.key": 1}):
        with pytest.raises(params.Invalid):
            params.save(harness, bad, "", check)
    assert not ovfile(harness).exists()


def test_harness_rejection_rolls_back(harness, monkeypatch):
    ovfile(harness).write_text('{"policy": {"usage": {"stale_after_minutes": 20}}}', encoding="utf-8")
    before = ovfile(harness).read_bytes()
    loose = [dict(i, max=999) if i["key"] == "policy.usage.stale_after_minutes" else i for i in params.items(harness)]
    monkeypatch.setattr(params, "items", lambda h: loose)              # 화면 범위를 넓혀 하네스 검증까지 보낸다
    with pytest.raises(params.Invalid) as e:
        params.save(harness, {"policy.usage.stale_after_minutes": 999}, params.state(harness)["hash"], check)
    assert "stale_after_minutes" in str(e.value)                        # 하네스 오류 문장
    assert ovfile(harness).read_bytes() == before


def test_rollback_removes_new_file_when_none_existed(harness, monkeypatch):
    loose = [dict(i, max=99999) if i["key"].endswith("codex-main.timeout") else i for i in params.items(harness)]
    monkeypatch.setattr(params, "items", lambda h: loose)
    with pytest.raises(params.Invalid):
        params.save(harness, {"backends.workers.codex-main.timeout": 99999}, "", check)
    assert not ovfile(harness).exists()


def test_conflict_when_file_changed(harness):
    h0 = params.state(harness)["hash"]
    ovfile(harness).write_text('{"policy": {"sessions": {"max_concurrent": 4}}}', encoding="utf-8")
    with pytest.raises(params.Conflict):
        params.save(harness, {"policy.sessions.max_concurrent": 1}, h0, check)


def test_presets_skip_preference_threshold(harness):
    keys = {k for p in params.PRESETS.values() for k in p}
    assert "policy.usage.preference_threshold" not in keys
    assert params.PRESETS["균형"]["policy.sessions.max_concurrent"] == 2
    valid = {i["key"] for i in params.items(harness)}
    assert keys <= valid


def test_validator_exception_rolls_back(harness):
    # 레드팀 r1 #6: 검증기가 예외(시간 초과 등)로 끝나도 원래 파일로 돌린다
    ovfile(harness).write_text('{"policy": {"usage": {"stale_after_minutes": 20}}}', encoding="utf-8")
    before = ovfile(harness).read_bytes()

    def boom(h):
        raise TimeoutError("timed out")
    with pytest.raises(params.Invalid) as e:
        params.save(harness, {"policy.sessions.max_concurrent": 3}, params.state(harness)["hash"], boom)
    assert "검증기 실행 실패" in str(e.value)
    assert ovfile(harness).read_bytes() == before


def test_overlapping_saves_one_wins_other_conflicts(harness):
    # 레드팀 r1 #5: 같은 기준 해시로 겹친 두 저장 — 하나만 반영되고 다른 하나는 Conflict(검증 중 겹치게 만든다)
    import threading
    h0 = params.state(harness)["hash"]
    gate = threading.Event()

    def slow(h):
        gate.set()
        threading.Event().wait(0.5)
        return None
    out = {}

    def first():
        out["a"] = params.save(harness, {"policy.sessions.max_concurrent": 3}, h0, slow)
    t = threading.Thread(target=first)
    t.start()
    gate.wait(5)
    with pytest.raises(params.Conflict):
        params.save(harness, {"policy.sessions.max_concurrent": 4}, h0, lambda h: None)
    t.join(5)
    assert json.loads(ovfile(harness).read_text(encoding="utf-8"))["policy"]["sessions"]["max_concurrent"] == 3


def test_save_does_not_write_through_linked_backup(harness):
    # 레드팀 r5: 고정 이름 .bak이 다른 파일의 hard link여도 그 파일은 그대로다
    import os
    params.save(harness, {"policy.sessions.max_concurrent": 3}, params.state(harness)["hash"], lambda h: None)
    victim = harness / "victim.txt"; victim.write_text("keep", encoding="utf-8")
    bak = ovfile(harness).with_name("overrides.json.bak")
    bak.unlink(missing_ok=True)
    os.link(victim, bak)
    params.save(harness, {"policy.sessions.max_concurrent": 4}, params.state(harness)["hash"], lambda h: None)
    assert victim.read_text(encoding="utf-8") == "keep"
