# 작업 보드(board.py)의 프로젝트 판정·열 분류·카드·ETag·원문 경로 검사(P1-D1·D5·D6) 회귀 테스트.
from datetime import datetime

import pytest

from mah_console.board import board, etag, project_of, task_text

NOW = datetime(2026, 11, 29, 10, 0)  # log.md 시각은 이 PC의 현지 시각(naive)


def meta(status, extra=""):
    return f"# t\n\n## 메타\n\n```yaml\nstatus: {status}  # 주석\ncreated: 2026-11-29\npriority: high\n{extra}```\n"


def mk(root, name, status="in_progress", extra="", log="", owner=None, workers=()):
    d = root / name
    d.mkdir(parents=True)
    (d / "task.md").write_text(meta(status, extra), encoding="utf-8")
    (d / "log.md").write_text(log, encoding="utf-8")
    if owner:
        (d / ".owner").write_text('{"session":"%s","pid":"%s"}' % owner, encoding="utf-8")
    for role, files in workers:
        (d / "workers" / role).mkdir(parents=True)
        for f in files:
            (d / "workers" / role / f).write_text("x", encoding="utf-8")
    return d


@pytest.mark.parametrize("text,expected", [
    ("project: gapachi\nworkers_approved:\n  - target_repo: D:/AI/projects/other\n", "gapachi"),
    ("  - worker: codex-main\n    target_repo: D:/AI/projects/gapachi\n", "gapachi"),
    ("    target_repo: /d/AI/llm_boost\n", "llm_boost"),
    ('    target_repo: "D:\\AI\\x\\TresorHeaven\\"\n', "TresorHeaven"),
    ("    target_repo: /d/AI/repo/.\n", "repo"),
    ("promote_to: D:\\AI\\projects\\gapachi\\docs\\catalog  # x\n", "gapachi"),
    ("promote_to: none\n", "기타"),
    ("project: none\n", "기타"),
    ("", "기타"),
])
def test_project_of(text, expected):
    assert project_of(meta("pending", text)) == expected


def test_columns_cards_and_warnings(tmp_path):
    p = "project: a\n"
    mk(tmp_path, "q1", "queued", p + "queued_at: 2026-11-29T01:00:00Z\n")
    mk(tmp_path, "w1", "waiting_resource", p)
    mk(tmp_path, "p1", "pending", p)
    mk(tmp_path, "r1", "in_progress", p, owner=("s1", "100"),
       log="[2026-11-29 09:00] [DECISION] 시작\n[2026-11-29 09:30] [WORKER_CALL] codex-main 호출\n",
       workers=[("codex-main", ["brief.md"]), ("gemini", ["brief.md", "result.md"])])
    mk(tmp_path, "odd", "running", p, owner=("s2", "200"))
    mk(tmp_path, "v1", "reviewing", p, owner=("s3", "300"))
    mk(tmp_path, "d1", "done", p, log="[2026-11-28 09:00] [COMPLETE] 끝\n")
    mk(tmp_path, "old", "done", p, log="[2026-11-01 09:00] [COMPLETE] 끝\n")
    mk(tmp_path, "other", "in_progress", "project: b\n")
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "task.md").write_text("메타 없음\n", encoding="utf-8")
    b = board(tmp_path, "a", NOW, alive={"100"})
    cols = {k: [c["name"] for c in v] for k, v in b["columns"].items()}
    assert sorted(cols["queue"]) == ["p1", "q1", "w1"]
    assert sorted(cols["progress"]) == ["odd", "r1"]
    assert cols["review"] == ["v1"]
    assert cols["done"] == ["d1"]                                  # 7일 지난 완료는 뺌
    cards = {c["name"]: c for col in b["columns"].values() for c in col}
    r1 = cards["r1"]
    assert r1["owner"] == "alive" and cards["odd"]["owner"] == "dead" and cards["q1"]["owner"] == "none"
    assert r1["priority"] == "high" and r1["status"] == "in_progress"
    assert r1["last"] == "[2026-11-29 09:30] [WORKER_CALL] codex-main 호출"
    assert r1["elapsed_min"] == 60                                 # log 첫 줄 09:00 기준
    assert r1["agents"] == [{"role": "codex-main", "state": "brief", "tag": "WORKER_CALL", "last": "", "stalled_min": None},
                            {"role": "gemini", "state": "result", "tag": None, "last": "", "stalled_min": None}]
    assert cards["odd"]["warn"] and not r1["warn"]
    assert b["warnings"] == ["broken: task.md에 status 없음"]
    assert b["counts"] == {"a": {"progress": 2, "queue": 3}, "b": {"progress": 1, "queue": 0}}


def test_etag_changes_with_files(tmp_path):
    d = mk(tmp_path, "t", "pending")
    e1 = etag(tmp_path)
    assert etag(tmp_path) == e1
    (d / "log.md").write_text("[2026-11-29 10:00] [DECISION] x\n", encoding="utf-8")
    import os
    os.utime(d / "log.md", (1, 1e9 + 5))
    assert etag(tmp_path) != e1


@pytest.mark.parametrize("name", ["..", "../x", "C:\\Windows", "/etc", "a/b", "없는작업", ""])
def test_task_text_rejects_bad_names(tmp_path, name):
    mk(tmp_path, "t", "pending")
    assert task_text(tmp_path, name) is None


def test_task_text_returns_task_and_log(tmp_path):
    mk(tmp_path, "t-1.x", "pending", log="[x] [DECISION] y\n")
    got = task_text(tmp_path, "t-1.x")
    assert got["task"].startswith("# t") and got["log"] == "[x] [DECISION] y\n"


def test_liveness_failure_is_unknown_not_dead(tmp_path):
    # 생존 확인(tasklist) 실패를 '모두 죽음'으로 보이지 않는다
    p = "project: p\n"
    mk(tmp_path, "r1", "in_progress", p, owner=("s1", "100"))
    out = board(tmp_path, "p", NOW, alive=None)
    cards = {c["name"]: c for col in out["columns"].values() for c in col}
    assert cards["r1"]["owner"] == "unknown"


def test_broken_owner_record_is_unknown_not_none(tmp_path):
    mk(tmp_path, "r2", "in_progress", "project: p\n")
    (tmp_path / "r2" / ".owner").write_text("{broken", encoding="utf-8")
    out = board(tmp_path, "p", NOW, alive=set())
    cards = {c["name"]: c for col in out["columns"].values() for c in col}
    assert cards["r2"]["owner"] == "unknown"
