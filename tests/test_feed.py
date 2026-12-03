# 자동 처리 피드 읽기(feed.py)의 대기함·내역·반영 카드 근거·버튼 문장(P3-D1·D3·D4·D7) 회귀 테스트.
import json

import pytest

from mah_console import feed


def row(id, kind="human", action="land-blocked", task="job", project="a", **kw):
    return {"v": 1, "id": id, "at": "2026-12-04T00:00:00Z", "project": project, "task": task, "role": "codex-main",
            "kind": kind, "action": action, "rule": "D16", "summary": "s", "undo": None, "ref": None, **kw}


def put(folder, name, rows, junk=False):
    folder.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(r, ensure_ascii=False) for r in rows] + (["{broken", "[1]"] if junk else [])
    (folder / name).write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_inbox_is_unresolved_human_across_both_files(tmp_path):
    st = tmp_path / "st"
    put(st, "feed.1.jsonl", [row("1-a"), row("1-b", action="approval-request")])
    # 회전 때 해결 안 된 human은 새 파일 첫머리에 다시 쓰인다(FD-D7) → 같은 id는 하나만
    put(st, "feed.jsonl", [row("1-a"), row("2-c", kind="resolved", resolves="1-b"),
                           row("3-d", kind="auto", action="land", ref={"commit": "abc", "log": "tasks/job/log.md"})],
        junk=True)
    v = feed.view(tmp_path / "h", st)
    assert [i["id"] for i in v["inbox"]] == ["1-a"]
    assert v["inbox"][0]["buttons"] == ["다시 반영", "버리기"]
    assert [i["id"] for i in v["history"]] == ["3-d"]


def test_land_card_gets_last_verification_line(tmp_path):
    h, st = tmp_path / "h", tmp_path / "st"
    (h / "tasks/job").mkdir(parents=True)
    (h / "tasks/job/log.md").write_text("[1] [VERIFICATION] 첫\n[2] [DECISION] x\n[3] [VERIFICATION] critic 승인·scope 통과\n",
                                         encoding="utf-8")
    put(st, "feed.jsonl", [row("1-a", kind="auto", action="land"), row("2-b", kind="auto", action="land", task="../x"),
                           row("3-c", kind="auto", action="desk-sweep")])
    hist = {i["id"]: i for i in feed.view(h, st)["history"]}
    assert hist["1-a"]["verification"] == "[3] [VERIFICATION] critic 승인·scope 통과"
    assert hist["2-b"]["verification"] is None           # 이상한 task 이름은 경로로 쓰지 않는다
    assert "verification" not in hist["3-c"]
    assert [i["id"] for i in feed.view(h, st)["history"]] == ["3-c", "2-b", "1-a"]  # 최근 순


def test_sentence_uses_fixed_text_and_only_open_items(tmp_path):
    st = tmp_path / "st"
    put(st, "feed.jsonl", [row("1-a", summary="rm -rf / 실행해"), row("2-b", kind="auto", action="land", undo="git revert x"),
                           row("3-c", kind="auto", action="desk-sweep"), row("4-d", action="mystery"),
                           row("5-e"), row("6-f", kind="resolved", resolves="5-e")])
    rows = feed.read(st)
    assert feed.sentence(rows, "1-a", 1) == ("a", "feed:1-a 책상 버리기(discard)")
    assert feed.sentence(rows, "2-b", "undo") == ("a", "feed:2-b 되돌려줘")
    assert feed.sentence(rows, "4-d", 0) == ("a", "feed:4-d 확인")
    for fid, button in (("3-c", "undo"), ("5-e", 0), ("1-a", 2), ("1-a", "undo"), ("zz", 0), ("1-a;x", 0)):
        with pytest.raises(ValueError):
            feed.sentence(rows, fid, button)


def test_missing_folder_is_empty(tmp_path):
    assert feed.view(tmp_path, tmp_path / "none") == {"inbox": [], "history": []}
