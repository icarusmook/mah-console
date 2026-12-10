# 지난 세션 목록(P7-D4): 호스트별 기록에서 그 폴더의 대화만, 최근 순, 제목은 첫 사용자 문장, 실행 중인 세션은 뺀다.
import json
import os

from mah_console import history

SID = "019f0000-0000-7000-8000-00000000000"


def jl(path, rows, mtime):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    os.utime(path, (mtime, mtime))


def test_claude_lists_folder_sessions_newest_first(tmp_path):
    d = tmp_path / "D--AI-proj"
    user = lambda t: {"type": "user", "message": {"role": "user", "content": t}}
    tool = {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result"}]}}
    jl(d / f"{SID}1.jsonl", [{"type": "summary"}, tool, user("첫  번째\n질문")], 100)
    jl(d / f"{SID}2.jsonl", [user("두 번째")], 200)
    jl(d / f"{SID}3.jsonl", [{"type": "summary"}], 300)            # 대화 없음 → 이을 것 없음
    jl(d / f"{SID}4.jsonl", [user("실행 중")], 400)
    jl(d / "bad name!.jsonl", [user("x")], 500)                    # 세션 ID 모양이 아님
    rows = history.claude(r"D:\AI\proj", running={f"{SID}4"}, projects=tmp_path)
    assert [(r["id"], r["title"]) for r in rows] == [(f"{SID}2", "두 번째"), (f"{SID}1", "첫 번째 질문")]


def test_codex_lists_interactive_sessions_of_that_folder(tmp_path, monkeypatch):
    cwd = tmp_path / "proj"
    cwd.mkdir()
    day = tmp_path / "sessions" / "2026" / "12" / "11"
    meta = lambda sid, origin="codex-tui", where=cwd: {"type": "session_meta", "payload": {
        "id": sid, "cwd": str(where), "originator": origin}}
    msg = lambda t: {"type": "response_item", "payload": {"type": "message", "role": "user",
                                                          "content": [{"type": "input_text", "text": t}]}}
    jl(day / "rollout-a.jsonl", [meta(f"{SID}1"), msg("# AGENTS.md instructions"), msg("<env>"), msg("할 일")], 100)
    jl(day / "rollout-b.jsonl", [meta(f"{SID}2", origin="codex_exec"), msg("워커 호출")], 200)     # 비대화형
    jl(day / "rollout-c.jsonl", [meta(f"{SID}3", where=tmp_path), msg("다른 폴더")], 300)
    jl(day / "rollout-d.jsonl", [meta(f"{SID}4"), msg("나중 대화")], 400)
    (day / "rollout-e.jsonl").write_text("{broken\n", encoding="utf-8")
    rows = history.codex(str(cwd), home=tmp_path)
    assert [(r["id"], r["title"]) for r in rows] == [(f"{SID}4", "나중 대화"), (f"{SID}1", "할 일")]
