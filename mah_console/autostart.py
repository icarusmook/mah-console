# 예약 시작: 하네스 scheduler.sh next가 낸 작업을 그 프로젝트의 빈 탭에 새 Claude 세션으로 띄운다(P1-D7, 하네스 MS-D6·D9).
import os
import re
import subprocess
import time
from datetime import datetime, timedelta

from mah_console.board import NAME, project_of
from mah_console.params import Conflict, _lock
from mah_console.waits import codex_reset

PROMPT = "(예약 시작) tasks/{task} 재진입해서 이어서 진행해"
RESUME = "(한도 리셋) 멈춘 곳에서 이어서 진행"  # P8-D2: 고정 문구만 입력한다
REPEAT_S = 600  # 같은 작업을 다시 띄우지 않는 시간(세션이 claim하기 전 중복 방지)


def scheduler_next(bash, harness):
    """하네스 스케줄러 판정. 시작할 작업 이름 또는 빈 문자열."""
    r = subprocess.run([bash, f"{harness}/_shared/scheduler.sh", "next"], cwd=harness,
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode != 0:
        raise OSError(f"scheduler.sh exit {r.returncode}: {r.stderr.strip()[:200]}")
    return r.stdout.strip()


class AutoStart:
    def __init__(self, tabs, next_task, tasks_dir, clock=time.monotonic, vendor_ok=lambda v: True, pause=1.0):
        self.tabs, self.next_task, self.tasks, self.clock = tabs, next_task, tasks_dir, clock
        self.vendor_ok, self.pause = vendor_ok, pause
        self.enabled, self.started, self.last_error, self.resumed = True, {}, None, set()

    def resume_limited(self, now=None):
        """P8-D1·D2: 한도로 멈춘 codex 탭을 리셋 1분 뒤 고정 문구로 한 번 깨운다(⏱를 따름). 깨운 탭 id 목록.
        claude 탭은 Claude Code 내장 이어 가기(autoContinueAtUsageLimit)가 맡는다.
        조건: 탭이 일하는 중이 아님 + 문구의 리셋 시각이 지남(모르면 안 함) + 하네스 사용량 판정이 중지가 아님 + 같은 멈춤에 처음."""
        if not self.enabled:
            return []
        now, woke = now or datetime.now(), []
        for t in self.tabs.list():
            if t.get("host") != "codex" or not t["running"]:
                continue
            c = self.tabs.get(t["id"])
            hit = c.osc != "Working" and codex_reset(c.tail(), now)
            key = hit and (t["id"], hit[0])
            if not hit or hit[1] is None or now < hit[1] + timedelta(minutes=1) or key in self.resumed \
                    or not self.vendor_ok("codex"):
                continue
            self.resumed.add(key)
            c.write(RESUME)
            time.sleep(self.pause)  # 바로 이어진 Enter는 붙여넣기의 줄바꿈으로 받는다(P7 실측)
            c.write("\r")
            woke.append(t["id"])
        return woke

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
