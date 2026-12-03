# 파라미터 탭: 하네스 덮어쓰기 허용 항목을 읽고, 기본값과 다른 값만 _local/overrides.json에 쓴 뒤 하네스 검증기로 판정한다(P2-D1~D5).
import hashlib
import json
import os
import subprocess
import tempfile
import time

if os.name == "nt":
    import msvcrt
else:
    import fcntl
from contextlib import contextmanager
from pathlib import Path

POLICY = [  # (키, 이름, 최소, 최대, 단위) — 범위는 하네스 route_by_usage의 POLICY_LIMITS·SESSIONS_LIMITS와 같다(테스트로 확인)
    ("policy.sessions.max_concurrent", "동시 실행 한도", 1, 8, "개"),
    ("policy.usage.resource_wait_threshold", "사용량 중지 기준", 1, 100, "%"),
    ("policy.usage.preference_threshold", "벤더 선호 전환 차이", 0, 100, "%p"),
    ("policy.usage.stale_after_minutes", "사용량 정보 유효 시간", 1, 60, "분"),
]
TIMEOUT = (60, 3600)  # 하네스 config.sh의 timeout 범위
PRESETS = {  # 폼만 채운다. 벤더 선호 전환 차이는 넣지 않는다(사용자 결정 2026-11-29)
    "절약": {"policy.sessions.max_concurrent": 1, "policy.usage.resource_wait_threshold": 75,
           "policy.usage.stale_after_minutes": 10, "backends.workers.codex-main.timeout": 300,
           "backends.workers.codex-critic.timeout": 300, "backends.workers.gemini.timeout": 300},
    "균형": {"policy.sessions.max_concurrent": 2, "policy.usage.resource_wait_threshold": 85,
           "policy.usage.stale_after_minutes": 10, "backends.workers.codex-main.timeout": 300,
           "backends.workers.codex-critic.timeout": 300, "backends.workers.gemini.timeout": 300},
    "품질": {"policy.sessions.max_concurrent": 3, "policy.usage.resource_wait_threshold": 92,
           "policy.usage.stale_after_minutes": 10, "backends.workers.codex-main.timeout": 1200,
           "backends.workers.codex-critic.timeout": 600, "backends.workers.gemini.timeout": 600},
}


class Invalid(ValueError):
    pass


class Conflict(RuntimeError):
    pass


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _get(d, key):
    for part in key.split("."):
        d = d[part]
    return d


def items(harness):
    """화면이 다루는 항목과 기준값(기본값 + 프로필, 덮어쓰기 제외). 프로필은 이 값들을 바꾸지 않는다."""
    h = Path(harness)
    policy = {"policy": _read(h / "_shared" / "defaults" / "policy.json")}
    out = [{"key": k, "name": n, "min": lo, "max": hi, "unit": u, "base": _get(policy, k)} for k, n, lo, hi, u in POLICY]
    for worker, spec in _read(h / "_shared" / "backends.json")["workers"].items():
        if isinstance(spec.get("timeout"), (int, float)):
            out.append({"key": f"backends.workers.{worker}.timeout", "name": f"{worker} 타임아웃",
                        "min": TIMEOUT[0], "max": TIMEOUT[1], "unit": "초", "base": spec["timeout"]})
    return out


def _ovpath(harness):
    return Path(harness) / "_local" / "overrides.json"


def _hash(data):
    return hashlib.sha256(data).hexdigest() if data is not None else ""


def state(harness):
    p = _ovpath(harness)
    raw = p.read_bytes() if p.exists() else None
    try:
        ov = json.loads(raw.decode("utf-8-sig")) if raw else {}
    except ValueError:
        ov = {}
    rows = []
    for it in items(harness):
        try:
            value = _get(ov, it["key"])
        except (KeyError, TypeError):
            value = it["base"]
        rows.append({**it, "value": value})
    return {"items": rows, "hash": _hash(raw), "presets": PRESETS}


def _set(d, key, value):
    parts = key.split(".")
    for part in parts[:-1]:
        d = d.setdefault(part, {})
    d[parts[-1]] = value


