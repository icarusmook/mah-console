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
            urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3)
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
