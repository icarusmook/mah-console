# 실행 진입점: 하네스 확인, machine.json 준비, 토큰·포트 결정, 탭·콘솔·예약 시작 준비, 서버 실행과 브라우저 열기.
import argparse
import json
import os
import secrets
import shutil
import socket
import sys
import threading
import time
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

import uvicorn

DEFAULT_HARNESS = r"D:\AI\multiagent-harness"
# 부모 Claude Code 세션이 남기는 표식. 상속되면 콘솔의 claude가 하위 세션으로 동작하고(기록 끔),
# CLAUDE_JOB_DIR은 하네스 게이트 G0가 백그라운드 세션으로 판정해 워커 호출을 막는다.
PARENT_SESSION_VARS = {"CLAUDECODE", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_CHILD_NOTES_DIR",
                       "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_SESSION_ATTENDED", "CLAUDE_CODE_ENTRYPOINT",
                       "CLAUDE_CODE_EXECPATH", "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN",
                       "CLAUDE_JOB_DIR", "CLAUDE_PID", "CLAUDE_SESSION_ID", "CLAUDE_TITLE", "CLAUDE_TARGET",
                       "CLAUDE_CODE_BRIDGE_SESSION_ID", "CLAUDE_EFFORT", "CLAUDE_PLUGIN_DATA"}  # SE-D6: 세션별 값


def console_env(environ):
    return {k: v for k, v in environ.items() if k.upper() not in PARENT_SESSION_VARS}


# P1-D10: 📁 콘솔(프로젝트 폴더에서 시작)에 붙이는 안내. cmd /c를 거치므로 & | < > ^ % " 를 쓰지 않는다
HARNESS_HINT = ("이 세션의 작업 폴더는 대상 프로젝트다. 하네스 운영 규칙은 추가 폴더 {h} 의 {f}이고, "
                "그 안의 상대 경로(tasks/, scripts/, _shared/, _local/, _templates/)는 {h} 기준이다. "
                "하네스 스크립트는 그 폴더에서 실행한다.")


def tab_argv(exe, prompt=None, resume=None, model=None, harness=None, host="claude", settings=None, effort=None):
    """탭 콘솔 명령. model은 역할 배정의 오케스트레이터 모델(P2B-D6, 새로 시작하는 탭부터).
    harness는 📁 콘솔일 때만: 하네스를 추가 폴더로 붙인다(--add-dir는 값을 여러 개 받으므로 다른 옵션 앞에 둔다).
    host codex(P7-D2): 안내는 developer_instructions로 붙인다(재개한 세션에도 남음, P7 실측 1). 재개는 resume 하위 명령.
    codex는 TUI 알림을 OSC로 켜 탭 대기 상태를 출력에서 읽는다(P8 실측 3). settings는 claude 탭 전용 설정 파일(P8-D2·D3)
    effort는 역할 배정의 오케스트레이터 추론 수준(없으면 CLI 사용자 설정)"""
    if host == "codex":
        return ["cmd", "/c", exe, *CODEX_NOTIFY,
                *(["-s", "workspace-write", "--add-dir", harness, "-c", "developer_instructions=" + HARNESS_HINT.format(h=harness, f="AGENTS.md")]
                  if harness else []),
                *(["-m", model] if model else []), *(["-c", "model_reasoning_effort=" + effort] if effort else []),
                *(["resume", resume] if resume else []), *([prompt] if prompt else [])]
    return ["cmd", "/c", exe,
            *(["--add-dir", harness, "--append-system-prompt", HARNESS_HINT.format(h=harness, f="CLAUDE.md")] if harness else []),
            *(["--settings", settings] if settings else []),
            *(["--model", model] if model else []), *(["--effort", effort] if effort else []), *(["--resume", resume] if resume else []),
            *([prompt] if prompt else [])]


CODEX_NOTIFY = ["-c", "tui.notifications=true", "-c", "tui.notification_method=osc9", "-c", "tui.notification_condition=always"]


def tab_settings(folder, auto_continue):
    """claude 탭 전용 --settings 파일(사용자 설정과 합쳐지고 사용자 파일은 건드리지 않는다).
    P8-D2: 한도 리셋 뒤 이어 가기는 Claude Code 내장 autoContinueAtUsageLimit(⏱ 스위치를 따름, P8 실측 1).
    P8-D3: 훅은 탭 환경변수 MAH_SIGNAL_FILE에 상태 낱말만 쓴다(대화 내용 없음). 알림이면 notification_type만"""
    def hook(cmd):
        return [{"hooks": [{"type": "command", "command": '[ -n "$MAH_SIGNAL_FILE" ] && ' + cmd}]}]
    busy = hook('printf busy > "$MAH_SIGNAL_FILE"')
    s = {"autoContinueAtUsageLimit": auto_continue,
         "hooks": {"Notification": hook("grep -o '\"notification_type\": *\"[a-z_]*\"' > \"$MAH_SIGNAL_FILE\""),
                   "UserPromptSubmit": busy, "PostToolUse": busy, "Stop": hook('printf idle > "$MAH_SIGNAL_FILE"')}}
    path = Path(folder) / f"tab-settings-{'auto' if auto_continue else 'manual'}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(s, indent=1), encoding="utf-8")
    return str(path)


