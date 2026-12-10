# 외부 세션 발견·가져오기(SE-D1~D4)를 가짜 세션 기록·프로세스 표·종료 함수로 검사한다.
import json

from mah_console.sessions import Adopter, external

CLAUDE, CMD = "claude.exe", "cmd.exe"


def write(folder, pid, **kw):
    rec = {"pid": pid, "sessionId": f"s{pid}", "cwd": r"D:\AI\proj", "kind": "interactive",
           "status": "idle", "procStart": str(pid * 10), "startedAt": 1}
    rec.update(kw)
    (folder / f"{pid}.json").write_text(json.dumps(rec), encoding="utf-8")


def started(pid):
    return pid * 10


class FakeConsole:
    def __init__(self, argv):
        self.argv, self.pid, self.started = argv, None, False

    def start(self):
        self.started, self.pid = True, 900


class FakeTabs:
    def __init__(self):
        self.consoles, self.made, self.tabs = {}, [], []

    def free_tab(self, project, cwd=None, plain=False):
        self.tabs.append(project)
        self.plain = plain
        return "t1"

    def resume(self, tid, session, cwd, plain=False):
        self.made.append((tid, session, cwd, plain))


def test_external_filters_dead_reused_gui_and_background(tmp_path):
    write(tmp_path, 10)                                   # 정상
    write(tmp_path, 11)                                   # 죽음(표에 없음)
    write(tmp_path, 12, procStart="999")                  # PID 재사용
    write(tmp_path, 13)                                   # GUI 콘솔(부모 cmd 500)의 자식
    write(tmp_path, 14, kind="bg")                        # 백그라운드 세션
    write(tmp_path, 15)                                   # 다른 프로그램이 같은 PID
    (tmp_path / "10.abc.key").write_text("SECRET", encoding="utf-8")   # 읽지 않는다
    (tmp_path / "16.json").write_text("{broken", encoding="utf-8")
    procs = {10: (1, CLAUDE), 12: (1, CLAUDE), 13: (500, CLAUDE), 14: (1, CLAUDE), 15: (1, "notepad.exe"),
             500: (1, CMD), 20: (10, "bash.exe"), 21: (20, "codex.exe")}
    rows = external({500}, procs, started, tmp_path)
    assert [r["pid"] for r in rows] == [10]
    assert rows[0]["workers"] == ["codex.exe"]            # 손자 프로세스까지 본다


def test_list_hides_session_id_and_shows_owned_task(tmp_path):
    sess, tasks = tmp_path / "s", tmp_path / "tasks"
    sess.mkdir(); (tasks / "a").mkdir(parents=True); (tasks / "b").mkdir()
    write(sess, 10)
    (tasks / "a/task.md").write_text("status: in_progress\nproject: gapachi\n", encoding="utf-8")
    (tasks / "a/.owner").write_text(json.dumps({"pid": 10}), encoding="utf-8")
    (tasks / "b/task.md").write_text("status: done\nproject: old\n", encoding="utf-8")
    (tasks / "b/.owner").write_text(json.dumps({"pid": 10}), encoding="utf-8")
    ad = Adopter(FakeTabs(), tasks, procs=lambda: {10: (1, CLAUDE)}, started=started, folder=sess)
    [row] = ad.list()
    assert "session" not in row and "sessionId" not in json.dumps(row)
    assert (row["tasks"], row["project"]) == (["a"], "gapachi")


def test_adopt_waits_while_busy_then_proceeds(tmp_path):
    write(tmp_path, 10, status="busy")
    tabs, killed = FakeTabs(), []
    proj = tmp_path / "projects"
    (proj / "D--AI-proj").mkdir(parents=True)
    (proj / "D--AI-proj/s10.jsonl").write_text("{}", encoding="utf-8")       # 대화가 있는 세션 → 이어 연다
    ad = Adopter(tabs, tmp_path / "tasks", procs=lambda: {10: (1, CLAUDE)}, started=started,
                 killer=lambda pid: killed.append(pid) or True, folder=tmp_path, wait=0, projects=proj)
    assert ad.request(10)["state"] == "waiting"
    assert killed == [] and ad.pending == {10}
    ad.tick()
    assert ad.pending == {10}                             # 아직 busy
    write(tmp_path, 10, status="idle")
    ad.tick()
    assert killed == [10] and ad.pending == set()
    assert tabs.made == [("t1", "s10", r"D:\AI\proj", True)]  # 같은 세션을 원래 폴더에서, 하네스 밖이라 plain
    assert tabs.tabs == ["proj"]                          # 작업이 없으면 cwd 폴더 이름 탭
    assert ad.results[10]["state"] == "adopted" and ad.results[10]["resumed"]


