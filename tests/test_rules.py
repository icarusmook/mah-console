# 자동 처리 탭의 규칙·권한(rules.py): guard _extra 추가 편집과 5b 사전 승인 호출(P3-D8) 회귀 테스트.
import json

import pytest

from mah_console import params, rules


@pytest.fixture
def h(tmp_path):
    d = tmp_path / "h"
    (d / "_shared" / "defaults").mkdir(parents=True)
    (d / "_shared" / "defaults" / "guard.json").write_text(json.dumps({
        "sensitive_paths": [".env"], "blocked_commands": ["git push"],
        "scope_risk": {"high": [".github/**"], "low": ["docs/**"]}}), encoding="utf-8")
    (d / "_shared" / "defaults" / "policy.json").write_text(json.dumps({"approval": {"readonly_per_task": 3}}), encoding="utf-8")
    (d / "_local").mkdir()
    (d / "_local" / "overrides.json").write_text(json.dumps({"policy": {"x": 1}}), encoding="utf-8")
    return d


def ok(_):
    return None


def test_state_shows_defaults_and_extras(h):
    s = rules.state(h, run=lambda argv, **kw: type("R", (), {"returncode": 0, "stdout": '{"entries":[{"repo":"r"}]}', "stderr": ""})())
    assert s["guard"]["sensitive_paths"] == {"base": [".env"], "extra": []}
    assert s["scope_risk"] == {"high": [".github/**"], "low": ["docs/**"]}
    assert s["approvals"] == [{"repo": "r"}] and s["readonly_per_task"] == 3


def test_save_extra_adds_keeps_other_keys_and_reverts_on_reject(h):
    base = rules.state(h, run=None)["hash"]
    s = rules.save_extra(h, "sensitive_paths_extra", ["secrets/**", " "], base, ok)
    ov = json.loads((h / "_local/overrides.json").read_text(encoding="utf-8"))
    assert ov == {"policy": {"x": 1}, "guard": {"sensitive_paths_extra": ["secrets/**"]}}
    assert s["guard"]["sensitive_paths"]["extra"] == ["secrets/**"]
    rules.save_extra(h, "sensitive_paths_extra", [], s["hash"], ok)                 # 비우면 키도 지운다
    assert json.loads((h / "_local/overrides.json").read_text(encoding="utf-8")) == {"policy": {"x": 1}}
    before = (h / "_local/overrides.json").read_bytes()
    with pytest.raises(params.Invalid, match="하네스가 거부함"):
        rules.save_extra(h, "blocked_commands_extra", ["rm -rf"], rules.state(h, run=None)["hash"], lambda _: "나쁨")
    assert (h / "_local/overrides.json").read_bytes() == before
    with pytest.raises(params.Conflict):
        rules.save_extra(h, "blocked_commands_extra", ["x"], "old", ok)
    for key, vals in (("sensitive_paths", ["x"]), ("blocked_commands_extra", "x"), ("blocked_commands_extra", [1])):
        with pytest.raises(params.Invalid):
            rules.save_extra(h, key, vals, rules.state(h, run=None)["hash"], ok)


def test_approvals_calls_harness_cli_with_arg_list(h):
    calls = []
    def run(argv, **kw):
        calls.append(argv)
        return type("R", (), {"returncode": 1 if "bad" in argv else 0, "stdout": "", "stderr": "고위험 범위는 사전 승인할 수 없음\n"})()
    assert rules.approvals(h, "py", {"op": "add", "repo": "D:/r", "roles": "codex-main", "write_scope": "src/**",
                                     "allowed_commands": ""}, run=run) is None
    assert calls[-1][1:] == [str(h / "_shared/adapters/assignments.py"), "approvals", "add", "D:/r", "codex-main", "src/**", ""]
    assert rules.approvals(h, "py", {"op": "remove", "repo": "D:/r", "write_scope": "src/**"}, run=run) is None
    assert calls[-1][3:] == ["remove", "D:/r", "src/**"]
    assert rules.approvals(h, "py", {"op": "add", "repo": "bad", "roles": "codex-main", "write_scope": "s"}, run=run) \
        == "고위험 범위는 사전 승인할 수 없음"
    for body in ({"op": "drop"}, {"op": "add", "repo": "r"}, {"op": "remove", "repo": 1, "write_scope": "s"}):
        with pytest.raises(params.Invalid):
            rules.approvals(h, "py", body, run=run)
