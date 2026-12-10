# 프로젝트 탭 관리(tabs.py)의 추가·닫기·저장·복원·첫 실행 채움과 동시 한도(P1-D2·D3·D4) 회귀 테스트.
import json

from mah_console.tabs import ANY, Tabs


class FakeConsole:
    def __init__(self, prompt=None):
        self.prompt, self.started, self.stopped, self.alive = prompt, 0, False, False

    @property
    def pid(self):
        return 1 if self.started else None

    def start(self):
        self.started += 1
        self.alive = True

    def stop(self):
        self.stopped, self.alive = True, False


def make(tmp_path, limit=2, initial=("a", "b")):
    made = []

    def factory(prompt=None):
        made.append(FakeConsole(prompt))
        return made[-1]

    return Tabs(tmp_path / "tabs.json", factory, lambda: limit, lambda: list(initial)), made


def test_first_run_fills_from_active_projects_and_saves(tmp_path):
    tabs, _ = make(tmp_path)
    assert [t["project"] for t in tabs.list()] == ["a", "b"]
    assert json.loads((tmp_path / "tabs.json").read_text(encoding="utf-8")) == [
        {"id": "t1", "project": "a"}, {"id": "t2", "project": "b"}]


def test_restore_add_close(tmp_path):
    tabs, made = make(tmp_path)
    tid = tabs.add("새 프로젝트 이름")
    assert tid == "t3" and tabs.add("새 프로젝트 이름") == "t3"        # 같은 프로젝트는 같은 탭
    tabs.start("t1")
    tabs.close("t1")
    assert made[0].stopped and tabs.get("t1") is None
    again, _ = make(tmp_path, initial=("x",))                       # 파일이 있으면 첫 실행 채움을 하지 않음
    assert [(t["id"], t["project"]) for t in again.list()] == [("t2", "b"), ("t3", "새 프로젝트 이름")]
    assert again.add("c") == "t4"                                   # 닫은 id는 다시 쓰지 않음


def test_console_starts_lazily_and_respects_limit(tmp_path):
    tabs, made = make(tmp_path, limit=1, initial=("a", "b"))
    assert made == []                                               # 만들기만 하고 띄우지 않음(P1-D3)
    assert tabs.start("t1") is True and tabs.running() == 1
    assert tabs.start("t2") is False and tabs.get("t2").pid is None  # 한도 1이 참
    assert tabs.start("t2", force=True) is True                    # [그래도 시작]
    assert tabs.running() == 2
    tabs.get("t1").alive = False                                    # 콘솔이 끝나면 다시 셈
    assert tabs.running() == 1
    assert tabs.list()[0]["running"] is False and tabs.list()[1]["running"] is True


def test_start_with_prompt_uses_new_console(tmp_path):
    tabs, made = make(tmp_path)
    assert tabs.start("t1", prompt="(예약 시작) tasks/x 재진입")
    assert made[-1].prompt == "(예약 시작) tasks/x 재진입" and made[-1].started == 1


def test_unknown_id(tmp_path):
    tabs, _ = make(tmp_path)
    assert tabs.get("t99") is None and tabs.start("t99") is False
    tabs.close("t99")                                               # 없는 id 닫기는 무시


def test_broken_state_file_falls_back_to_initial(tmp_path):
    (tmp_path / "tabs.json").write_text("{not json", encoding="utf-8")
    tabs, _ = make(tmp_path)
    assert [t["project"] for t in tabs.list()] == ["a", "b"]


def test_get_creates_console_once(tmp_path):
    tabs, made = make(tmp_path)
    assert tabs.get("t1") is tabs.get("t1") and len(made) == 1


def test_save_does_not_write_through_linked_state_file(tmp_path):
    # 레드팀 r5: 탭 상태 파일이 다른 파일의 hard link여도 그 파일은 그대로다
    import os
    tabs, _ = make(tmp_path)
    victim = tmp_path / "victim.txt"; victim.write_text("keep", encoding="utf-8")
    tabs.file.unlink(missing_ok=True)
    os.link(victim, tabs.file)
    tabs.add("x")
    assert victim.read_text(encoding="utf-8") == "keep"


def test_free_tab_and_resume_for_adopted_session(tmp_path):
    # 외부 세션 가져오기: 콘솔이 꺼진 같은 프로젝트 탭을 쓰고, 돌고 있으면 새 탭. 이어 열기는 동시 한도와 무관
    calls = []

    def factory(prompt=None, resume=None, cwd=None):
        calls.append((prompt, resume, cwd))
        return FakeConsole(prompt)

    tabs = Tabs(tmp_path / "tabs.json", factory, lambda: 0, lambda: ["a"])
    t1 = tabs.free_tab("a")
    assert t1 == tabs.find("a")
    tabs.resume(t1, "sid", r"D:\x")
    assert calls[-1] == (None, "sid", r"D:\x") and tabs.list()[0]["running"]
    t2 = tabs.free_tab("a")
    assert t2 != t1 and [t["project"] for t in tabs.list()] == ["a", "a"]


