# 실행 진입점(하네스 확인·machine.json 생성·127.0.0.1 바인딩) 회귀 테스트.
import json
import socket
import threading
import time
import urllib.request

import pytest

from mah_console.__main__ import bind_socket, check_harness, console_env, ensure_machine, make_server
from mah_console.server import create_app


def test_check_harness(tmp_path):
    with pytest.raises(SystemExit) as e:
        check_harness(tmp_path)
    assert e.value.code == 2
    (tmp_path / "_shared").mkdir()
    check_harness(tmp_path)


def test_ensure_machine_creates_once(tmp_path):
    ensure_machine(tmp_path)
    p = tmp_path / "_local" / "machine.json"
    assert json.loads(p.read_text(encoding="utf-8")) == {"profile": "laptop"}
    p.write_text('{"profile": "server"}', encoding="utf-8")
    ensure_machine(tmp_path)
    assert "server" in p.read_text(encoding="utf-8")


def lan_ip():
    ips = [ip for ip in socket.gethostbyname_ex(socket.gethostname())[2] if not ip.startswith("127.")]
    return ips[0] if ips else None


def test_binds_loopback_only():
    sock = bind_socket()
    port = sock.getsockname()[1]
    assert sock.getsockname()[0] == "127.0.0.1"
    server = make_server(create_app(token="x" * 43, port=port))
    t = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    t.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        with pytest.raises(urllib.error.HTTPError) as e:  # 루프백은 연결되고 토큰이 없어 401
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/x", timeout=3)
        assert e.value.code == 401
        ip = lan_ip()
        if ip is None:
            pytest.skip("비루프백 주소 없음")
        with pytest.raises(OSError):
            socket.create_connection((ip, port), timeout=3)
    finally:
        server.should_exit = True
        t.join(5)


def test_console_env_drops_parent_session_markers():
    env = console_env({"PATH": "x", "CLAUDE_JOB_DIR": "j", "CLAUDECODE": "1", "Claude_Pid": "9",
                       "CLAUDE_CODE_USE_BEDROCK": "1"})
    assert env == {"PATH": "x", "CLAUDE_CODE_USE_BEDROCK": "1"}


def test_git_bash_finds_bin_bash_above_git(tmp_path, monkeypatch):
    from mah_console import __main__ as m
    git = tmp_path / "Git" / "mingw64" / "bin" / "git.exe"
    for f in (git, tmp_path / "Git" / "bin" / "bash.exe"):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("")
    (tmp_path / "Git" / "usr" / "bin").mkdir(parents=True)
    monkeypatch.delenv("MAH_BASH", raising=False)
    monkeypatch.setattr(m.shutil, "which", lambda name: str(git))
    assert m.git_bash() == str(tmp_path / "Git" / "bin" / "bash.exe")
    monkeypatch.setenv("MAH_BASH", "X:/bash.exe")
    assert m.git_bash() == "X:/bash.exe"
    monkeypatch.delenv("MAH_BASH")
    monkeypatch.setattr(m.shutil, "which", lambda name: None)
    assert m.git_bash() is None


def test_session_limit_from_harness_policy_and_fallback(monkeypatch):
    from mah_console import usage
    from mah_console.__main__ import session_limit
    expected = usage.load_gate(r"D:\AI\multiagent-harness").FULL_POLICY["sessions"]["max_concurrent"]  # 기본 2, _local이 덮어씀
    assert session_limit(r"D:\AI\multiagent-harness") == expected
    def broken(harness):
        raise RuntimeError("정책 오류")
    monkeypatch.setattr(usage, "load_gate", broken)
    assert session_limit(r"D:\AI\multiagent-harness") == 1      # 정책을 못 읽으면 1


def test_console_env_drops_session_specific_values():
    # SE-D6: 부모 세션의 브리지 ID·추론 강도·플러그인 데이터 경로도 물려주지 않는다
    env = console_env({"PATH": "x", "CLAUDE_CODE_BRIDGE_SESSION_ID": "b", "CLAUDE_EFFORT": "max", "CLAUDE_PLUGIN_DATA": "p"})
    assert env == {"PATH": "x"}


