# 🌳 탭의 git 읽기: 그래프·브랜치·worktree·병합 미리보기·충돌 안내·diff·reflog. gtm gitops에서 옮겼고 쓰기 함수는 없다(P6-D1·D4).
# git.exe를 인자 목록으로만 부른다(셸 없음 — 명령 주입 불가).
import os
import re
import subprocess
from pathlib import Path


class GitError(Exception):
    """git이 실패했을 때. 메시지는 git의 오류 문장 그대로다(원인을 사용자에게 보여 주기 위해)."""


SHA = re.compile(r"^[0-9a-fA-F]{4,64}$")
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # Windows에서 git 호출마다 검은 창이 뜨지 않게


def git(cwd, *args, write=False, timeout=30, check=True, stdin=None):
    """git을 인자 목록으로 실행한다(셸을 거치지 않아 명령 주입이 안 된다).
    읽기 전용 호출은 GIT_OPTIONAL_LOCKS=0 — git status가 index.lock을 잡아 에이전트의 git 작업을 실패시키지 않게 한다."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")  # 비밀번호 입력을 기다리며 서버가 멈추지 않게
    if not write:
        env["GIT_OPTIONAL_LOCKS"] = "0"
    r = subprocess.run(["git", "-c", "core.quotepath=false", "-C", str(cwd), *args], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env, input=stdin,
                       stdin=None if stdin is not None else subprocess.DEVNULL, creationflags=_NOWIN)
    if check and r.returncode != 0:
        raise GitError((r.stderr or r.stdout).strip() or f"git {args[0]} 실패(exit {r.returncode})")
    return r


def out(cwd, *args, **kw):
    return git(cwd, *args, **kw).stdout


# ---------- 입력 검사 (사용자 입력이 git 옵션으로 해석되는 것을 막는다) ----------

def check_rev(repo, rev):
    """브랜치 이름·원격 브랜치·커밋 해시를 커밋 해시로 바꾼다. '-'로 시작하면 옵션 주입이라 거부한다."""
    if not isinstance(rev, str) or not rev or rev.startswith("-") or any(c.isspace() for c in rev):
        raise GitError(f"잘못된 이름: {rev!r}")
    r = git(repo, "rev-parse", "--verify", "--quiet", "--end-of-options", rev + "^{commit}", check=False)
    if r.returncode != 0:
        raise GitError(f"커밋을 찾을 수 없음: {rev}")
    return r.stdout.strip()


def check_branch_name(repo, name):
    """새 브랜치 이름이 Git 규칙에 맞는지 git에게 묻는다(규칙을 직접 다시 만들지 않는다)."""
    if not isinstance(name, str) or not name or name.startswith("-"):
        raise GitError(f"잘못된 브랜치 이름: {name!r}")
    git(repo, "check-ref-format", "--branch", name)
    return name


def toplevel(path):
    """폴더가 Git 저장소(또는 그 하위)인지 확인하고 최상위 폴더를 돌려준다."""
    p = Path(path)
    if not p.is_dir():
        raise GitError(f"폴더가 없음: {path}")
    return str(Path(out(p, "rev-parse", "--show-toplevel").strip()).resolve())


def same_path(a, b):
    return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))


def inside(child, parent):
    """child가 parent 폴더 안(같은 폴더 포함)인지. 대소문자·슬래시 차이를 무시한다(Windows)."""
    try:
        Path(os.path.normcase(str(Path(child).resolve()))).relative_to(os.path.normcase(str(Path(parent).resolve())))
        return True
    except ValueError:
        return False


# ---------- 그래프 ----------

def commits(repo, limit=300):
    """모든 브랜치(원격 포함)의 커밋을 위상 순서로 읽는다. 구분자로 NUL(\\x00)을 쓴다 — 제목에 나올 수 없는 글자라서."""
    fmt = "%H%x00%P%x00%an%x00%aI%x00%D%x00%s%x1e"
    raw = out(repo, "log", "--all", "--topo-order", f"--max-count={int(limit)}", f"--format={fmt}")
    rows = []
    for rec in raw.split("\x1e"):
        rec = rec.strip("\n")
        if not rec:
            continue
        sha, parents, author, date, refs, subject = rec.split("\x00")
        rows.append({"sha": sha, "parents": parents.split(), "author": author, "date": date,
                     "refs": [r.strip() for r in refs.split(",") if r.strip()], "subject": subject})
    return rows


def layout(rows):
    """커밋마다 그릴 열(lane)과 부모로 가는 선을 정한다.
    방법: '다음에 올 커밋 해시'를 담은 lane 목록을 위에서 아래로 갱신한다. 커밋이 오면 자기를 기다리던 lane에 앉고,
    그 lane은 첫 부모를 기다리게 된다. 둘째 부모부터는 빈 lane을 새로 잡는다(병합선).
    각 선은 (부모가 기다린 lane)을 함께 저장해, 화면이 '자식 → lane을 따라 내려감 → 부모'로 그린다."""
    lanes, pos = [], {}
    for i, c in enumerate(rows):
        mine = [k for k, v in enumerate(lanes) if v == c["sha"]]
        if mine:
            col = mine[0]
        else:  # 이 커밋을 기다린 lane이 없음 = 브랜치 끝(tip) → 빈 자리에 새로 앉는다
            col = lanes.index(None) if None in lanes else len(lanes)
            if col == len(lanes):
                lanes.append(None)
        for k in mine:  # 같은 커밋을 기다리던 다른 lane들은 여기서 합쳐진다
            lanes[k] = None
        c["col"], pos[c["sha"]] = col, (i, col)
        c["edges"] = []
        for n, p in enumerate(c["parents"]):
            if n == 0:
                lanes[col] = p
                lane = col
            elif p in lanes:
                lane = lanes.index(p)
            else:
                lane = lanes.index(None) if None in lanes else len(lanes)
                if lane == len(lanes):
                    lanes.append(None)
                lanes[lane] = p
            c["edges"].append({"parent": p, "lane": lane})
    for c in rows:  # 부모 위치를 채운다. 목록 밖(오래된) 부모는 row None → 화면 아래로 이어 그린다
        for e in c["edges"]:
            e["row"], e["col"] = pos.get(e["parent"], (None, e["lane"]))
    return rows


def graph(repo, limit=300):
    rows = layout(commits(repo, limit))
    head = git(repo, "rev-parse", "HEAD", check=False).stdout.strip()
    return {"commits": rows, "head": head, "lanes": 1 + max((max([c["col"]] + [e["lane"] for e in c["edges"]])
                                                             for c in rows), default=0)}


def commit_detail(repo, rev):
    sha = check_rev(repo, rev)
    info = out(repo, "show", "-s", "--format=%H%x00%P%x00%an <%ae>%x00%aI%x00%B", sha).split("\x00")
    files = out(repo, "show", "--format=", "--name-status", "-m", "--first-parent", sha)
    return {"sha": info[0], "parents": info[1].split(), "author": info[2], "date": info[3],
            "message": info[4].strip(), "files": _name_status(files), "is_merge": len(info[1].split()) > 1,
            "parent_subjects": [out(repo, "log", "-1", "--format=%h %s", p).strip() for p in info[1].split()]}


DIFF_MAX = 200_000  # 화면에 보낼 diff 글자 수 상한(큰 생성 파일이 브라우저를 멈추지 않게)


def file_diff(repo, rev, path, base=None):
    """파일 하나의 변경 내용. base가 없으면 커밋 rev의 첫째 부모 대비(첫 커밋도 됨),
    base가 있으면 병합 미리보기와 같은 base...rev(갈라진 지점 → rev, 들어올 변경만)."""
    if not isinstance(path, str) or not path or path.startswith(":"):
        raise GitError(f"잘못된 파일 경로: {path!r}")  # ':'로 시작하면 pathspec 마법으로 해석된다
    sha = check_rev(repo, rev)
    if base is None:
        args = ["show", "--format=", "--no-color", "-m", "--first-parent", sha]
    else:
        args = ["diff", "--no-color", f"{check_rev(repo, base)}...{sha}"]
    text = out(repo, *args, "--", path)
    return {"text": text[:DIFF_MAX], "truncated": len(text) > DIFF_MAX}


def _name_status(text):
    rows = []
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            rows.append({"status": parts[0][:1], "path": parts[-1]})
    return rows


# ---------- 브랜치·worktree·상태 ----------

def branches(repo):
    fmt = "%(refname)%00%(objectname:short)%00%(upstream:short)%00%(upstream:track,nobracket)%00%(worktreepath)%00%(committerdate:iso-strict)"
    local, remote = [], []
    for line in out(repo, "for-each-ref", f"--format={fmt}", "refs/heads", "refs/remotes").splitlines():
        ref, sha, up, track, wt, date = line.split("\x00")
        if ref.startswith("refs/heads/"):
            ahead = re.search(r"ahead (\d+)", track)
            behind = re.search(r"behind (\d+)", track)
            local.append({"name": ref[11:], "sha": sha, "upstream": up, "gone": "gone" in track,
                          "ahead": int(ahead.group(1)) if ahead else 0, "behind": int(behind.group(1)) if behind else 0,
                          "worktree": wt or None, "date": date})
        elif not ref.endswith("/HEAD"):
            remote.append({"name": ref[13:], "sha": sha, "date": date})
    return {"local": local, "remote": remote}


def worktrees(repo):
    """git worktree list --porcelain을 읽는다. 첫 항목이 주 작업 폴더다."""
    items, cur = [], None
    for line in out(repo, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            cur = {"path": str(Path(line[9:])), "head": None, "branch": None, "detached": False,
                   "locked": False, "prunable": False}
            items.append(cur)
        elif cur is None:
            continue
        elif line.startswith("HEAD "):
            cur["head"] = line[5:]
        elif line.startswith("branch "):
            cur["branch"] = line[7:].removeprefix("refs/heads/")
        elif line == "detached":
            cur["detached"] = True
        elif line.startswith("locked"):
            cur["locked"] = True
        elif line.startswith("prunable"):
            cur["prunable"] = True
    for n, w in enumerate(items):
        w["main"] = n == 0
        w["dirty"] = len(status(w["path"])) if Path(w["path"]).is_dir() and not w["prunable"] else None
    return items


def status(path):
    """커밋 안 된 변경 목록(추적 안 된 파일 포함). 비어 있으면 깨끗하다."""
    return [l for l in out(path, "status", "--porcelain=v1", "--untracked-files=normal").splitlines() if l.strip()]


def current_branch(path):
    return git(path, "symbolic-ref", "--quiet", "--short", "HEAD", check=False).stdout.strip() or None


def head(path):
    return git(path, "rev-parse", "HEAD", check=False).stdout.strip() or None


def git_path(path, name):
    """worktree마다 다른 .git 내부 파일 위치(index.lock, MERGE_HEAD 등)."""
    p = Path(out(path, "rev-parse", "--git-path", name).strip())
    return p if p.is_absolute() else Path(path) / p


def remotes(repo):
    seen = {}
    for line in out(repo, "remote", "-v").splitlines():
        name, url, *_ = line.split()
        seen.setdefault(name, url)
    return [{"name": n, "url": u} for n, u in seen.items()]


# ---------- 병합 미리보기·병합 ----------

def merge_preview(repo, target, source):
    """작업 폴더를 건드리지 않고 target에 source를 병합하면 어떻게 되는지 본다.
    git merge-tree --write-tree(Git 2.38+)는 결과 트리만 객체로 만들고 파일·HEAD는 그대로 둔다."""
    t, s = check_rev(repo, target), check_rev(repo, source)
    if git(repo, "merge-base", "--is-ancestor", s, t, check=False).returncode == 0:
        return {"target": target, "source": source, "already_merged": True, "clean": True, "conflicts": [],
                "commits": [], "files": [], "fast_forward": False,
                "reverted_merges": reverted_merges(repo, t, s)}  # 이미 병합됐어도 그 병합이 revert됐으면 알려야 한다
    r = git(repo, "merge-tree", "--write-tree", "--name-only", "--no-messages", t, s, check=False)
    if r.returncode not in (0, 1):  # 0 깨끗, 1 충돌, 그 밖은 오류(예: 너무 옛 Git)
        raise GitError(r.stderr.strip() or "merge-tree 실패 — Git 2.38 이상이 필요합니다")
    lines = r.stdout.splitlines()
    conflicts = [l for l in lines[1:] if l.strip()]
    log = out(repo, "log", "--format=%h%x00%an%x00%s", f"{t}..{s}")
    return {"target": target, "source": source, "already_merged": False, "clean": r.returncode == 0,
            "conflicts": conflicts,
            "commits": [dict(zip(("sha", "author", "subject"), l.split("\x00"))) for l in log.splitlines() if l],
            "files": _name_status(out(repo, "diff", "--name-status", f"{t}...{s}")),
            "fast_forward": git(repo, "merge-base", "--is-ancestor", t, s, check=False).returncode == 0,
            "reverted_merges": reverted_merges(repo, t, s),
            "tree": lines[0].strip() if lines else None,  # 충돌 표시가 들어간 결과 트리(객체만, 작업 폴더 무변경)
            "conflict_authors": _conflict_authors(repo, t, s, conflicts)}


def _conflict_authors(repo, t, s, files):
    """충돌 파일마다 갈라진 뒤 양쪽에서 그 파일을 고친 사람 — '누구와 상의할지' 안내용."""
    if not files:
        return {}
    mb = out(repo, "merge-base", t, s).strip()
    who = lambda tip, f: sorted(set(out(repo, "log", "--format=%an", f"{mb}..{tip}", "--", f).splitlines()) - {""})
    return {f: {"target": who(t, f), "source": who(s, f)} for f in files}


def conflict_file(repo, tree, path):
    """병합 미리보기 결과 트리에서 충돌 표시(<<<<<<< ======= >>>>>>>)가 들어간 파일 내용을 읽는다(읽기 전용)."""
    if not isinstance(tree, str) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", tree):
        raise GitError("잘못된 트리 ID")
    if not isinstance(path, str) or not path or path.startswith(":"):
        raise GitError(f"잘못된 파일 경로: {path!r}")
    text = out(repo, "cat-file", "-p", f"{tree}:{path}")
    return {"text": text[:DIFF_MAX], "truncated": len(text) > DIFF_MAX}


def reverted_merges(repo, target, source, limit=300):
    """target에 'source 쪽을 병합했다가 revert한' 기록이 있는지 찾는다.
    있으면 source를 다시 병합해도 그 변경은 돌아오지 않는다(Git은 이미 병합된 커밋으로 본다) → revert를 revert해야 한다."""
    raw = out(repo, "log", f"--max-count={limit}", "--grep=This reverts commit", "--format=%H%x00%B%x1e", target)
    reverts = {}
    for rec in raw.split("\x1e"):
        rec = rec.strip()
        if rec:
            sha, body = rec.split("\x00", 1)
            m = re.search(r"This reverts commit ([0-9a-f]{40})", body)
            if m:
                reverts[sha] = m.group(1)
    found = []
    for rsha, msha in reverts.items():
        if rsha in reverts.values():  # 이 revert 자체가 이미 revert됨 → 해결된 상태
            continue
        parents = out(repo, "rev-list", "--parents", "-n", "1", msha).split()[1:]
        if len(parents) > 1 and git(repo, "merge-base", "--is-ancestor", parents[1], source, check=False).returncode == 0:
            found.append({"revert": rsha, "merge": msha})
    return found


def reflog(wt, n=40):
    """작업 폴더 HEAD가 움직인 기록(병합·revert·커밋·전환). 별도 감사 파일 대신 이것을 실행 기록으로 쓴다(P6-D6)."""
    raw = out(wt, "reflog", f"-n{int(n)}", "--format=%H%x00%gs%x00%cI", check=False)
    mine = set(out(wt, "rev-list", "--max-count=5000", "HEAD", check=False).split())  # 지금 브랜치 히스토리의 커밋만 되돌릴 수 있다
    rows = []
    for line in raw.splitlines():
        parts = line.split("\x00")
        if len(parts) == 3:
            rows.append({"sha": parts[0], "action": parts[1], "date": parts[2], "in_head": parts[0] in mine})
    return rows


# ---------- 협업 웹 링크 (gtm forge.detect, 토큰·API 없음 — PR/MR은 화면이 웹 링크로 연다) ----------

def forge(url):
    """원격 주소 → {kind, host, path}. 지원하지 않는 서비스면 None.
    https://host/a/b.git, git@host:a/b.git, ssh://git@host[:port]/a/b.git 세 형식을 받는다.
    사내 GitLab처럼 이름에 gitlab이 없는 호스트는 환경 변수 MAH_GITLAB_HOSTS(쉼표 구분)로 알려 준다."""
    m = (re.match(r"^https?://(?:[^@/]+@)?([^/:]+)(?::\d+)?/(.+?)(?:\.git)?/?$", url)
         or re.match(r"^ssh://(?:[^@/]+@)?([^/:]+)(?::\d+)?/(.+?)(?:\.git)?/?$", url)
         or re.match(r"^(?:[^@/]+@)?([^/:]+):(?!//)(.+?)(?:\.git)?/?$", url))
    if not m:
        return None
    host, path = m.group(1).lower(), m.group(2).strip("/")
    extra = {h.strip().lower() for h in os.environ.get("MAH_GITLAB_HOSTS", "").split(",") if h.strip()}
    if host == "github.com":
        if not re.match(r"^[\w.-]+/[\w.-]+$", path):  # API 경로에 그대로 들어가므로 owner/repo 꼴만 받는다
            return None
        kind = "github"
    elif "gitlab" in host or host in extra:
        kind = "gitlab"
    else:
        return None
    return {"kind": kind, "host": host, "path": path}