def test_adopt_session_without_conversation_opens_fresh(tmp_path):
    # 대화를 한 번도 안 한 세션은 --resume이 바로 끝난다(SE-A5 실측) → 같은 폴더에서 새로 연다
    write(tmp_path, 10)
    tabs = FakeTabs()
    ad = Adopter(tabs, tmp_path / "t", procs=lambda: {10: (1, CLAUDE)}, started=started, killer=lambda pid: True,
                 folder=tmp_path, wait=0, projects=tmp_path / "none")
    r = ad.request(10)
    assert (r["state"], r["resumed"]) == ("adopted", False)
    assert tabs.made == [("t1", None, r"D:\AI\proj", True)]


def test_adopt_refuses_with_worker_child_and_reports_kill_failure(tmp_path):
    write(tmp_path, 10)
    tabs = FakeTabs()
    ad = Adopter(tabs, tmp_path / "t", procs=lambda: {10: (1, CLAUDE), 30: (10, "agy.exe")}, started=started,
                 killer=lambda pid: True, folder=tmp_path, wait=0)
    assert ad.request(10)["state"] == "waiting"           # 워커가 돌면 idle이어도 기다린다
    ad.procs, ad.killer = (lambda: {10: (1, CLAUDE)}), (lambda pid: False)
    assert ad.request(10) == {"state": "error", "error": "원래 세션을 끝내지 못함"}
    assert tabs.made == []                                # 끝내지 못하면 이어 열지 않는다(같은 세션 두 개 방지)


def test_adopt_unknown_and_unreadable_process_table(tmp_path):
    ad = Adopter(FakeTabs(), tmp_path, procs=lambda: None, started=started, folder=tmp_path, wait=0)
    assert ad.request(1)["state"] == "error"              # 표를 못 읽으면 '없음'으로 보지 않는다
    assert ad.list() is None
    ad.procs = lambda: {}
    assert ad.request(1) == {"state": "gone"}


def test_verify_sees_new_record_with_same_session(tmp_path):
    write(tmp_path, 10)
    tabs = FakeTabs()
    ad = Adopter(tabs, tmp_path, folder=tmp_path, wait=1, settle=0)
    assert ad._verify("t1", "s10", "x", 10) is False      # 원래 PID의 기록은 증거가 아니다
    write(tmp_path, 77, sessionId="s10")
    assert ad._verify("t1", "s10", "x", 10) is True
    tabs.consoles["t1"] = type("C", (), {"alive": False})()
    assert ad._verify("t1", "s10", "x", 10) is False      # 기록이 생겨도 콘솔이 바로 끝났으면 실패(SE-A5 실측)


def test_auto_adopts_only_mah_sessions(tmp_path):
    # SE-D5: 스위치를 켜면 하네스 폴더 안 세션·하네스 작업을 잡은 세션만 쉬는 순간 가져온다
    sess, harness = tmp_path / "s", tmp_path / "h"
    sess.mkdir(); (harness / "tasks/a").mkdir(parents=True)
    write(sess, 10, cwd=str(harness))                       # 하네스 폴더 안
    write(sess, 11, cwd=str(tmp_path / "other"))            # 하네스 작업을 잡음
    write(sess, 12, cwd=str(tmp_path / "other"))            # 관계없는 세션
    (harness / "tasks/a/task.md").write_text("status: in_progress\nproject: x\n", encoding="utf-8")
    (harness / "tasks/a/.owner").write_text(json.dumps({"pid": 11}), encoding="utf-8")
    killed, tabs = [], FakeTabs()
    ad = Adopter(tabs, harness / "tasks", procs=lambda: {p: (1, CLAUDE) for p in (10, 11, 12)},
                 started=started, killer=lambda pid: killed.append(pid) or True, folder=sess, wait=0)
    ad.tick()
    assert killed == []                                     # 기본 끔
    assert {r["pid"]: r["mah"] for r in ad.list()} == {10: True, 11: True, 12: False}
    ad.auto = True
    ad.tick()
    assert sorted(killed) == [10, 11]
    assert [m[3] for m in tabs.made] == [False, False]      # mah 세션은 하네스 규칙을 붙여 연다(plain 아님)
    ad.tick()
    assert sorted(killed) == [10, 11]                       # 한 번 처리한 PID는 다시 하지 않는다


