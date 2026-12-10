# 하네스 tasks/를 읽어 작업 보드(프로젝트 판정·열 분류·카드)를 만든다. 읽기 전용(P1-D1·D5·D6).
import hashlib
import json
import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from mah_console import stream

NAME = re.compile(r"^[A-Za-z0-9._-]+$")
STAMP = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2})\]")
TAG = re.compile(r"^\[[^]]*\]\s*\[([A-Z_]+)\]")
KNOWN = {"pending", "queued", "in_progress", "reviewing", "done", "handoff"}
OTHER = "기타"


def _field(text, key):
    m = re.search(rf"^[ \t-]*{key}:[ \t]*(.*)$", text, re.M)
    if not m:
        return ""
    return re.sub(r"\s+#.*$", "", m.group(1)).strip().strip("\"'")


def project_of(text):
    """① project: ② target_repo 폴더 이름 ③ promote_to의 projects\\<이름> ④ 기타."""
    p = _field(text, "project")
    if p and p != "none":
        return p
    repo = _field(text, "target_repo").replace("\\", "/").rstrip("/")
    if repo.endswith("/."):
        repo = repo[:-2]
    if repo and repo != "none":
        return repo.rsplit("/", 1)[-1]
    m = re.search(r"[\\/]projects[\\/]([^\\/\s]+)", _field(text, "promote_to"))
    return m.group(1) if m else OTHER


def column_of(status):
    if status in ("pending", "queued") or status.startswith("waiting_"):
        return "queue"
    if status == "reviewing":
        return "review"
    if status == "done":
        return "done"
    return "progress"  # in_progress·handoff, 그리고 허용 집합 밖의 상태(⚠)


def claude_pids():
    """살아 있는 오케스트레이터(claude.exe·codex.exe, P7) PID 집합(tasklist 한 번). 확인에 실패하면 None — 모두 죽음으로 보지 않는다."""
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, timeout=10, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return {row.split('","')[1] for row in out.splitlines() if row.lower().startswith(('"claude.exe"', '"codex.exe"'))}


def _owner(d, alive):
    try:
        pid = str(json.loads((d / ".owner").read_text(encoding="utf-8")).get("pid", ""))
    except FileNotFoundError:
        return "none"
    except (OSError, ValueError, AttributeError):
        return "unknown"  # 깨진 소유 기록을 '소유 없음'으로 보이지 않는다(레드팀 r5)
    if alive is None:
        return "unknown"
    return "alive" if pid in alive else "dead"


def _stamp(line):
    m = STAMP.match(line)
    return datetime.strptime(m.group(1), "%Y-%m-%d %H:%M") if m else None


def _card(d, text, status, now, alive):
    log = (d / "log.md").read_text(encoding="utf-8", errors="replace") if (d / "log.md").exists() else ""
    lines = [l for l in log.splitlines() if l.startswith("[")]
    start = _stamp(lines[0]) if lines else None
    if start is None and re.fullmatch(r"\d{4}-\d{2}-\d{2}", _field(text, "created")):
        start = datetime.strptime(_field(text, "created"), "%Y-%m-%d")
    agents, live = [], stream.last(d)   # P4-D4·D5: 역할별 마지막 이벤트 한 줄과 멈춤
    for w in sorted(p for p in (d / "workers").glob("*") if p.is_dir()):
        tags = [TAG.match(l).group(1) for l in lines if w.name in l and TAG.match(l)]
        ev = live.get(w.name, {})
        agents.append({"role": w.name, "state": "result" if (w / "result.md").exists() else "brief",
                       "tag": tags[-1] if tags else None, "last": ev.get("last", ""),
                       "stalled_min": ev.get("stalled_min") if status != "done" else None})
    return {"name": d.name, "status": status, "priority": _field(text, "priority") or "medium",
            "owner": _owner(d, alive), "warn": status not in KNOWN and not status.startswith("waiting_"),
            "elapsed_min": int((now - start).total_seconds() // 60) if start else None,
            "last": lines[-1][:120] if lines else "", "agents": agents,
            "_ended": _stamp(lines[-1]) if lines else None}


def board(tasks, project, now, alive=...):
    """project의 4열과 전체 프로젝트별 개수. now는 현지 시각(naive) — log.md 시각과 같은 기준."""
    alive = claude_pids() if alive is ... else alive
    cols = {"queue": [], "progress": [], "review": [], "done": []}
    counts, warnings = {}, []
    for md in sorted(Path(tasks).glob("*/task.md")):
        text = md.read_text(encoding="utf-8", errors="replace")
        status = _field(text, "status")
        if not status:
            warnings.append(f"{md.parent.name}: task.md에 status 없음")
            continue
        proj, col = project_of(text), column_of(status)
        c = counts.setdefault(proj, {"progress": 0, "queue": 0})
        if col in c:
            c[col] += 1
        if proj != project:
            continue
        card = _card(md.parent, text, status, now, alive)
        ended = card.pop("_ended")
        if col == "done" and (ended is None or now - ended > timedelta(days=7)):
            continue
        cols[col].append(card)
    return {"columns": cols, "counts": counts, "warnings": warnings}


def etag(tasks):
    """tasks/ 아래 보드가 읽는 파일들의 (경로, mtime, 크기) 요약. 바뀌면 값이 달라진다."""
    parts = []
    for d in sorted(Path(tasks).glob("*")):
        for f in (d / "task.md", d / "log.md", d / ".owner"):
            if f.exists():
                st = f.stat()
                parts.append(f"{f}:{st.st_mtime_ns}:{st.st_size}")
        parts += sorted(str(p) for p in d.glob("workers/*/*.md"))
        parts += [f"{p}:{p.stat().st_mtime_ns}:{p.stat().st_size}" for p in sorted(d.glob("artifacts/events/*.jsonl"))]
    return f'"{hashlib.sha1(chr(10).join(parts).encode()).hexdigest()[:16]}"'


def task_dir(tasks, name):
    """tasks/ 바로 아래의 실제 작업 폴더만 돌려준다(P1 보안 검토). 아니면 None."""
    if not NAME.match(name or "") or name in (".", ".."):
        return None
    root = Path(tasks).resolve()
    d = (root / name).resolve()
    return d if d.parent == root and (d / "task.md").is_file() else None


def task_text(tasks, name):
    """카드 원문."""
    d = task_dir(tasks, name)
    if d is None:
        return None
    log = d / "log.md"
    return {"task": (d / "task.md").read_text(encoding="utf-8", errors="replace"),
            "log": log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""}
