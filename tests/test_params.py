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
    assert timeouts == ["backends.workers.codex-critic.timeout", "backends.workers.codex-main.timeout",
                        "backends.workers.gemini.timeout"]                 # timeout이 있는 워커만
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
