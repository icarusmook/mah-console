# 예약 시작: 하네스 scheduler.sh next가 낸 작업을 그 프로젝트의 빈 탭에 새 Claude 세션으로 띄운다(P1-D7, 하네스 MS-D6·D9).
import os
import re
import subprocess
import time

from mah_console.board import NAME, project_of
from mah_console.params import Conflict, _lock

PROMPT = "(예약 시작) tasks/{task} 재진입해서 이어서 진행해"
REPEAT_S = 600  # 같은 작업을 다시 띄우지 않는 시간(세션이 claim하기 전 중복 방지)


def scheduler_next(bash, harness):
    """하네스 스케줄러 판정. 시작할 작업 이름 또는 빈 문자열."""
    r = subprocess.run([bash, f"{harness}/_shared/scheduler.sh", "next"], cwd=harness,
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode != 0:
        raise OSError(f"scheduler.sh exit {r.returncode}: {r.stderr.strip()[:200]}")
    return r.stdout.strip()


class AutoStart:
    def __init__(self, tabs, next_task, tasks_dir, clock=time.monotonic):
        self.tabs, self.next_task, self.tasks, self.clock = tabs, next_task, tasks_dir, clock
        self.enabled, self.started, self.last_error = True, {}, None

    def tick(self):
        """한 번 판정한다. 띄운 작업 이름 또는 None."""
        if not self.enabled:
            return None
        try:
            name = self.next_task()
            self.last_error = None
        except (OSError, subprocess.SubprocessError) as e:
            self.last_error = str(e)
            return None
        if not NAME.match(name or "") or name in (".", ".."):
            return None
        if self.clock() - self.started.get(name, -REPEAT_S) < REPEAT_S:
            return None
        try:
            project = project_of((self.tasks / name / "task.md").read_text(encoding="utf-8", errors="replace"))
        except OSError:
            return None
        if self.tabs.running() >= self.tabs.limit():
            return None
        tid = self.tabs.find(project)
        if tid and self.tabs.get(tid).alive:
            return None  # 사람이 쓰고 있을 수 있는 콘솔에는 입력하지 않는다
        token = reserve(self.tasks / name)
        if not token:
            return None  # 다른 콘솔이 방금 띄웠다
        tid = tid or self.tabs.add(project)
        if not self.tabs.start(tid, prompt=PROMPT.format(task=name)):
            release(self.tasks / name, token)
            return None
        self.started[name] = self.clock()
        return name


def reserve(task_dir, now=time.time):
    """같은 하네스를 보는 콘솔 사이의 예약 시작 중복 방지(레드팀 r1 #11). tasks/<작업>/.autostart에 내 표식을 남기고 그 값을 돌려준다.
    REPEAT_S보다 오래된 표식은 세션이 claim을 못 하고 끝난 잔재로 보고 바꾼다. 확인과 교체는 OS 잠금 안에서 한다(레드팀 r3 #4)."""
    mark = task_dir / ".autostart"
    token = f"{int(now())}-{os.getpid()}-{time.monotonic_ns()}"
    try:
        with _lock(mark, wait=5):
            if mark.exists() and now() - mark.stat().st_mtime < REPEAT_S:
                return None
            # 새 파일을 만들어 바꿔 끼운다 — 기존 표식(링크일 수도 있음)의 내용을 덮어쓰지 않는다(레드팀 r4 #3)
            tmp = mark.with_name(f".autostart.{os.getpid()}.tmp")
            with open(tmp, "x", encoding="utf-8") as f:
                f.write(token)
            os.replace(tmp, mark)
            return token
    except (Conflict, OSError):
        return None


def release(task_dir, token):
    """내 표식일 때만 지운다 — 그새 다른 콘솔이 바꾼 표식은 건드리지 않는다."""
    mark = task_dir / ".autostart"
    try:
        with _lock(mark, wait=5):
            if mark.read_text(encoding="utf-8") == token:
                mark.unlink()
    except (Conflict, OSError):
        pass
