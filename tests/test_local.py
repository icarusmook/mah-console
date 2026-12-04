# 로컬 LLM 서버 관리(local.py)의 모델·예산·시작·중지·잠금·외부 서버·남은 서버 정리(P5-D1~D6) 회귀 테스트.
import json
import os
import socket
import subprocess
import sys
import time

import pytest

from mah_console import local

HARNESS = r"D:\AI\multiagent-harness"
FAKE = r'''
import json, sys, http.server
a = sys.argv; port = int(a[a.index("--port") + 1]); model = a[a.index("-m") + 1]
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def do_GET(self):
        b = json.dumps({"status": "ok"} if self.path == "/health" else {"model_path": model}).encode()
        self.send_response(200); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
http.server.HTTPServer(("127.0.0.1", port), H).serve_forever()
'''


PY = getattr(sys, "_base_executable", sys.executable)  # venv python.exe는 실제 Python을 자식으로 띄워 대기 PID가 달라진다


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def env(tmp_path, monkeypatch):
    models = tmp_path / "models"
    for name, size in (("qwen3.5-9b", 10), ("other-model", 20)):
        (models / name).mkdir(parents=True)
        (models / name / "m.gguf").write_bytes(b"x" * size)
        (models / name / "mmproj-m.gguf").write_bytes(b"x" * 99)   # 시각 보조 파일은 크기에 넣지 않는다
    (tmp_path / "fake.py").write_text(FAKE, encoding="utf-8")
    monkeypatch.setenv("MAH_LOCAL_MODELS", str(models))
    monkeypatch.setenv("MAH_LOCAL_FREE_GB", "100")
    monkeypatch.setenv("MAH_LOCAL_SERVER", json.dumps([PY, str(tmp_path / "fake.py")]))
    scan = [free_port(), free_port()]
    m = local.Local(HARNESS, tmp_path / "state" / "local-servers.json", own_port=free_port(),
                    lock_file=tmp_path / "local.lock", scan=scan)
    yield m, tmp_path, scan
    m.stop_all()


def wait_running(m, port, limit=20):
    for _ in range(limit * 4):
        s = next((s for s in m.state()["servers"] if s["port"] == port), None)
        if s and s["state"] == "running":
            return s
        time.sleep(0.25)
    raise AssertionError(f"{port} 안 뜸: {m.state()}")


def test_models_and_budget(env, monkeypatch):
    m, _, _ = env
    st = m.state()
    by = {x["name"]: x for x in st["models"]}
    assert set(by) == {"qwen3.5-9b", "other-model"}
    assert by["qwen3.5-9b"]["harness"] and not by["other-model"]["harness"]   # 하네스 정책 모델(P5-D4)
    assert by["qwen3.5-9b"]["fits"] and by["qwen3.5-9b"]["need_gb"] == st["margin_gb"]
    assert by["other-model"]["port"] != st["harness_port"]
    monkeypatch.setenv("MAH_LOCAL_FREE_GB", "2")                                # 3GB 여유분도 안 됨
    assert not any(x["fits"] for x in m.state()["models"])
    with pytest.raises(local.Invalid, match="예산"):
        m.start("qwen3.5-9b", free_port())


def test_start_stop_roundtrip(env):
    m, tmp, _ = env
    port = free_port()
    m.start("other-model", port)
    s = wait_running(m, port)
    assert s["owner"] == "mah" and s["model"] == "other-model"
    saved = json.loads((tmp / "state" / "local-servers.json").read_text(encoding="utf-8"))
    assert saved[str(port)]["pid"] == s["pid"]
    m.stop(port)
    assert all(x["port"] != port for x in m.state()["servers"])
    assert json.loads((tmp / "state" / "local-servers.json").read_text(encoding="utf-8")) == {}
    assert port not in local.listening([port])                                  # 프로세스가 끝나 포트에서 대기하지 않는다


def test_start_rejects(env):
    m, tmp, _ = env
    for model, port in (("nope", free_port()), ("../x", free_port()), ("qwen3.5-9b", 80), ("qwen3.5-9b", "8801"),
                        ("qwen3.5-9b", m.own_port)):
        with pytest.raises(local.Invalid):
            m.start(model, port)
    with socket.socket() as busy:                                               # 다른 프로그램이 쓰는 포트
        busy.bind(("127.0.0.1", 0)); busy.listen()
        with pytest.raises(local.Invalid, match="씀"):
            m.start("qwen3.5-9b", busy.getsockname()[1])
    held = open(tmp / "local.lock", "a+b")                                     # 하네스 호출이 잠금을 쥔 동안(P5-D3)
    import msvcrt
    msvcrt.locking(held.fileno(), msvcrt.LK_NBLCK, 1)
    try:
        assert m.state()["busy"]
        with pytest.raises(local.Busy):
            m.start("qwen3.5-9b", free_port())
    finally:
        held.close()
    assert not m.state()["busy"]


def test_external_server_is_listed_but_not_stoppable(env):
    m, tmp, scan = env
    p = subprocess.Popen([PY, str(tmp / "fake.py"), "-m", str(tmp / "models/other-model/m.gguf"),
                          "--port", str(scan[0])])
    try:
        for _ in range(40):
            ext = [s for s in m.state()["servers"] if s["port"] == scan[0]]
            if ext:
                break
            time.sleep(0.25)
        assert ext and ext[0]["owner"] == "external" and ext[0]["model"] == "other-model"
        with pytest.raises(local.Invalid):
            m.stop(scan[0])                                                     # 남의 서버는 끄지 않는다(P5-D6)
        assert p.poll() is None
    finally:
        p.kill(); p.wait()


def test_reap_kills_only_recorded_listening_pid(env):
    m, tmp, scan = env
    p = subprocess.Popen([PY, str(tmp / "fake.py"), "-m", str(tmp / "models/qwen3.5-9b/m.gguf"), "--port", str(scan[1])])
    try:
        for _ in range(40):
            if local.listening([scan[1]]):
                break
            time.sleep(0.25)
        m.state_file.parent.mkdir(parents=True, exist_ok=True)
        m.state_file.write_text(json.dumps({str(scan[1]): {"pid": p.pid + 999999, "model": "qwen3.5-9b"}}), encoding="utf-8")
        m.reap()                                                                # PID가 다르면 끄지 않는다
        assert p.poll() is None
        m.state_file.write_text(json.dumps({str(scan[1]): {"pid": p.pid, "model": "other-model"}}), encoding="utf-8")
        m.reap()                                                                # PID·포트가 맞아도 다른 모델이면 끄지 않는다(PID 재사용, 레드팀 p45 A-2)
        with pytest.raises(subprocess.TimeoutExpired):                         # 종료는 비동기 — 잠깐 기다려 본다
            p.wait(2)
        m.state_file.write_text(json.dumps({str(scan[1]): {"pid": p.pid, "model": "qwen3.5-9b"}}), encoding="utf-8")
        m.reap()                                                                # 기록된 PID가 그 포트에서 대기 중이면 끈다(P5-D5)
        p.wait(10)
        assert json.loads(m.state_file.read_text(encoding="utf-8")) == {}
    finally:
        p.kill(); p.wait()
