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
    console = Console(["cmd", "/c", claude], cwd=args.harness)
    console.start()
    url = f"http://127.0.0.1:{port}/?t={token}"
    print(f"mah-console: {url}", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        make_server(build_app(args.harness, token, port, console)).run(sockets=[sock])
    finally:
        console.stop()


if __name__ == "__main__":
    main()
