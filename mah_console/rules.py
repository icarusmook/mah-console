# 자동 처리 탭의 규칙·권한(P3-D8): guard 기본값·고위험/완충 범위 보기, guard _extra 추가 편집, 5b 저장소별 사전 승인 보기·추가·철회.
import json
import subprocess
import sys
from pathlib import Path

from mah_console import params

EXTRA = {"sensitive_paths_extra": "sensitive_paths", "blocked_commands_extra": "blocked_commands"}  # 하네스 config.sh가 받는 키뿐


def _cli(harness):
    return str(Path(harness) / "_shared" / "adapters" / "assignments.py")


def _ov(raw):
    try:
        ov = json.loads(raw.decode("utf-8-sig")) if raw else {}
    except ValueError:
        raise params.Invalid("overrides.json이 JSON이 아님 — 직접 고친 뒤 다시 시도") from None
    return ov if isinstance(ov, dict) else {}


def state(harness, python=sys.executable, run=subprocess.run):
    """run=None이면 사전 승인 목록을 읽지 않는다."""
    h = Path(harness)
    g = params._read(h / "_shared" / "defaults" / "guard.json")
    p = params._ovpath(h)
    raw = p.read_bytes() if p.exists() else None
    try:
        extra = _ov(raw).get("guard") or {}
    except params.Invalid:
        extra = {}
    approvals, error = [], None
    if run:
        try:
            r = run([python, _cli(h), "approvals", "list"], capture_output=True, text=True, encoding="utf-8", timeout=30)
            approvals = json.loads(r.stdout)["entries"] if r.returncode == 0 else []
            error = None if r.returncode == 0 else (r.stderr.strip() or f"exit {r.returncode}")
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as e:
            error = f"사전 승인 목록을 읽을 수 없음: {e}"
    try:
        per_task = params._read(h / "_shared" / "defaults" / "policy.json")["approval"]["readonly_per_task"]
    except (OSError, ValueError, KeyError):
        per_task = None
    return {"guard": {base: {"base": g.get(base, []), "extra": extra.get(key, [])} for key, base in EXTRA.items()},
            "scope_risk": g.get("scope_risk", {}), "approvals": approvals, "approvals_error": error,
            "readonly_per_task": per_task, "hash": params._hash(raw)}


def save_extra(harness, key, values, base_hash, check):
    """guard._extra 목록 하나를 통째로 바꾼다(빈 줄 제거, 비면 키 삭제). 기본 목록은 손대지 않는다(하네스가 추가만 허용)."""
    if key not in EXTRA:
        raise params.Invalid(f"다룰 수 없는 항목: {key}")
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        raise params.Invalid("값은 문자열 목록이어야 함")
    values = [v.strip() for v in values if v.strip()]
    with params._lock(params._ovpath(harness)):
        p = params._ovpath(harness)
        raw = p.read_bytes() if p.exists() else None
        if params._hash(raw) != base_hash:
            raise params.Conflict("다른 곳에서 overrides.json이 바뀌었음 — 다시 불러온 뒤 저장")
        ov = _ov(raw)
        if values:
            params._set(ov, f"guard.{key}", values)
        else:
            params._unset(ov, f"guard.{key}")
        params.write_checked(harness, raw, ov, check)
    return state(harness, run=None)


def approvals(harness, python, body, run=subprocess.run):
    """5b 사전 승인 추가·철회를 하네스 CLI에 맡긴다(판정·고위험 범위 거부는 하네스, RA-D2·D4). 거부면 하네스 문장, 성공이면 None."""
    op = body.get("op")
    names = {"add": ("repo", "roles", "write_scope"), "remove": ("repo", "write_scope")}.get(op)
    if names is None:
        raise params.Invalid("op는 add 또는 remove")
    args = [body.get(n) for n in names]
    if op == "add":
        args.append(body.get("allowed_commands") or "")
    if not all(isinstance(a, str) for a in args) or not all(a.strip() for a in args[:len(names)]):
        raise params.Invalid(f"{', '.join(names)} 필요(문자열)")
    r = run([python, _cli(harness), "approvals", op, *args], capture_output=True, text=True, encoding="utf-8", timeout=30)
    return None if r.returncode == 0 else ((r.stderr or r.stdout).strip()[:400] or f"exit {r.returncode}")
