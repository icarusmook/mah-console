# 역할 배정(P2b): 하네스 모델 목록과 슬롯 배정 기록(승인 저장소 assignments.json)을 읽고, 저장은 하네스 검사기 판정에 맡긴다.
import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mah_console.params import Conflict, Invalid, _hash, _lock, write_new

# 슬롯 + 모델 벤더 → 워커. 하네스 assignments.py WORKER의 사본(같은지 테스트로 확인, P2B-D1)
WORKER = {
    ("strategist", "claude"): "claude-main",
    ("engineer", "codex"): "codex-main",
    ("engineer", "claude"): "claude-main",
    ("computer-use", "codex"): "codex-main",
    ("reviewer", "codex"): "codex-critic",
    ("reviewer", "claude"): "claude-critic",  # Codex 오케스트레이터의 교차 벤더 검토자(mah-console P7)
    ("multimodal", "gemini"): "gemini",
}
SLOTS = ["strategist", "engineer", "reviewer", "computer-use", "multimodal"]  # 화면 순서(P2B-D3)
NEW_DAYS = 7


def state_dir():
    """하네스 assignments.state_dir()와 같은 곳(승인 근거는 하네스 루트 밖, SA-D1)."""
    base = os.environ.get("MAH_STATE")
    if base:
        return Path(base)
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "mah"


def _path():
    return state_dir() / "assignments.json"