def signal_env(folder):
    """claude 탭의 대기 신호 파일 경로(P8-D3). 탭 콘솔이 뜰 때마다 새 경로. 훅은 폴더를 만들지 않으므로 여기서 만든다."""
    Path(folder).mkdir(parents=True, exist_ok=True)
    return {"MAH_SIGNAL_FILE": str(Path(folder) / f"{secrets.token_hex(8)}.txt")}


def check_harness(harness):
    if not (Path(harness) / "_shared").is_dir():
        print(f"하네스 폴더가 아님(_shared 없음): {harness}", file=sys.stderr)
        sys.exit(2)


def ensure_machine(harness):
    """하네스 _local/machine.json이 없을 때만 laptop 프로필로 만든다(GUI는 A 전용)."""
    p = Path(harness) / "_local" / "machine.json"
    p.parent.mkdir(exist_ok=True)
    try:  # 배타 생성: 이미 있으면(끊긴 링크 포함) 건드리지 않는다
        with open(p, "x", encoding="utf-8") as f:
            f.write(json.dumps({"profile": "laptop"}) + "\n")
    except FileExistsError:
        pass


def bind_socket():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))  # 루프백만, 포트는 OS가 고른다(P0-D4)
    return sock


def git_bash():
    """하네스 스크립트용 Git Bash. MAH_BASH → git 설치 폴더의 bin/bash.exe. (PATH의 bash는 WSL일 수 있어 쓰지 않는다)"""
    if os.environ.get("MAH_BASH"):
        return os.environ["MAH_BASH"]
    git = shutil.which("git")  # Git\cmd\git.exe 또는 Git\mingw64\bin\git.exe
    for d in Path(git).resolve().parents if git else ():
        if (d / "bin" / "bash.exe").exists() and (d / "usr" / "bin").is_dir():
            return str(d / "bin" / "bash.exe")
    return None


def session_limit(harness):
    """하네스 policy.sessions.max_concurrent(P1-D4). 정책을 읽을 수 없으면 1(안전한 쪽)."""
    from mah_console.usage import load_gate
    try:
        return int(load_gate(harness).FULL_POLICY["sessions"]["max_concurrent"])
    except (RuntimeError, AttributeError, KeyError, TypeError, ValueError):
        return 1


def active_projects(tasks):
    from mah_console.board import board
    counts = board(tasks, None, datetime.now(), set())["counts"]
    return [p for p, c in counts.items() if c["progress"] or c["queue"]]


def tabs_file():
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "mah-console" / "tabs.json"


def codex_owner(folder):
    """codex 탭의 작업 소유 표식(P7, p7-A9 실측): Windows codex는 셸 명령을 샌드박스 서비스로 띄워 하네스 task-claim이
    조상에서 codex.exe를 못 찾는다. 탭마다 파일 경로를 환경변수로 넘기고, 콘솔이 뜰 때마다 그 프로세스(cmd.exe)를 적는다."""
    path = Path(folder) / f"{secrets.token_hex(8)}.json"  # ponytail: 끝난 탭 파일은 지우지 않는다(수십 바이트), 쌓이면 시작 시 정리

    def on_start(pid):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"pid": pid, "image": "cmd.exe"}), encoding="utf-8")
    return {"MAH_OWNER_FILE": str(path)}, on_start


def make_server(app):
    return uvicorn.Server(uvicorn.Config(app, log_level="warning", ws="websockets"))


