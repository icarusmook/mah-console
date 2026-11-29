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
