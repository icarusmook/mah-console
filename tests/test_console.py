# pywinpty 콘솔 세션(시작·쓰기·크기·버퍼·종료·재시작) 회귀 테스트. claude 대신 cmd로 시험한다.
import os
import time

from mah_console.console import BUFFER_LIMIT, Console


def wait_for(cond, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_output_exit_and_restart():
    exits = []
    c = Console(["cmd", "/c", "echo hello"], cwd=".", on_exit=exits.append)
    c.start()
    assert wait_for(lambda: b"hello" in c.buffer())
    assert wait_for(lambda: exits == [0]) and not c.alive
    first = c.pid
    c.restart()
    assert wait_for(lambda: len(exits) == 2) and c.pid != first


def test_write_resize_and_listener():
    seen, exits = [], []
    c = Console(["cmd"], cwd=".", on_exit=exits.append)
    c.listener = seen.append
    c.start()
    try:
        c.resize(100, 30)
        c.write("echo hi-there\r")
        assert wait_for(lambda: b"hi-there" in b"".join(seen))
        c.restart()  # 살아 있는 세션을 재시작해도 이전 프로세스의 종료는 알리지 않는다
        assert c.alive and not wait_for(lambda: exits, timeout=1)
    finally:
        c.stop()
    assert wait_for(lambda: not c.alive)


def test_buffer_is_capped():
    c = Console(["cmd"], cwd=".")
    c._append(b"x" * (BUFFER_LIMIT + 10))
    c._append(b"tail")
    assert len(c.buffer()) == BUFFER_LIMIT and c.buffer().endswith(b"tail")


def test_env_is_passed():
    c = Console(["cmd", "/c", "echo [%MAHX%]"], cwd=".", env={**os.environ, "MAHX": "ok"})
    c.start()
    assert wait_for(lambda: b"[ok]" in c.buffer())


def test_on_start_gets_cmd_pid():
    import subprocess
    seen = []
    c = Console(["cmd"], cwd=".", on_start=seen.append)
    c.start()
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {seen[0]}", "/NH", "/FO", "CSV"], capture_output=True, text=True).stdout
        assert seen == [c.pid] and out.lower().startswith('"cmd.exe"')
    finally:
        c.stop()


def test_osc_state_and_tail():
    # P8: codex 상태 OSC를 조각 경계에 걸려도 읽고, tail은 커서 이동을 공백으로 바꾼 글자만 준다
    c = Console(["cmd"], cwd=".")
    c._append(b"\x1b]21337;status=Work")
    c._append(b"ing;indicator=\x07hi\x1b[1Cthere\x1b[31m!")
    assert c.osc == "Working" and c.tail().endswith("hi there!")
    c._append(b"\x1b]7501;state=done\x1b\\")
    assert c.osc == "done"
