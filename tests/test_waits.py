# 탭 대기 판정(waits.py): codex 한도 문구·리셋 시각, 상태 OSC, claude 훅 신호 파일(P8-D1·D3) 회귀 테스트.
from datetime import datetime

from mah_console.waits import codex_reset, state

NOW = datetime(2026, 12, 11, 21, 0)
MSG = "■ You've hit your usage limit. Upgrade to Pro, or try again at 9:05 PM."


class C:
    def __init__(self, osc=None, text="", env=None, alive=True):
        self.osc, self.text, self.env, self.alive = osc, text, env, alive

    def tail(self):
        return self.text


def test_codex_reset_time_only_is_today():
    key, at = codex_reset("작업\n" + MSG, NOW)
    assert at == datetime(2026, 12, 11, 21, 5) and "9:05 PM" in key


def test_codex_reset_date_form_and_squeezed_spaces():
    t = "You'vehityourusagelimit. or try again at Dec 12th, 2026 9:05 AM."
    assert codex_reset(t, NOW)[1] == datetime(2026, 12, 12, 9, 5)


def test_codex_reset_unknown_time_and_absent():
    assert codex_reset("You've hit your usage limit. Try again at soon-ish.", NOW)[1] is None
    assert codex_reset("평범한 출력", NOW) is None


def test_codex_state_from_osc_and_limit():
    assert state(C("Waiting"), "codex", NOW) == "approval"
    assert state(C("done"), "codex", NOW) == "input"
    assert state(C("Working"), "codex", NOW) is None
    assert state(C("done", MSG), "codex", NOW) == "limit"
    assert state(C("Working", MSG), "codex", NOW) is None  # 다시 일하는 중이면 한도 아님
    assert state(C("Waiting", alive=False), "codex", NOW) is None


def test_claude_state_from_signal_file(tmp_path):
    f = tmp_path / "s.txt"
    c = C(env={"MAH_SIGNAL_FILE": str(f)})
    assert state(c, "claude", NOW) is None  # 아직 신호 없음
    f.write_text('"notification_type":"permission_prompt"', encoding="utf-8")
    assert state(c, "claude", NOW) == "approval"
    f.write_text('"notification_type": "idle_prompt"', encoding="utf-8")
    assert state(c, "claude", NOW) == "input"
    f.write_text("busy", encoding="utf-8")
    assert state(c, "claude", NOW) is None
    assert state(C(), "claude", NOW) is None  # 신호 파일 없는 탭(plain)