def test_kill_asks_claude_to_exit_then_forces_and_resets(monkeypatch):
    # 먼저 Ctrl+C로 정상 종료시킨다(claude가 kitty 키보드 등 터미널 모드를 스스로 끈다, 실측).
    # 안 끝나면 강제 종료 후 부모 셸 콘솔을 정리하고, 강제 종료도 실패하면 콘솔을 건드리지 않는다
    from mah_console import sessions
    calls, alive = [], {"v": False}
    monkeypatch.setattr(sessions, "process_table", lambda: {10: (5, CLAUDE)} if alive["v"] else {})
    monkeypatch.setattr(sessions, "_console", lambda pid, op: calls.append((pid, op)))
    rc = {"v": 0}
    monkeypatch.setattr(sessions.subprocess, "run", lambda argv, **kw: calls.append(argv) or type("R", (), {"returncode": rc["v"]})())
    alive["v"] = True
    monkeypatch.setattr(sessions, "_console", lambda pid, op: calls.append((pid, op)) or alive.update(v=False))
    assert sessions.kill(10, grace=1) is True
    assert calls == [(10, "ctrlc")]                         # 정상 종료면 강제 종료·정리 없음
    calls.clear(); alive["v"] = True
    monkeypatch.setattr(sessions, "_console", lambda pid, op: calls.append((pid, op)))
    assert sessions.kill(10, grace=0) is True
    assert calls == [(10, "ctrlc"), ["taskkill", "/PID", "10", "/F"], (5, "reset")]
    calls.clear(); rc["v"] = 1
    assert sessions.kill(10, grace=0) is False
    assert calls == [(10, "ctrlc"), ["taskkill", "/PID", "10", "/F"]]


def test_switch_plain_tab_to_harness_keeps_conversation(tmp_path):
    # 🔌 탭 콘솔(cmd 500) 아래 claude 10 → 쉬는 중이면 끄고 같은 대화를 하네스 규칙과 함께 이어 연다(P1-D11)
    write(tmp_path, 10, status="busy")
    proj = tmp_path / "projects"
    (proj / "D--AI-proj").mkdir(parents=True)
    (proj / "D--AI-proj/s10.jsonl").write_text("{}", encoding="utf-8")
    stopped = []
    con = type("C", (), {"alive": True, "pid": 500, "stop": lambda self: stopped.append(1)})()
    tabs = FakeTabs()
    tabs.list = lambda: [{"id": "t1", "project": "proj", "cwd": r"D:\AI\proj", "plain": True},
                         {"id": "t2", "project": "x"}]
    tabs.consoles = {"t1": con}
    ad = Adopter(tabs, tmp_path / "t", procs=lambda: {500: (1, CMD), 10: (500, CLAUDE)}, started=started,
                 folder=tmp_path, wait=0, projects=proj)
    assert ad.harness("t2")["state"] == "error"            # 🔌 탭만
    assert ad.harness("t1")["state"] == "waiting"          # 작업 중이면 끄지 않는다
    assert stopped == [] and tabs.made == []
    write(tmp_path, 10)
    assert ad.harness("t1") == {"state": "switched", "tab": "t1", "resumed": True}
    assert stopped == [1] and tabs.made == [("t1", "s10", r"D:\AI\proj", False)]
    con.alive = False                                      # 꺼진 탭은 이을 대화 없이 새로
    assert ad.harness("t1")["resumed"] is False


def test_switch_host_waits_for_idle_and_restarts_with_reentry(tmp_path):
    # P7-D6: claude 탭은 쉬는 중일 때만, codex 탭은 꺼졌을 때만 바꾼다. 대화 대신 재진입 문장을 넘긴다
    con = type("C", (), {"alive": True, "pid": 500, "stop": lambda self: None})()
    switched = []
    tabs = FakeTabs()
    rows = [{"id": "t1", "project": "mah-console"}, {"id": "t2", "project": "a b&c", "host": "codex"},
            {"id": "t3", "project": "x", "plain": True}]
    tabs.list = lambda: rows
    tabs.consoles = {"t1": con, "t2": con}
    tabs.switch_host = lambda tid, host, prompt: switched.append((tid, host, prompt))
    ad = Adopter(tabs, tmp_path, procs=lambda: {500: (1, CMD), 10: (500, CLAUDE)}, started=started, folder=tmp_path, wait=0)
    write(tmp_path, 10, status="busy")
    assert ad.switch_host("t1", "codex")["state"] == "waiting"
    assert ad.switch_host("t2", "claude")["reason"].startswith("codex 세션은 /quit")
    assert ad.switch_host("t3", "codex")["state"] == "error" and ad.switch_host("t1", "claude")["state"] == "error"
    write(tmp_path, 10)
    assert ad.switch_host("t1", "codex")["state"] == "switched"
    con.alive = False
    assert ad.switch_host("t2", "claude")["state"] == "switched"
    assert [s[:2] for s in switched] == [("t1", "codex"), ("t2", "claude")]
    assert "mah-console 프로젝트" in switched[0][2] and "이 탭 프로젝트" in switched[1][2]   # cmd 특수문자 이름은 넣지 않음
    assert ad.live_sessions() == {"s10"}
