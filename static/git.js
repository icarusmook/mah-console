// 🌳 Git 트리 탭(P6): 현재 프로젝트 저장소의 브랜치·커밋 그래프·선택 상세를 보여 주고, git 쓰기는 콘솔 지시 문장으로만 보낸다.
// 원칙: 화면은 git을 실행하지 않는다(핵심 원칙 1). 버튼 → 서버가 검증한 한 줄 문장을 그 프로젝트 콘솔에 입력 → 사람이 Enter.
// 커밋 제목·작성자·파일 내용 등 남이 쓴 글자는 모두 textContent로만 넣는다(app.js의 el과 같음).
"use strict";
{
const G = {project: null, ov: null, graph: null, wt: null, sel: null, pane: "sel", open: false, busy: false};
const HOLD_OPS = new Set(["merge", "revert", "switch", "pull", "branch_delete", "worktree_remove"]);
const q = encodeURIComponent;
const short = (s) => (s || "").slice(0, 8);
const base = (p) => (p || "").split(/[\\/]/).filter(Boolean).pop() || p;
const day = (iso) => (iso || "").slice(0, 16).replace("T", " ");
function h(tag, cls, ...kids) {  // el()에 자식 붙이기만 더한 것. 문자열은 텍스트 노드로 들어간다
  const e = el(tag, cls);
  for (const k of kids.flat()) if (k != null && k !== false && k !== "") e.append(k instanceof Node ? k : String(k));
  return e;
}
function btn(text, onclick, cls = "btn", disabled = false, title = "") {
  const b = h("button", cls, text);
  b.onclick = onclick; b.disabled = !!disabled; if (title) b.title = title;
  return b;
}
const projectNow = () => (tabsData && tabsData.tabs.find((t) => t.id === curTab) || {}).project || null;
const P = (name, extra = "") => `/api/git/${name}?project=${q(G.project)}${extra}`;
async function get(url) {
  const r = await api(url);
  const d = await r.json().catch(() => ({error: `응답 오류 ${r.status}`}));
  if (!r.ok) { const e = new Error(d.error || r.status); e.status = r.status; e.data = d; throw e; }
  return d;
}
async function post(url, body) {
  const r = await api(url, {method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify(body)});
  const d = await r.json().catch(() => ({error: `응답 오류 ${r.status}`}));
  if (!r.ok) { const e = new Error(d.error || r.status); e.status = r.status; e.data = d; throw e; }
  return d;
}
function msg(text, bad = false) {
  const m = $("gmsg");
  m.textContent = text; m.className = "gmsg" + (bad ? " bad" : "");
  clearTimeout(msg.t); msg.t = setTimeout(() => { m.textContent = ""; }, bad ? 8000 : 4000);
}

// ---------- 불러오기 ----------
async function load() {
  G.project = projectNow();
  $("gproj").textContent = G.project || "프로젝트 탭 없음";
  if (!G.project) return showNoRepo(null);
  const p = G.project;
  try {
    const [ov, graph] = await Promise.all([get(P("overview")), get(P("graph", `&limit=${$("glimit").value}`))]);
    if (p !== G.project) return;
    G.ov = ov; G.graph = graph;
    if (!G.wt || !ov.worktrees.some((w) => w.path === G.wt)) G.wt = ov.worktrees[0] && ov.worktrees[0].path;
    $("gnorepo").hidden = true; $("ggrid").hidden = false;
    $("grepo").textContent = `${ov.path} (${ov.source})`;
    renderLeft(); renderGraph(); renderPane();
  } catch (e) {
    if (e.status === 404) return showNoRepo(e.message);
    msg(e.message, true);
  }
}
function showNoRepo(text) {
  G.ov = null;
  $("ggrid").hidden = true; $("gnorepo").hidden = false;
  $("grepo").textContent = "";
  $("gnorepo-msg").textContent = text || "위쪽 프로젝트 탭을 먼저 여세요.";
}
$("gsave").onclick = async () => {
  try { await post("/api/git/repo", {project: G.project, path: $("gpath").value.trim()}); $("gpath").value = ""; load(); }
  catch (e) { msg(e.message, true); }
};
const curWt = () => G.ov.worktrees.find((w) => w.path === G.wt) || G.ov.worktrees[0];
const localBranch = (n) => G.ov.branches.local.find((b) => b.name === n);

// ---------- 위 왼쪽: 작업 폴더·세션·브랜치·worktree ----------
function renderLeft() {
  const ov = G.ov, w = curWt(), b = w.branch && localBranch(w.branch);
  $("gwt").replaceChildren(...ov.worktrees.map((x) => {
    const o = h("option", "", `${x.main ? "★ " : ""}${base(x.path)} — ${x.branch || "(detached)"}${x.dirty ? ` ✎${x.dirty}` : ""}`);
    o.value = x.path; o.selected = x.path === G.wt;
    return o;
  }));
  $("gstate").replaceChildren(
    h("div", w.dirty ? "warn" : "ok", w.dirty ? `커밋 안 된 변경 ${w.dirty}개(병합·revert·pull·전환이 막힘)` : "작업 폴더 깨끗함"),
    b && b.upstream ? h("div", b.behind ? "warn" : "muted", `원격 ${b.upstream}: ↑${b.ahead} ↓${b.behind}${b.gone ? " (원격에서 삭제됨)" : ""}`)
      : h("div", "muted", "원격 연결(upstream) 없음"));
  const items = [
    ...ov.sessions.map((s) => h("div", s.parent ? "muted" : "warn", `🤖 Claude PID ${s.pid} (${s.status || "?"})${s.parent ? " · 상위 폴더(참고)" : ""} — ${s.cwd}`)),
    ...ov.mah_tasks.map((t) => h("div", "warn", `📋 MAH 작업 ${t.task} (${t.status})${t.owner_pid ? ` · 소유 PID ${t.owner_pid}` : ""}`)),
  ];
  $("gsessions").replaceChildren(...(items.length ? items : [h("div", "ok", "이 저장소를 쓰는 세션·작업 없음")]));
  renderBranches();
  $("gworktrees").replaceChildren(...ov.worktrees.map((x) => {
    const li = h("li", G.sel && G.sel.type === "wt" && G.sel.path === x.path ? "on" : "",
      h("span", "name", `${x.main ? "★ " : ""}${base(x.path)}`), h("span", "badge", x.branch || "detached"),
      x.dirty ? h("span", "badge warn", `✎${x.dirty}`) : "");
    li.title = x.path; li.onclick = () => select({type: "wt", path: x.path});
    return li;
  }));
}
function renderBranches() {
  const f = $("gfilter").value.toLowerCase(), head = curWt().branch;
  $("gbranches").replaceChildren(...G.ov.branches.local.filter((b) => b.name.toLowerCase().includes(f)).map((b) => {
    const li = h("li", G.sel && G.sel.type === "branch" && G.sel.name === b.name ? "on" : "",
      h("span", "name", (b.name === head ? "● " : "") + b.name),
      b.agent_task ? h("span", "badge agent", "🤖") : "", b.ahead ? h("span", "badge", `↑${b.ahead}`) : "",
      b.behind ? h("span", "badge warn", `↓${b.behind}`) : "", b.gone ? h("span", "badge bad", "gone") : "");
    li.title = `${b.name} @ ${b.sha}`; li.onclick = () => select({type: "branch", name: b.name, remote: false});
    return li;
  }));
  const rem = G.ov.branches.remote.filter((b) => b.name.toLowerCase().includes(f));
  $("grcount").textContent = `(${rem.length})`;
  $("gremote").replaceChildren(...rem.map((b) => {
    const li = h("li", G.sel && G.sel.type === "branch" && G.sel.name === b.name ? "on" : "", h("span", "name", b.name));
    li.onclick = () => select({type: "branch", name: b.name, remote: true});
    return li;
  }));
}

// ---------- 위 오른쪽: 커밋 그래프 (gtm 그리기 그대로) ----------
const ROW = 24, LW = 14, PAD = 10;
const LC = ["#2f6feb", "#1a7f37", "#bf3989", "#9a6700", "#8250df", "#cf222e", "#0a7ea4", "#6e7781"];
const gx = (c) => PAD + c * LW, gy = (r) => r * ROW + ROW / 2;
function renderGraph() {
  const g = G.graph, n = g.commits.length, NS = "http://www.w3.org/2000/svg";
  const width = PAD * 2 + g.lanes * LW, height = Math.max(n * ROW, 10), svg = $("gsvg");
  svg.setAttribute("width", width); svg.setAttribute("height", height);
  svg.replaceChildren();
  const mk = (tag, a) => { const e = document.createElementNS(NS, tag); for (const k in a) e.setAttribute(k, a[k]); svg.append(e); return e; };
  const curve = (x1, y1, x2, y2) => (x1 === x2 ? `L${x2} ${y2}` : `C${x1} ${(y1 + y2) / 2} ${x2} ${(y1 + y2) / 2} ${x2} ${y2}`);
  g.commits.forEach((c, i) => {
    for (const e of c.edges) {  // 자식 → 부모가 기다린 lane으로 꺾음 → lane을 따라 내려감 → 부모 열로 합쳐짐
      const end = e.row == null ? n : e.row;
      let d = `M${gx(c.col)} ${gy(i)} `;
      if (end === i + 1) d += curve(gx(c.col), gy(i), gx(e.col), gy(end));
      else {
        d += curve(gx(c.col), gy(i), gx(e.lane), gy(i + 1)) + ` L${gx(e.lane)} ${gy(end - 1)} `;
        d += e.row == null ? `L${gx(e.lane)} ${height}` : curve(gx(e.lane), gy(end - 1), gx(e.col), gy(end));
      }
      mk("path", {d, fill: "none", stroke: LC[e.lane % LC.length], "stroke-width": 2});
    }
  });
  g.commits.forEach((c, i) => {
    const top = c.sha === g.head, col = LC[c.col % LC.length];
    mk("circle", {cx: gx(c.col), cy: gy(i), r: top ? 6 : 4, fill: c.parents.length > 1 ? "var(--panel)" : col, stroke: col, "stroke-width": top ? 3 : 2});
  });
  $("grows").style.paddingLeft = width + "px";
  $("grows").replaceChildren(...g.commits.map((c) => {
    const r = h("div", "crow" + (G.sel && G.sel.type === "commit" && G.sel.sha === c.sha ? " on" : ""),
      c.refs.map(refBadge), h("span", "subj", c.subject), h("span", "meta", c.author), h("span", "meta", day(c.date)), h("span", "sha", c.sha.slice(0, 7)));
    r.dataset.sha = c.sha; r.title = c.subject; r.onclick = () => select({type: "commit", sha: c.sha});
    return r;
  }));
  $("ginfo").textContent = `커밋 ${n}개(모든 브랜치)`;
}
function refBadge(r) {
  if (r.startsWith("HEAD -> ")) return h("span", "badge head", r.slice(8));
  if (r === "HEAD") return h("span", "badge head", "HEAD");
  if (r.startsWith("tag: ")) return h("span", "badge", "🏷 " + r.slice(5));
  const remote = G.ov.branches.remote.some((b) => b.name === r);
  return h("span", "badge" + (remote ? " remote" : "") + (r.startsWith("mah/") ? " agent" : ""), r);
}

// ---------- 아래: 선택 · 협업 · 실행 기록 ----------
function select(sel) {
  G.sel = sel; G.pane = "sel"; $("gpane").scrollTop = 0;
  renderLeft();
  document.querySelectorAll("#grows .crow").forEach((r) => r.classList.toggle("on", sel.type === "commit" && r.dataset.sha === sel.sha));
  renderPane();
}
function renderPane() {
  document.querySelectorAll("#gptabs button").forEach((b) => b.classList.toggle("on", b.dataset.p === G.pane));
  const pane = $("gpane");
  if (G.pane === "collab") return renderCollab(pane);
  if (G.pane === "log") return renderLog(pane);
  if (!G.sel) return pane.replaceChildren(h("p", "muted", "브랜치·커밋·worktree를 누르면 여기에 상세와 할 수 있는 일이 나옵니다. 실행 버튼은 콘솔에 지시 문장을 넣기만 합니다(Enter는 직접)."));
  if (G.sel.type === "commit") return renderCommit(pane, G.sel.sha);
  if (G.sel.type === "branch") return renderBranch(pane, G.sel);
  if (G.sel.type === "wt") return renderWt(pane, G.sel.path);
}
document.querySelectorAll("#gptabs button").forEach((b) => b.onclick = () => { G.pane = b.dataset.p; renderPane(); });

async function renderCommit(pane, sha) {
  let c;
  try { c = await get(P("commit", `&rev=${q(sha)}`)); } catch (e) { return pane.replaceChildren(h("p", "bad", e.message)); }
  const w = curWt();
  let ml = 1;
  const choice = c.is_merge ? h("div", "gbox warn", "병합 커밋 — 되돌릴 때 유지할 부모를 고르세요(보통 1번).",
    ...c.parent_subjects.map((s, k) => {
      const i = h("input"); i.type = "radio"; i.name = "gml"; i.checked = k === 0; i.onchange = () => { ml = k + 1; };
      return h("label", "gline", i, ` ${k + 1}: ${s}`);
    })) : "";
  pane.replaceChildren(
    h("h4", "", "커밋 ", h("code", "", c.sha.slice(0, 10)), h("span", "muted", ` · ${c.author} · ${day(c.date)}`)),
    h("div", "gbox pre", c.message),
    h("h4", "", `바뀐 파일 ${c.files.length}개`), fileList(c.files, c.sha), choice,
    h("div", "gacts",
      btn("↩ 되돌리기(revert) 지시", () => ask("revert", {sha: c.sha, mainline: c.is_merge ? ml : undefined}, `revert: ${short(c.sha)}`,
        [`작업 폴더 ${base(w.path)}의 ${w.branch || "HEAD"}에 이 커밋을 되돌리는 새 커밋을 만들라고 지시합니다.`])),
      btn("⑂ 여기서 새 브랜치", () => newBranch(c.sha)), btn("📂 여기서 새 worktree", () => newWorktree(null, c.sha))));
}
function renderBranch(pane, sel) {
  const w = curWt(), target = w.branch || "HEAD";
  const b = sel.remote ? G.ov.branches.remote.find((x) => x.name === sel.name) : localBranch(sel.name);
  if (!b) return pane.replaceChildren(h("p", "muted", "브랜치가 없습니다."));
  const isHead = !sel.remote && sel.name === w.branch, agent = !sel.remote && b.agent_task, out = h("div");
  pane.replaceChildren(
    h("h4", "", sel.remote ? "원격 브랜치 " : "브랜치 ", h("code", "", sel.name), h("span", "muted", ` · ${short(b.sha)} · ${day(b.date)}`)),
    !sel.remote ? h("div", "muted", b.upstream ? `원격 ${b.upstream} ↑${b.ahead} ↓${b.behind}` : "원격 연결 없음(아직 push 안 함)") : "",
    b.worktree ? h("div", "muted", `체크아웃된 폴더: ${b.worktree}`) : "",
    agent ? h("div", "warn", `🤖 MAH 에이전트 책상 브랜치(작업 ${b.agent_task}) — 하네스가 land/discard로 관리. 삭제·push 막힘.`) : "",
    h("div", "gacts",
      btn(`🔍 ${target}에 병합 미리보기`, () => preview(sel.name, out), "btn primary", isHead),
      !sel.remote ? btn("⇄ 전환 지시", () => ask("switch", {branch: sel.name}, `전환: ${base(w.path)} → ${sel.name}`), "btn", isHead || b.worktree) : "",
      !sel.remote ? btn("⬆ push 지시", () => ask("push", {branch: sel.name}, `push: ${sel.name}`, ["force 없이 올립니다. 원격이 앞서 있으면 git이 거부합니다."]), "btn", agent) : "",
      !sel.remote ? btn("📂 worktree로 열기", () => newWorktree(sel.name), "btn", b.worktree) : "",
      sel.remote ? btn("⑂ 로컬 브랜치로 받기", () => newBranch(sel.name, sel.name.split("/").slice(1).join("/"))) : "",
      !sel.remote ? btn("📨 PR/MR", () => { G.pane = "collab"; G.collabSrc = sel.name; renderPane(); }) : "",
      !sel.remote ? btn("🗑 삭제 지시", () => ask("branch_delete", {name: sel.name}, `브랜치 삭제: ${sel.name}`, ["git branch -d: 병합 안 된 브랜치는 git이 거부합니다."]), "btn", isHead || agent || b.worktree) : ""),
    out);
}
async function preview(source, out) {
  const w = curWt(), target = w.branch || w.head;
  out.replaceChildren(h("p", "muted", "계산 중… (작업 폴더는 건드리지 않음)"));
  let p, pf;
  try {
    [p, pf] = await Promise.all([get(P("preview", `&target=${q(target)}&source=${q(source)}`)), get(P("preflight", `&op=merge&worktree=${q(G.wt)}`))]);
  } catch (e) { return out.replaceChildren(h("p", "bad", e.message)); }
  const parts = [h("h4", "", `병합 미리보기: ${source} → ${w.branch || "HEAD"}`)];
  if (p.already_merged) parts.push(h("div", "gbox " + (p.reverted_merges.length ? "warn" : "ok"), p.reverted_merges.length ? "이미 병합됐지만 그 병합이 revert되어 변경이 빠져 있습니다." : "이미 모두 병합되어 있습니다."));
  for (const r of p.reverted_merges || []) {
    parts.push(h("div", "gbox warn", `⚠️ 예전 병합(${short(r.merge)})을 되돌린 revert(${short(r.revert)})가 있어, 지금 병합해도 예전 변경은 돌아오지 않습니다. `,
      btn("↩ revert의 revert 지시", () => ask("revert", {sha: r.revert}, `revert의 revert: ${short(r.revert)}`))));
  }
  if (!p.already_merged) {
    parts.push(p.clean ? h("div", "gbox ok", h("b", "", "충돌 없음 — 병합할 수 있습니다."), p.fast_forward ? " 나중에 한 번에 되돌릴 수 있게 병합 커밋(--no-ff)을 만듭니다." : "") : conflictHelp(p, w));
    parts.push(pfBox(pf), h("div", "gacts", btn("✔ 병합 지시", () => ask("merge", {source}, `병합: ${source} → ${w.branch}`,
      [`커밋 ${p.commits.length}개, 파일 ${p.files.length}개가 들어옵니다.`]), "btn primary", !p.clean || !w.branch)));
    parts.push(h("h4", "", `들어올 커밋 ${p.commits.length}개`), h("div", "gfiles", p.commits.map((c) => h("div", "", `${c.sha} ${c.subject} — ${c.author}`))));
    parts.push(h("h4", "", `바뀔 파일 ${p.files.length}개`), fileList(p.files, source, target));
  }
  out.replaceChildren(...parts);
}
function fileList(files, rev, baseRev) {  // 누르면 그 파일 diff. baseRev가 있으면 병합 미리보기(base...rev)
  const view = h("div", "gdiff"); view.hidden = true;
  const list = h("div", "gfiles", files.map((f) => {
    const row = h("div", "click", `${f.status}  ${f.path}`);
    row.onclick = () => {
      if (row.classList.contains("on")) { row.classList.remove("on"); view.hidden = true; return; }
      list.querySelectorAll(".on").forEach((x) => x.classList.remove("on")); row.classList.add("on");
      showText(view, P("diff", `&rev=${q(rev)}&path=${q(f.path)}` + (baseRev ? `&base=${q(baseRev)}` : "")));
    };
    return row;
  }));
  return h("div", "", list, view);
}
async function showText(view, url) {
  view.hidden = false; view.replaceChildren("불러오는 중…");
  try {
    const d = await get(url);
    const cls = (l) => (/^@@/.test(l) ? "hunk" : /^(<<<<<<<|=======|>>>>>>>)/.test(l) ? "mark" : /^\+(?!\+\+)/.test(l) ? "add" : /^-(?!--)/.test(l) ? "del" : "");
    view.replaceChildren(...(d.text || "(내용 변경 없음 — 이름·권한만 바뀌었거나 바이너리)\n").split("\n").map((l) => h("div", cls(l), l || " ")),
      d.truncated ? h("div", "warn", "… 너무 길어 잘랐습니다.") : "");
  } catch (e) { view.replaceChildren(h("div", "bad", e.message)); }
}
function conflictHelp(p, w) {  // 충돌 안내(gtm A22): 파일별 충돌 결과·양쪽 변경·고친 사람, 해결 경로
  const view = h("div", "gdiff"); view.hidden = true;
  const who = (a) => (a && a.length ? a.join(", ") : "없음"), src = localBranch(p.source);
  const rows = p.conflicts.map((f) => {
    const a = (p.conflict_authors || {})[f] || {};
    return h("div", "gconf", h("code", "", f), h("div", "muted", `고친 사람 — ${p.target.slice(0, 12)} 쪽: ${who(a.target)} · ${p.source} 쪽: ${who(a.source)}`),
      h("div", "gacts",
        btn("충돌 결과 보기", () => showText(view, P("conflict", `&tree=${q(p.tree)}&path=${q(f)}`)), "btn", !p.tree),
        btn("받는 쪽 변경", () => showText(view, P("diff", `&rev=${q(p.target)}&base=${q(p.source)}&path=${q(f)}`))),
        btn(`${p.source} 쪽 변경`, () => showText(view, P("diff", `&rev=${q(p.source)}&base=${q(p.target)}&path=${q(f)}`)))));
  });
  const where = src && src.worktree ? `그 브랜치가 열린 폴더(${src.worktree})에서` : src ? "그 브랜치를 [📂 worktree로 열기] 한 폴더에서" : "원격 브랜치는 먼저 [로컬 브랜치로 받기] 후 그 폴더에서";
  return h("div", "gbox conflict", h("b", "bad", `충돌 예상 ${p.conflicts.length}개 — 병합 지시 버튼은 막힙니다.`), ...rows, view,
    h("ol", "steps",
      h("li", "", h("b", "", "(권장) 브랜치 쪽에서 먼저 해결: "), `${where} git merge ${w.branch || "<받는 브랜치>"} → 충돌 정리 → 커밋 → 다시 미리보기. 받는 브랜치는 깨끗하게 남습니다. 오케스트레이터에게 그 폴더에서 해결하라고 맡겨도 됩니다.`),
      h("li", "", h("b", "", "지금 작업 폴더에서 직접: "), `${base(G.wt)}에서 git merge ${p.source} → 충돌 정리 → 커밋. 그만두려면 git merge --abort.`),
      h("li", "", h("b", "", "브랜치 주인에게 맡기기: "), "위 고친 사람에게 충돌 파일을 알려 1번을 부탁합니다.")));
}
function renderWt(pane, path) {
  const w = G.ov.worktrees.find((x) => x.path === path);
  if (!w) return;
  const agent = w.branch && w.branch.startsWith("mah/");
  pane.replaceChildren(
    h("h4", "", "worktree ", h("code", "", base(w.path)), h("span", "muted", ` · ${w.branch || "(detached)"} @ ${short(w.head)}`)),
    h("div", "muted", w.path), h("div", w.dirty ? "warn" : "ok", w.dirty ? `커밋 안 된 변경 ${w.dirty}개` : "깨끗함"),
    agent ? h("div", "warn", "🤖 MAH 에이전트 책상 — 하네스가 정리합니다") : "",
    h("div", "gacts",
      btn("이 폴더를 작업 대상으로", () => { G.wt = w.path; renderLeft(); renderPane(); }, "btn primary", w.path === G.wt),
      btn("🗑 worktree 삭제 지시", () => ask("worktree_remove", {path: w.path}, `worktree 삭제: ${base(w.path)}`, ["--force 없이: 미커밋 변경이 있으면 git이 거부합니다."]), "btn", w.main || agent)));
}
function renderCollab(pane) {  // PR/MR은 웹 링크로만(토큰 없음, gtm B-D9)
  const remotes = G.ov.remotes.filter((r) => r.forge);
  if (!remotes.length) return pane.replaceChildren(h("p", "muted", "GitHub/GitLab 원격이 없습니다. 사내 GitLab처럼 주소에 gitlab이 없으면 환경 변수 MAH_GITLAB_HOSTS에 호스트를 적으세요."),
    ...G.ov.remotes.map((r) => h("div", "", `${r.name}: ${r.url}`)));
  const f = (remotes.find((r) => r.name === "origin") || remotes[0]).forge, gh = f.kind === "github", kind = gh ? "PR" : "MR";
  const repoUrl = `https://${f.host}/${f.path}`;
  const names = G.ov.branches.local.map((b) => b.name).filter((n) => !n.startsWith("mah/"));
  const sel = (v) => { const s = h("select", "btn"); for (const n of names) { const o = h("option", "", n); o.selected = n === v; s.append(o); } return s; };
  const src = sel(G.collabSrc || curWt().branch), tgt = sel(names.includes("main") ? "main" : names.includes("master") ? "master" : names[0]);
  const a = h("a", "btn primary", `🌐 웹에서 ${kind} 만들기`); a.target = "_blank"; a.rel = "noopener noreferrer";
  const hint = h("span", "warn");
  const upd = () => {
    a.href = gh ? `${repoUrl}/compare/${q(tgt.value)}...${q(src.value)}?expand=1` : `${repoUrl}/-/merge_requests/new?merge_request%5Bsource_branch%5D=${q(src.value)}&merge_request%5Btarget_branch%5D=${q(tgt.value)}`;
    const b = localBranch(src.value);
    hint.textContent = !b || !b.upstream ? ` ⚠️ ${src.value}은(는) 아직 원격에 없음 — 먼저 push` : b.ahead ? ` ⚠️ push 안 한 커밋 ${b.ahead}개` : "";
  };
  src.onchange = tgt.onchange = upd; upd();
  const link = (u, t) => { const x = h("a", "", t); x.href = u; x.target = "_blank"; x.rel = "noopener noreferrer"; return x; };
  pane.replaceChildren(h("h4", "", `협업 — ${gh ? "GitHub" : "GitLab"} `, link(repoUrl, `${f.host}/${f.path}`), " · ", link(repoUrl + (gh ? "/pulls" : "/-/merge_requests"), `열린 ${kind}`)),
    h("div", "gacts", "보낼 ", src, " → 받을 ", tgt, a, hint), h("p", "muted", "제목·리뷰·병합은 웹 화면에서 합니다(토큰을 쓰지 않음)."));
}
async function renderLog(pane) {  // 실행 기록 = 이 작업 폴더의 reflog(P6-D6). 되돌리기도 지시로
  let rows;
  try { rows = (await get(P("reflog", `&worktree=${q(G.wt)}`))).rows; } catch (e) { return pane.replaceChildren(h("p", "bad", e.message)); }
  const w = curWt();
  pane.replaceChildren(h("p", "muted", `${base(w.path)}(${w.branch || "detached"})의 HEAD 이동 기록(git reflog). 되돌리기는 그 커밋을 revert하라는 지시를 넣습니다.`),
    h("table", "gtable", rows.map((r) => {
      const undo = r.in_head && /^(merge|revert|commit)/.test(r.action) && !/^commit \(initial\)/.test(r.action);
      return h("tr", "", h("td", "", day(r.date)), h("td", "", h("code", "", short(r.sha))), h("td", "", r.action),
        h("td", "", undo ? btn("↩ 되돌리기 지시", () => ask("revert", {sha: r.sha, mainline: r.action.startsWith("merge") ? 1 : undefined}, `되돌리기: ${short(r.sha)}`,
          ["그 커밋을 되돌리는 새 커밋을 만들라고 지시합니다. 현재 브랜치 히스토리에 없으면 서버가 거부합니다."])) : ""));
    })));
}

// ---------- 지시: 점검 → 확인창 → 콘솔에 문장 입력(Enter는 사람) ----------
function pfBox(pf) {
  if (!pf) return "";
  const holds = HOLD_OPS.has(pf.op) ? pf.holds : [];
  const list = (arr, cls) => (arr.length ? h("ul", cls, arr.map((x) => h("li", "", x))) : "");
  return h("div", "gbox " + (pf.blockers.length ? "bad" : holds.length ? "warn" : "ok"),
    h("b", "", pf.blockers.length ? "⛔ 지시 불가" : holds.length ? "✋ 보류 — 사유를 적어야 지시 가능" : "✅ 점검 통과"),
    list(pf.blockers, "bad"), list(holds, "warn"), list(pf.warnings, "muted"));
}
function dialogAsk(title, lines, pf, fields) {
  return new Promise((resolve) => {
    const d = $("gmodal"), inputs = {};
    const holds = HOLD_OPS.has(pf.op) ? pf.holds : [];
    $("gm-title").textContent = title;
    $("gm-body").replaceChildren(...lines.map((l) => h("p", "", l)), ...fields.map((f) => {
      const i = h("input", f.type === "checkbox" ? "" : "btn");
      if (f.type === "checkbox") { i.type = "checkbox"; i.checked = !!f.value; } else { i.value = f.value || ""; i.size = 50; }
      inputs[f.name] = i;
      return h("label", "gline", f.label + " ", i);
    }), pfBox(pf));
    $("gm-reason-wrap").hidden = !holds.length; $("gm-reason").value = "";
    $("gm-ok").disabled = pf.blockers.length > 0;
    d.onclose = () => {
      if (d.returnValue !== "ok") return resolve(null);
      const vals = {};
      for (const [k, i] of Object.entries(inputs)) vals[k] = i.type === "checkbox" ? i.checked : i.value.trim();
      resolve({vals, reason: $("gm-reason").value.trim()});
    };
    d.returnValue = ""; d.showModal();
  });
}
async function ask(op, payload, title, lines = [], fields = []) {
  let pf;
  try { pf = await get(P("preflight", `&op=${op}&worktree=${q(G.wt)}`)); } catch (e) { return msg(e.message, true); }
  for (;;) {
    const a = await dialogAsk(title, lines, pf, fields);
    if (!a) return;
    try {
      const d = await post("/api/git/instruct", {project: G.project, op, worktree: G.wt, ...payload, ...a.vals, reason: a.reason});
      setConsoleVisible(true);
      if (d.tab && d.tab !== curTab) selectTab(d.tab);
      return msg("콘솔에 지시를 입력했습니다 — 확인하고 Enter를 누르세요");
    } catch (e) {
      if (e.status === 409 && e.data.preflight) { pf = {...e.data.preflight, op}; msg(e.message, true); continue; }
      return msg(e.message, true);
    }
  }
}
function newBranch(baseRev, suggested = "") {
  return ask("branch_create", {base: baseRev}, `새 브랜치 (기준 ${baseRev.length === 40 ? short(baseRev) : baseRev})`, ["브랜치만 만듭니다(전환하지 않음)."],
    [{name: "name", label: "브랜치 이름", value: suggested}]);
}
function newWorktree(branch, baseRev) {
  const root = G.ov.path, parent = root.replace(/[\\/][^\\/]+$/, ""), sep = root.includes("\\") ? "\\" : "/", name = branch || "new-branch";
  return ask("worktree_add", {base: baseRev || curWt().branch || "HEAD"}, branch ? `worktree로 열기: ${branch}` : "새 worktree",
    ["같은 저장소를 다른 폴더에 열어 브랜치 전환 없이 병행 작업합니다. 경로는 아직 없는 절대 경로여야 합니다."],
    [{name: "branch", label: "브랜치", value: name}, {name: "new_branch", label: "새 브랜치로 만들기", type: "checkbox", value: !branch},
     {name: "path", label: "폴더 경로", value: `${parent}${sep}${base(root)}-wt-${name.replace(/[^\w.-]+/g, "-")}`}]);
}

// ---------- 위쪽 도구 막대 ----------
$("gwt").onchange = (e) => { G.wt = e.target.value; renderLeft(); renderPane(); };
$("gfilter").oninput = renderBranches;
$("glimit").onchange = load;
$("grefresh").onclick = load;
$("gfetch").onclick = () => ask("fetch", {}, "원격 모두 fetch", ["원격 추적 브랜치만 갱신합니다(작업 폴더 무변경)."]);
$("gpull").onclick = () => { const w = curWt(); ask("pull", {}, `pull: ${base(w.path)} (${w.branch})`, ["git pull --ff-only: 갈라졌으면 git이 거부합니다."]); };
$("gnewb").onclick = () => newBranch(curWt().branch || "HEAD");
$("gneww").onclick = () => newWorktree(null);

// ---------- 열기·닫기와 갱신: 🌳 탭이 보일 때만(P6-D2) ----------
const stamp = (ov) => JSON.stringify([ov.path, ov.worktrees, ov.branches, ov.remotes, ov.sessions.map((x) => x.pid), ov.mah_tasks]);
function setOpen(open) {
  G.open = open;
  document.body.classList.toggle("gitview", open);
  if (open) load();
}
document.querySelectorAll("nav [data-view]").forEach((b) => b.addEventListener("click", () => setOpen(b.dataset.view === "vgit")));
const origSelect = selectTab;
selectTab = (id) => { origSelect(id); if (G.open && projectNow() !== G.project) { G.sel = null; G.wt = null; load(); } };
setInterval(async () => {
  if (!G.open || G.busy || document.hidden || $("gmodal").open || !G.project) return;
  if (projectNow() !== G.project) { G.sel = null; G.wt = null; return load(); }
  if (!G.ov) return;
  G.busy = true;
  try {
    const ov = await get(P("overview"));
    if (G.open && stamp(ov) !== stamp(G.ov)) { await load(); msg("저장소가 바뀌어 다시 그렸습니다"); }
  } catch (e) { /* 다음 차례에 */ } finally { G.busy = false; }
}, 5000);

// ---------- 막대 끌기: 브랜치↔그래프(세로), 위층↔선택(가로). 이 브라우저에 기억 ----------
function drag(bar, prop, key, calc, min, max) {
  const grid = $("ggrid");
  const set = (v, save = true) => { v = Math.max(min, Math.min(v, max())); grid.style.setProperty(prop, v + "px"); if (save) try { localStorage.setItem(key, v); } catch (e) {} };
  const saved = Number(localStorage.getItem(key));
  if (saved) set(saved, false);
  bar.onpointerdown = (ev) => {
    ev.preventDefault(); bar.setPointerCapture(ev.pointerId); document.body.classList.add("resizing");
    bar.onpointermove = (e) => set(calc(e, grid.getBoundingClientRect()));
    bar.onpointerup = () => { bar.onpointermove = null; document.body.classList.remove("resizing"); };
  };
  bar.ondblclick = () => { grid.style.removeProperty(prop); try { localStorage.removeItem(key); } catch (e) {} };
}
drag($("gvsplit"), "--gb", "mah.git.branchw", (e, r) => e.clientX - r.left, 180, () => $("ggrid").clientWidth - 240);
drag($("ghsplit"), "--gt", "mah.git.toph", (e, r) => e.clientY - r.top, 120, () => $("ggrid").clientHeight - 100);
}
