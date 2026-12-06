# usage.json을 사용량 막대 표시값으로 바꾼다. 중지·판단 보류 판정은 하네스 route_by_usage.resource_gate를 그대로 쓴다(P0-D7).
import importlib
import json
import sys
from datetime import datetime
from pathlib import Path

VENDORS = (("claude", "Claude", {"five_hour": "5h", "seven_day": "7d"}),
           ("codex", "Codex", {"primary": "5h", "secondary": "7d", "monthly": "30d"}),  # monthly: 구독 없는(free) 계정의 30일 창
           ("gemini", "Gemini", {"weekly": "7d"}))  # 하네스 adapters/gemini_usage.py가 채운다(8b)


def load_gate(harness):
    """하네스의 route_by_usage를 불러온다(정책 파일을 다시 읽도록 매번 reload). 정책 오류면 RuntimeError."""
    path = str(Path(harness) / "_shared" / "adapters")
    if path not in sys.path:
        sys.path.insert(0, path)
    try:
        mod = sys.modules.get("route_by_usage")
        return importlib.reload(mod) if mod else importlib.import_module("route_by_usage")
    except SystemExit as e:  # config_error는 sys.exit(5)로 끝낸다
        raise RuntimeError(f"하네스 사용량 정책 오류(exit {e.code})") from None


def _valid(w):  # 판단 보류(오래된 자료)는 게이트가 창을 검사하지 않으므로 여기서 거른다
    # 구독이 끝나면(plan free) 창이 resets_at 0으로 온다 — Windows에서 0초 시각 변환이 OSError라 창 없음으로 본다
    return isinstance(w, dict) and all(isinstance(w.get(k), (int, float)) and not isinstance(w.get(k), bool)
                                       for k in ("used_percentage", "resets_at")) and w["resets_at"] > 0


def _remain(seconds):
    m = max(0, int(seconds) // 60)
    return f"{m // 1440}d {m % 1440 // 60}h" if m >= 1440 else f"{m // 60}h{m % 60:02d}m"


def _window(label, w, now):
    reset = datetime.fromtimestamp(w["resets_at"]).astimezone()
    left = w["resets_at"] - now.timestamp()
    return {"label": label, "pct": round(w["used_percentage"]),
            "reset": reset.strftime("%H:%M" if left < 86400 else "%m/%d"), "remain": _remain(left)}


def summarize(usage_file, now, gate):
    try:
        data = json.loads(Path(usage_file).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        data = {}
    out = []
    for key, name, labels in VENDORS:
        g = gate.resource_gate(Path(usage_file), key, now)
        v = {"name": name, "state": "none", "label": "⚠ 미수집", "windows": []}
        if g["reason"] not in ("missing", "invalid"):
            raw = data[key]
            for k in labels:
                w = raw.get(k)
                if _valid(w):
                    v["windows"].append(_window(labels[k], w, now))
                elif key == "claude" and isinstance(w, dict) and w.get("resets_at") == 0 \
                        and isinstance(w.get("used_percentage"), (int, float)):
                    # 5시간 동안 안 쓰면 /usage에 리셋 시각이 없다(수집기가 0으로 씀) — 빈 창으로 보여 준다
                    v["windows"].append({"label": labels[k], "pct": round(w["used_percentage"]), "text": "—"})
            if g["action"] != "run":
                v.update(state="stop", label=f"● 중지 · {labels[g['window']]} {round(g['used_percentage'])}%")
            elif g["reason"] == "stale":
                age = int((now - gate.parse_time(raw["updated_at"])).total_seconds() // 60)
                v.update(state="stale", label=f"⚠ {age}분 전 · 판단 보류")
            elif g["reason"] == "free_plan":   # 하네스는 무료 계정 한도를 모름으로 다룬다(진행 중 호출 하나) — 막대는 참고용
                v.update(state="ok", label="● 무료 · 한도 판단 안 함")
            else:
                v.update(state="ok", label="● 여유")
        out.append(v)
    return out