def _models(harness, now):
    data = json.loads((Path(harness) / "cache" / "models.json").read_text(encoding="utf-8"))
    models = data["models"]
    first = min((m.get("first_seen") or "" for m in models), default="")
    newest = {}
    for m in models:  # 이전 세대: 같은 벤더·이름 계열에서 주 버전이 최신보다 낮은 것(P2B-D4)
        g = re.match(r"(\D*?)(\d+)", m["id"])
        m["_family"], m["_major"] = ((m["vendor"], g.group(1)), int(g.group(2))) if g else (None, None)
        if g:
            newest[m["_family"]] = max(newest.get(m["_family"], 0), m["_major"])
    cutoff = (now - timedelta(days=NEW_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = []
    for m in models:
        seen = m.get("first_seen") or ""
        out.append({"id": m["id"], "name": m.get("name") or m["id"], "vendor": m["vendor"], "via": m.get("via"),
                    "levels": m.get("levels") or [], "default_level": m.get("default_level"),
                    "assignable": bool(m.get("assignable")), "gone": m.get("gone_since") is not None,
                    "size_gb": m.get("size_gb"), "new": seen > first and seen >= cutoff,
                    "older": m["_major"] is not None and m["_major"] < newest[m["_family"]],
                    # Claude 별칭: 목록 기준 버전과 실제 호출에서 본 가장 새 버전(하네스 models.py)
                    "resolves_to": m.get("resolves_to"), "seen": m.get("seen"), "newer_seen": bool(m.get("newer_seen"))})
    return out, data.get("collected_at")


def state(harness, now=None):
    now = now or datetime.now(timezone.utc)
    p = _path()
    raw = p.read_bytes() if p.exists() else None
    try:
        rec = json.loads(raw.decode("utf-8-sig")) if raw else {}
    except ValueError:
        rec = {}
    rec = rec if isinstance(rec, dict) else {}
    try:
        models, collected = _models(harness, now)
        error = None
    except (OSError, ValueError, KeyError, TypeError):
        models, collected, error = [], None, "모델 목록(cache/models.json)을 읽을 수 없음 — [목록 새로고침]"
    slots = rec.get("slots") if isinstance(rec.get("slots"), dict) else {}
    return {"models": models, "collected_at": collected, "error": error, "hash": _hash(raw),
            "orchestrator": (rec.get("orchestrator") or {}).get("model") if isinstance(rec.get("orchestrator"), dict) else None,
            "orchestrator_effort": (rec.get("orchestrator") or {}).get("effort") if isinstance(rec.get("orchestrator"), dict) else None,
            "slots": {s: {"model": e.get("model"), "effort": e.get("effort")} for s, e in slots.items() if isinstance(e, dict)},
            "slot_order": SLOTS, "worker": [{"slot": s, "vendor": v, "worker": w} for (s, v), w in WORKER.items()]}


def check(harness, python):
    """하네스 검사기 판정. 정상이면 None, 아니면 오류 문장."""
    r = subprocess.run([python, str(Path(harness) / "_shared" / "adapters" / "assignments.py"), "check"],
                       cwd=harness, capture_output=True, text=True, encoding="utf-8", timeout=60)
    try:
        got = json.loads(r.stdout)
    except ValueError:
        return (r.stderr or r.stdout).strip()[:400] or f"exit {r.returncode}"
    return None if got.get("status") == "ok" else "; ".join(got.get("errors") or [got.get("status", "?")])[:400]


def refresh(harness, python):
    """하네스 모델 목록 수집기를 다시 돌린다(P2B-D4). 실패면 오류 문장."""
    r = subprocess.run([python, str(Path(harness) / "_shared" / "adapters" / "models.py"), "--refresh"],
                       cwd=harness, capture_output=True, text=True, encoding="utf-8", timeout=120)
    return None if r.returncode == 0 else ((r.stderr or "").strip()[:400] or f"exit {r.returncode}")


def _orchestrator():
    try:
        o = json.loads(_path().read_text(encoding="utf-8-sig")).get("orchestrator") or {}
        return o.get("host") or "claude", o.get("model"), o.get("effort")  # host가 없으면 claude(P7-D5, 이전 기록 호환)
    except (OSError, ValueError, AttributeError):
        return "claude", None, None


def orchestrator_host():
    """새 탭의 기본 호스트(P7-D5). 모르는 값이면 claude."""
    h = _orchestrator()[0]
    return h if h in ("claude", "codex") else "claude"


def orchestrator_model(host="claude"):
    """그 호스트 콘솔 탭에 줄 --model 값(P2B-D6). 배정된 오케스트레이터가 다른 호스트거나 기록이 없거나 깨졌으면 None(기본 모델)."""
    h, m, _ = _orchestrator()
    if h != host:
        return None
    return m if isinstance(m, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,60}", m) else None


def orchestrator_effort(host="claude"):
    """그 호스트 탭에 줄 추론 수준. 모델이 배정돼 있을 때만, 낱말(소문자)만 — 아니면 None(CLI 사용자 설정)."""
    e = _orchestrator()[2]
    return e if orchestrator_model(host) and isinstance(e, str) and re.fullmatch(r"[a-z]{1,10}", e) else None


def save(harness, body, base_hash, check_fn):
    """body: {orchestrator: id|None, orchestrator_effort?, slots: {슬롯: {model, effort}}}. 저장 절차는 P2a와 같다(P2B-D2)."""
    with _lock(_path()):
        return _save(harness, body, base_hash, check_fn)


def _save(harness, body, base_hash, check_fn):
    models = {m["id"]: m for m in state(harness)["models"]}
    orch, slots = body.get("orchestrator"), body.get("slots")
    host = (models.get(orch) or {}).get("via") if isinstance(orch, str) else None
    if orch is not None and host not in ("claude", "codex"):  # P7-D5: 모델의 실행 경로가 곧 호스트
        raise Invalid("오케스트레이터는 Claude Code·Codex 모델만")
    if not isinstance(slots, dict):
        raise Invalid("slots(객체) 필요")
    rec = {"version": 1, "slots": {}}
    if orch:
        rec["orchestrator"] = {"model": orch, "host": host}
        oe = body.get("orchestrator_effort")
        if oe is not None:
            if oe not in models[orch]["levels"]:
                raise Invalid(f"오케스트레이터: 레벨 {oe}은 {orch}이 지원하지 않음")
            rec["orchestrator"]["effort"] = oe
    for slot, e in slots.items():
        if slot not in SLOTS or not isinstance(e, dict) or not isinstance(e.get("model"), str):
            raise Invalid(f"{slot}: 슬롯·모델이 올바르지 않음")
        m = models.get(e["model"])
        worker = WORKER.get((slot, (m or {}).get("vendor")))
        if worker is None:
            raise Invalid(f"{slot}: {e['model']}은 이 슬롯에 둘 수 없음")
        entry = {"worker": worker, "model": e["model"]}
        if e.get("effort") is not None:
            entry["effort"] = e["effort"]
        rec["slots"][slot] = entry
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    raw = p.read_bytes() if p.exists() else None
    if _hash(raw) != base_hash:
        raise Conflict("다른 곳에서 assignments.json이 바뀌었음 — 다시 불러온 뒤 저장")
    bak = p.with_name("assignments.json.bak")
    if raw is not None:
        write_new(bak, raw)
    write_new(p, (json.dumps(rec, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    try:
        err = check_fn(harness)
    except Exception as e:  # 시간 초과·실행 실패도 거부 — 검증 안 된 승인 기록을 남기지 않는다
        err = f"검증기 실행 실패: {e}"
    if err:
        if raw is None:
            p.unlink()
        else:
            os.replace(bak, p)
        raise Invalid(f"하네스가 거부함: {err}")
    return state(harness)
