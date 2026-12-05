# 🌳 탭: 프로젝트 탭 → 저장소 찾기(P6-D3)와, git 쓰기 버튼을 검증된 인자만 담은 한 줄 콘솔 지시 문장으로 바꾸기(P6-D4·D5).
import json
import os
import re
from datetime import datetime
from pathlib import Path

from mah_console import board
from mah_console.git import ops, safety
from mah_console.params import write_new

PROJECTS = Path(os.environ.get("MAH_PROJECTS", r"D:\AI\projects"))
# 지시 문장에 들어가는 이름: 오케스트레이터가 셸 명령으로 옮겨 쓰므로 따옴표·$·`·;·| 같은 글자가 없는 것만(git 규칙보다 좁다)
SAFE_NAME = re.compile(r"^(?!-)[\w./@+-]+$")
BAD_PATH = re.compile(r"[\"$`%\r\n]")
RULE = ("규칙: 실행 전 git status로 미커밋 변경을 확인하고, 실패하면 멈추고 보고해줘. "
        "reset·stash·clean·push --force·branch -D·worktree remove --force는 쓰지 마.")


class Refused(Exception):
    """점검에 걸려 문장을 넣지 않을 때(409). payload에 점검 결과."""

    def __init__(self, msg, preflight=None):
        super().__init__(msg)
        self.preflight = preflight


# ---------- 저장소 찾기 ----------

