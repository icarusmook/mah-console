# 프로젝트 탭 목록(tabs.json)과 탭별 오케스트레이터 콘솔, 동시 실행 한도를 관리한다(P1-D2·D3·D4).
import json
import threading
from pathlib import Path

from mah_console.params import write_new


class Tabs:
    """make_console(prompt) → 시작 전 Console, limit() → 동시 한도, initial() → 첫 실행 때 열 프로젝트 목록."""

    def __init__(self, state_file, make_console, limit, initial):
        self.file, self.make, self.limit = Path(state_file), make_console, limit
        self.lock = threading.Lock()
        self.consoles, self.next = {}, 1
        self.on_replace = None  # 탭 콘솔이 새 프로세스로 바뀌면 부른다(server: 연결 중인 화면을 다시 붙게)
        try:
            self.tabs = [{"id": t["id"], "project": t["project"]}
                         for t in json.loads(self.file.read_text(encoding="utf-8"))]
            self.next = 1 + max((int(t["id"][1:]) for t in self.tabs), default=0)
        except (OSError, ValueError, TypeError, KeyError):
            self.tabs = []
            for p in initial():
                self._new(p)
        self._save()

    def _new(self, project):
        tid, self.next = f"t{self.next}", self.next + 1
        self.tabs.append({"id": tid, "project": project})
        return tid

    def _save(self):
        self.file.parent.mkdir(parents=True, exist_ok=True)
        write_new(self.file, json.dumps(self.tabs, ensure_ascii=False).encode("utf-8"))

    def list(self):
        return [{**t, "running": self._alive(t["id"])} for t in self.tabs]

    def _alive(self, tid):
        c = self.consoles.get(tid)
        return bool(c and c.alive)

    def find(self, project):
        return next((t["id"] for t in self.tabs if t["project"] == project), None)

    def add(self, project):
        with self.lock:
            tid = self.find(project) or self._new(project)
            self._save()
            return tid

    def get(self, tid):
        if not any(t["id"] == tid for t in self.tabs):
            return None
        if tid not in self.consoles:
            self.consoles[tid] = self.make(None)
        return self.consoles[tid]

    def running(self):
        return sum(1 for tid in self.consoles if self._alive(tid))

    def start(self, tid, prompt=None, force=False):
        """콘솔을 띄운다. 이미 돌고 있으면 True. 한도가 찼으면 force일 때만 띄운다."""
        with self.lock:
            if self.get(tid) is None:
                return False
            if self._alive(tid):
                return True
            if not force and self.running() >= self.limit():
                return False
            replaced = prompt is not None or self.consoles[tid].pid is not None
            if replaced:
                self.consoles[tid] = self.make(prompt)  # 예약 시작 문장은 새 프로세스의 인자로만 넘긴다
            self.consoles[tid].start()
        if replaced and self.on_replace:
            self.on_replace(tid)
        return True

    def free_tab(self, project):
        """그 프로젝트의 콘솔이 꺼진 탭, 없으면 새 탭(외부 세션 가져오기용)."""
        with self.lock:
            tid = next((t["id"] for t in self.tabs if t["project"] == project and not self._alive(t["id"])), None)
            tid = tid or self._new(project)
            self._save()
            return tid

    def resume(self, tid, session, cwd):
        """가져온 외부 세션을 이 탭에서 이어 연다. 한 세션을 끝내고 하나를 여는 것이라 동시 한도와 무관하다."""
        with self.lock:
            self.consoles[tid] = self.make(None, session, cwd)
            self.consoles[tid].start()
        if self.on_replace:
            self.on_replace(tid)

    def close(self, tid):
        with self.lock:
            c = self.consoles.pop(tid, None)
            if c is not None:
                c.stop()
            self.tabs = [t for t in self.tabs if t["id"] != tid]
            self._save()

    def stop_all(self):
        for c in self.consoles.values():
            c.stop()
