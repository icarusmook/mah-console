# pywinpty로 프로세스 하나를 띄워 출력 버퍼를 유지하고, 브라우저 연결과 무관하게 살아 있는 콘솔 세션.
import threading

from winpty import PtyProcess

BUFFER_LIMIT = 256 * 1024  # 다시 접속했을 때 보여 줄 최근 출력(바이트)


class Console:
    def __init__(self, argv, cwd, on_exit=None):
        self.argv, self.cwd, self.on_exit = argv, cwd, on_exit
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
        self._proc = PtyProcess.spawn(self.argv, cwd=self.cwd, dimensions=(rows, cols))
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

    def _append(self, data):
        with self._lock:
            self._buf += data
            del self._buf[:-BUFFER_LIMIT]

    def _read(self, proc):
        while True:
            try:
                data = proc.read(4096).encode("utf-8", "replace")
            except EOFError:
                break
            self._append(data)
            if self.listener:
                self.listener(data)
        proc.wait()
        if proc is not self._proc:  # 재시작으로 교체된 이전 프로세스의 종료는 알리지 않는다
            return
        self.exit_code = proc.exitstatus
        if self.on_exit:
            self.on_exit(proc.exitstatus)
