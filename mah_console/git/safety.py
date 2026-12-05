# git 쓰기 지시 전 점검(preflight): 이 저장소를 쓰는 Claude 세션·MAH 작업·잠금·미커밋 변경을 찾는다. gtm safety에서 옮겼다(감사 기록은 뺌, P6-D6).
import json
import re
from pathlib import Path

from mah_console import board
from mah_console.git import ops

SESSIONS = Path.home() / ".claude" / "sessions"


def claude_pids():
    """살아 있는 claude.exe PID(정수) 집합. 목록을 못 읽으면 None — '세션 없음'으로 착각하지 않게 구분한다."""
    alive = board.claude_pids()
    return None if alive is None else {int(p) for p in alive if str(p).isdigit()}


def sessions(paths, folder=None, pids=None):
    """paths(저장소와 그 worktree들) 안에서 도는 살아 있는 Claude Code 세션.
    parent=True: 저장소의 상위 폴더(예: D:\\AI)에서 시작한 세션 — 하위 저장소를 고칠 수도 있지만 확실하지 않아 '참고'로만 쓴다.
    ~/.claude/sessions/*.json만 읽는다(같은 폴더의 .key 파일은 비밀이라 열지 않는다).
    ponytail: PID 재사용은 실행 파일 이름(claude.exe)으로만 거른다. 더 엄격히 하려면 sessions.start_time으로 procStart 비교."""
    alive = (pids or claude_pids)()
    folder = Path(folder) if folder else SESSIONS
    found = []
    for f in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
            pid, cwd = int(r["pid"]), str(r.get("cwd", ""))
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if (alive is not None and pid not in alive) or not cwd:
            continue
        parent = not any(ops.inside(cwd, p) for p in paths)
        if parent and not any(ops.inside(p, cwd) for p in paths):
            continue  # 저장소와 관계없는 폴더
        found.append({"pid": pid, "cwd": cwd, "status": r.get("status"), "unverified": alive is None, "parent": parent})
    return found


def _win_path(p):
    """하네스 문서의 Git Bash 경로(/d/AI/x)를 Windows 경로(D:/AI/x)로 바꾼다."""
    m = re.match(r"^/([a-zA-Z])/(.*)$", p)
    return f"{m.group(1).upper()}:/{m.group(2)}" if m else p


def mah_tasks(repo, tasks):
    """target_repo가 이 저장소인, 끝나지 않은 하네스 작업. 소유 세션(.owner)이 있으면 함께 보여 준다. 읽기만 한다."""
    got = []
    for t in sorted(Path(tasks).glob("*/task.md")) if tasks and Path(tasks).is_dir() else []:
        try:
            text = t.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        st, target = board._field(text, "status"), _win_path(board._field(text, "target_repo"))
        if not target or target == "none" or st == "done":
            continue
        if not (Path(target).is_dir() and ops.same_path(target, repo)):
            continue
        owner = None
        try:
            owner = json.loads((t.parent / ".owner").read_text(encoding="utf-8")).get("pid")
        except (OSError, ValueError, AttributeError):
            pass
        got.append({"task": t.parent.name, "status": st or "?", "owner_pid": owner})
    return got


def agent_branch(name):
    """하네스 책상 브랜치(mah/<task>-<role>)인지. 맞으면 작업 이름을 돌려준다."""
    return name[4:] if name and name.startswith("mah/") else None


# 작업 폴더 파일을 바꾸는 조작은 미커밋 변경이 있으면 막는다
DIRTY_BLOCKS = {"merge", "revert", "switch", "pull"}
# 사람·에이전트의 작업 폴더나 브랜치를 바꾸는 조작만 세션·MAH 작업이 있을 때 보류한다(gtm HOLD_OPS)
HOLD_OPS = {"merge", "revert", "switch", "pull", "branch_delete", "worktree_remove"}


def preflight(repo, wt, op, tasks, folder=None, pids=None):
    """막아야 할 것(blockers: 지시 불가), 사람이 판단할 것(holds: 사유를 받으면 지시 가능), 참고(warnings).
    설계: 세션은 GUI가 볼 수 있지만 에이전트는 서로를 모른다 → 지시 문장을 넣기 전에 GUI가 멈춘다."""
    blockers, holds, warnings = [], [], []
    paths = [w["path"] for w in ops.worktrees(repo)]
    if wt:
        if ops.git_path(wt, "index.lock").exists():
            blockers.append("index.lock이 있음 — 다른 git 작업이 진행 중이거나 비정상 종료됨")
        for name, what in (("MERGE_HEAD", "병합"), ("REVERT_HEAD", "revert"), ("CHERRY_PICK_HEAD", "cherry-pick")):
            if ops.git_path(wt, name).exists():
                blockers.append(f"끝나지 않은 {what}이 있음 — 먼저 마무리하거나 취소하세요")
        if ops.git_path(wt, "rebase-merge").exists() or ops.git_path(wt, "rebase-apply").exists():
            blockers.append("진행 중인 rebase가 있음")
        if op in DIRTY_BLOCKS:
            dirty = ops.status(wt)
            if dirty:
                blockers.append(f"커밋 안 된 변경 {len(dirty)}개 — 먼저 커밋하거나 정리하세요(남의 변경을 덮지 않음)")
        br = ops.current_branch(wt)
        if op in ("merge", "revert", "pull") and br:
            b = next((x for x in ops.branches(repo)["local"] if x["name"] == br), None)
            if b and b["behind"]:
                warnings.append(f"{br}이(가) 원격보다 {b['behind']}커밋 뒤 — pull 먼저 권장(마지막 fetch 기준)")
            if agent_branch(br):
                holds.append(f"{br}은(는) MAH 에이전트 책상 브랜치 — 하네스가 land/discard로 관리함")
    alive = (pids or claude_pids)()  # 한 번만 읽는다(tasklist는 느리다)
    ss = sessions(paths, folder, lambda: alive)
    for s in ss:
        if s["parent"]:
            warnings.append(f"Claude 세션 PID {s['pid']}이 상위 폴더 {s['cwd']}에서 실행 중 — 이 저장소를 고치는지는 모름")
        else:
            holds.append(f"Claude 세션 PID {s['pid']}({s['status'] or '?'})이 {s['cwd']}에서 실행 중")
    if alive is None:
        warnings.append("프로세스 목록을 읽지 못함 — 세션 탐지 결과를 믿을 수 없음")
    mt = mah_tasks(repo, tasks)
    for t in mt:
        holds.append(f"MAH 작업 '{t['task']}'({t['status']})이 이 저장소를 대상으로 함")
    if op not in HOLD_OPS:
        warnings += [f"(참고) {h}" for h in holds]
        holds = []
    return {"op": op, "worktree": wt, "blockers": blockers, "holds": holds, "warnings": warnings,
            "sessions": ss, "mah_tasks": mt, "ok": not blockers and not holds}
