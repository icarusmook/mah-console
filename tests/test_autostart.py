# 예약 시작(autostart.py): 스케줄러가 낸 작업을 빈 탭에 띄우는 판정(P1-D7) 회귀 테스트.
import os

from mah_console.autostart import AutoStart, PROMPT

from tests.test_tabs import make


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def setup(tmp_path, nxt, limit=2, initial=("a",)):
    tabs, made = make(tmp_path, limit=limit, initial=initial)
    (tmp_path / "tasks" / "job").mkdir(parents=True)
    (tmp_path / "tasks" / "job" / "task.md").write_text("status: queued\nproject: b\n", encoding="utf-8")
    clock = Clock()
    auto = AutoStart(tabs, lambda: nxt[0], tmp_path / "tasks", clock)
    return tabs, made, auto, clock


def test_starts_queued_task_in_new_tab_with_marked_prompt(tmp_path):
    tabs, made, auto, _ = setup(tmp_path, ["job"])
    assert auto.tick() == "job"
    tid = tabs.find("b")
    assert tid and tabs.get(tid).alive
    assert made[-1].prompt == PROMPT.format(task="job") and made[-1].prompt.startswith("(예약 시작)")


def test_does_not_touch_tab_with_running_console(tmp_path):
    tabs, made, auto, _ = setup(tmp_path, ["job"])
    tid = tabs.add("b")
    tabs.start(tid)
    before = len(made)
    assert auto.tick() is None and len(made) == before


def test_no_duplicate_within_ten_minutes(tmp_path):
    tabs, made, auto, clock = setup(tmp_path, ["job"])
    assert auto.tick() == "job"
    tabs.get(tabs.find("b")).alive = False          # 세션이 claim 전에 끝났어도
    clock.t += 300
    assert auto.tick() is None
    clock.t += 301
    mark = tmp_path / "tasks" / "job" / ".autostart"         # 콘솔 사이 예약 표식도 같은 시간만큼 오래된 것으로
    os.utime(mark, (mark.stat().st_mtime - 601,) * 2)
    assert auto.tick() == "job"


def test_two_consoles_do_not_start_same_task(tmp_path):
    # 레드팀 r1 #11: 같은 하네스를 보는 독립 콘솔 둘 — 하나만 띄운다
    tabs, made, auto, clock = setup(tmp_path, ["job"])
    tabs2, made2 = make(tmp_path / "second", limit=2, initial=("a",))
    auto2 = AutoStart(tabs2, lambda: "job", tmp_path / "tasks", clock)
    assert auto.tick() == "job"
    assert auto2.tick() is None
    assert not tabs2.find("b") or not tabs2.get(tabs2.find("b")).alive


def test_failed_start_releases_reservation(tmp_path):
    tabs, made, auto, _ = setup(tmp_path, ["job"])
    tabs.start = lambda tid, prompt=None: False
    assert auto.tick() is None
    assert not (tmp_path / "tasks" / "job" / ".autostart").exists()


def test_toggle_off_bad_name_empty_and_limit(tmp_path):
    tabs, made, auto, _ = setup(tmp_path, ["job"])
    auto.enabled = False
    assert auto.tick() is None
    auto.enabled = True
    for bad in ("", "../x", "a b", "job;calc"):
        auto.next_task = lambda bad=bad: bad
        assert auto.tick() is None
    assert tabs.find("b") is None


def test_full_limit_does_not_start(tmp_path):
    tabs, made, auto, _ = setup(tmp_path, ["job"], limit=1)
    tabs.start(tabs.find("a"))
    assert auto.tick() is None
    assert not (tabs.find("b") and tabs.get(tabs.find("b")).alive)


def test_scheduler_failure_is_ignored(tmp_path):
    tabs, made, auto, _ = setup(tmp_path, ["job"])

    def boom():
        raise OSError("bash 없음")
    auto.next_task = boom
    assert auto.tick() is None and auto.last_error == "bash 없음"


def test_stale_mark_reclaimed_by_only_one(tmp_path):
    # 레드팀 r3 #4: 오래된 표식을 여러 콘솔이 동시에 회수해도 하나만 예약한다
    import threading
    from mah_console.autostart import release, reserve
    d = tmp_path / "job"; d.mkdir()
    (d / ".autostart").write_text("old", encoding="utf-8")
    os.utime(d / ".autostart", (1, 1))
    got, go = [], threading.Barrier(5)

    def one():
        go.wait()
        got.append(reserve(d))
    ts = [threading.Thread(target=one) for _ in range(5)]
    [t.start() for t in ts]; [t.join(10) for t in ts]
    mine = [t for t in got if t]
    assert len(mine) == 1
    release(d, "someone-else")                       # 남의 표식은 지우지 않는다
    assert (d / ".autostart").read_text(encoding="utf-8") == mine[0]
    release(d, mine[0])
    assert not (d / ".autostart").exists()


def test_reserve_does_not_write_through_linked_mark(tmp_path):
    # 레드팀 r4 #3: 오래된 표식이 다른 파일의 hard link여도 그 파일 내용은 그대로다
    from mah_console.autostart import reserve
    d = tmp_path / "job"; d.mkdir()
    victim = tmp_path / "overrides.json"; victim.write_text('{"keep": 1}', encoding="utf-8")
    os.link(victim, d / ".autostart")
    os.utime(victim, (1, 1))
    assert reserve(d)
    assert victim.read_text(encoding="utf-8") == '{"keep": 1}'


class CodexConsole:
    def __init__(self, text, osc="done"):
        self.text, self.osc, self.alive, self.sent, self.pid = text, osc, True, [], 1

    def tail(self):
        return self.text

    def write(self, s):
        self.sent.append(s)

    def start(self):
        pass


def limited(tmp_path, text, osc="done", ok=True):
    from datetime import datetime
    from mah_console.tabs import Tabs
    con = CodexConsole(text, osc)
    tabs = Tabs(tmp_path / "tabs.json", lambda prompt=None, **kw: con, lambda: 2, lambda: [])
    tabs.get(tabs.add("p", host="codex"))
    auto = AutoStart(tabs, lambda: "", tmp_path, vendor_ok=lambda v: ok, pause=0)
    return auto, con, datetime(2026, 12, 11, 21, 10)


MSG = "You've hit your usage limit. Try again at 9:05 PM."


def test_resume_limited_codex_once_after_reset(tmp_path):
    from mah_console.autostart import RESUME
    auto, con, now = limited(tmp_path, MSG)
    assert auto.resume_limited(now) == ["t1"] and con.sent == [RESUME, "\r"]
    assert auto.resume_limited(now) == [] and len(con.sent) == 2  # 같은 멈춤에 한 번만


def test_resume_limited_waits_or_skips(tmp_path):
    from datetime import datetime
    auto, con, now = limited(tmp_path, MSG)
    assert auto.resume_limited(datetime(2026, 12, 11, 21, 5, 30)) == []  # 리셋 1분 전
    auto.enabled = False
    assert auto.resume_limited(now) == []  # ⏱ 끔
    for args in ((MSG, "Working", True), (MSG, "done", False), ("Try again later. hit your usage limit", "done", True)):
        auto, con, now = limited(tmp_path, *args)
        assert auto.resume_limited(now) == [] and con.sent == []  # 일하는 중·사용량 중지·시각 모름
