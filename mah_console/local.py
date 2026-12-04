# 로컬 LLM 서버 관리(P5): 하네스 local_http.py 판정으로 모델·예산을 보고, 하네스와 같은 잠금 안에서 llama-server를 켜고 끈다.
import ctypes
import importlib
import json
import os
import signal
import socket
import subprocess
import sys
import threading
from pathlib import Path

SCAN = range(8801, 8900)   # 외부 서버를 찾는 포트(P5-D6)


class Busy(Exception):
    """하네스 로컬 호출이 잠금을 쥐고 있음(P5-D3)."""


class Invalid(Exception):
    pass


def adapter(harness):
    """하네스 local_http.py(P5-D1). usage.load_gate가 route_by_usage를 부르는 방식과 같다."""
    path = str(Path(harness) / "_shared" / "adapters")
    if path not in sys.path:
        sys.path.insert(0, path)
    return importlib.import_module("local_http")


def ram():
    """(전체 GiB, 사용률 %)."""
    class MEM(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in
                                                                          ("total", "avail", "tp", "ap", "tv", "av", "ae")]
    m = MEM(); m.len = ctypes.sizeof(MEM)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    return m.total / 2**30, m.load


def listening(ports):
    """{포트: PID} — ports 안에서 TCP 대기 중인 것."""
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.decode("ascii", "replace")
    except (OSError, subprocess.SubprocessError):
        return {}
    got = {}
    for line in out.splitlines():
        f = line.split()
        if len(f) == 5 and f[3] == "LISTENING" and f[1].rsplit(":", 1)[-1].isdigit():
            port = int(f[1].rsplit(":", 1)[1])
            if port in ports:
                got[port] = int(f[4])
    return got


def _free(port):
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