def _saved(file):
    try:
        d = json.loads(Path(file).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save(file, project, path):
    """사용자가 지정한 저장소(실제 Git 저장소의 최상위만). path가 비면 지정을 지운다."""
    rows = _saved(file)
    if path:
        rows[project] = ops.toplevel(path)
    else:
        rows.pop(project, None)
    Path(file).parent.mkdir(parents=True, exist_ok=True)
    write_new(Path(file), json.dumps(rows, ensure_ascii=False, indent=1).encode("utf-8"))
    return rows.get(project)


def resolve(project, tasks, file, projects=None):
    """{path, source} 또는 {path: None}. 순서: 사용자 지정 → 그 프로젝트 하네스 작업의 target_repo(최근 것부터) → projects\\<이름>.
    사용자 지정을 먼저 본다 — 자동으로 고른 것이 틀렸을 때 바로잡는 수단이라서. 어느 것이든 실제 저장소일 때만."""
    cands = []
    if _saved(file).get(project):
        cands.append((_saved(file)[project], "지정"))
    t = Path(tasks) if tasks else None
    for md in sorted(t.glob("*/task.md"), key=lambda p: p.stat().st_mtime, reverse=True) if t and t.is_dir() else []:
        try:
            text = md.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        repo = safety._win_path(board._field(text, "target_repo"))
        if repo and repo != "none" and board.project_of(text) == project:
            cands.append((repo, f"작업 {md.parent.name}"))
    cands.append((str(Path(projects or PROJECTS) / project), "projects 폴더"))
    for path, source in cands:
        try:
            return {"path": ops.toplevel(path), "source": source}
        except (ops.GitError, OSError):
            continue
    return {"path": None, "source": None}


def candidates(tasks, file, projects=None, n=10):
    """＋ 드롭다운 후보(P1-D12): 하네스 작업이 있었던 프로젝트를 최근 작업 순으로 n개.
    저장소를 못 찾거나 경로에 _로 시작하는 폴더(_scratch 등 실측용)가 있으면 뺀다."""
    last = {}
    for md in Path(tasks).glob("*/task.md"):
        try:
            text = md.read_text(encoding="utf-8", errors="replace")
            t = max(f.stat().st_mtime for f in (md, md.parent / "log.md") if f.exists())
        except OSError:
            continue
        p = board.project_of(text)
        last[p] = max(last.get(p, 0), t)
    out = []
    for p in sorted(last, key=last.get, reverse=True):
        path = resolve(p, tasks, file, projects)["path"]
        if path and not any(part.startswith("_") for part in Path(path).parts):
            out.append(p)
            if len(out) == n:
                break
    return out


def worktree(repo, path):
    """요청의 worktree 경로가 이 저장소의 worktree 중 하나인지(임의 폴더를 문장에 넣지 않게)."""
    for w in ops.worktrees(repo):
        if ops.same_path(w["path"], path or repo):
            return w
    raise ValueError(f"이 저장소의 worktree가 아님: {path}")


# ---------- 인자 검증 ----------

def _name(repo, v, new=False):
    if not isinstance(v, str) or not SAFE_NAME.match(v):
        raise ValueError(f"지시 문장에 넣을 수 없는 이름(영문·숫자·./_@+- 만): {v!r} — 필요하면 터미널에서 직접")
    if new:
        ops.check_branch_name(repo, v)
    else:
        ops.check_rev(repo, v)
    return v


def _path(v):
    if not isinstance(v, str) or not v or BAD_PATH.search(v):
        raise ValueError(f"지시 문장에 넣을 수 없는 경로: {v!r}")
    return str(Path(v))


def _q(p):
    return '"' + str(p).replace("\\", "/") + '"'


# ---------- 조작별 문장 ----------

def _merge(repo, w, b):
    if not w["branch"]:
        raise ValueError("작업 폴더가 브랜치에 있지 않음(detached) — 병합할 브랜치로 먼저 전환")
    src = _name(repo, b.get("source"))
    return (f"{src}를 {w['branch']}에 병합(--no-ff)해줘",
            f"git -C {_q(w['path'])} merge --no-ff --no-edit {src}")


def _revert(repo, w, b):
    sha = b.get("sha")
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{7,64}", sha):
        raise ValueError("커밋 SHA 형식 오류")
    full = ops.check_rev(w["path"], sha)
    if ops.git(w["path"], "merge-base", "--is-ancestor", full, "HEAD", check=False).returncode != 0:
        raise ValueError("현재 브랜치 히스토리에 없는 커밋 — 그 커밋이 들어 있는 브랜치에서 되돌리세요")
    parents = ops.out(w["path"], "rev-list", "--parents", "-n", "1", full).split()[1:]
    m = ""
    if len(parents) > 1:
        ml = b.get("mainline", 1)
        if ml not in range(1, len(parents) + 1):
            raise ValueError("병합 커밋 — 유지할 부모 번호(mainline) 오류")
        m = f" -m {ml}"
    subj = ops.out(w["path"], "log", "-1", "--format=%h", full).strip()
    return (f"커밋 {subj}를 {w['branch'] or 'HEAD'}에서 revert해줘",
            f"git -C {_q(w['path'])} revert --no-edit{m} {full}")


def _switch(repo, w, b):
    br = _name(repo, b.get("branch"))
    return f"작업 폴더를 {br} 브랜치로 전환해줘", f"git -C {_q(w['path'])} switch {br}"


def _pull(repo, w, b):
    return f"{w['branch'] or 'HEAD'}를 원격에서 fast-forward로 받아줘", f"git -C {_q(w['path'])} pull --ff-only"


def _push(repo, w, b):
    br = _name(repo, b.get("branch"))
    if safety.agent_branch(br):
        raise Refused("MAH 에이전트 책상 브랜치는 push하지 않습니다(하네스가 land로 반영)")
    up = ops.git(repo, "rev-parse", "--abbrev-ref", f"{br}@{{upstream}}", check=False).stdout.strip()
    remote = up.split("/", 1)[0] if up else "origin"
    if remote not in [r["name"] for r in ops.remotes(repo)] or not SAFE_NAME.match(remote):
        raise ValueError(f"원격이 없음: {remote}")
    return (f"{br}를 {remote}에 push해줘(force 없이)",
            f"git -C {_q(w['path'])} push {'' if up else '-u '}{remote} {br}")


def _fetch(repo, w, b):
    return "원격을 모두 fetch해줘", f"git -C {_q(repo)} fetch --all --prune"


def _branch_create(repo, w, b):
    name, base = _name(repo, b.get("name"), new=True), _name(repo, b.get("base") or "HEAD")
    return f"{base}에서 새 브랜치 {name}를 만들어줘", f"git -C {_q(repo)} branch {name} {base}"


def _branch_delete(repo, w, b):
    name = _name(repo, b.get("name"))
    if safety.agent_branch(name):
        raise Refused("MAH 에이전트 책상 브랜치는 하네스(land/discard)가 지웁니다")
    return f"병합된 브랜치 {name}를 지워줘(-d, 강제 삭제 아님)", f"git -C {_q(repo)} branch -d {name}"


def _worktree_add(repo, w, b):
    p = _path(b.get("path"))
    if not Path(p).is_absolute() or Path(p).exists():
        raise ValueError(f"새 worktree 경로는 아직 없는 절대 경로여야 함: {p}")
    if b.get("new_branch"):
        name, base = _name(repo, b.get("branch"), new=True), _name(repo, b.get("base") or "HEAD")
        return (f"{base}에서 새 브랜치 {name}로 worktree를 {p}에 만들어줘",
                f"git -C {_q(repo)} worktree add -b {name} {_q(p)} {base}")
    br = _name(repo, b.get("branch"))
    return f"{br} 브랜치를 worktree로 {p}에 열어줘", f"git -C {_q(repo)} worktree add {_q(p)} {br}"


def _worktree_remove(repo, w, b):
    t = worktree(repo, _path(b.get("path")))
    if t["main"]:
        raise Refused("주 작업 폴더는 지울 수 없습니다")
    if t["branch"] and safety.agent_branch(t["branch"]):
        raise Refused("MAH 에이전트 책상은 하네스(land/discard)가 정리합니다")
    return f"worktree {t['path']}를 지워줘(--force 없이)", f"git -C {_q(repo)} worktree remove {_q(t['path'])}"


OPS = {"merge": _merge, "revert": _revert, "switch": _switch, "pull": _pull, "push": _push, "fetch": _fetch,
       "branch_create": _branch_create, "branch_delete": _branch_delete, "worktree_add": _worktree_add,
       "worktree_remove": _worktree_remove}


def sentence(repo, body, tasks, now=None, pf=None):
    """(문장, 점검 결과). 막힘이면 Refused, 보류인데 사유가 없으면 Refused. 문장은 한 줄 — 줄바꿈이 들어가면 콘솔에서 Enter가 된다."""
    op = body.get("op")
    if op not in OPS:
        raise ValueError(f"모르는 조작: {op}")
    w = worktree(repo, body.get("worktree"))
    what, cmd = OPS[op](repo, w, body)
    check = (pf or safety.preflight)(repo, w["path"], op, tasks)
    reason = re.sub(r"\s+", " ", str(body.get("reason") or "")).strip()[:200]
    if check["blockers"]:
        raise Refused("실행 전 점검에서 막힘", check)
    if check["holds"] and not reason:
        raise Refused("보류 사유가 필요함", check)
    seen = f"점검 {(now or datetime.now()).strftime('%H:%M')}: 막힘 없음"
    seen += f", 보류 {len(check['holds'])}건(사유: {reason})" if check["holds"] else ", 보류 없음"
    seen += f", 참고 {len(check['warnings'])}건" if check["warnings"] else ""
    text = f"[🌳 git] {what}. 명령: {cmd} / {seen} / {RULE}"
    if "\n" in text or "\r" in text:
        raise ValueError("문장에 줄바꿈")
    return text, check