def test_start_folder_is_part_of_tab_and_survives_restart(tmp_path):
    # P1-D10: 탭 = (프로젝트, 시작 폴더). 하네스 폴더는 cwd 없음(🧭)으로 저장한다
    calls = []

    def factory(prompt=None, resume=None, cwd=None):
        calls.append((prompt, resume, cwd))
        return FakeConsole(prompt)

    def open_(): return Tabs(tmp_path / "tabs.json", factory, lambda: 5, lambda: [], home=r"D:\H")
    tabs = open_()
    h, p = tabs.add("a"), tabs.add("a", r"D:\P\a")
    assert h != p and tabs.add("a", r"D:\P\a") == p and tabs.add("a", r"d:\h") == h   # 하네스 경로 = 🧭
    assert [t.get("cwd") for t in tabs.list()] == [None, r"D:\P\a"]
    tabs.start(p)
    assert calls[-1] == (None, None, r"D:\P\a")
    tabs.get(p).alive = False
    tabs.start(p, prompt="x")                                       # 다시 띄워도 폴더 유지
    assert calls[-1] == ("x", None, r"D:\P\a")
    tabs.start(h)
    assert calls[-1] == (None, None, None)                          # 🧭는 지금과 같다
    again = open_()                                                 # 재시작 뒤에도 폴더 유지
    assert again.find("a", r"D:\P\a") == p and again.find("a") == h
    again.close(h)
    assert again.find("a") is None and again.find("a", ANY) == p    # ANY: 🧭 먼저, 없으면 📁


def test_adopted_session_keeps_its_folder(tmp_path):
    calls = []

    def factory(prompt=None, resume=None, cwd=None):
        calls.append((prompt, resume, cwd))
        return FakeConsole(prompt)

    tabs = Tabs(tmp_path / "tabs.json", factory, lambda: 0, lambda: [], home=r"D:\H")
    t = tabs.free_tab("a", r"D:\P\a")
    tabs.resume(t, "sid", r"D:\P\a")
    assert calls[-1] == (None, "sid", r"D:\P\a") and tabs.list()[0]["cwd"] == r"D:\P\a"
    tabs.get(t).alive = False
    assert tabs.free_tab("a", r"D:\P\a") == t and tabs.free_tab("a") != t   # 폴더가 같은 꺼진 탭만 다시 쓴다
    assert tabs.start(t, force=True)                                # (한도 0이라 force)
    assert calls[-1] == (None, None, r"D:\P\a")                     # 다시 시작은 같은 폴더에서 새로


def test_plain_tab_for_adopted_non_mah_session(tmp_path):
    # 하네스를 쓰지 않던 세션은 하네스 규칙 없이(plain) 이어 연다. 오케스트레이터 탭 찾기(find·ANY)에서는 빠진다
    calls = []

    def factory(prompt=None, resume=None, cwd=None, plain=False):
        calls.append((resume, cwd, plain))
        return FakeConsole(prompt)

    tabs = Tabs(tmp_path / "tabs.json", factory, lambda: 5, lambda: [], home=r"D:\H")
    t = tabs.free_tab("a", r"D:\P\a", plain=True)
    tabs.resume(t, "sid", r"D:\P\a", plain=True)
    assert calls[-1] == ("sid", r"D:\P\a", True) and tabs.list()[0]["plain"] is True
    assert tabs.find("a", r"D:\P\a") is None and tabs.find("a", ANY) is None
    assert tabs.add("a", r"D:\P\a") != t                            # ＋는 하네스를 붙인 📁 탭을 따로 연다
    tabs.get(t).alive = False
    assert tabs.free_tab("a", r"D:\P\a", plain=True) == t and tabs.free_tab("a", r"D:\P\a") != t
    tabs.start(t)
    assert calls[-1] == (None, r"D:\P\a", True)                     # 다시 시작해도 plain
    again = Tabs(tmp_path / "tabs.json", factory, lambda: 5, lambda: [], home=r"D:\H")
    assert next(x for x in again.list() if x["id"] == t)["plain"] is True


def test_host_is_part_of_tab_and_switch_restarts(tmp_path):
    # P7-D1·D6: 같은 프로젝트라도 호스트가 다르면 다른 탭. claude는 기록하지 않는다(이전 모양 호환)
    made = []

    def factory(prompt=None, host="claude"):
        made.append((FakeConsole(prompt), host))
        return made[-1][0]

    tabs = Tabs(tmp_path / "tabs.json", factory, lambda: 2, lambda: [])
    a, b = tabs.add("p"), tabs.add("p", host="codex")
    assert a != b and tabs.add("p", host="codex") == b
    assert json.loads((tmp_path / "tabs.json").read_text(encoding="utf-8")) == [
        {"id": a, "project": "p"}, {"id": b, "project": "p", "host": "codex"}]
    tabs.start(b)
    assert made[-1][1] == "codex"
    old = made[-1][0]
    tabs.switch_host(b, "claude", "이어서")
    assert old.stopped and made[-1][1] == "claude" and made[-1][0].prompt == "이어서" and made[-1][0].alive
    assert "host" not in tabs.list()[1]
