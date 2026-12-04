# 에이전트 스트림(stream.py)의 역할 판정·줄 요약·이어 읽기·카드 한 줄·멈춤 판정(P4-D1~D5) 회귀 테스트.
import json
import os
import time

from mah_console import stream

CODEX = [{"type": "thread.started", "thread_id": "x"},
         {"type": "item.completed", "item": {"type": "agent_message", "text": "검토하겠습니다"}},
         {"type": "item.started", "item": {"type": "command_execution", "command": "git status"}},
         {"type": "item.completed", "item": {"type": "command_execution", "command": "git status", "exit_code": 0}},
         {"type": "turn.completed", "usage": {"input_tokens": 100, "output_tokens": 20}}]
CLAUDE = [{"type": "system", "subtype": "hook_started"},
          {"type": "assistant", "message": {"content": [{"type": "text", "text": "pong"},
                                                        {"type": "tool_use", "name": "Read"}]}},
          {"type": "result", "subtype": "success", "result": "pong"}]
AGY = [{"event": "init", "init": {}},
       {"event": "step_update", "step_update": {"step_type": "agent_response", "text_delta": "Git에서 "}},
       {"event": "step_update", "step_update": {"step_type": "agent_response", "text_delta": "branch는"}},
       {"event": "result", "result": {"status": "SUCCESS", "response": "Git에서 branch는"}}]
LOCAL = [{"event": "model", "model": "qwen3.5-9b"},
         {"choices": [{"delta": {"reasoning_content": "Thinking"}}]},
         {"choices": [{"delta": {"content": "답"}}]},
         {"choices": [], "usage": {"completion_tokens": 5}},
         {"event": "result", "result": {"status": "SUCCESS", "response": "답"}}]


def task(tmp_path, files, journals=()):
    d = tmp_path / "t1"
    (d / "artifacts" / "events").mkdir(parents=True)
    for name, rows in files.items():
        (d / "artifacts" / "events" / name).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                                                       encoding="utf-8")
    for aid, rows in journals:
        (d / "artifacts" / "attempts").mkdir(parents=True, exist_ok=True)
        (d / "artifacts" / "attempts" / f"{aid}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return d


def kinds(rows):
    return [stream.summarize(json.dumps(r))["k"] for r in rows]


def test_summaries_per_backend():
    assert kinds(CODEX) == ["hide", "msg", "hide", "cmd", "done"]
    assert stream.summarize(json.dumps(CODEX[3]))["s"] == "$ git status (exit 0)"
    assert kinds(CLAUDE) == ["hide", "msg", "done"]
    assert stream.summarize(json.dumps(CLAUDE[1]))["s"] == "pong · 🔧 Read"
    assert kinds(AGY) == ["hide", "delta", "delta", "done"]
    assert kinds(LOCAL) == ["info", "hide", "delta", "hide", "done"]
    assert stream.summarize("not json")["k"] == "raw"


def test_role_from_journal_or_suffix(tmp_path):
    d = task(tmp_path, {"A1.jsonl": CODEX, "20261203T1-1-2-agy.jsonl": AGY, "B-local.jsonl": LOCAL, "C.jsonl": []},
             journals=[("A1", [{"event": "attempt_started", "role": "codex-critic"}])])
    assert {f["name"]: f["role"] for f in stream.files(d)} == {
        "A1.jsonl": "codex-critic", "20261203T1-1-2-agy.jsonl": "gemini", "B-local.jsonl": "local", "C.jsonl": "?"}


def test_read_resumes_and_caps(tmp_path):
    d = task(tmp_path, {"A.jsonl": CODEX})
    got = stream.read(d, {})
    f = got["files"][0]
    assert [e["k"] for e in f["entries"]] == kinds(CODEX) and f["offset"] == f["size"]
    assert json.loads(f["entries"][1]["r"]) == CODEX[1]       # 원문은 펼치기용으로 함께
    again = stream.read(d, {"A.jsonl": f["offset"]})
    assert again["files"][0]["entries"] == []
    small = stream.read(d, {}, cap=60)          # 첫 줄만 들어가는 크기 — 줄 중간에서 자르지 않는다
    assert len(small["files"][0]["entries"]) == 1 and small["files"][0]["offset"] < f["size"]


def test_read_rejects_unknown_since_keys(tmp_path):
    d = task(tmp_path, {"A.jsonl": CODEX})
    assert stream.read(d, {"../x.jsonl": 0}) is None
    assert stream.read(d, {"A.jsonl": "0"}) is None


def test_last_line_and_stall(tmp_path):
    d = task(tmp_path, {"A1.jsonl": CODEX[:2], "L-local.jsonl": LOCAL[:3]},
             journals=[("A1", [{"event": "attempt_started", "role": "codex-main"}, {"event": "run_started"}])])
    old = time.time() - 7 * 60
    for f in (d / "artifacts" / "events").iterdir():
        os.utime(f, (old, old))
    got = stream.last(d, now=time.time())
    assert got["codex-main"] == {"last": "💬 검토하겠습니다", "stalled_min": 7}
    assert got["local"]["stalled_min"] == 7
    # 끝난 호출은 멈춤이 아니다
    (d / "artifacts" / "attempts" / "A1.jsonl").open("a").write(json.dumps({"event": "attempt_finished"}) + "\n")
    with (d / "artifacts" / "events" / "L-local.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(LOCAL[4]) + "\n")
    for f in (d / "artifacts" / "events").iterdir():
        os.utime(f, (old, old))
    got = stream.last(d, now=time.time())
    assert got["codex-main"]["stalled_min"] is None and got["local"] == {"last": "✅ 답", "stalled_min": None}


def test_events_dir_link_outside_task_is_ignored(tmp_path):  # 레드팀 p45 B-1: 워커가 만든 링크로 작업 폴더 밖 읽기
    import _winapi
    out = tmp_path / "outside"
    out.mkdir()
    (out / "secret.jsonl").write_text(json.dumps({"event": "result", "result": {"response": "SECRET"}}) + "\n")
    d = tmp_path / "t1"
    (d / "artifacts").mkdir(parents=True)
    _winapi.CreateJunction(str(out), str(d / "artifacts" / "events"))
    assert stream.files(d) == [] and stream.read(d, {}) == {"files": []} and stream.last(d) == {}


def test_file_count_and_journal_size_are_bounded(tmp_path, monkeypatch):  # 레드팀 p45 B-2: 워커가 만든 대량 파일·큰 저널
    monkeypatch.setattr(stream, "MAX_FILES", 3)
    d = task(tmp_path, {f"2026-12-04T00-00-0{i}-x-local.jsonl": LOCAL for i in range(6)})
    names = [f["name"] for f in stream.files(d)]
    assert names == [f"2026-12-04T00-00-0{i}-x-local.jsonl" for i in (3, 4, 5)]   # 가장 최근 것만
    j = d / "artifacts" / "attempts"
    j.mkdir()
    big = j / "2026-12-04T00-00-05-x-local.jsonl"
    with open(big, "w") as fh:  # 앞에 run_started, 가운데 큰 쓰레기, 끝에 attempt_finished
        fh.write(json.dumps({"role": "codex-main", "event": "run_started"}) + "\n")
        fh.write(("x" * 1000 + "\n") * 20000)
        fh.write(json.dumps({"event": "attempt_finished"}) + "\n")
    monkeypatch.setattr(type(big), "read_text", lambda *a, **k: (_ for _ in ()).throw(AssertionError("저널 전체 읽기")))
    assert stream.last(d)["codex-main"]["stalled_min"] is None   # 끝의 종료 표시는 읽는다