class Local:
    def __init__(self, harness, state_file, own_port=None, lock_file=None, scan=SCAN):
        self.mod = adapter(harness)
        self.state_file, self.own_port, self.scan = Path(state_file), own_port, scan
        self.lock_file = Path(lock_file) if lock_file else Path(harness) / "cache" / "local.lock"
        self.servers, self.errors, self.mu = {}, {}, threading.Lock()

    def _lock(self):
        """하네스 local_http와 같은 OS 잠금을 기다리지 않고 잡는다. 닫으면 풀린다(P5-D3)."""
        import msvcrt
        self.lock_file.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.lock_file, "a+b")
        try:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            fh.close()
            raise Busy("하네스 로컬 호출(또는 다른 시작)이 진행 중 — 끝난 뒤 다시") from None
        return fh

    def busy(self):
        try:
            self._lock().close()
            return False
        except Busy:
            return True

    def _models(self):
        root, pol = self.mod.models_root(), self.mod.policy()
        mine = [pol["default"]] + pol.get("fallback", [])
        out = {}
        for d in sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []:
            path, size = self.mod.gguf(d.name)
            if path:
                out[d.name] = {"name": d.name, "size_gb": round(size / 2**30, 1), "harness": d.name in mine,
                               "_path": path, "_gb": size / 2**30}
        return out

    def _save(self):
        with self.mu:
            rec = {str(p): {"pid": s["pid"], "model": s["model"]} for p, s in self.servers.items() if s.get("pid")}
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(rec), encoding="utf-8")
        os.replace(tmp, self.state_file)

    def state(self):
        pol, models = self.mod.policy(), self._models()
        margin, hport = pol.get("ram_margin_gb", 3), int(pol.get("port", 8801))
        avail = self.mod.free_gb()
        total, load = ram()
        pidf = self.mod.PIDF.read_text().strip() if self.mod.PIDF.exists() else ""
        with self.mu:
            mine = {p: dict(s) for p, s in self.servers.items()}
        servers = [{"port": p, "model": s["model"], "pid": s.get("pid"), "state": s["state"], "owner": "mah"}
                   for p, s in sorted(mine.items())]
        for port, pid in sorted(listening(self.scan).items()):
            if port in mine:
                continue
            try:
                path = self.mod.get(f"http://127.0.0.1:{port}/props", timeout=1).get("model_path", "")
            except Exception:
                continue   # llama-server가 아님
            servers.append({"port": port, "model": Path(path).parent.name or path, "pid": pid, "state": "running",
                            "owner": "harness" if str(pid) == pidf else "external"})
        used = {s["port"] for s in servers}
        rows = []
        for m in models.values():
            rows.append({k: v for k, v in m.items() if not k.startswith("_")} | {
                "need_gb": round(m["_gb"] + margin, 1), "fits": m["_gb"] + margin <= avail,
                "port": self._default_port(m["harness"], hport, used),
                "running": [s["port"] for s in servers if s["model"] == m["name"]]})
        with self.mu:
            errors = dict(self.errors)
        return {"ram": {"total_gb": round(total, 1), "avail_gb": round(avail, 1), "load_pct": load},
                "margin_gb": margin, "budget_gb": round(max(0.0, avail - margin), 1), "harness_port": hport,
                "busy": self.busy(), "models": rows, "servers": servers, "errors": errors}

    def _default_port(self, harness_model, hport, used):
        """P5-D4: 하네스 정책 모델은 8801, 아니면 그다음부터 빈 포트."""
        if harness_model and hport not in used and _free(hport):
            return hport
        p = hport + 1
        while p in used or p == self.own_port or not _free(p):
            p += 1
        return p

    def start(self, model, port):
        """검사 뒤 잠금을 잡고 뒤에서 띄운다(P5-D8). 곧바로 돌아오고, 상태는 state()로 본다."""
        models = self._models()
        if model not in models:
            raise Invalid("모델 폴더 목록에 없는 모델")
        if type(port) is not int or not 1024 <= port <= 65535 or port == self.own_port:
            raise Invalid("포트는 1024~65535(콘솔 포트 제외)")
        with self.mu:
            if port in self.servers:
                raise Invalid(f"{port}은 이미 씀")
        if not _free(port):
            raise Invalid(f"{port}은 다른 프로그램이 씀")
        pol = self.mod.policy()
        need = models[model]["_gb"] + pol.get("ram_margin_gb", 3)
        if self.mod.free_gb() < need:
            raise Invalid(f"예산 부족(필요 {need:.1f}GiB)")
        fh = self._lock()
        with self.mu:
            self.servers[port] = {"model": model, "state": "starting"}
            self.errors.pop(model, None)
        threading.Thread(target=self._boot, args=(fh, model, models[model]["_path"], port, pol), daemon=True).start()

    def _boot(self, fh, model, path, port, pol):
        # ponytail: 시작 도중 mah-console이 끝나면 이 서버는 기록 전이라 남을 수 있다 — 화면에 "외부"로 보이니 사람이 안다
        try:
            proc = None
            for backend in pol.get("backends", ["vulkan", "cpu"]):
                proc = self.mod.start(backend, path, port, int(pol.get("timeout", 840)))
                if proc:
                    break
            with self.mu:
                if proc:
                    self.servers[port] = {"model": model, "state": "running", "pid": proc.pid, "proc": proc}
                else:
                    self.servers.pop(port, None)
                    self.errors[model] = "기동 실패(vulkan·cpu)"
            self._save()
        finally:
            fh.close()

    def stop(self, port):
        """P5가 띄운 구동 중 서버만, 하네스 호출이 없을 때 끈다(P5-D3·D6)."""
        with self.mu:
            s = self.servers.get(port)
        if not s or s["state"] != "running":
            raise Invalid("mah-console이 띄운 구동 중 서버만 끌 수 있음")
        fh = self._lock()
        try:
            s["proc"].kill()
            s["proc"].wait(10)
            with self.mu:
                self.servers.pop(port, None)
            self._save()
        finally:
            fh.close()

    def stop_all(self):
        """mah-console 종료 때(P5-D5). 하네스 호출 중이어도 끈다 — 남겨 두지 않는 쪽."""
        with self.mu:
            procs = [s.get("proc") for s in self.servers.values()]
            self.servers.clear()
        for p in procs:
            if p:
                p.kill()
        self._save()

    def reap(self):
        """비정상 종료로 남은 우리 서버를 끈다 — 기록된 PID가 기록된 포트에서 대기 중일 때만(P5-D5·D6)."""
        try:
            old = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = {}
        killed, models = [], self._models()
        for port, s in old.items() if isinstance(old, dict) else []:
            try:  # PID가 재사용돼 우연히 같은 포트에 있어도, 기록한 모델을 띄운 서버가 아니면 끄지 않는다(레드팀 p45 A-2)
                path = models[s["model"]]["_path"]
                props = self.mod.get(f"http://127.0.0.1:{int(port)}/props").get("model_path", "")
                if self.mod.is_server(s["pid"], int(port)) and Path(props).resolve() == Path(path).resolve():
                    os.kill(int(s["pid"]), signal.SIGTERM)
                    killed.append(int(port))
            except Exception:  # 응답 없음·깨진 기록 — 끄지 않는다
                pass
        self._save()
        return killed

    def summary(self):
        """상단 Local 막대(P5-D7) — 사용량 막대와 같은 모양."""
        st = self.state()
        n = len(st["servers"])
        return {"name": "Local", "state": "ok", "label": f"● {n}개 구동" if n else "● 대기",
                "windows": [{"label": "RAM", "pct": st["ram"]["load_pct"],
                             "text": f"예산 {st['budget_gb']} / {st['ram']['total_gb']}GiB"}]}