def _unset(d, key):
    parts, trail = key.split("."), []
    for part in parts[:-1]:
        if not isinstance(d.get(part), dict):
            return
        trail.append((d, part))
        d = d[part]
    d.pop(parts[-1], None)
    for parent, part in reversed(trail):  # 비어 버린 상위 객체도 지운다
        if parent[part]:
            break
        del parent[part]


def validate(harness, bash, python):
    """하네스 검증기(config.sh, route_by_usage.py --policy). 실패면 오류 문장, 통과면 None."""
    h = str(harness)
    for cmd in ([bash, f"{h}/_shared/config.sh"], [python, f"{h}/_shared/adapters/route_by_usage.py", "--policy"]):
        r = subprocess.run(cmd, cwd=h, capture_output=True, text=True, encoding="utf-8", timeout=60)
        if r.returncode != 0:
            return (r.stderr or r.stdout).strip()[:400] or f"exit {r.returncode}"
    return None


def save(harness, values, base_hash, check):
    """values: {키: 정수}. base_hash: 화면을 열 때의 파일 해시. check(harness) → 오류 문장 또는 None.
    해시 확인부터 교체·검증·복구까지 프로세스 사이 잠금 안에서 한다(겹친 두 저장 중 하나는 409, 레드팀 r1 #5)."""
    with _lock(_ovpath(harness)):
        return _save(harness, values, base_hash, check)


def write_new(p, data):
    """같은 폴더에 새 이름으로 배타 생성한 뒤 바꿔 끼운다 — 그 자리에 미리 둔 링크를 따라 덮어쓰지 않는다(레드팀 r5)."""
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=p.name + ".", suffix=".tmp")
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, p)


@contextmanager
def _lock(p, wait=150):
    """OS 파일 잠금(<파일>.oslock). 쥔 프로세스가 끝나면 OS가 풀어 잔재를 치울 일이 없다(레드팀 r3 #5).
    검증기가 최대 120초라 그보다 길게 기다린다."""
    lock = p.with_name(p.name + ".oslock")
    p.parent.mkdir(parents=True, exist_ok=True)
    f = open(lock, "a+b")
    try:
        deadline = time.monotonic() + wait
        while True:
            try:
                if os.name == "nt":
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise Conflict("다른 저장이 진행 중 — 잠시 뒤 다시 저장") from None
                time.sleep(0.1)
        try:
            yield
        finally:
            if os.name == "nt":
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    finally:
        f.close()


def _save(harness, values, base_hash, check):
    spec = {i["key"]: i for i in items(harness)}
    for k, v in values.items():
        i = spec.get(k)
        if i is None:
            raise Invalid(f"다룰 수 없는 항목: {k}")
        if isinstance(v, bool) or not isinstance(v, int) or not i["min"] <= v <= i["max"]:
            raise Invalid(f"{i['name']}: {i['min']}~{i['max']} 정수여야 함")
    p = _ovpath(harness)
    raw = p.read_bytes() if p.exists() else None
    if _hash(raw) != base_hash:
        raise Conflict("다른 곳에서 overrides.json이 바뀌었음 — 다시 불러온 뒤 저장")
    try:
        ov = json.loads(raw.decode("utf-8-sig")) if raw else {}
    except ValueError:
        raise Invalid("overrides.json이 JSON이 아님 — 직접 고친 뒤 다시 시도") from None
    for k, v in values.items():
        if v == spec[k]["base"]:
            _unset(ov, k)
        else:
            _set(ov, k, v)
    write_checked(harness, raw, ov, check)
    return state(harness)


def write_checked(harness, raw, ov, check):
    """원본(raw)을 .bak으로 두고 ov를 쓴 뒤 하네스 검증. 거부면 원래대로 되돌리고 Invalid(P2-D2, P3b도 같은 절차)."""
    p = _ovpath(harness)
    bak = p.with_name("overrides.json.bak")
    if raw is not None:
        write_new(bak, raw)
    write_new(p, (json.dumps(ov, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    try:
        err = check(harness)
    except Exception as e:  # 시간 초과·실행 실패도 거부로 본다 — 검증 안 된 설정을 남기지 않는다(레드팀 r1 #6)
        err = f"검증기 실행 실패: {e}"
    if err:
        if raw is None:
            p.unlink()
        else:
            os.replace(bak, p)
        raise Invalid(f"하네스가 거부함: {err}")
