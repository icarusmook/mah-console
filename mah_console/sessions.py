# GUI 밖 터미널의 Claude Code 세션을 세션 기록에서 찾고, 쉬는 중일 때 끝낸 뒤 GUI 콘솔에서 같은 세션으로 이어 연다(SE-D1~D4).
import ctypes
import json
import re
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

SESSIONS = Path.home() / ".claude" / "sessions"
SAFE = re.compile(r"^[\w.-]{1,60}$")  # 콘솔 인자에 넣어도 되는 프로젝트 이름(cmd 특수문자 없음)
WORKERS = {"codex.exe", "agy.exe"}  # 이 세션 아래에서 돌고 있으면 워커 호출 중 → 끝내지 않는다


class _Entry(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]


def process_table():
    """{pid: (부모 pid, 실행 파일 이름 소문자)}. 읽지 못하면 None — 빈 표로 보지 않는다."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = k.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == wintypes.HANDLE(-1).value:
        return None
    try:
        e, out = _Entry(), {}
        e.dwSize = ctypes.sizeof(_Entry)
        ok = k.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            out[e.th32ProcessID] = (e.th32ParentProcessID, e.szExeFile.lower())
            ok = k.Process32NextW(snap, ctypes.byref(e))
        return out or None
    finally:
        k.CloseHandle(snap)


def start_time(pid):
    """프로세스 시작 시각(FILETIME 정수, 세션 기록의 procStart와 같은 값). 열 수 없으면 None."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        t = [wintypes.FILETIME() for _ in range(4)]
        if not k.GetProcessTimes(h, *[ctypes.byref(x) for x in t]):
            return None
        return (t[0].dwHighDateTime << 32) | t[0].dwLowDateTime
    finally:
        k.CloseHandle(h)


def _descendants(pid, procs):
    kids, todo = set(), [pid]
    while todo:
        p = todo.pop()
        for c, (parent, _) in procs.items():
            if parent == p and c not in kids and c != pid:
                kids.add(c); todo.append(c)
    return kids


