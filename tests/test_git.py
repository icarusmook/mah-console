# P6 🌳 Git 트리: gtm에서 옮긴 읽기·점검 테스트 + 저장소 찾기·콘솔 지시 문장 검증. 임시 저장소만 쓴다(실제 저장소 무변경).
import json
import os
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from mah_console.git import instruct, ops, safety

ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
       "GIT_CONFIG_NOSYSTEM": "1"}


def run(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL).stdout.strip()


def commit(repo, name, text, msg=None):
    Path(repo, name).write_text(text, encoding="utf-8")
    run(repo, "add", name)
    run(repo, "commit", "-q", "-m", msg or f"{name} 수정")
    return run(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """main(a.txt) + feat(b.txt 추가) + clash(a.txt 충돌 수정). 사용자 전역 git 설정을 읽지 않는다."""
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("HOME", str(tmp_path / "userhome"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    r = tmp_path / "repo"
    r.mkdir()
    run(r, "init", "-q", "-b", "main")
    commit(r, "a.txt", "1\n", "첫 커밋")
    commit(r, "a.txt", "1\n2\n", "둘째")
    run(r, "branch", "feat")
    run(r, "branch", "clash")
    run(r, "switch", "-q", "feat")
    commit(r, "b.txt", "b\n", "feat 작업")
    run(r, "switch", "-q", "clash")
    commit(r, "a.txt", "X\n", "clash 작업")
    run(r, "switch", "-q", "main")
    commit(r, "a.txt", "1\n2\n3\n", "main 진행")
    return r


def none(*a, **k):
    return set()


# ---------- ops (gtm gitops 읽기 부분) ----------

def test_layout_lanes():
    rows = ops.layout([{"sha": "M", "parents": ["A", "B"]}, {"sha": "B", "parents": ["R"]},
                       {"sha": "A", "parents": ["R"]}, {"sha": "R", "parents": []}])
    col = {r["sha"]: r["col"] for r in rows}
    assert col == {"M": 0, "B": 1, "A": 0, "R": 0}
    assert [(e["parent"], e["lane"], e["row"]) for e in rows[0]["edges"]] == [("A", 0, 2), ("B", 1, 1)]


def test_graph_branches_and_options_refused(repo):
    g = ops.graph(repo)
    assert len(g["commits"]) == 5 and g["lanes"] >= 3
    assert {b["name"] for b in ops.branches(repo)["local"]} == {"main", "feat", "clash"}
    for bad in ("--output=x", "-h", "a b", ""):
        with pytest.raises(ops.GitError):
            ops.check_rev(repo, bad)


def test_preview_conflict_help_and_diff(repo):
    before = ops.head(repo)
    p = ops.merge_preview(repo, "main", "feat")
    assert p["clean"] and [f["path"] for f in p["files"]] == ["b.txt"]
    c = ops.merge_preview(repo, "main", "clash")
    assert c["conflicts"] == ["a.txt"] and c["conflict_authors"]["a.txt"] == {"target": ["t"], "source": ["t"]}
    text = ops.conflict_file(repo, c["tree"], "a.txt")["text"]
    assert "<<<<<<<" in text and ">>>>>>>" in text
    with pytest.raises(ops.GitError):
        ops.conflict_file(repo, "HEAD", "a.txt")
    assert "+b" in ops.file_diff(repo, "feat", "b.txt", base="main")["text"]
    with pytest.raises(ops.GitError):
        ops.file_diff(repo, "main", ":(top)a.txt")
    assert ops.head(repo) == before and ops.status(repo) == []  # 보기는 아무것도 바꾸지 않는다


def test_reflog_and_forge(repo):
    run(repo, "merge", "-q", "--no-ff", "--no-edit", "feat")
    log = ops.reflog(repo)
    assert log[0]["action"].startswith("merge feat") and len(log[0]["sha"]) == 40
    clash = run(repo, "rev-parse", "clash")
    assert log[0]["in_head"] and not any(r["in_head"] for r in log if r["sha"] == clash)
    assert ops.forge("git@github.com:me/x.git") == {"kind": "github", "host": "github.com", "path": "me/x"}
    assert ops.forge("https://example.com/a/b.git") is None


# ---------- safety ----------

def _session(folder, pid, cwd):
    folder.mkdir(exist_ok=True)
    (folder / f"{pid}.json").write_text(json.dumps({"pid": pid, "cwd": str(cwd), "status": "busy"}), encoding="utf-8")


def test_preflight_blocks_holds_and_parent(repo, tmp_path):
    f = tmp_path / "sessions"
    assert safety.preflight(str(repo), str(repo), "merge", None, f, none)["ok"]
    Path(repo, "a.txt").write_text("dirty")
    assert safety.preflight(str(repo), str(repo), "merge", None, f, none)["blockers"]
    run(repo, "checkout", "--", "a.txt")
    _session(f, 21, repo)
    p = safety.preflight(str(repo), str(repo), "merge", None, f, lambda: {21})
    assert p["holds"] and not p["blockers"]
    assert not safety.preflight(str(repo), str(repo), "fetch", None, f, lambda: {21})["holds"]  # 보류 대상 아님 → 참고
    (f / "21.json").unlink()
    _session(f, 31, tmp_path)  # 상위 폴더 세션 → 참고만
    p = safety.preflight(str(repo), str(repo), "merge", None, f, lambda: {31})
    assert not p["holds"] and any("상위 폴더" in w for w in p["warnings"])


def test_mah_tasks(repo, tmp_path):
    t = tmp_path / "tasks"
    for name, status in (("t1", "in_progress"), ("t2", "done")):
        (t / name).mkdir(parents=True)
        (t / name / "task.md").write_text(f"```yaml\nstatus: {status}\ntarget_repo: {repo}\n```\n", encoding="utf-8")
    assert [x["task"] for x in safety.mah_tasks(str(repo), t)] == ["t1"]


# ---------- 저장소 찾기 (P6-D3) ----------

def test_resolve_order(repo, tmp_path):
    t, saved, projects = tmp_path / "tasks", tmp_path / "state" / "git_repos.json", tmp_path / "projects"
    assert instruct.resolve("demo", t, saved, projects)["path"] is None
    (t / "w1").mkdir(parents=True)
    (t / "w1" / "task.md").write_text(f"project: demo\ntarget_repo: {repo}\n", encoding="utf-8")
    r = instruct.resolve("demo", t, saved, projects)
    assert ops.same_path(r["path"], repo) and r["source"] == "작업 w1"
    other = tmp_path / "other"
    other.mkdir()
    run(other, "init", "-q", "-b", "main")
    instruct.save(saved, "demo", str(other))  # 사용자 지정이 자동보다 먼저
    assert instruct.resolve("demo", t, saved, projects)["source"] == "지정"
    with pytest.raises(ops.GitError):
        instruct.save(saved, "demo", str(tmp_path))  # 저장소가 아니면 저장하지 않는다
    instruct.save(saved, "demo", "")
    assert instruct.resolve("demo", t, saved, projects)["source"] == "작업 w1"


def test_candidates_recent_resolvable_not_underscore(tmp_path):
    # ＋ 드롭다운 후보(P1-D12): 최근 작업 순, 저장소를 찾는 것만, 경로에 _로 시작하는 폴더가 있으면 뺀다, n개까지
    t, saved = tmp_path / "tasks", tmp_path / "state" / "git_repos.json"
    for name in ("a", "b", "c"):
        (tmp_path / "projects" / name).mkdir(parents=True)
        run(tmp_path / "projects" / name, "init", "-q", "-b", "main")
    (tmp_path / "_scratch" / "probe").mkdir(parents=True)
    run(tmp_path / "_scratch" / "probe", "init", "-q", "-b", "main")
    for i, (task, meta) in enumerate((("w1", "project: a"), ("w2", "project: b"), ("w3", "project: nowhere"),
                                      ("w4", f"project: probe\ntarget_repo: {tmp_path / '_scratch' / 'probe'}"),
                                      ("w5", "project: c"))):
        (t / task).mkdir(parents=True)
        md = t / task / "task.md"
        md.write_text(meta + "\nstatus: done\n", encoding="utf-8")
        os.utime(md, (1000 + i, 1000 + i))
    assert instruct.candidates(t, saved, tmp_path / "projects") == ["c", "b", "a"]
    assert instruct.candidates(t, saved, tmp_path / "projects", n=2) == ["c", "b"]


# ---------- 콘솔 지시 문장 (P6-D4·D5) ----------

def _ok(*a, **k):
    return {"blockers": [], "holds": [], "warnings": []}


def test_sentence_merge_one_line_with_rule(repo):
    text, _ = instruct.sentence(str(repo), {"op": "merge", "source": "feat"}, None, datetime(2026, 12, 5, 9, 30), _ok)
    assert "\n" not in text and "merge --no-ff --no-edit feat" in text and "점검 09:30" in text
    assert "reset·stash·clean·push --force" in text
    assert ops.head(repo) == run(repo, "rev-parse", "HEAD")  # 문장만 만든다 — 실행하지 않음
    assert "feat" not in run(repo, "log", "--format=%s", "-1")


def test_sentence_refuses_unsafe_names_and_paths(repo):
    run(repo, "branch", "x'$(rm)")  # git은 허용하지만 셸에 옮겨 쓰면 위험한 이름
    for body in ({"op": "merge", "source": "x'$(rm)"}, {"op": "merge", "source": "-h"},
                 {"op": "merge", "source": "없는브랜치"}, {"op": "nope"},
                 {"op": "merge", "source": "feat", "worktree": "C:/elsewhere"}):
        with pytest.raises((ValueError, ops.GitError)):
            instruct.sentence(str(repo), body, None, pf=_ok)


def test_sentence_blockers_and_holds(repo):
    blocked = lambda *a: {"blockers": ["index.lock"], "holds": [], "warnings": []}
    held = lambda *a: {"blockers": [], "holds": ["세션 1"], "warnings": []}
    with pytest.raises(instruct.Refused):
        instruct.sentence(str(repo), {"op": "merge", "source": "feat"}, None, pf=blocked)
    with pytest.raises(instruct.Refused):
        instruct.sentence(str(repo), {"op": "merge", "source": "feat"}, None, pf=held)
    text, _ = instruct.sentence(str(repo), {"op": "merge", "source": "feat", "reason": "내 세션\n확인함"}, None, pf=held)
    assert "보류 1건(사유: 내 세션 확인함)" in text and "\n" not in text


def test_sentence_revert_and_desk_branch(repo):
    run(repo, "merge", "-q", "--no-ff", "--no-edit", "feat")
    m = run(repo, "rev-parse", "HEAD")
    text, _ = instruct.sentence(str(repo), {"op": "revert", "sha": m}, None, pf=_ok)
    assert f"revert --no-edit -m 1 {m}" in text
    clash = run(repo, "rev-parse", "clash")
    with pytest.raises(ValueError, match="히스토리에 없는"):
        instruct.sentence(str(repo), {"op": "revert", "sha": clash}, None, pf=_ok)
    run(repo, "branch", "mah/t1-codex")
    with pytest.raises(instruct.Refused):
        instruct.sentence(str(repo), {"op": "push", "branch": "mah/t1-codex"}, None, pf=_ok)


# ---------- API (P6-A5): 인증, 서버가 정한 저장소, 콘솔 입력만 ----------

def test_git_api(repo, tmp_path, monkeypatch):
    from starlette.testclient import TestClient
    from mah_console.console import Console
    from mah_console.server import HEADER, build_app
    from mah_console.tabs import Tabs
    from tests.test_api import ORIGIN, TOKEN, FakeConsole
    monkeypatch.setattr(safety, "claude_pids", lambda: set())
    h = tmp_path / "harness"
    (h / "tasks" / "w1").mkdir(parents=True)
    (h / "tasks" / "w1" / "task.md").write_text(f"status: done\nproject: demo\ntarget_repo: {repo}\n", encoding="utf-8")
    tabs = Tabs(tmp_path / "tabs.json", lambda prompt=None: FakeConsole(), lambda: 1, lambda: ["demo"])
    tabs.consoles[tabs.find("demo")] = con = FakeConsole()
    app = build_app(h, TOKEN, 8000, tabs, Console(["cmd"], cwd="."), git_repos=tmp_path / "gr.json",
                    projects=tmp_path / "projects")
    bare = TestClient(app, base_url=ORIGIN)
    assert bare.get("/api/git/overview?project=demo").status_code == 401
    c = TestClient(app, base_url=ORIGIN)
    c.headers.update({HEADER: TOKEN, "origin": ORIGIN})
    ov = c.get("/api/git/overview?project=demo").json()
    assert ops.same_path(ov["path"], repo) and {b["name"] for b in ov["branches"]["local"]} == {"main", "feat", "clash"}
    assert len(c.get("/api/git/graph?project=demo").json()["commits"]) == 5
    assert c.get("/api/git/preview?project=demo&target=main&source=clash").json()["conflicts"] == ["a.txt"]
    assert c.get("/api/git/overview?project=none").status_code == 404
    assert c.get("/api/git/commit?project=demo&rev=--help").status_code == 400
    assert c.get("/api/git/reflog?project=demo&worktree=C:/x").status_code == 400

    r = c.post("/api/git/instruct", json={"project": "demo", "op": "merge", "source": "feat"})
    assert r.status_code == 200 and con.sent == [r.json()["text"]] and "merge --no-ff" in con.sent[0]
    assert "feat" not in run(repo, "log", "-1", "--format=%s")  # 실행은 오케스트레이터 몫 — 서버는 입력만
    Path(repo, "a.txt").write_text("dirty")
    r = c.post("/api/git/instruct", json={"project": "demo", "op": "merge", "source": "feat"})
    assert r.status_code == 409 and r.json()["preflight"]["blockers"] and len(con.sent) == 1
    assert c.post("/api/git/instruct", json={"project": "demo", "op": "merge", "source": "feat"},
                  headers={"origin": "http://evil"}).status_code == 403

    assert c.post("/api/git/repo", json={"project": "demo", "path": str(tmp_path)}).status_code == 400
    assert c.post("/api/git/repo", json={"project": "demo", "path": str(repo)}).json()["source"] == "지정"

    # P1-D10: ＋의 📁는 🌳 탭과 같은 저장소 판정으로 시작 폴더를 정한다. 못 찾으면 🧭
    tid = c.post("/api/tabs", json={"project": "demo", "place": "project"}).json()["id"]
    assert ops.same_path(next(t for t in tabs.list() if t["id"] == tid)["cwd"], repo)
    nope = c.post("/api/tabs", json={"project": "nope", "place": "project"}).json()["id"]
    assert "cwd" not in next(t for t in tabs.list() if t["id"] == nope)
    assert c.post("/api/tabs", json={"project": "demo", "place": "x"}).status_code == 400
    tabs.close(tabs.find("demo"))                                   # 🧭 탭이 없으면 📁 탭으로 보낸다
    tabs.consoles[tid] = FakeConsole()
    run(repo, "checkout", "--", "a.txt")
    assert c.post("/api/git/instruct", json={"project": "demo", "op": "merge", "source": "feat"}).json()["tab"] == tid
