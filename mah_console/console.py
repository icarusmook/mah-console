# pywinpty로 프로세스 하나를 띄워 출력 버퍼를 유지하고, 브라우저 연결과 무관하게 살아 있는 콘솔 세션.
import threading

from winpty import PtyProcess

BUFFER_LIMIT = 256 * 1024  # 다시 접속했을 때 보여 줄 최근 출력(바이트)


class Console:
    def __init__(self, argv, cwd, on_exit=None, env=None, on_start=None):
        self.argv, self.cwd, self.on_exit, self.env, self.on_start = argv, cwd, on_exit, env, on_start
        self.listener = None  # 출력 바이트를 받는 함수(리더 스레드에서 호출). 연결이 없으면 None
        self._buf = bytearray()
        self._lock = threading.Lock()
        self._proc = None
        self.exit_code = None

    @property
    def alive(self):
        return bool(self._proc and self._proc.isalive())

    @property
    def pid(self):
        return self._proc.pid if self._proc else None

    def start(self, cols=80, rows=24):
        self.exit_code = None
        self._proc = PtyProcess.spawn(self.argv, cwd=self.cwd, env=self.env, dimensions=(rows, cols))
        if self.on_start:  # 새 프로세스 PID를 알린다(codex 탭 소유 파일, P7)
            self.on_start(self._proc.pid)
        threading.Thread(target=self._read, args=(self._proc,), daemon=True).start()

    def restart(self):
        old, self._proc = self._proc, None  # 먼저 떼어 내야 이전 리더 스레드가 종료를 알리지 않는다
        if old and old.isalive():
            old.terminate(force=True)
        self.start()

    def stop(self):
        if self.alive:
            self._proc.terminate(force=True)

    def write(self, text):
        if self.alive:
            self._proc.write(text)

    def resize(self, cols, rows):
        if self.alive:
            self._proc.setwinsize(rows, cols)

    def buffer(self):
        with self._lock:
            return bytes(self._buf)

    def attach(self, listener):
        """출력 수신자를 바꾸고 그 순간까지의 버퍼를 돌려준다(사이에 낀 출력이 빠지거나 겹치지 않게 한 잠금 안에서)."""
        with self._lock:
            self.listener = listener
            return bytes(self._buf)

    def _append(self, data):
        with self._lock:  # 버퍼 추가와 전달을 attach와 같은 잠금 안에서
            self._buf += data
            del self._buf[:-BUFFER_LIMIT]
            if self.listener:
                self.listener(data)

    def _read(self, proc):
        while True:
            try:
                data = proc.read(4096).encode("utf-8", "replace")
            except EOFError:
                break
            self._append(data)
        proc.wait()
        if proc is not self._proc:  # 재시작으로 교체된 이전 프로세스의 종료는 알리지 않는다
            return
        self.exit_code = proc.exitstatus
        if self.on_exit:
            self.on_exit(proc.exitstatus)