def main():
    ap = argparse.ArgumentParser(prog="mah_console")
    ap.add_argument("--harness", default=os.environ.get("MAH_HARNESS", DEFAULT_HARNESS))
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    check_harness(args.harness)
    from mah_console.history import HOSTS
    exes = {h: shutil.which(h) for h in HOSTS}  # P7-D1: 오케스트레이터 호스트. claude는 꼭 있어야 한다
    if not exes["claude"]:
        print("claude 실행 파일을 찾을 수 없음", file=sys.stderr)
        sys.exit(2)
    ensure_machine(args.harness)

    from mah_console import assign, params
    from mah_console.autostart import AutoStart, scheduler_next
    from mah_console.console import Console
    from mah_console.local import Local
    from mah_console.sessions import Adopter
    from mah_console.server import build_app
    from mah_console.tabs import Tabs

    token, sock = secrets.token_urlsafe(32), bind_socket()
    port = sock.getsockname()[1]
    env = console_env(os.environ)
    shell = shutil.which("pwsh") or "powershell"
    tasks = Path(args.harness) / "tasks"
    # 탭 콘솔은 화면에서 시작을 누르거나 예약 시작될 때만 띄운다(P1-D3). 예약 시작 문장은 인자 하나로 넘긴다
    # resume·cwd는 외부 세션 가져오기(같은 세션을 원래 폴더에서 이어 연다)
    # cwd는 📁 탭만 준다(P1-D10). 환경변수가 있어야 추가 폴더(하네스)의 CLAUDE.md를 읽는다(2026-12-05 실측).
    # plain(하네스를 쓰지 않던 외부 세션)은 원래처럼: 추가 폴더·안내·환경변수 없이(전역 설정의 추가 폴더 CLAUDE.md도 안 읽게)
    tab_env = {**env, "CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD": "1"}
    def tab_console(prompt=None, resume=None, cwd=None, plain=False, host="claude"):
        if not exes.get(host):
            raise OSError(f"{host} 실행 파일을 찾을 수 없음")
        extra, on_start = codex_owner(assign.state_dir() / "owners") if host == "codex" and not plain else ({}, None)
        settings = None
        if host == "claude" and not plain:
            settings = tab_settings(assign.state_dir(), bool(auto.enabled))
            extra = signal_env(assign.state_dir() / "signals")
        return Console(tab_argv(exes[host], prompt, resume, assign.orchestrator_model(host),
                                args.harness if cwd and not plain else None, host, settings, assign.orchestrator_effort(host)),
                       cwd=cwd or args.harness, env={**(env if plain else tab_env), **extra}, on_start=on_start)
    tabs = Tabs(tabs_file(), tab_console, lambda: session_limit(args.harness), lambda: active_projects(tasks),
                home=args.harness)
    shell_console = Console([shell, "-NoLogo"], cwd=args.harness, env=env)  # PowerShell은 처음 열 때 시작
    bash = git_bash()

    def next_task():
        if not bash:
            raise OSError("Git Bash를 찾을 수 없음(MAH_BASH로 지정)")
        return scheduler_next(bash, args.harness)
    try:  # P5: 로컬 LLM 서버 관리. 지난번 비정상 종료로 남은 우리 서버부터 끈다(P5-D5)
        local = Local(args.harness, assign.state_dir() / "local-servers.json", own_port=port)
        killed = local.reap()
        if killed:
            print(f"mah-console: 지난번에 남은 로컬 서버 정리 {killed}", flush=True)
    except Exception as e:  # 하네스 local_http가 없거나 깨짐 — P5만 끈다
        print(f"mah-console: 로컬 LLM 관리 꺼짐({e})", file=sys.stderr)
        local = None
    def vendor_ok(vendor):  # P8-D1: 하네스 사용량 판정이 중지면 깨우지 않는다(판정 실패도 중지로 본다)
        from mah_console.usage import load_gate
        try:
            return load_gate(args.harness).resource_gate(Path(args.harness) / "_shared" / "usage.json", vendor,
                                                         datetime.now(timezone.utc))["action"] != "stop"
        except Exception:
            return False
    auto = AutoStart(tabs, next_task, tasks, vendor_ok=vendor_ok)
    adopter = Adopter(tabs, tasks)

    def loop():  # 60초마다 예약 시작 판정(P1-D7)
        while True:
            auto.tick()
            auto.resume_limited()
            time.sleep(60)
    threading.Thread(target=loop, daemon=True).start()

    def adopt_loop():  # 가져오기 대기 중인 외부 세션을 5초마다 다시 본다(SE-D3)
        while True:
            adopter.tick()
            time.sleep(5)
    threading.Thread(target=adopt_loop, daemon=True).start()
    url = f"http://127.0.0.1:{port}/?t={token}"
    print(f"mah-console: {url}", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        check = (lambda h: params.validate(h, bash, sys.executable)) if bash else None
        make_server(build_app(args.harness, token, port, tabs, shell_console, auto, check, adopter,
                              assign_check=lambda h: assign.check(h, sys.executable),
                              refresh=lambda h: assign.refresh(h, sys.executable), local=local)).run(sockets=[sock])
    finally:
        tabs.stop_all()
        if local:
            local.stop_all()  # P5-D5: mah-console과 함께 끈다
        shell_console.stop()


if __name__ == "__main__":
    main()
