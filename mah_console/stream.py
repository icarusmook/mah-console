# 하네스 이벤트 사본(tasks/<task>/artifacts/events/*.jsonl)을 읽어 사람이 읽을 줄로 요약한다. 읽기 전용(P4-D1~D5).
import json
import time
from pathlib import Path

CAP = 256 * 1024     # 한 번에 돌려주는 파일당 최대 바이트(보안 검토 — 큰 local 스트림)
TAIL = 4096          # 카드 한 줄은 파일 끝만 읽는다(P4-D4)
STALL_S = 5 * 60     # 이벤트 없이 이만큼 지나면 멈춤(P4-D5)
MAX_FILES = 200      # 작업당 보는 이벤트 파일 수(가장 최근 것) — 워커가 만든 대량 파일(레드팀 p45 B-2)
JOURNAL_PEEK = 64 * 1024  # 저널은 앞뒤만 읽는다(시작 표시는 앞, 종료 표시는 뒤)
ICON = {"msg": "💬 ", "done": "✅ ", "info": "ℹ ", "delta": "✍ ", "error": "⚠ "}


def _e(k, s=""):
    return {"k": k, "s": str(s)[:300]}


def summarize(line):
    """줄 하나 → {"k": 종류, "s": 요약}. 종류: msg·cmd·done·info·delta·error·hide(내부 줄)·raw(해석 불가)."""
    try:
        o = json.loads(line)
    except ValueError:
        return _e("raw", line.strip())
    if not isinstance(o, dict):
        return _e("raw", line.strip())
    t, ev = o.get("type"), o.get("event")
    if t == "item.completed":                                    # codex exec --json
        it = o.get("item") or {}
        if it.get("type") == "agent_message":
            return _e("msg", it.get("text", ""))
        if it.get("type") == "command_execution":
            return _e("cmd", f"$ {it.get('command', '')} (exit {it.get('exit_code')})")
        return _e("hide")
    if t == "turn.completed":
        u = o.get("usage") or {}
        return _e("done", f"토큰 in {u.get('input_tokens')} · out {u.get('output_tokens')}")
    if t == "error" or t == "turn.failed":
        return _e("error", o.get("message") or (o.get("error") or {}).get("message", ""))
    if t == "assistant":                                         # claude stream-json
        parts = [c.get("text", "") if c.get("type") == "text" else f"🔧 {c.get('name')}"
                 for c in (o.get("message") or {}).get("content") or [] if c.get("type") in ("text", "tool_use")]
        return _e("msg", " · ".join(p for p in parts if p)) if parts else _e("hide")
    if t == "result":
        return _e("error" if o.get("is_error") else "done", o.get("result", ""))
    if ev == "step_update":                                      # agy stream-json
        d = (o.get("step_update") or {}).get("text_delta")
        return _e("delta", d) if d else _e("hide")
    if ev == "result":                                           # agy·local 마지막 줄
        r = o.get("result") or {}
        return _e("done" if r.get("status") == "SUCCESS" else "error", r.get("response") or r.get("status", ""))
    if ev == "model":                                            # local 고른 모델
        return _e("info", f"모델 {o.get('model')}")
    if isinstance(o.get("choices"), list):                       # local SSE 조각(생각 조각은 숨김)
        d = ((o["choices"] or [{}])[0].get("delta") or {}).get("content")
        return _e("delta", d) if d else _e("hide")
    return _e("hide")


def _inside(d, p, sub):
    """p가 링크·junction을 따라가도 작업 폴더의 artifacts/<sub> 바로 아래인지(레드팀 p45 B-1)."""
    try:
        return p.resolve().parent == (Path(d).resolve() / "artifacts" / sub)
    except OSError:
        return False


def _events(d):
    fs = [f for f in sorted((d / "artifacts" / "events").glob("*.jsonl")) if _inside(d, f, "events")]
    return fs[-MAX_FILES:]


def _journal(d, f):
    j = d / "artifacts" / "attempts" / f.name
    return j if j.is_file() and _inside(d, j, "attempts") else None


def _role(d, f):
    j = _journal(d, f)
    if j:
        try:
            return json.loads(j.open(encoding="utf-8").readline()).get("role") or "?"
        except (OSError, ValueError):
            return "?"
    return {"-local": "local", "-agy": "gemini"}.get(f.stem[f.stem.rfind("-"):], "?")


def files(d):
    """이벤트 파일 목록(이름 = 시작 시각 순)과 역할(P4-D1)."""
    d = Path(d)
    return [{"name": f.name, "role": _role(d, f), "size": f.stat().st_size}
            for f in _events(d)]


def read(d, since, cap=CAP):
    """since(파일 이름 → 바이트 위치)부터 새 줄. 모르는 파일 이름·정수 아닌 위치면 None(보안 검토)."""
    fs = files(d)
    names = {f["name"] for f in fs}
    if not isinstance(since, dict) or any(k not in names or type(v) is not int or v < 0 for k, v in since.items()):
        return None
    for f in fs:
        start = min(since.get(f["name"], 0), f["size"])
        with open(Path(d) / "artifacts" / "events" / f["name"], "rb") as fh:
            fh.seek(start)
            chunk = fh.read(cap)
        cut = chunk.rfind(b"\n") + 1      # 끝난 줄까지만 — 나머지는 다음 폴링에서
        f["offset"] = start + cut
        f["entries"] = [{**summarize(l), "r": l[:2000]}   # r = 원문(줄 펼치기, P4-D3)
                        for l in chunk[:cut].decode("utf-8", "replace").splitlines() if l.strip()]
    return {"files": fs}


def _finished(d, f):
    j = _journal(d, f)
    if j:
        with open(j, "rb") as fh:
            head = fh.read(JOURNAL_PEEK)
            fh.seek(max(len(head), j.stat().st_size - JOURNAL_PEEK))
            text = (head + b"\n" + fh.read()).decode("utf-8", "replace")
        return '"attempt_finished"' in text or '"run_started"' not in text
    return None   # 저널 없음(local·옛 agy) — 마지막 줄로 판단


def last(d, now=None):
    """역할마다 가장 최근 이벤트 파일의 마지막 요약 한 줄과 멈춘 분(P4-D4·D5)."""
    d, now = Path(d), time.time() if now is None else now
    latest = {}
    for f in _events(d):
        latest[_role(d, f)] = f
    out = {}
    for role, f in latest.items():
        st = f.stat()
        with open(f, "rb") as fh:
            fh.seek(max(0, st.st_size - TAIL))
            lines = fh.read().decode("utf-8", "replace").splitlines()[(1 if st.st_size > TAIL else 0):]
        rows = [summarize(l) for l in lines if l.strip()]
        shown = [r for r in rows if r["k"] != "hide"]
        text = (ICON.get(shown[-1]["k"], "") + shown[-1]["s"])[:120] if shown else ""
        fin = _finished(d, f)
        if fin is None:
            tail = [l for l in lines if l.strip()]
            fin = bool(tail) and '"event": "result"' in tail[-1].replace('"event":"', '"event": "')
        idle = now - st.st_mtime
        out[role] = {"last": text, "stalled_min": int(idle // 60) if not fin and idle >= STALL_S else None}
    return out
