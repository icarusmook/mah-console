# 실행 진입점: 하네스 확인, machine.json 준비, 토큰·포트 결정, 콘솔 시작, 서버 실행과 브라우저 열기.
import argparse
import json
import os
import secrets
import shutil
import socket
import sys
import webbrowser
from pathlib import Path

import uvicorn

DEFAULT_HARNESS = r"D:\AI\multiagent-harness"
# 부모 Claude Code 세션이 남기는 표식. 상속되면 콘솔의 claude가 하위 세션으로 동작하고(기록 끔),
# CLAUDE_JOB_DIR은 하네스 게이트 G0가 백그라운드 세션으로 판정해 워커 호출을 막는다.
PARENT_SESSION_VARS = {"CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_CHILD_NOTES_DIR",
                       "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_CODE_ENTRYPOINT",
                       "CLAUDE_CODE_EXECPATH", "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN",
                       "CLAUDE_JOB_DIR", "CLAUDE_PID", "CLAUDE_SESSION_ID", "CLAUDE_TITLE", "CLAUDE_TARGET"}


def console_env(environ):
    return {k: v for k, v in environ.items() if k.upper() not in PARENT_SESSION_VARS}


def check_harness(harness):
    if not (Path(harness) / "_shared").is_dir():
        print(f"하네스 폴더가 아님(_shared 없음): {harness}", file=sys.stderr)
        sys.exit(2)


def ensure_machine(harness):
    """하네스 _local/machine.json이 없을 때만 laptop 프로필로 만든다(GUI는 A 전용)."""
    p = Path(harness) / "_local" / "machine.json"
    if not p.exists():
        p.parent.mkdir(exist_ok=True)
        p.write_text(json.dumps({"profile": "laptop"}) + "\n", encoding="utf-8")


def bind_socket():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))  # 루프백만, 포트는 OS가 고른다(P0-D4)
    return sock


def make_server(app):
    return uvicorn.Server(uvicorn.Config(app, log_level="warning", ws="websockets"))


def main():
    ap = argparse.ArgumentParser(prog="mah_console")
    ap.add_argument("--harness", default=os.environ.get("MAH_HARNESS", DEFAULT_HARNESS))
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    check_harness(args.harness)
    claude = shutil.which("claude")
    if not claude:
        print("claude 실행 파일을 찾을 수 없음", file=sys.stderr)
        sys.exit(2)
    ensure_machine(args.harness)

    from mah_console.console import Console
    from mah_console.server import build_app

    token, sock = secrets.token_urlsafe(32), bind_socket()
    port = sock.getsockname()[1]
    env = console_env(os.environ)
    shell = shutil.which("pwsh") or "powershell"
    consoles = {"claude": Console(["cmd", "/c", claude], cwd=args.harness, env=env),
                "pwsh": Console([shell, "-NoLogo"], cwd=args.harness, env=env)}  # PowerShell은 탭을 처음 열 때 시작
    consoles["claude"].start()
    url = f"http://127.0.0.1:{port}/?t={token}"
    print(f"mah-console: {url}", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        make_server(build_app(args.harness, token, port, consoles)).run(sockets=[sock])
    finally:
        for c in consoles.values():
            c.stop()


if __name__ == "__main__":
    main()
