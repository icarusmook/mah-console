# usage.json → 사용량 막대 표시값 변환과 하네스 resource_gate 판정 일치(P0-D7) 회귀 테스트.
import json
from datetime import datetime, timezone

import pytest

from mah_console.usage import load_gate, summarize

HARNESS = r"D:\AI\multiagent-harness"
NOW = datetime(2026, 11, 29, 5, 0, tzinfo=timezone.utc)
FRESH = "2026-11-29T04:55:00Z"
T = int(NOW.timestamp())


def write(tmp_path, data):
    p = tmp_path / "usage.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


def sample(claude5=17, claude7=11, codex5=71, codex7=14, updated=FRESH):
    return {
        "claude": {"five_hour": {"used_percentage": claude5, "resets_at": T + 8040},
                   "seven_day": {"used_percentage": claude7, "resets_at": T + 4 * 86400 + 3 * 3600},
                   "updated_at": updated},
        "codex": {"primary": {"used_percentage": codex5, "resets_at": T + 3720, "window_minutes": 300},
                  "secondary": {"used_percentage": codex7, "resets_at": T + 6 * 86400, "window_minutes": 10080},
                  "updated_at": updated},
    }


@pytest.fixture(scope="module")
def gate():
    return load_gate(HARNESS)


def by_name(result):
    return {v["name"]: v for v in result}


def test_ok_and_71_is_still_ok(tmp_path, gate):
    v = by_name(summarize(write(tmp_path, sample()), NOW, gate))
    assert v["Claude"]["state"] == "ok" and v["Claude"]["label"] == "● 여유"
    assert v["Codex"]["state"] == "ok"
    assert [(w["label"], w["pct"]) for w in v["Claude"]["windows"]] == [("5h", 17), ("7d", 11)]
    assert v["Claude"]["windows"][0]["remain"] == "2h14m"
    assert v["Claude"]["windows"][1]["remain"] == "4d 3h"
    assert v["Codex"]["windows"][0]["remain"] == "1h02m"


def test_stop_names_window(tmp_path, gate):
    pct = int(gate.RESOURCE_WAIT_THRESHOLD) + 1   # 기준은 하네스 정책(_local 덮어쓰기 포함)에서 — 기본 85
    v = by_name(summarize(write(tmp_path, sample(claude7=pct)), NOW, gate))
    assert v["Claude"]["state"] == "stop" and v["Claude"]["label"] == f"● 중지 · 7d {pct}%"


def test_stale(tmp_path, gate):
    v = by_name(summarize(write(tmp_path, sample(updated="2026-11-29T04:38:00Z")), NOW, gate))
    assert v["Claude"]["state"] == "stale" and v["Claude"]["label"] == "⚠ 22분 전 · 판단 보류"


def test_stale_with_broken_window_does_not_crash(tmp_path, gate):
    d = sample(updated="2026-11-29T04:38:00Z")
    del d["claude"]["five_hour"]["resets_at"]
    v = by_name(summarize(write(tmp_path, d), NOW, gate))
    assert v["Claude"]["state"] == "stale" and [w["label"] for w in v["Claude"]["windows"]] == ["7d"]


def test_claude_idle_session_window_shows_zero(tmp_path, gate):  # 5시간 동안 안 쓰면 /usage에 리셋 시각이 없어 resets_at 0
    d = sample()
    d["claude"]["five_hour"] = {"used_percentage": 0, "resets_at": 0}
    v = by_name(summarize(write(tmp_path, d), NOW, gate))
    assert [(w["label"], w["pct"]) for w in v["Claude"]["windows"]] == [("5h", 0), ("7d", 11)]
    assert v["Claude"]["windows"][0]["text"] == "—"


def test_missing_and_broken_file(tmp_path, gate):
    for path in (tmp_path / "none.json", write(tmp_path, "x")):
        if path.name == "usage.json":
            path.write_text("{broken", encoding="utf-8")
        v = by_name(summarize(path, NOW, gate))
        assert v["Claude"]["state"] == v["Codex"]["state"] == "none"


def test_gemini_is_never_collected(tmp_path, gate):
    assert by_name(summarize(write(tmp_path, sample()), NOW, gate))["Gemini"]["label"] == "⚠ 미수집"


@pytest.mark.parametrize("vals", [(17, 11, 71, 14), (85, 11, 84, 14), (17, 90, 99, 100), (100, 100, 0, 0)])
def test_stop_matches_harness_gate(tmp_path, gate, vals):
    path = write(tmp_path, sample(*vals))
    v = by_name(summarize(path, NOW, gate))
    for vendor, name in (("claude", "Claude"), ("codex", "Codex")):
        assert (v[name]["state"] == "stop") == (gate.resource_gate(path, vendor, NOW)["action"] != "run")


def test_zero_reset_windows_after_subscription_ends_do_not_crash(tmp_path, gate):
    # 구독 종료(plan free) 뒤 codex 창이 used 0·resets_at 0·window_minutes 0으로 온다
    d = sample()
    d["codex"]["primary"] = d["codex"]["secondary"] = {"used_percentage": 0, "resets_at": 0, "window_minutes": 0}
    v = by_name(summarize(write(tmp_path, d), NOW, gate))
    assert v["Codex"]["windows"] == []


def test_gemini_weekly_window(tmp_path, gate):  # 8b: agy usage 수집값
    data = sample()
    data["gemini"] = {"weekly": {"used_percentage": 1.6, "resets_at": T + 6 * 86400}, "updated_at": FRESH}
    g = by_name(summarize(write(tmp_path, data), NOW, gate))["Gemini"]
    assert (g["state"], [w["label"] for w in g["windows"]]) == ("ok", ["7d"])


def test_codex_free_plan_shows_30d_window(tmp_path, gate):  # 구독 없는 계정: 5h·7d는 0으로 오고 30일 창만 실제 값
    data = sample()
    zero = {"used_percentage": 0, "resets_at": 0, "window_minutes": 0}
    data["codex"] = {"plan_type": "free", "primary": zero, "secondary": zero, "updated_at": FRESH,
                     "monthly": {"used_percentage": 66, "resets_at": T + 26 * 86400, "window_minutes": 43200}}
    c = by_name(summarize(write(tmp_path, data), NOW, gate))["Codex"]
    assert [(w["label"], w["pct"]) for w in c["windows"]] == [("30d", 66)]
    assert c["label"] == "● 무료 · 한도 판단 안 함"
