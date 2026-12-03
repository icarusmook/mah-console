# 하네스 자동 처리 피드(feed*.jsonl)를 읽어 검토 대기함·처리 내역·버튼 문장을 만든다(P3-D1·D3·D4·D7).
import json
import re
from pathlib import Path

from mah_console.assign import state_dir

ID = re.compile(r"^[0-9A-Za-z-]{1,64}$")
TASK = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]*$")
HISTORY = 200
# action → [(버튼, 콘솔 문장)]. 문장은 고정 문구뿐이다 — 피드 문자열(summary·undo)을 넣지 않는다(P3-D4)
BUTTONS = {
    "approval-request": [("이번만 승인", "승인 요청을 이번만 승인"), ("거절(작업 중단)", "승인 요청 거절, 작업 중단")],
    "land-blocked": [("다시 반영", "반영 다시 시도"), ("버리기", "책상 버리기(discard)")],
    "conflict-second": [("버리기", "책상 버리기(discard)"), ("직접 해결함", "충돌 직접 해결했음, 확인 후 진행")],
    "review-exhausted": [("critic 1회 늘리기", "이 작업만 review_max_rounds 1 늘려서 진행"), ("중단", "작업 중단")],
    "timeout-exhausted": [("다른 모델로", "다른 모델로 재배정해서 진행"), ("중단", "작업 중단")],
    "resume-revalidate": [("재검증 후 진행", "재검증하고 진행")],
    "quarantine": [("교체 완료 표시", "비밀 교체 완료"), ("사고 보고", "사고 보고서 작성")],
}
OTHER = [("확인", "확인")]


def read(folder=None):
    """회전된 파일부터 읽는다. 해석 안 되는 줄·객체 아닌 줄은 건너뛴다(FD-D4)."""
    folder = Path(folder) if folder else state_dir()
    rows = []
    for name in ("feed.1.jsonl", "feed.jsonl"):
        try:
            lines = (folder / name).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and isinstance(r.get("id"), str):
                rows.append(r)
    return rows


def _open(rows):
    """해결 안 된 human 항목(id 기준 하나, 회전 재기록 중복 제거)."""
    done = {r.get("resolves") for r in rows if r.get("kind") == "resolved"}
    return {r["id"]: r for r in rows if r.get("kind") == "human" and r["id"] not in done}


def _verification(harness, task):
    if not isinstance(task, str) or not TASK.match(task):
        return None
    try:
        lines = (Path(harness) / "tasks" / task / "log.md").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    return next((l for l in reversed(lines) if "[VERIFICATION]" in l), None)


def view(harness, folder=None):
    rows = read(folder)
    inbox = [{**r, "buttons": [b for b, _ in BUTTONS.get(r.get("action"), OTHER)]} for r in _open(rows).values()]
    history = []
    for r in reversed([r for r in rows if r.get("kind") == "auto"][-HISTORY:]):
        if r.get("action") in ("land", "land-retry"):  # 반영 카드(P3-D3): 근거는 log의 마지막 [VERIFICATION]
            r = {**r, "verification": _verification(harness, r.get("task"))}
        history.append(r)
    return {"inbox": inbox, "history": history}


def sentence(rows, fid, button):
    """(project, 콘솔 문장). button은 대기함 항목의 버튼 번호 또는 내역 항목의 "undo". 맞지 않으면 ValueError."""
    if not isinstance(fid, str) or not ID.match(fid):
        raise ValueError("id 형식 오류")
    if button == "undo":
        r = next((r for r in rows if r["id"] == fid and r.get("kind") == "auto" and r.get("undo")), None)
        if r is None:
            raise ValueError("되돌릴 수 있는 자동 처리 항목이 아님")
        return r.get("project"), f"feed:{fid} 되돌려줘"
    r = _open(rows).get(fid)
    choices = BUTTONS.get(r.get("action"), OTHER) if r else []
    if not isinstance(button, int) or isinstance(button, bool) or not 0 <= button < len(choices):
        raise ValueError("해결 안 된 항목·버튼이 아님")
    return r.get("project"), f"feed:{fid} {choices[button][1]}"


def etag(folder=None):
    folder = Path(folder) if folder else state_dir()
    parts = []
    for name in ("feed.1.jsonl", "feed.jsonl"):
        try:
            s = (folder / name).stat()
            parts.append(f"{s.st_mtime_ns}-{s.st_size}")
        except OSError:
            parts.append("0")
    return '"' + ".".join(parts) + '"'