def external(gui_pids, procs, started=start_time, folder=SESSIONS):
    """살아 있는 GUI 밖 대화형 세션 목록. 세션 기록(*.json)만 읽는다 — 같은 폴더의 .key(비밀)는 열지 않는다.
    PID 재사용에 속지 않게 실행 파일 이름과 procStart까지 맞아야 한다. GUI 콘솔(gui_pids)의 자식은 뺀다."""
    out = []
    for f in sorted(folder.glob("*.json")):
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
            pid = int(r["pid"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        parent, name = procs.get(pid, (None, ""))
        if r.get("kind") != "interactive" or name != "claude.exe" or parent in gui_pids:
            continue
        if str(started(pid)) != str(r.get("procStart")):
            continue
        busy = sorted({procs[c][1] for c in _descendants(pid, procs)} & WORKERS)
        out.append({"pid": pid, "cwd": str(r.get("cwd", "")), "status": r.get("status"),
                    "started_at": r.get("startedAt"), "workers": busy, "session": r.get("sessionId")})
    return out


def _records(folder):
    for f in folder.glob("*.json"):
        try:
            yield json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue


def owned(tasks, pid):
    """이 PID가 소유한(.owner) 끝나지 않은 작업 [(이름, project)]."""
    got = []
    for o in Path(tasks).glob("*/.owner"):
        try:
            if int(json.loads(o.read_text(encoding="utf-8")).get("pid", -1)) != pid:
                continue
            text = (o.parent / "task.md").read_text(encoding="utf-8", errors="replace")
        except (OSError, ValueError, AttributeError, TypeError):
            continue
        if re.search(r"^status:\s*done\b", text, re.M):
            continue
        m = re.search(r"^project:\s*(\S+)", text, re.M)
        got.append((o.parent.name, m.group(1) if m else ""))
    return got


def project_of(s, tasks):
    """탭 이름: 그 세션이 잡은 작업의 project, 없으면 cwd 폴더 이름."""
    return next((p for _, p in owned(tasks, s["pid"]) if p), Path(s["cwd"]).name or "외부 세션")


def has_transcript(cwd, session, projects=None):
    """대화 기록 파일이 있는지. 폴더 이름은 cwd의 영숫자·하이픈 밖 글자를 '-'로 바꾼 것(실측: D:\\AI\\x → D--AI-x)."""
    projects = projects or Path.home() / ".claude" / "projects"
    return (Path(projects) / re.sub(r"[^A-Za-z0-9-]", "-", cwd) / f"{session}.jsonl").is_file()


# 남의 콘솔에 붙는 일은 별도 프로세스에서 한다(서버 자신의 콘솔을 떼지 않게). argv: pid, get|reset
_CONSOLE = r"""
import ctypes, sys
from ctypes import wintypes
k = ctypes.WinDLL("kernel32")
k.CreateFileW.restype = wintypes.HANDLE
k.FreeConsole()
if not k.AttachConsole(int(sys.argv[1])):
    sys.exit(1)
i, o = (k.CreateFileW(n, 0xC0000000, 3, None, 3, 0, None) for n in ("CONIN$", "CONOUT$"))
m = wintypes.DWORD()
k.GetConsoleMode(wintypes.HANDLE(i), ctypes.byref(m))
if sys.argv[2] == "get":
    print(m.value); sys.exit(0)
if sys.argv[2] == "ctrlc":  # Ctrl+C 키 입력 3번: 입력 지우기 → "한 번 더" → 종료. 남는 1번은 셸이 받는다(무해)
    import time

    class KEY(ctypes.Structure):
        _fields_ = [("down", wintypes.BOOL), ("rep", wintypes.WORD), ("vk", wintypes.WORD), ("scan", wintypes.WORD),
                    ("ch", wintypes.WCHAR), ("ctrl", wintypes.DWORD)]

    class REC(ctypes.Structure):
        _fields_ = [("type", wintypes.WORD), ("key", KEY)]

    for _ in range(3):
        recs = (REC * 2)(REC(1, KEY(1, 1, 0x43, 0x2E, "\x03", 0x8)), REC(1, KEY(0, 1, 0x43, 0x2E, "\x03", 0x8)))
        k.WriteConsoleInputW(wintypes.HANDLE(i), recs, 2, ctypes.byref(wintypes.DWORD()))
        time.sleep(0.3)
    sys.exit(0)
k.SetConsoleMode(wintypes.HANDLE(i), 0x1E7)  # 셸 기본 입력 모드(실측 487: 줄 입력·에코·삽입·빠른 편집, VT 입력 끔)
# 포커스·붙여넣기·테마 알림 끄기, 커서 보이기, kitty 키보드 모드 끄기
# (Windows Terminal 실측: kitty 모드가 켜진 채면 Enter·Ctrl+C가 ESC[13u 같은 글자로 들어와 셸이 >>에 갇힌다)
s = "\x1b[?1004l\x1b[?2004l\x1b[?2031l\x1b[?25h\x1b[=0;1u\x1b[<99u"
k.WriteConsoleW(wintypes.HANDLE(o), s, len(s), None, None)
"""


def _console(pid, op):
    r = subprocess.run([sys.executable, "-c", _CONSOLE, str(pid), op], capture_output=True, text=True,
                       creationflags=subprocess.DETACHED_PROCESS)
    return r.stdout.strip() if r.returncode == 0 else None


def console_mode(pid):
    """그 프로세스 콘솔의 입력 모드(실측·테스트용). 붙지 못하면 None."""
    m = _console(pid, "get")
    return int(m) if m else None


def _alive(pid):
    return pid in (process_table() or {})


def kill(pid, grace=5):
    """그 PID 하나만 끝낸다(트리 아님). 먼저 원래 터미널에 Ctrl+C를 넣어 claude가 스스로 정상 종료하게 한다 —
    강제 종료는 claude가 켠 터미널 모드(kitty 키보드·포커스 알림 등)를 남겨 셸에 이상한 글자가 찍히고 Enter가 먹지 않는다(실측).
    grace초 안에 안 끝나면 강제 종료하고, 남은 셸 콘솔의 모드를 할 수 있는 만큼 끈다."""
    parent = ((process_table() or {}).get(pid) or (None,))[0]
    _console(pid, "ctrlc")
    end = time.time() + grace
    while time.time() < end and _alive(pid):
        time.sleep(0.5)
    if not _alive(pid):
        return True
    if subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True).returncode != 0:
        return False
    if parent:
        _console(parent, "reset")
    return True


class Adopter:
    """가져오기 요청을 받아 조건이 맞으면 바로, 아니면 쉬는 순간에 진행한다(SE-D3 대기)."""

    def __init__(self, tabs, tasks, procs=process_table, started=start_time, killer=kill, folder=SESSIONS, wait=20,
                 projects=None, settle=3):
        self.tabs, self.tasks, self.procs, self.started, self.killer = tabs, tasks, procs, started, killer
        self.folder, self.wait, self.projects, self.settle = folder, wait, projects, settle
        self.pending, self.results, self.lock = set(), {}, threading.Lock()
        self.auto = False  # SE-D5: mah 세션만 쉬면 자동으로 가져온다(기본 끔, 서버를 다시 켜면 끔)

    def is_mah(self, s):
        """하네스 폴더 안에서 돌거나 하네스 작업을 잡은 세션. 관계없는 터미널은 자동으로 닫지 않는다."""
        return Path(s["cwd"]).is_relative_to(Path(self.tasks).parent) or bool(owned(self.tasks, s["pid"]))

    def gui_pids(self):
        return {c.pid for c in list(self.tabs.consoles.values()) if c.pid}

    def list(self):
        procs = self.procs()
        if procs is None:
            return None
        rows = external(self.gui_pids(), procs, self.started, self.folder)
        for s in rows:
            s["tasks"] = [n for n, _ in owned(self.tasks, s["pid"])]
            s["project"] = project_of(s, self.tasks)
            s["waiting"] = s["pid"] in self.pending
            s["mah"] = self.is_mah(s)
            s.pop("session")  # 세션 ID는 화면·API로 내지 않는다(SE-D2)
        return rows

    def request(self, pid):
        r = self._try(pid)
        with self.lock:
            (self.pending.add if r["state"] == "waiting" else self.pending.discard)(pid)
        return r

    def tick(self):
        if self.auto:
            procs = self.procs()
            if procs is not None:
                mah = {s["pid"] for s in external(self.gui_pids(), procs, self.started, self.folder) if self.is_mah(s)}
                with self.lock:
                    self.pending |= mah - set(self.results)  # 한 번 처리한 PID는 다시 시도하지 않는다
        for pid in list(self.pending):
            r = self._try(pid)
            if r["state"] != "waiting":
                with self.lock:
                    self.pending.discard(pid)
                    self.results[pid] = r

    def _try(self, pid):
        procs = self.procs()
        if procs is None:
            return {"state": "error", "error": "프로세스 목록을 읽을 수 없음"}
        s = next((x for x in external(self.gui_pids(), procs, self.started, self.folder) if x["pid"] == pid), None)
        if s is None:
            return {"state": "gone"}
        if s["status"] != "idle" or s["workers"]:
            return {"state": "waiting", "reason": f"작업 중({', '.join(s['workers']) or s['status']})"}
        plain = not self.is_mah(s)  # 하네스를 쓰지 않던 세션은 하네스 규칙 없이 이어 연다(P1-D10)
        tid = self.tabs.free_tab(project_of(s, self.tasks), s["cwd"], plain)
        if not self.killer(pid):
            return {"state": "error", "error": "원래 세션을 끝내지 못함"}
        # 대화를 한 번도 안 한 세션은 기록 파일이 없어 --resume이 바로 끝난다 → 잃을 것이 없으니 새로 연다(SE-A5 실측)
        resume = s["session"] if has_transcript(s["cwd"], s["session"], self.projects) else None
        self.tabs.resume(tid, resume, s["cwd"], plain)
        return {"state": "adopted", "tab": tid, "resumed": bool(resume),
                "verified": self._verify(tid, resume, s["cwd"], pid)}

    def harness(self, tid):
        """🔌 탭을 같은 대화 그대로 하네스 규칙을 붙여 📁 탭으로 다시 연다(P1-D11). 콘솔이 꺼져 있으면 이을 대화가 없어 새로 연다."""
        tab = next((t for t in self.tabs.list() if t["id"] == tid and t.get("plain")), None)
        if tab is None:
            return {"state": "error", "error": "🔌 탭이 아님"}
        r, session = self.idle_record(tid), None
        if isinstance(r, dict) and "state" in r:
            return r
        if r is not None:
            self.tabs.consoles[tid].stop()
            session = r.get("sessionId") if has_transcript(tab["cwd"], r.get("sessionId"), self.projects) else None
        self.tabs.resume(tid, session, tab["cwd"], False)
        return {"state": "switched", "tab": tid, "resumed": bool(session)}

    def idle_record(self, tid):
        """탭 claude 콘솔의 세션 기록. 콘솔이 꺼져 있으면 None, 끝내면 안 되면 {state: waiting|error}.
        codex 탭은 쉬는 중을 알 수 없어 사람이 /quit으로 끝내야 한다(P7-D6)."""
        c = self.tabs.consoles.get(tid)
        if c is None or not c.alive:
            return None
        if next((t for t in self.tabs.list() if t["id"] == tid), {}).get("host", "claude") != "claude":
            return {"state": "waiting", "reason": "codex 세션은 /quit으로 끝낸 뒤 다시 누르세요"}
        procs = self.procs()
        if procs is None:
            return {"state": "error", "error": "프로세스 목록을 읽을 수 없음"}
        kids = _descendants(c.pid, procs)
        r = next((r for r in _records(self.folder) if r.get("pid") in kids
                  and procs[r["pid"]][1] == "claude.exe"), None)
        if r is None:
            return {"state": "error", "error": "이 탭의 세션 기록을 찾지 못함"}
        if r.get("status") != "idle" or {procs[k][1] for k in _descendants(r["pid"], procs)} & WORKERS:
            return {"state": "waiting", "reason": "작업 중 — 쉬는 중일 때 다시 누르세요"}
        return r

    def switch_host(self, tid, host):
        """P7-D6: 쉬는 중이거나 꺼진 탭을 다른 호스트로 새로 연다. 대화는 옮기지 않고 하네스 재진입 프로토콜로 잇는다."""
        tab = next((t for t in self.tabs.list() if t["id"] == tid and not t.get("plain")), None)
        if tab is None:
            return {"state": "error", "error": "하네스 탭이 아님"}
        if tab.get("host", "claude") == host:
            return {"state": "error", "error": "이미 그 호스트"}
        r = self.idle_record(tid)
        if isinstance(r, dict) and "state" in r:
            return r
        name = tab["project"] if SAFE.match(tab["project"]) else "이 탭"  # 콘솔 인자로 가므로 안전한 이름만
        self.tabs.switch_host(tid, host, f"(호스트 전환) {name} 프로젝트의 진행 중 작업을 하네스 재진입 프로토콜로 이어서 진행")
        return {"state": "switched", "tab": tid, "host": host}

    def live_sessions(self):
        """살아 있는 claude 세션 ID(지난 세션 목록에서 뺀다, P7-D4)."""
        procs = self.procs() or {}
        return {r.get("sessionId") for r in _records(self.folder)
                if r.get("pid") in procs and procs[r["pid"]][1] == "claude.exe"}

    def _verify(self, tid, session, cwd, old_pid):
        """새 프로세스의 세션 기록이 생기고(이어 열면 같은 sessionId, 실측 4) 잠시 뒤에도 콘솔이 살아 있는지."""
        end = time.time() + self.wait
        while time.time() < end:
            for f in self.folder.glob("*.json"):
                try:
                    r = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if r.get("pid") != old_pid and (r.get("sessionId") == session if session else r.get("cwd") == cwd):
                    time.sleep(self.settle)
                    c = self.tabs.consoles.get(tid)
                    return bool(c is None or c.alive)  # 기록이 생겨도 콘솔이 바로 끝났으면 실패(SE-A5 실측)
            time.sleep(1)
        return False
