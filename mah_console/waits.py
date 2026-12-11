# 탭이 사람을 기다리는지(P8-D3)와 codex 한도 멈춤(P8-D1) 판정. claude는 훅이 쓴 신호 파일, codex는 출력의 상태 OSC로 본다.
import re
from datetime import datetime
from pathlib import Path

# codex 한도 문구(P8 실측 1): "You've hit your usage limit … try again at 9:05 PM." / "… at Dec 12th, 2026 9:05 PM."
LIMIT = re.compile(r"hit\s*your\s*usage\s*limit.*?try\s*again\s*at\s*([^\n]+?)\.(?:\s|$)", re.S | re.I)
FORMATS = ("%I:%M%p", "%b%d,%Y%I:%M%p")
CODEX = {"Waiting": "approval", "done": "input"}  # Working·clear·빈 값은 기다림 아님
CLAUDE = {"permission_prompt": "approval", "idle_prompt": "input"}


def codex_reset(tail, now):
    """끝부분에 codex 한도 문구가 있으면 (문구, 리셋 시각 또는 None=모름), 없으면 None.
    시각만 있는 문구는 오늘 그 시각으로 본다(지났으면 이미 리셋)."""
    m = None
    for m in LIMIT.finditer(tail):
        pass
    if not m:
        return None
    s = re.sub(r"(\d)(st|nd|rd|th)", r"\1", re.sub(r"\s+", "", m.group(1)))
    for f in FORMATS:
        try:
            t = datetime.strptime(s, f)
        except ValueError:
            continue
        return m.group(0), (now.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0) if f == FORMATS[0] else t)
    return m.group(0), None


def state(console, host, now):
    """'limit'·'approval'·'input' 또는 None. 콘솔이 꺼져 있으면 None."""
    if not console or not console.alive:
        return None
    if host == "codex":
        if console.osc != "Working" and codex_reset(console.tail(), now):
            return "limit"
        return CODEX.get(console.osc)
    f = (getattr(console, "env", None) or {}).get("MAH_SIGNAL_FILE")
    try:
        sig = Path(f).read_text(encoding="utf-8") if f else ""
    except OSError:
        return None
    return next((v for k, v in CLAUDE.items() if k in sig), None)
