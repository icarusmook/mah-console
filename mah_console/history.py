# 탭 폴더(cwd)의 지난 오케스트레이터 대화를 호스트별 기록에서 찾아 최근 순으로 보여 준다(P7-D4). 읽기 전용.
import json
import os
import re
from pathlib import Path

HOSTS = ("claude", "codex")  # 오케스트레이터 호스트(P7-D1). gemini는 다음 단계
LIMIT = 10
SCAN = 500  # codex 기록은 폴더가 날짜별이라 최근 파일부터 이만큼만 본다
ID = re.compile(r"^[0-9A-Za-z-]{8,64}$")


def _norm(p):
    return os.path.normcase(os.path.abspath(str(p)))


def _title(text):
    return " ".join(str(text).split())[:80]


def _claude_title(f):
    """첫 사용자 문장. 도구 결과(list)·메타 줄은 건너뛴다."""
    try:
        with open(f, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if d.get("type") == "user" and not d.get("isMeta") and isinstance((d.get("message") or {}).get("content"), str):
                    return _title(d["message"]["content"])
    except OSError:
        pass
    return ""


def claude(cwd, running=(), projects=None):
    folder = Path(projects or Path.home() / ".claude" / "projects") / re.sub(r"[^A-Za-z0-9-]", "-", str(cwd))
    files = sorted(folder.glob("*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)
    out = []
    for f in files:
        if f.stem in running or not ID.match(f.stem):
            continue
        title = _claude_title(f)
        if title:  # 대화가 없는 기록은 이어 갈 것이 없다(SE-A5 실측)
            out.append({"id": f.stem, "title": title, "at": f.stat().st_mtime})
        if len(out) >= LIMIT:
            break
    return out


def _codex_title(f):
    """첫 사용자 입력. 하네스·AGENTS.md 안내(#·<로 시작)는 건너뛴다."""
    try:
        with open(f, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    p = json.loads(line).get("payload") or {}
                except ValueError:
                    continue
                if p.get("type") == "message" and p.get("role") == "user":
                    for c in p.get("content") or []:
                        t = (c or {}).get("text") or ""
                        if t and not t.lstrip().startswith(("#", "<")):
                            return _title(t)
    except OSError:
        pass
    return ""


def codex(cwd, running=(), home=None):
    """대화형(originator codex-tui)이고 처음 폴더가 cwd인 기록만(P7 실측 2·3)."""
    home = Path(home or Path.home() / ".codex")
    files = sorted((home / "sessions").glob("*/*/*/rollout-*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True)
    out, want = [], _norm(cwd)
    for f in files[:SCAN]:
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                meta = json.loads(fh.readline()).get("payload") or {}
        except (OSError, ValueError):
            continue
        sid = meta.get("id")
        if meta.get("originator") != "codex-tui" or not isinstance(sid, str) or not ID.match(sid) or sid in running:
            continue
        if not meta.get("cwd") or _norm(meta["cwd"]) != want:
            continue
        title = _codex_title(f)
        if title:
            out.append({"id": sid, "title": title, "at": f.stat().st_mtime})
        if len(out) >= LIMIT:
            break
    return out


def listing(host, cwd, running=()):
    return {"claude": claude, "codex": codex}[host](cwd, running)