def test_tab_argv_adds_orchestrator_model_only_when_set():
    from mah_console.__main__ import tab_argv
    assert tab_argv("claude") == ["cmd", "/c", "claude"]
    assert tab_argv("claude", "go", "sid", "opus") == ["cmd", "/c", "claude", "--model", "opus", "--resume", "sid", "go"]
    assert tab_argv("claude", model="opus", effort="high") == ["cmd", "/c", "claude", "--model", "opus", "--effort", "high"]
    from mah_console.__main__ import CODEX_NOTIFY
    assert tab_argv("codex", model="gpt-x", host="codex", effort="low")[3 + len(CODEX_NOTIFY):] == \
        ["-m", "gpt-x", "-c", "model_reasoning_effort=low"]


def test_tab_argv_project_folder_adds_harness():
    # P1-D10: 📁 콘솔은 하네스를 추가 폴더로 붙이고 상대 경로 기준을 알린다. cmd가 해석하는 문자는 넣지 않는다
    from mah_console.__main__ import tab_argv
    a = tab_argv("claude", "go", None, "opus", harness=r"D:\H")
    assert a[:7] == ["cmd", "/c", "claude", "--add-dir", r"D:\H", "--append-system-prompt", a[6]]
    assert a[7:] == ["--model", "opus", "go"] and r"D:\H" in a[6] and "tasks/" in a[6]
    assert not set(a[6]) & set('&|<>^%"')


def test_tab_argv_codex_host():
    # P7-D2: codex는 -m·resume 하위 명령, 📁 탭은 --add-dir + developer_instructions(AGENTS.md 안내)
    from mah_console.__main__ import CODEX_NOTIFY, tab_argv
    n = 3 + len(CODEX_NOTIFY)
    a = tab_argv("codex", "go", "sid", "gpt-x", host="codex")
    assert a[3:n] == CODEX_NOTIFY and a[:3] + a[n:] == ["cmd", "/c", "codex", "-m", "gpt-x", "resume", "sid", "go"]
    a = tab_argv("codex", None, None, None, harness=r"D:\H", host="codex")
    a = a[:3] + a[n:]  # P8: 알림 OSC 설정은 위에서 확인
    assert a[:8] == ["cmd", "/c", "codex", "-s", "workspace-write", "--add-dir", r"D:\H", "-c"] and len(a) == 9
    a = a[2:]  # 아래 검사는 안내 문장 위치(6)를 본다
    assert a[6].startswith("developer_instructions=") and "AGENTS.md" in a[6] and not set(a[6]) & set('&|<>^%"')


def test_codex_owner_file_records_console_pid(tmp_path):
    # P7 p7-A9: 하네스 task-claim이 MAH_OWNER_FILE에서 codex 탭의 소유 프로세스를 읽는다
    import json
    from mah_console.__main__ import codex_owner
    env, on_start = codex_owner(tmp_path / "owners")
    on_start(4321)
    assert json.loads(open(env["MAH_OWNER_FILE"], encoding="utf-8").read()) == {"pid": 4321, "image": "cmd.exe"}


def test_claude_tab_settings_and_argv(tmp_path):
    # P8-D2·D3: 탭 전용 --settings — 내장 한도 이어 가기는 ⏱를 따르고, 훅은 신호 파일에 상태만 쓴다
    import json
    from mah_console.__main__ import signal_env, tab_argv, tab_settings
    on, off = tab_settings(tmp_path, True), tab_settings(tmp_path, False)
    s = json.loads(open(on, encoding="utf-8").read())
    assert s["autoContinueAtUsageLimit"] is True and json.loads(open(off, encoding="utf-8").read())["autoContinueAtUsageLimit"] is False
    assert set(s["hooks"]) == {"Notification", "UserPromptSubmit", "PostToolUse", "Stop"}
    assert all('"$MAH_SIGNAL_FILE"' in h["hooks"][0]["command"] for h in sum(s["hooks"].values(), []))
    assert signal_env(tmp_path / "sig")["MAH_SIGNAL_FILE"] != signal_env(tmp_path / "sig")["MAH_SIGNAL_FILE"]
    assert (tmp_path / "sig").is_dir()  # 훅의 > 리다이렉트는 폴더를 만들지 않는다(p8 실측)
    a = tab_argv("claude", "go", settings=on)
    assert a[3:5] == ["--settings", on] and a[-1] == "go"
