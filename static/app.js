// mah-console 화면 동작: 사용량 막대, 프로젝트 탭(탭마다 오케스트레이터 콘솔), 검토 대기함·자동 처리 내역(P3), 작업 보드 5초 갱신, 파라미터(P2), PowerShell, 예약 시작 토글, 콘솔 숨기기, 경계선, 테마.
const COLORS = {Claude: "var(--claude)", Codex: "var(--codex)", Gemini: "var(--gemini)", Local: "var(--local)"};
const $ = (id) => document.getElementById(id);

// 접속 토큰: 시작 URL의 ?t=를 이 출처(포트별)의 저장소에 두고 주소창에서 지운다. 쿠키는 쓰지 않는다(포트를 가리지 않아서).
// URL 토큰은 서버가 받아들일 때만 저장한다. 잘못된 링크(/?t=wrong)가 저장해 둔 정상 토큰을 덮지 않게(레드팀 r2 #6)
let TOKEN = "";
try { TOKEN = localStorage.getItem("mah.token") || ""; } catch (e) {}
const urlToken = new URLSearchParams(location.search).get("t");
if (location.search) history.replaceState(null, "", "/");
const ready = !urlToken ? Promise.resolve() : fetch("/api/usage", {headers: {"x-mah-token": urlToken}})
  .then((r) => { if (r.ok) { TOKEN = urlToken; try { localStorage.setItem("mah.token", urlToken); } catch (e) {} } })
  .catch(() => {});
const api = async (url, opts = {}) => { await ready; return fetch(url, {...opts, headers: {...(opts.headers || {}), "x-mah-token": TOKEN}}); };

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

// 사용량 막대 (값은 textContent로만 넣는다)
async function loadUsage() {
  const stamp = $("updated");
  try {
    const r = await api("/api/usage");
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || r.status);
    $("usage").replaceChildren(...data.map(vendorEl));
    stamp.textContent = "🔄 " + new Date().toLocaleTimeString("ko-KR", {hour: "2-digit", minute: "2-digit"}) + " 갱신";
  } catch (e) {
    stamp.textContent = "⚠ 사용량 읽기 실패: " + e.message;
  }
}

function vendorEl(v) {
  const d = el("div", "vendor");
  d.style.setProperty("--c", COLORS[v.name] || "var(--muted)");
  const h = el("div", "vhead");
  h.append(el("b", "", v.name), el("span", "state " + v.state, v.label));
  d.append(h);
  const wins = v.windows.length ? v.windows : [{label: "5h", pct: null}];
  for (const w of wins) {
    const g = el("div", "gauge"), bar = el("div", "gbar");
    if (w.pct !== null) {
      const fill = el("i");
      fill.style.width = Math.min(100, w.pct) + "%";
      fill.style.background = v.state === "stop" ? "var(--bad)" : COLORS[v.name];
      bar.append(fill);
    }
    bar.append(el("span", "", w.label + ":" + (w.pct === null ? "—" : w.pct + "%")));
    g.append(bar, el("div", "greset", w.text || (w.pct === null ? (v.note || "") : w.reset + " · " + w.remain)));
    d.append(g);
  }
  return d;
}

// 콘솔 세션: 키("tab:<id>" 또는 "pwsh")마다 xterm 하나와 WS 하나. 탭을 바꿔도 연결을 유지해 화면 내용이 남는다.
const enc = new TextEncoder();
const sessions = {};
let curTab = null, kind = "claude";            // 현재 프로젝트 탭 id, 콘솔 종류(claude | pwsh)
const activeKey = () => kind === "pwsh" ? "pwsh" : (curTab ? "tab:" + curTab : null);

// 콘솔 글자 크기: Ctrl+= / Ctrl+- / Ctrl+0(기본), 콘솔 위 Ctrl+휠. 모든 콘솔에 같이 적용하고 브라우저에 기억한다
const FONT_DEFAULT = 13;
let fontSize = FONT_DEFAULT;
try { fontSize = Number(localStorage.getItem("mah.console.font")) || FONT_DEFAULT; } catch (e) {}
function setFont(n) {
  fontSize = Math.min(28, Math.max(9, n));
  try { localStorage.setItem("mah.console.font", String(fontSize)); } catch (e) {}
  for (const s of Object.values(sessions)) { s.term.options.fontSize = fontSize; s.resize(); }
}
// 브라우저 확대·축소 대신 콘솔 글자만 바꾼다: 키는 페이지 어디서든, 휠은 콘솔 위에서. capture로 xterm보다 먼저 잡는다
const FONT_KEYS = {Equal: 1, NumpadAdd: 1, Minus: -1, NumpadSubtract: -1, Digit0: 0, Numpad0: 0};
window.addEventListener("keydown", (e) => {
  if (!e.ctrlKey || e.altKey || e.metaKey || !(e.code in FONT_KEYS)) return;
  e.preventDefault(); e.stopPropagation();
  const step = FONT_KEYS[e.code];
  setFont(step ? fontSize + step : FONT_DEFAULT);
}, {capture: true});
$("terms").addEventListener("wheel", (e) => {
  if (!e.ctrlKey) return;
  e.preventDefault(); e.stopPropagation();
  setFont(fontSize + (e.deltaY < 0 ? 1 : -1));
}, {capture: true, passive: false});
$("fdown").onclick = () => setFont(fontSize - 1);
$("fup").onclick = () => setFont(fontSize + 1);

// 키 진단(F9로 켜고 끔): 눌린 키 이벤트(code·key·keyCode·조합 중 여부)와 서버로 실제 보낸 값을 화면 오른쪽 위에 12줄 보여 준다
let dbg = null;
const dbgLines = [];
function dbgLog(t) {
  if (!dbg) return;
  dbgLines.push(String(Math.round(performance.now()) % 100000).padStart(5) + " " + t);
  if (dbgLines.length > 12) dbgLines.shift();
  dbg.textContent = dbgLines.join("\n");
}
function toggleDebug() {
  if (dbg) { dbg.remove(); dbg = null; return; }
  dbg = el("pre", "keydbg");
  dbg.style.cssText = "position:fixed;right:8px;top:48px;z-index:99;background:#000d;color:#9f9;font:11px Consolas,monospace;padding:6px;pointer-events:none;max-width:460px;white-space:pre-wrap";
  document.body.append(dbg);
  dbgLines.length = 0;
  dbgLog("키 진단 켜짐 (F9로 끔) 버전 v4-queue");
}
window.addEventListener("keydown", (e) => { if (e.code === "F9") { e.preventDefault(); toggleDebug(); } }, {capture: true});
const hex = (d) => [...d].map((c) => c.charCodeAt(0).toString(16).padStart(2, "0")).join(" ");

function makeSession(key) {
  const box = el("div", "term");
  box.hidden = true;
  $("terms").append(box);
  const term = new Terminal({fontFamily: "Consolas, 'D2Coding', monospace", fontSize, cursorBlink: true,
    theme: {background: "#0f1117", foreground: "#d1d5db"}});
  const fit = new FitAddon.FitAddon();
  term.loadAddon(fit);
  term.open(box);
  // Claude CLI 단축키를 Windows Terminal처럼: 나머지 키(Ctrl+C·Esc·Shift+Tab·Ctrl+R·Ctrl+J·Alt+Enter 등)는 xterm이 그대로 보낸다
  term.attachCustomKeyEventHandler((e) => {
    if (e.type !== "keydown") return true;
    if (e.code === "F9") return false;           // 진단 토글은 아래 window 리스너가 처리(포커스가 어디 있든)
    dbgLog(`KD code=${e.code} key=${e.key} kc=${e.keyCode} comp=${e.isComposing} ctrl=${e.ctrlKey} shift=${e.shiftKey}`);
    // 한글 등 입력기를 쓰면 (1) 마지막으로 조합한 글자의 확정이 한 박자 늦게 나가 키가 그 글자보다 먼저 나가고(Shift+Enter가 글자를 달고 내려감, ^X ^S 사이에 글자가 끼어 연속 입력이 끊김),
    // (2) 한글 모드에서는 Ctrl 조합이 keyCode 229(입력기 처리 중)로 와 xterm이 아무것도 보내지 않는다.
    // 그래서 이 키들은 xterm에 맡기지 않고 물리 키(e.code)로 판단해 직접, 확정 글자가 먼저 나가도록 30ms 늦춰 보낸다. 같은 지연이라 키끼리의 순서는 유지된다
    // 또 Chrome은 한글 조합 중에 키를 누르면 keydown을 두 번 보낸다: 조합 확정용(isComposing·229) 하나, 그 뒤 진짜 키 하나.
    // 확정용은 바로 보내지 않고 60ms 기다려, 진짜 키가 오면 그걸로 한 번만 보내고 안 오면 그때 보낸다(안 그러면 줄바꿈이 두 번 나감)
    const composing = e.isComposing || e.keyCode === 229;
    const later = (d) => {
      clearTimeout(s.pend);
      if (composing) s.pend = setTimeout(() => afterCommit(d), 60);
      else afterCommit(d);
    };
    // Shift+Enter 줄바꿈: xterm은 Enter와 같은 \r을 보낸다 → Claude CLI 줄바꿈 기본 키(chat:newline = Ctrl+J, \n)로 보낸다
    if (e.code === "Enter" && e.shiftKey && !e.ctrlKey && !e.altKey) {
      if (!composing) e.preventDefault();      // 조합 중 Enter의 기본 동작을 막으면 입력기의 글자 확정이 늦어질 수 있어 그대로 둔다
      later("\n");
      return false;
    }
    if (!e.ctrlKey || e.altKey || e.shiftKey) return true;
    // xterm은 Ctrl+V를 제어 문자(^V)로 보내 브라우저 붙여넣기가 안 일어난다 → 브라우저에 넘기면 xterm이 paste로 받는다
    if (e.code === "KeyV") return false;
    // 선택 영역이 있으면 Ctrl+C는 복사(중단 신호 대신)
    if (e.code === "KeyC" && term.hasSelection()) {
      navigator.clipboard.writeText(term.getSelection()).catch(() => {});
      term.clearSelection();
      return false;
    }
    if (/^Key[A-Z]$/.test(e.code)) {            // Ctrl+글자 → 제어 문자(Ctrl+X=0x18, Ctrl+S=0x13 …). preventDefault로 브라우저 저장·잘라내기도 막는다
      if (!composing) e.preventDefault();
      later(String.fromCharCode(e.code.charCodeAt(3) - 64));
      return false;
    }
    return true;
  });
  const s = {key, box, term, fit, ws: null, state: "연결 중", exitCode: null, idle: null, dead: false};
  for (const ev of ["compositionstart", "compositionend"]) term.textarea.addEventListener(ev, (e) => dbgLog(`${ev} "${e.data || ""}"`));
  // 입력기가 확정한 글자는 xterm이 한 박자(실측 약 30ms) 늦게 내보낸다. 확정이 났는데 아직 안 나간 동안(s.commit)은 특수 키를 보내지 않고 기다린다
  term.textarea.addEventListener("compositionend", (e) => { if (e.data) s.commit = true; });
  s.queue = [];
  const flushQueue = () => { s.commit = false; for (const q of s.queue.splice(0)) emit(q, 0); };
  function afterCommit(d) {
    if (!s.commit) return emit(d, 0);
    s.queue.push(d);                                // 확정 글자를 내보내는 onData가 이 키들을 바로 이어서 내보낸다(순서는 emit이 보장)
    setTimeout(() => { if (s.queue.length) flushQueue(); }, 200);   // 200ms 넘게 글자가 안 나오면 그냥 보낸다
  }
  // 입력은 모두 이 한 줄로 내보내고, 늦춘 키(위 later)가 대기 중이면 그 뒤 입력도 같이 늦춰 순서를 지킨다
  let free = 0;
  function emit(d, delay) {
    const at = Math.max(performance.now() + delay, free);
    free = at + 1;
    setTimeout(() => { if (s.ws && s.ws.readyState === 1) { s.ws.send(enc.encode(d)); dbgLog("→ " + hex(d)); } else dbgLog("→ (연결 없음) " + hex(d)); }, at - performance.now());
  }
  // 클립보드에 이미지만 있으면 Alt+V(ESC v)를 보낸다 — 서버와 claude가 같은 PC라 CLI가 윈도우 클립보드의 이미지를 직접 읽는다
  box.addEventListener("paste", (e) => {
    const cd = e.clipboardData;
    if (!cd || cd.getData("text/plain") || ![...cd.items].some((i) => i.type.startsWith("image/"))) return;
    e.preventDefault(); e.stopPropagation();
    if (s.ws && s.ws.readyState === 1) s.ws.send(enc.encode("\x1bv"));
  }, true);
  term.onData((d) => { emit(d, 0); flushQueue(); });
  s.resize = () => {
    if (box.hidden || document.body.classList.contains("noconsole")) return;
    fit.fit();
    if (s.ws && s.ws.readyState === 1) s.ws.send(JSON.stringify({type: "resize", cols: term.cols, rows: term.rows}));
  };
  s.connect = async () => {
    await ready;
    if (s.dead) return;
    const path = key === "pwsh" ? "pwsh" : "tab/" + key.slice(4);
    const ws = new WebSocket("ws://" + location.host + "/ws/console/" + path + "?t=" + encodeURIComponent(TOKEN));
    s.ws = ws;
    ws.binaryType = "arraybuffer";
    ws.onopen = () => { s.exitCode = null; s.idle = null; setState(s, "연결됨"); term.reset(); s.resize(); };
    ws.onmessage = (e) => {
      if (typeof e.data !== "string") return term.write(new Uint8Array(e.data));
      const m = JSON.parse(e.data);
      if (m.type === "exit") { s.exitCode = m.code; setState(s, "종료됨"); }
      else if (m.type === "idle") { s.idle = m; setState(s, "시작 전"); }
      else if (m.type === "started") { s.idle = null; setState(s, "연결됨"); setTimeout(s.resize, 300); }
    };
    ws.onclose = (e) => {
      if (e.code === 4000) return setState(s, "다른 창에서 연결함");
      if (e.code === 4404) { s.dead = true; return setState(s, "탭 없음"); }
      if (e.code === 4001) return s.connect();          // 예약 시작으로 새 세션이 됨 → 바로 다시 붙는다
      setState(s, "연결 끊김 · 3초 뒤 재연결");
      setTimeout(s.connect, 3000);
    };
  };
  s.restart = () => {
    s.exitCode = null;
    term.reset();
    s.ws.send(JSON.stringify({type: "restart"}));
    setState(s, "연결됨");
    setTimeout(s.resize, 300);
  };
  s.start = () => s.ws.send(JSON.stringify({type: "start", force: !!s.idle && s.idle.running >= s.idle.limit}));
  s.dispose = () => { s.dead = true; if (s.ws) s.ws.close(); term.dispose(); box.remove(); };
  s.connect();
  return s;
}

function setState(s, text) {
  s.state = text;
  if (s.key === activeKey()) showChrome();
}

function showChrome() {
  const s = sessions[activeKey()];
  $("cstate").textContent = s ? s.state : "탭 없음";
  $("ended").hidden = !s || s.exitCode === null;
  $("code").textContent = s && s.exitCode !== null ? s.exitCode : "";
  $("idle").hidden = !s || !s.idle;
  if (s && s.idle) {
    const full = s.idle.running >= s.idle.limit;
    $("idletext").textContent = full ? `대기 — 동시 실행 ${s.idle.running}/${s.idle.limit}` : "오케스트레이터 세션 시작 전";
    $("start").textContent = full ? "그래도 시작" : "시작";
  }
}

function showConsole() {
  const key = activeKey();
  for (const b of document.querySelectorAll(".ctab")) b.classList.toggle("on", b.dataset.s === kind);
  if (key && !sessions[key]) sessions[key] = makeSession(key);  // 처음 볼 때 연결(탭 콘솔은 시작 버튼을 기다린다)
  for (const s of Object.values(sessions)) s.box.hidden = s.key !== key;
  showChrome();
  if (key) { sessions[key].resize(); sessions[key].term.focus(); }
}

for (const b of document.querySelectorAll(".ctab")) b.onclick = () => { kind = b.dataset.s; showConsole(); };
$("restart").onclick = $("restart2").onclick = () => sessions[activeKey()] && sessions[activeKey()].restart();
$("start").onclick = () => sessions[activeKey()] && sessions[activeKey()].start();
new ResizeObserver(() => sessions[activeKey()] && sessions[activeKey()].resize()).observe($("console"));

// 프로젝트 탭: 서버의 탭 목록을 5초마다 읽는다(진행·대기 개수, 콘솔 실행 여부)
let tabsData = null, adding = false, addPlace = "project", cands = [];  // P1-D10: ＋의 시작 폴더, 기본 📁
let addHost = null;  // P7-D1: ＋의 오케스트레이터 호스트. 처음에는 역할 배정의 호스트
const HOSTNAME = {claude: "Claude", codex: "Codex"};
// GUI 밖 터미널의 Claude 세션(SE-D1·D2): 목록과 가져오기. 값은 textContent로만 넣는다
let extData = {sessions: []}, extOpen = false, extMsg = {};
const ST = {idle: "쉬는 중", busy: "작업 중", shell: "명령 실행 중"};
async function loadSessions() {
  try { extData = await (await api("/api/sessions")).json(); } catch (e) { return; }
  if (!extData.sessions.length) extOpen = false;
  if (!adding) renderTabs();
  renderExt();
}
function renderExt() {
  const box = $("extlist");
  box.hidden = !extOpen;
  if (!extOpen) return;
  const rows = extData.sessions.map((s) => {
    const r = el("div", "row");
    const b = el("button", "btn", s.waiting ? "⏳ 쉬면 가져오기" : "GUI로 가져오기");
    b.disabled = s.waiting;
    b.title = "원래 터미널의 세션을 끝내고 같은 대화를 이 화면의 탭에서 이어 연다. 작업 중이면 쉬는 순간 자동으로 진행";
    b.onclick = async () => {
      b.disabled = true;
      const res = await (await api(`/api/sessions/${s.pid}/adopt`, {method: "POST"})).json();
      extMsg[s.pid] = res.state === "adopted" ? (res.verified ? "" : "⚠ 이어 연 세션을 확인하지 못함 — 탭 화면을 확인")
        : res.state === "waiting" ? `${res.reason} — 쉬면 자동으로 가져온다` : res.state === "gone" ? "세션이 이미 끝남" : "⚠ " + res.error;
      await loadTabs();
      if (res.state === "adopted") selectTab(res.tab);
      loadSessions();
    };
    const m = el("span", "m", [s.cwd, ST[s.status] || s.status, s.tasks.length ? "작업 " + s.tasks.join(", ") : "",
      s.workers.length ? "워커 " + s.workers.join(", ") : ""].filter(Boolean).join(" · "));
    r.append(el("span", "", `${s.mah ? "🧩 " : ""}PID ${s.pid} · ${s.project}`), m, b);
    if (extMsg[s.pid]) r.append(el("span", "msg" + (extMsg[s.pid].startsWith("⚠") ? " bad" : ""), extMsg[s.pid]));
    return r;
  });
  const sw = el("button", "btn" + (extData.auto ? " primary" : ""), extData.auto ? "🔁 mah 세션 자동 가져오기 켬" : "🔁 mah 세션 자동 가져오기 끔");
  sw.title = "하네스 폴더에서 돌거나 하네스 작업을 잡은 세션만, 쉬는 순간 자동으로 가져온다(다른 세션은 그대로)";
  sw.onclick = async () => {
    await api("/api/sessions/auto", {method: "POST", headers: {"content-type": "application/json"},
      body: JSON.stringify({enabled: !extData.auto})});
    loadSessions();
  };
  const top = el("div", "row");
  top.append(sw);
  rows.unshift(top);
  if (extData.error) rows.push(el("div", "msg bad", "⚠ " + extData.error));
  box.replaceChildren(...rows);
}
async function loadTabs() {
  try {
    const r = await api("/api/tabs");
    tabsData = await r.json();
  } catch (e) { return; }
  const ids = tabsData.tabs.map((t) => t.id);
  for (const key of Object.keys(sessions)) {
    if (key.startsWith("tab:") && !ids.includes(key.slice(4))) { sessions[key].dispose(); delete sessions[key]; }
  }
  if (!ids.includes(curTab)) selectTab(ids[0] || null);
  if (!adding) renderTabs();
  notifyWaits(tabsData.tabs);
  const a = $("auto");
  a.textContent = tabsData.autostart ? "⏱ 예약 시작 켬" : "⏱ 예약 시작 끔";
  a.classList.toggle("primary", !!tabsData.autostart);
  a.title = tabsData.autostart_error ? "⚠ " + tabsData.autostart_error : "대기열 작업을 빈 탭에 자동으로 시작";
}

function renderTabs() {
  const items = tabsData.tabs.map((t) => {
    const d = el("div", "ptab" + (t.id === curTab ? " on" : ""));
    const q = [t.progress ? `진행 ${t.progress}` : "", t.queue ? `대기 ${t.queue}` : ""].filter(Boolean).join(" · ");
    const x = el("button", "x", "✕");
    x.title = "탭 닫기(콘솔을 끈다)";
    x.onclick = (e) => { e.stopPropagation(); closeTab(t, x); };
    d.title = t.plain ? "🔌 가져온 외부 세션(하네스 규칙 없음): " + t.cwd : t.cwd ? "📁 프로젝트 폴더에서 시작: " + t.cwd : "🧭 하네스 폴더에서 시작";  // P1-D10
    d.append(el("span", "dot" + (t.running ? " live" : "")), el("span", "", (t.plain ? "🔌 " : t.cwd ? "📁 " : "🧭 ") + t.project),
             ...(t.host ? [el("span", "hostb", HOSTNAME[t.host] || t.host)] : []), el("span", "q", q), ...waitBadges(t), x);  // claude가 아닐 때만 표시
    d.onclick = () => selectTab(t.id);
    return d;
  });
  const add = el("div", "ptab add");
  if (adding) {
    const inp = el("input");
    inp.setAttribute("list", "projlist");
    inp.placeholder = "프로젝트 이름";
    const dl = el("datalist");
    dl.id = "projlist";
    for (const p of cands) { const o = el("option"); o.value = p; dl.append(o); }
    inp.onkeydown = async (e) => {
      if (e.key === "Escape") { adding = false; return renderTabs(); }
      if (e.key !== "Enter" || !inp.value.trim()) return;
      const r = await api("/api/tabs", {method: "POST", headers: {"content-type": "application/json"},
        body: JSON.stringify({project: inp.value.trim(), place: addPlace, host: addHost || tabsData.default_host})});
      adding = false;
      if (r.ok) { const id = (await r.json()).id; await loadTabs(); selectTab(id); } else renderTabs();
    };
    const place = el("button", "btn");
    const label = () => { place.textContent = addPlace === "project" ? "📁 프로젝트 폴더" : "🧭 하네스"; };
    label();
    place.title = "콘솔 시작 폴더 — 📁 프로젝트 저장소를 못 찾으면 🧭 하네스로 연다";
    place.onclick = () => { addPlace = addPlace === "project" ? "harness" : "project"; label(); inp.focus(); };  // 입력한 이름은 그대로
    const host = el("button", "btn");
    const hlabel = () => { host.textContent = "🤖 " + HOSTNAME[addHost || tabsData.default_host]; };
    hlabel();
    host.title = "오케스트레이터 호스트";
    host.onclick = () => { addHost = (addHost || tabsData.default_host) === "codex" ? "claude" : "codex"; hlabel(); inp.focus(); };
    add.append(inp, dl, place, host);
    setTimeout(() => inp.focus(), 0);
  } else {
    add.textContent = "＋ 프로젝트";
    add.onclick = async () => {  // P1-D12: 최근 작업 순 후보(실측용 _ 폴더·저장소 없는 것 제외)
      adding = true; renderTabs();
      try { cands = (await (await api("/api/tabs/candidates")).json()).projects; } catch (e) { cands = []; }
      const dl = $("projlist");  // 다시 그리지 않고 목록만 채운다(입력 중인 글자 유지)
      if (dl) dl.replaceChildren(...cands.map((p) => { const o = el("option"); o.value = p; return o; }));
    };
  }
  const parts = [...items, add];
  if (extData.sessions.length) {  // SE-D1: GUI 밖 세션이 있을 때만 보인다
    const ext = el("div", "ptab ext", `🔌 외부 세션 ${extData.sessions.length}`);
    ext.title = "GUI 밖 터미널에서 돌고 있는 Claude 세션 — 눌러서 목록";
    ext.onclick = () => { extOpen = !extOpen; renderExt(); };
    parts.push(ext);
  }
  $("ptabs").replaceChildren(...parts);
}

async function closeTab(t, x) {
  if (t.running && !x.classList.contains("confirm")) {   // 브라우저 대화상자 대신 두 번 누르기로 확인
    x.classList.add("confirm");
    x.textContent = "닫기?";
    return setTimeout(() => { x.classList.remove("confirm"); x.textContent = "✕"; }, 3000);
  }
  await api("/api/tabs/" + t.id, {method: "DELETE"});
  loadTabs();
}

function selectTab(id) {
  curTab = id;
  kind = "claude";
  boardTag = null;
  adding = false;  // ＋ 입력을 연 채 다른 탭을 누르면 adding이 남아 탭 표시가 멈췄다
  $("detail").hidden = true;
  if (tabsData) renderTabs();
  showConsole();
  loadBoard();
}

$("auto").onclick = async () => {
  if (!tabsData || tabsData.autostart === null) return;
  await api("/api/autostart", {method: "POST", headers: {"content-type": "application/json"},
    body: JSON.stringify({enabled: !tabsData.autostart})});
  loadTabs();
};

$("toharness").onclick = async () => {  // P1-D11
  const b = $("toharness");
  b.disabled = true;
  b.textContent = "🧩 멀티에이전트로 전환";
  try {
    const res = await (await api(`/api/tabs/${curTab}/harness`, {method: "POST"})).json();
    if (res.state !== "switched") b.textContent = "🧩 ⚠ " + (res.reason || res.error);
    await loadTabs();
    loadBoard();
  } finally { b.disabled = false; }
};

let histTab = null;  // P7-D4: 지난 세션 목록을 연 탭
$("hist").onclick = async () => {
  const box = $("histbox");
  if (!box.hidden) { box.hidden = true; histTab = null; return; }
  histTab = curTab;
  box.hidden = false;
  box.replaceChildren(el("div", "note", "불러오는 중…"));
  let r;
  try { r = await (await api(`/api/tabs/${curTab}/history`)).json(); } catch (e) { r = {sessions: [], error: String(e)}; }
  const t = tabsData.tabs.find((x) => x.id === curTab);
  const rows = (r.sessions || []).map((s) => {
    const row = el("div", "histrow");
    const go = el("button", "btn", "이어 가기");
    go.disabled = !!(t && t.running);
    go.title = go.disabled ? "콘솔이 돌고 있음 — 끝낸 뒤 이어 간다" : "이 대화를 이 탭에서 이어 간다";
    go.onclick = async () => {
      const res = await api(`/api/tabs/${curTab}/resume`, {method: "POST", headers: {"content-type": "application/json"},
        body: JSON.stringify({id: s.id})});
      if (!res.ok) return box.prepend(el("div", "msg bad", "⚠ " + ((await res.json()).error || res.status)));
      box.hidden = true; histTab = null;
      await loadTabs();
    };
    row.append(el("time", "", new Date(s.at * 1000).toLocaleString()), el("span", "", s.title), go);
    return row;
  });
  box.replaceChildren(el("div", "note", `${HOSTNAME[r.host] || ""} · 이 탭 폴더의 지난 대화(최근 10개, 실행 중인 Claude 세션 제외)`),
    ...(rows.length ? rows : [el("div", "note", r.error ? "⚠ " + r.error : "없음")]));
};

$("swhost").onclick = async () => {  // P7-D6
  const b = $("swhost");
  const t = tabsData.tabs.find((x) => x.id === curTab);
  if (!t) return;
  b.disabled = true;
  try {
    const res = await (await api(`/api/tabs/${curTab}/host`, {method: "POST", headers: {"content-type": "application/json"},
      body: JSON.stringify({host: t.host === "codex" ? "claude" : "codex"})})).json();
    if (res.state !== "switched") b.textContent = "🔁 ⚠ " + (res.reason || res.error);
    await loadTabs();
    loadBoard();
  } finally { b.disabled = false; }
};

// 작업 보드: 현재 프로젝트만, ETag로 바뀌었을 때만 다시 그린다
const COLS = [["queue", "⏳ 대기열"], ["progress", "⚙️ 진행"], ["review", "🔍 검증"], ["done", "✅ 완료"]];
const OWN = {alive: "세션 살아 있음", dead: "소유 세션 죽음", none: "소유 세션 없음", unknown: "생존 확인 실패"};
let boardTag = null;
async function loadBoard() {
  const t = tabsData && tabsData.tabs.find((x) => x.id === curTab);
  $("scope").textContent = t ? t.project + " · " + (t.plain ? "🔌 " + t.cwd + " (하네스 없음)" : t.cwd ? "📁 " + t.cwd : "🧭 하네스") : "—";
  $("toharness").hidden = !(t && t.plain);
  $("hist").hidden = !t;
  $("swhost").hidden = !(t && !t.plain);
  if (t && !t.plain) $("swhost").textContent = "🔁 " + (t.host === "codex" ? "Claude" : "Codex") + "로 전환";
  if (histTab !== curTab) { histTab = null; $("histbox").hidden = true; }
  if (!t) return $("kanban").replaceChildren();
  let r;
  try {
    r = await api("/api/board?project=" + encodeURIComponent(t.project), {headers: boardTag ? {"if-none-match": boardTag} : {}});
  } catch (e) { return; }
  if (r.status === 304 || !r.ok) return;
  boardTag = r.headers.get("etag");
  const b = await r.json();
  $("warnings").replaceChildren(...b.warnings.map((w) => el("p", "warn", "⚠ " + w)));
  $("kanban").replaceChildren(...COLS.map(([k, title]) => {
    const col = el("div", "col");
    col.append(el("h4", "", `${title} ${b.columns[k].length}`), ...b.columns[k].map(cardEl));
    return col;
  }));
  $("bstamp").textContent = "🔄 " + new Date().toLocaleTimeString("ko-KR", {hour: "2-digit", minute: "2-digit", second: "2-digit"});
}

function ago(min) {
  if (min === null || min === undefined) return "—";
  if (min >= 1440) return `${Math.floor(min / 1440)}d ${Math.floor(min % 1440 / 60)}h`;
  return min >= 60 ? `${Math.floor(min / 60)}h${String(min % 60).padStart(2, "0")}m` : `${min}m`;
}

function cardEl(c) {
  const d = el("div", "task");
  d.append(el("b", "", (c.warn ? "⚠ " : "") + c.name));
  const own = el("span", "own " + c.owner);
  own.title = OWN[c.owner];
  const meta = el("div", "meta");
  meta.append(own, el("span", "badge", c.status), el("span", "", c.priority), el("span", "", "⏱ " + ago(c.elapsed_min)));
  d.append(meta);
  for (const a of c.agents) {
    const r = el("div", "agent");
    r.append(el("span", "dot " + a.state), el("b", "", a.role));
    if (a.stalled_min !== null && a.stalled_min !== undefined) r.append(el("span", "stall", `⏸ ${a.stalled_min}분째 멈춤`));
    r.append(el("span", "last", a.last || ((a.state === "result" ? "결과 있음" : "실행 중 또는 대기") + (a.tag ? " · " + a.tag : ""))));
    d.append(r);
  }
  if (c.last) d.append(el("div", "last", c.last));
  d.onclick = () => openStream(c.name);
  return d;
}

// 에이전트 스트림(P4-D2·D3·D7): 열려 있는 동안만 2초마다 새 줄을 받아 붙인다
const ICON = {msg: "💬 ", done: "✅ ", info: "ℹ ", error: "⚠ ", hide: "· ", raw: "? "};
let S = null;
function openStream(name) {
  closeStream();
  S = {name, files: {}, role: "", timer: null};
  $("stitle").textContent = name;
  $("sbody").replaceChildren();
  $("sroles").replaceChildren();
  $("vboard").classList.add("streaming");
  $("stream").hidden = false;
  pollStream();
}
function closeStream() {
  if (S) clearTimeout(S.timer);
  S = null;
  $("stream").hidden = true;
  $("vboard").classList.remove("streaming");
}
$("sclose").onclick = closeStream;
$("sdetail").onclick = () => { const n = S && S.name; closeStream(); if (n) showDetail(n); };
$("shidden").onchange = () => $("sbody").classList.toggle("showhidden", $("shidden").checked);

function startTime(fname) {  // 시도 id 앞의 UTC 시각(YYYYMMDDTHHMMSSZ) → 현지 시각
  const m = /^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z/.exec(fname);
  return m ? new Date(Date.UTC(+m[1], m[2] - 1, +m[3], +m[4], +m[5], +m[6])).toLocaleString("ko-KR") : fname;
}
function roleTabs() {
  const roles = [...new Set(Object.values(S.files).map((f) => f.role))];
  $("sroles").replaceChildren(...["", ...roles].map((r) => {
    const b = el("button", "btn" + (S.role === r ? " on" : ""), r || "전체");
    b.onclick = () => { S.role = r; roleTabs(); };
    return b;
  }));
  for (const sec of $("sbody").children) sec.hidden = !!S.role && sec.dataset.role !== S.role;
}
async function pollStream() {
  const cur = S;
  const since = Object.fromEntries(Object.entries(cur.files).map(([n, f]) => [n, f.offset]));
  let more = false;
  try {
    const r = await api(`/api/stream/${encodeURIComponent(cur.name)}?since=${encodeURIComponent(JSON.stringify(since))}`);
    if (cur !== S) return;
    if (r.ok) {
      const body = $("sbody"), atEnd = body.scrollHeight - body.scrollTop - body.clientHeight < 40;
      let added = false;
      for (const f of (await r.json()).files) {
        let st = cur.files[f.name];
        if (!st) {
          st = cur.files[f.name] = {role: f.role, offset: 0, sec: el("div"), delta: null};
          st.sec.dataset.role = f.role;
          st.sec.append(el("div", "fh", `── ${f.role} · ${startTime(f.name)}`));
          body.append(st.sec);
          added = true;
        }
        st.offset = f.offset;
        if (f.offset < f.size) more = true;   // 256KB씩 — 남은 것은 바로 이어 받는다
        for (const e of f.entries) appendEntry(st, e);
      }
      if (added) roleTabs();
      if (atEnd) body.scrollTop = body.scrollHeight;   // 위로 올려 읽는 중이면 따라가지 않는다
    }
  } finally {
    if (cur === S) cur.timer = setTimeout(pollStream, more ? 50 : 2000);
  }
}
function appendEntry(st, e) {
  if (e.k === "delta") {  // 조각(agy·local)은 한 줄로 이어 붙인다
    if (!st.delta) { st.delta = el("div", "k-delta", "✍ "); st.sec.append(st.delta); }
    st.delta.textContent += e.s;
    return;
  }
  if (e.k === "hide" && st.delta) return st.sec.append(row(e));  // 숨은 줄은 조각 이어 붙이기를 끊지 않는다
  st.delta = null;
  st.sec.append(row(e));
}
function row(e) {
  const d = el("details", "k-" + e.k), s = el("summary", "", (ICON[e.k] || "") + (e.s || e.r.slice(0, 160)));
  d.append(s, el("pre", "", e.r));
  return d;
}

async function showDetail(name) {
  const r = await api("/api/task/" + encodeURIComponent(name));
  if (!r.ok) return;
  const t = await r.json();
  $("dname").textContent = name;
  $("dtask").textContent = t.task;
  $("dlog").textContent = t.log.split("\n").slice(-41).join("\n");
  $("detail").hidden = false;
}
$("dclose").onclick = () => { $("detail").hidden = true; };

// 콘솔 숨기기·보이기: 세션은 서버에서 계속 돈다
function setConsoleVisible(show) {
  if (!show) document.body.classList.remove("noleft");  // 콘솔을 숨기면 왼쪽 창은 보인다
  document.body.classList.toggle("noconsole", !show);
  try { localStorage.setItem("mah.console.hidden", show ? "" : "1"); } catch (e) {}
  if (show) setTimeout(() => { const s = sessions[activeKey()]; if (s) { s.resize(); s.term.focus(); } }, 0);
}
$("ctoggle").onclick = () => setConsoleVisible(document.body.classList.contains("noconsole"));
// 왼쪽 창 접기: 콘솔을 넓게 쓴다. 둘 다 숨기지는 않는다. 접힌 채 왼쪽 메뉴를 누르면 다시 펼친다
function setLeftVisible(show) {
  if (!show && document.body.classList.contains("noconsole")) setConsoleVisible(true);
  document.body.classList.toggle("noleft", !show);
  try { localStorage.setItem("mah.left.hidden", show ? "" : "1"); } catch (e) {}
  setTimeout(() => { const s = sessions[activeKey()]; if (s) s.resize(); }, 0);
}
$("ltoggle").onclick = () => setLeftVisible(document.body.classList.contains("noleft"));
document.querySelectorAll("nav [data-view]").forEach((b) => b.addEventListener("click", () => setLeftVisible(true)));
$("hide").onclick = () => setConsoleVisible(false);

// 경계선 끌기, 테마
const split = $("split"), con = $("console");
split.onmousedown = () => {
  document.onmousemove = (e) => { con.style.width = (innerWidth - e.clientX) + "px"; };
  document.onmouseup = () => { document.onmousemove = null; };
};
$("theme").onclick = () => {
  const r = document.documentElement, dark = matchMedia("(prefers-color-scheme: dark)").matches;
  const cur = r.dataset.theme || (dark ? "dark" : "light");
  r.dataset.theme = cur === "dark" ? "light" : "dark";
};

let hidden = false;
try { hidden = localStorage.getItem("mah.console.hidden") === "1"; } catch (e) {}
setConsoleVisible(!hidden);
try { if (localStorage.getItem("mah.left.hidden") === "1" && !hidden) setLeftVisible(false); } catch (e) {}
loadUsage();
setInterval(loadUsage, 30000);
$("unow").onclick = async () => {  // 사람이 누른 즉시 수집(force) — 끝나면 막대를 다시 그린다
  const b = $("unow");
  b.disabled = true; b.textContent = "⏳ 갱신 중";
  try {
    const r = await api("/api/usage/refresh", {method: "POST"});
    if (!r.ok) $("updated").textContent = "⚠ " + ((await r.json()).error || r.status);
    else await loadUsage();
  } finally { b.disabled = false; b.textContent = "🔄 지금 갱신"; }
};
loadTabs();
loadSessions();
setInterval(() => { loadTabs(); loadBoard(); loadSessions(); loadFeed(); if (!$("vroles").hidden) loadLocal(); }, 5000);

// 검토 대기함·자동 처리 내역(P3-D1~D7). 피드 문자열은 textContent로만 넣는다(FD-D9)
let feedTag = null, feedMsg = {};
const hhmm = (at) => { const d = new Date(at); return isNaN(d) ? "" : d.toLocaleTimeString("ko-KR", {hour: "2-digit", minute: "2-digit"}); };
async function loadFeed() {
  let r;
  try { r = await api("/api/feed", {headers: feedTag ? {"if-none-match": feedTag} : {}}); } catch (e) { return; }
  if (r.status === 304 || !r.ok) return;
  feedTag = r.headers.get("etag");
  const f = await r.json();
  inboxItems = f.inbox;
  renderInbox(f.inbox);
  $("history").replaceChildren(...(f.history.length ? f.history.map(historyEl) : [el("p", "note", "자동 처리 기록 없음")]));
  notify(f.inbox);
}
function renderInbox(items) {
  $("ncount").hidden = !items.length;
  $("ncount").textContent = items.length;
  $("icount").textContent = items.length ? `사람만 할 수 있는 일 ${items.length}건` : "없음";
  $("inbox").replaceChildren(...items.map((i) => {
    const c = el("div", "icard");
    const h = el("h4", "");
    h.append(el("span", "badge", i.project || "-"), " ", el("b", "", i.action || ""), " ", el("span", "note", `${i.task || ""} · ${i.role || ""} · ${hhmm(i.at)}`));
    const acts = el("div", "pact");
    (i.buttons || []).forEach((b, n) => { const x = el("button", "btn" + (n ? "" : " primary"), b); x.onclick = () => act(i, n); acts.append(x); });
    const m = feedMsg[i.id];
    if (m) acts.append(" ", el("span", m.cls, m.text), ...(m.open ? [" ", openTabBtn(i)] : []));
    c.append(h, el("p", "", i.summary || ""), acts);
    return c;
  }));
}
function historyEl(i) {
  const row = el("div", "hrow");
  row.append(el("time", "", hhmm(i.at)), el("span", "badge", i.project || "-"),
    el("span", "what", `${i.action || ""} — ${i.summary || ""}`), el("span", "note", "규칙: " + (i.rule || "-")));
  if (i.action === "land" || i.action === "land-retry") {
    const ref = i.ref || {}, ev = ref.evidence || {};
    row.append(el("div", "land", `커밋 ${ref.commit || "?"} · 비밀 스캔 ${ev.secret_scan || "?"} · ${i.verification || "log에 [VERIFICATION] 없음"}`));
  }
  if (i.undo) {
    const x = el("button", "btn", "되돌리기");
    x.title = i.undo;
    x.onclick = () => act(i, "undo", row);
    row.append(x);
  }
  return row;
}
function openTabBtn(i) {
  const x = el("button", "btn", "탭 열기");
  x.onclick = async () => {
    await api("/api/tabs", {method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify({project: i.project})});
    delete feedMsg[i.id]; feedTag = null; await loadTabs(); loadFeed();
  };
  return x;
}
async function act(i, button, row) {
  const r = await api(`/api/feed/${encodeURIComponent(i.id)}/act`, {method: "POST", headers: {"content-type": "application/json"},
    body: JSON.stringify({button})});
  const d = await r.json().catch(() => ({}));
  const m = r.ok ? {text: "콘솔에 입력됨 — 확인하고 Enter", cls: "ok"} : {text: d.error || "실패", cls: "warn", open: r.status === 409 && !d.tab};
  if (row) { row.append(" ", el("span", m.cls, m.text)); } else { feedMsg[i.id] = m; feedTag = null; loadFeed(); }
  if (d.tab) { selectTab(d.tab); setConsoleVisible(true); }
}
// P8-D3: 탭 배지 — ① 그 프로젝트의 검토 대기함 항목 ② CLI가 사람을 기다림(승인·입력) ③ 한도 대기
const WAIT = {approval: ["🔔 승인 대기", "CLI가 권한 승인을 기다린다"], input: ["💬 입력 대기", "턴이 끝나 다음 지시를 기다린다"],
              limit: ["⏳ 한도", "사용 한도로 멈춤 — 리셋 뒤 ⏱가 켜져 있으면 한 번 이어 간다"]};
let inboxItems = [];
function waitBadges(t) {
  const n = inboxItems.filter((i) => i.project === t.project).length;
  const out = n ? [el("span", "waitb inbox", "📥 " + n)] : [];
  if (WAIT[t.wait]) { const b = el("span", "waitb " + t.wait, WAIT[t.wait][0]); b.title = WAIT[t.wait][1]; out.push(b); }
  return out;
}
// P8-D4: ② 승인·입력 대기가 30초 넘게 이어지거나 ③ 한도가 생기면 한 번 알린다(같은 상태가 이어지는 동안은 다시 안 함)
const waitSince = {};
function notifyWaits(list) {
  const now = Date.now();
  for (const t of list) {
    const w = waitSince[t.id];
    if (!t.wait) { delete waitSince[t.id]; continue; }
    if (!w || w.state !== t.wait) { waitSince[t.id] = {state: t.wait, at: now, sent: false}; continue; }
    if (!w.sent && (t.wait === "limit" || now - w.at >= 30000) && window.Notification && Notification.permission === "granted") {
      w.sent = true;
      new Notification(`${WAIT[t.wait][0]} · ${t.project}`, {body: WAIT[t.wait][1], tag: "wait-" + t.id});
    }
  }
}
// P8-D4: 알림 권한은 첫 클릭 때 묻는다(브라우저는 사용자 동작 없이 묻지 못하게 한다)
document.addEventListener("click", () => { if (window.Notification && Notification.permission === "default") Notification.requestPermission(); }, {once: true});
// 알림(P3-D6): 처음 보는 human id에만 한 번. 처음 실행 때는 지금 있는 항목을 본 것으로만 기록한다
function notify(items) {
  let seen = null;
  try { seen = JSON.parse(localStorage.getItem("mah.seen") || "null"); } catch (e) {}
  const ids = items.map((i) => i.id);
  if (seen && window.Notification && Notification.permission === "granted") {
    for (const i of items) if (!seen.includes(i.id)) new Notification(`📥 ${i.project || "-"} · ${i.action || ""}`, {body: i.summary || "", tag: i.id});
  }
  try { localStorage.setItem("mah.seen", JSON.stringify(ids)); } catch (e) {}
}
loadFeed();

// 왼쪽 화면 전환(보드 ↔ 파라미터). 탭은 보드만 바꾸고, 파라미터는 전역이다
document.querySelectorAll("nav [data-view]").forEach((b) => b.onclick = () => {
  document.querySelectorAll("nav [data-view]").forEach((x) => x.classList.toggle("on", x === b));
  for (const v of ["vinbox", "vfeed", "vboard", "vparams", "vroles", "vgit"]) $(v).hidden = v !== b.dataset.view;
  if (b.dataset.view === "vinbox" || b.dataset.view === "vfeed") { feedTag = null; loadFeed(); }
  if (b.dataset.view === "vfeed") loadRules();
  if (b.dataset.view === "vparams") loadParams();
  if (b.dataset.view === "vroles") { loadAssign(); loadLocal(); }
});

// 로컬 LLM 서버 관리(P5): 예산 막대와 모델별 ▶·■. 판정은 서버(하네스 local_http 기준)가 한다
const lport = {};
async function loadLocal() {
  const r = await api("/api/local");
  if (!r.ok) { $("lmodels").replaceChildren(el("p", "note", "로컬 LLM 관리 꺼짐")); return; }
  const L = await r.json(), total = L.ram.total_gb || 1;
  const size = Object.fromEntries(L.models.map((m) => [m.name, m.size_gb]));
  const starting = L.servers.some((s) => s.owner === "mah" && s.state === "starting");  // 잠금을 쥔 게 우리 시작이면
  const segs = L.servers.map((s) => {
    const d = el("div", "", `${s.model} :${s.port}`);
    d.style.width = ((size[s.model] || 0) / total * 100) + "%";
    d.style.background = s.owner === "mah" ? "var(--local)" : "#a78bfa";
    d.title = `${s.model} :${s.port} · ${({mah: "여기서 띄움", harness: "하네스가 띄움", external: "외부"})[s.owner]}`;
    return d;
  });
  const other = Math.max(0, total - L.ram.avail_gb - L.servers.reduce((a, s) => a + (size[s.model] || 0), 0));
  const o = el("div", "", "기타 사용");
  o.style.width = (other / total * 100) + "%";
  o.style.background = "var(--muted)";
  $("lmem").replaceChildren(...segs, o, el("div", "free", `여유 ${L.ram.avail_gb} · 예산 ${L.budget_gb} / 전체 ${L.ram.total_gb}GiB`));
  $("lmodels").replaceChildren(...L.models.map((m) => {
    const row = el("div", "lrow");
    row.append(el("b", "", m.name), el("span", "badge", m.size_gb + "GiB"));
    if (m.harness) row.append(el("span", "badge", "하네스 모델"));
    for (const s of L.servers.filter((s) => s.model === m.name)) {
      const tag = `:${s.port}` + (s.port === L.harness_port ? " (하네스가 씀)" : "");
      if (s.owner !== "mah") row.append(el("span", "why", `구동 중 ${tag} · ${s.owner === "harness" ? "하네스가 띄움" : "외부"}`));
      else if (s.state === "starting") row.append(el("span", "why", `⏳ 시작 중 ${tag}`));
      else { const b = el("button", "btn", `■ 중지 ${tag}`); b.onclick = () => localAct("stop", {port: s.port}); row.append(b); }
    }
    const port = Object.assign(el("input", "btn"), {type: "number", value: lport[m.name] ?? m.port, min: 1024, max: 65535});
    port.oninput = () => { lport[m.name] = port.value; };  // 5초 다시 그리기에 입력값을 잃지 않게
    const go = el("button", "btn", "▶ 시작");
    go.disabled = !m.fits || L.busy;
    go.onclick = () => localAct("start", {model: m.name, port: Number(port.value)});
    row.append(port, go);
    if (!m.fits) row.append(el("span", "why", `예산 부족(필요 ${m.need_gb}GiB)`));
    else if (L.busy) row.append(el("span", "why", starting ? "다른 서버 시작 중 — 끝나면 가능" : "하네스 호출 중 — 끝나면 가능"));
    if (L.errors[m.name]) row.append(el("span", "err", L.errors[m.name]));
    return row;
  }));
}
async function localAct(act, body) {
  const r = await api("/api/local/" + act, {method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify(body)});
  $("lmsg").textContent = r.ok ? "" : "⚠ " + ((await r.json()).error || r.status);
  loadLocal();
}

// 파라미터: 폼 값(form)과 저장된 값(p.items[].value)의 차이를 diff로 보여 주고, 저장은 하네스 판정에 맡긴다
let p = null, form = {};
function pmsg(text, cls) { const m = $("pmsg"); m.textContent = text; m.className = cls || ""; }
async function loadParams() {
  const r = await api("/api/params");
  const d = await r.json();
  if (!r.ok) return pmsg("⚠ " + (d.error || r.status), "bad");
  p = d;
  form = Object.fromEntries(p.items.map((i) => [i.key, i.value]));
  $("presets").replaceChildren(...Object.keys(p.presets).map((name) => {
    const b = el("button", "btn", name);
    b.onclick = () => { Object.assign(form, p.presets[name]); renderParams(); };
    return b;
  }));
  renderParams();
}
function renderParams() {
  $("prows").replaceChildren(...p.items.map((i) => {
    const row = el("div", "prow" + (form[i.key] !== i.value ? " changed" : ""));
    const range = Object.assign(el("input"), {type: "range", min: i.min, max: i.max, value: form[i.key]});
    const num = Object.assign(el("input"), {type: "number", min: i.min, max: i.max, value: form[i.key]});
    const set = (v) => { form[i.key] = v; renderParams(); };
    range.onchange = () => set(Number(range.value));
    range.oninput = () => { num.value = range.value; };
    num.onchange = () => set(Number(num.value));
    const reset = el("button", "btn", "기본값");
    reset.disabled = form[i.key] === i.base;
    reset.onclick = () => set(i.base);
    row.append(el("label", "", `${i.name} (${i.unit})`), range, num, reset);
    row.title = `${i.key} · ${i.min}~${i.max} · 기본 ${i.base}`;
    return row;
  }));
  const changed = p.items.filter((i) => form[i.key] !== i.value);
  $("psave").disabled = !changed.length;
  if (!changed.length) return $("pdiff").replaceChildren(el("p", "note", "바뀐 것 없음"));
  const t = el("table");
  t.append(...[["항목", "지금", "바꿀 값", "기본값"], ...changed.map((i) => [i.name, i.value, form[i.key], i.base])]
    .map((cells, n) => { const tr = el("tr"); tr.append(...cells.map((c) => el(n ? "td" : "th", "", String(c)))); return tr; }));
  $("pdiff").replaceChildren(t);
}
$("psave").onclick = async () => {
  const values = Object.fromEntries(p.items.filter((i) => form[i.key] !== i.value).map((i) => [i.key, form[i.key]]));
  $("psave").disabled = true;
  pmsg("하네스 검증 중…");
  const r = await api("/api/params", {method: "POST", headers: {"content-type": "application/json"},
    body: JSON.stringify({values, base_hash: p.hash})});
  const d = await r.json();
  if (!r.ok) { renderParams(); return pmsg("⚠ " + (d.error || r.status), "bad"); }
  p = d;
  form = Object.fromEntries(p.items.map((i) => [i.key, i.value]));
  renderParams();
  pmsg("✅ 저장됨 " + new Date().toLocaleTimeString("ko-KR"), "ok");
  loadTabs();
};
$("preload").onclick = () => { pmsg(""); loadParams(); };


// 역할 배정(P2b): 팔레트에서 카드를 슬롯에 끌어 놓고, diff를 본 뒤 저장한다. 판정은 하네스 검사기(P2B-D2)
const SLOT_ICON = {strategist: "🧠", engineer: "🛠️", reviewer: "🔍", "computer-use": "🖱️", multimodal: "🖼️"};
const EFF = {low: "L", medium: "M", high: "H", xhigh: "XH", max: "MAX", ultra: "U"};
let A = null, aform = null, vf = null, dragId = null;
const model = (id) => A.models.find((m) => m.id === id);
const workerOf = (slot, vendor) => (A.worker.find((w) => w.slot === slot && w.vendor === vendor) || {}).worker;
function amsg(text, cls) { const m = $("amsg"); m.textContent = text; m.className = cls || ""; }
function defaultEffort(m) {
  if (!m.levels.length) return null;
  return m.levels.includes(m.default_level) ? m.default_level : m.levels[Math.min(1, m.levels.length - 1)];
}
async function loadAssign() {
  const r = await api("/api/assign");
  const d = await r.json();
  if (!r.ok) return amsg("⚠ " + (d.error || r.status), "bad");
  A = d;
  aform = {orchestrator: A.orchestrator, slots: JSON.parse(JSON.stringify(A.slots))};
  if (!vf) vf = (A.models.find((m) => m.assignable) || A.models[0] || {}).vendor;
  if (A.error) amsg("⚠ " + A.error, "bad");
  renderAssign();
}
const shortVer = (id) => id.replace(/^claude-[a-z]+-/, "").replace(/-/g, ".");  // claude-opus-5-5 → 5.5
const cap = (s) => s[0].toUpperCase() + s.slice(1);
function orchLabel(m) {  // 별칭 opus → "Latest Opus (5.5)", 버전 고정 claude-opus-5-5 → "Opus 5.5 (버전 고정)"
  if (m.resolves_to) return `Latest ${cap(m.id)} (${shortVer(m.resolves_to)})`;
  const f = /^claude-([a-z]+)-/.exec(m.id);
  return f ? `${cap(f[1])} ${shortVer(m.id)} (버전 고정)` : m.id;
}
function card(m, inSlot) {
  const c = el("div", "model" + (m.assignable && !m.gone ? "" : " off") + (m.gone ? " gone" : ""));
  const dot = el("span", "vdot");
  dot.style.background = `var(--${m.vendor})`;
  c.append(dot, el("span", "", inSlot ? `${workerOf(inSlot, m.vendor)} · ${m.id}` : m.id));
  if (m.resolves_to) c.append(el("span", "badge", "→ " + shortVer(m.resolves_to)));  // 별칭이 가리키는 버전
  if (m.newer_seen) c.append(el("span", "badge newver", "⚠ 새 버전 " + shortVer(m.seen.id)));
  if (!inSlot) {
    if (m.new) c.append(el("span", "badge", "NEW"));
    if (m.gone) c.append(el("span", "badge", "중단"));
    if (m.size_gb) c.append(el("span", "badge", m.size_gb + "GB"));
  }
  c.title = (m.gone ? "목록에서 사라진 모델" : !m.assignable ? (m.via === "claude" ? m.name : "배정 대상 아님(다른 경로 전용이거나 로컬 백엔드 전)") : m.name) +
    (m.resolves_to ? "\n목록 기준 " + m.resolves_to + " · " + (m.seen ? "최근 실제 호출 " + m.seen.id + " (" + new Date(m.seen.at).toLocaleDateString("ko-KR") + ")" : "아직 호출 기록 없음") +
      (m.newer_seen ? "\n목록보다 새 버전이 실제로 쓰임 — 하네스 _shared/defaults/models.json 갱신 필요" : "") : "");
  if (m.assignable && !m.gone && !inSlot) {
    c.draggable = true;
    c.ondragstart = () => { dragId = m.id; };
  }
  return c;
}
function renderAssign() {
  // 오케스트레이터: Claude Code 별칭만(P2B-D6)
  const sel = $("orch");
  const opts = [["", "기본 모델"], ...A.models.filter((m) => (m.via === "claude" || m.via === "codex") && !m.gone)  // P7-D5: 모델의 실행 경로가 곧 호스트
    .map((m) => [m.id, (m.via === "codex" ? "Codex · " : "") + orchLabel(m)])];
  sel.replaceChildren(...opts.map(([v, t]) => { const o = el("option", "", t); o.value = v; return o; }));
  sel.value = aform.orchestrator || "";
  sel.onchange = () => { aform.orchestrator = sel.value || null; renderAssign(); };
  // 벤더 필터 + 검색
  const vendors = [...new Set(A.models.map((m) => m.vendor))];
  const q = ($("msearch") && $("msearch").value) || "";
  const tabs = vendors.map((v) => {
    const b = el("button", "vt" + (v === vf ? " on" : ""));
    const dot = el("span", "vdot"); dot.style.cssText = `width:8px;height:8px;border-radius:50%;background:var(--${v})`;
    b.append(dot, el("span", "", v), el("span", "badge", String(A.models.filter((m) => m.vendor === v).length)));
    b.onclick = () => { vf = v; renderAssign(); };
    return b;
  });
  const search = Object.assign(el("input"), {id: "msearch", placeholder: "🔍 모델 검색", value: q});
  search.oninput = () => { renderAssign(); $("msearch").focus(); };
  $("vtabs").replaceChildren(...tabs, search);
  const shown = A.models.filter((m) => m.vendor === vf && m.id.toLowerCase().includes(q.toLowerCase()));
  const older = shown.filter((m) => m.older);
  const pal = shown.filter((m) => !m.older).map((m) => card(m));
  if (older.length) {
    const d = el("details", "older");
    d.append(el("summary", "", `이전 세대 ${older.length}개`), ...older.map((m) => card(m)));
    pal.push(d);
  }
  $("palette").replaceChildren(...pal);
  $("mstamp").textContent = A.collected_at ? "목록 수집 " + new Date(A.collected_at).toLocaleString("ko-KR") : "목록 없음";
  // 슬롯
  $("slots").replaceChildren(...A.slot_order.map((slot) => {
    const z = el("div", "slot");
    const ok = A.worker.filter((w) => w.slot === slot).map((w) => w.vendor).join("·");
    const head = el("div", "sh");
    head.append(el("span", "", `${SLOT_ICON[slot] || ""} ${slot}`), el("span", "note", ok));
    z.append(head);
    const e = aform.slots[slot], m = e && model(e.model);
    if (e) {
      const c = m ? card(m, slot) : el("div", "model gone", e.model);
      if (m && m.levels.length) {
        const eff = el("span", "eff");
        for (const lv of m.levels) {
          const b = el("b", lv === e.effort ? "on" : "", EFF[lv] || lv);
          b.title = lv;
          b.onclick = () => { e.effort = lv; renderAssign(); };
          eff.append(b);
        }
        c.append(eff);
      }
      const x = el("button", "btn", "✕");
      x.title = "배정 빼기";
      x.onclick = () => { delete aform.slots[slot]; renderAssign(); };
      c.append(x);
      z.append(c);
    } else z.append(el("span", "note", "여기에 카드를 놓는다"));
    z.ondragover = (ev) => { ev.preventDefault(); z.classList.add("over"); };
    z.ondragleave = () => z.classList.remove("over");
    z.ondrop = (ev) => {
      ev.preventDefault(); z.classList.remove("over");
      const d = dragId && model(dragId); dragId = null;
      if (!d) return;
      if (!workerOf(slot, d.vendor)) return amsg(`⚠ ${slot}에는 ${ok} 모델만 둘 수 있음`, "bad");
      aform.slots[slot] = {model: d.id, effort: defaultEffort(d)};
      amsg("");
      renderAssign();
    };
    return z;
  }));
  // diff
  const fmt = (e) => (e ? e.model + (e.effort ? ` (${e.effort})` : "") : "—");
  const rows = [];
  if ((aform.orchestrator || null) !== (A.orchestrator || null)) rows.push(["오케스트레이터", A.orchestrator || "기본", aform.orchestrator || "기본"]);
  for (const s of A.slot_order) if (fmt(aform.slots[s]) !== fmt(A.slots[s])) rows.push([s, fmt(A.slots[s]), fmt(aform.slots[s])]);
  $("asave").disabled = !rows.length;
  if (!rows.length) return $("adiff").replaceChildren(el("p", "note", "바뀐 것 없음"));
  const t = el("table");
  t.append(...[["항목", "지금", "바꿀 값"], ...rows].map((cells, n) => {
    const tr = el("tr"); tr.append(...cells.map((c) => el(n ? "td" : "th", "", String(c)))); return tr;
  }));
  $("adiff").replaceChildren(t);
}
$("asave").onclick = async () => {
  $("asave").disabled = true;
  amsg("하네스 검증 중…");
  const r = await api("/api/assign", {method: "POST", headers: {"content-type": "application/json"},
    body: JSON.stringify({orchestrator: aform.orchestrator, slots: aform.slots, base_hash: A.hash})});
  const d = await r.json();
  if (!r.ok) { renderAssign(); return amsg("⚠ " + (d.error || r.status), "bad"); }
  A = d;
  aform = {orchestrator: A.orchestrator, slots: JSON.parse(JSON.stringify(A.slots))};
  renderAssign();
  amsg("✅ 저장됨 " + new Date().toLocaleTimeString("ko-KR"), "ok");
};
$("areload").onclick = () => { amsg(""); loadAssign(); };
$("mrefresh").onclick = async () => {
  $("mrefresh").disabled = true;
  amsg("모델 목록 수집 중…");
  const r = await api("/api/models/refresh", {method: "POST"});
  const d = await r.json();
  $("mrefresh").disabled = false;
  if (!r.ok) return amsg("⚠ " + (d.error || r.status), "bad");
  A = {...d};
  renderAssign();
  amsg("✅ 목록 갱신", "ok");
};

// 규칙·권한(P3-D8): 기본은 읽기 전용, "편집"을 눌러야 입력란이 생긴다. 판정은 하네스(guard _extra 검증·approvals CLI)
let rs = null, rEdit = false, pEdit = false;
async function loadRules() {
  const r = await api("/api/rules").catch(() => null);
  if (!r || !r.ok) return;
  rs = await r.json();
  renderRules();
}
const chips = (list, cls) => { const d = el("div", "chips"); for (const x of list || []) d.append(el("code", cls || "", x)); return d; };
function listBox(title, g, key, msgId) {
  const box = el("div", "rbox");
  box.append(el("h4", "", title), chips(g.base));
  if (!(key === "sensitive_paths_extra" ? rEdit : pEdit)) { box.append(chips(g.extra, "extra")); return box; }
  const ta = el("textarea", "");
  ta.rows = 3; ta.value = (g.extra || []).join("\n"); ta.placeholder = "추가할 항목을 한 줄에 하나씩";
  const save = el("button", "btn primary", "저장");
  save.onclick = async () => {
    const r = await api("/api/rules/guard", {method: "POST", headers: {"content-type": "application/json"},
      body: JSON.stringify({key, values: ta.value.split("\n"), base_hash: rs.hash})});
    const d = await r.json().catch(() => ({}));
    if (r.ok) { rs = d; renderRules(); setMsg(msgId, "저장됨 — 다음 워커 호출부터", "ok"); } else setMsg(msgId, d.error || "실패", "warn");
  };
  box.append(ta, save);
  return box;
}
function setMsg(id, text, cls) { $(id).textContent = text; $(id).className = cls; }
function renderRules() {
  if (!rs) return;
  $("redit").textContent = rEdit ? "✏️ 편집 중 · 닫기" : "🔒 읽기 전용 · 편집";
  $("pedit").textContent = pEdit ? "✏️ 편집 중 · 닫기" : "🔒 읽기 전용 · 편집";
  const sr = rs.scope_risk || {};
  const hi = el("div", "rbox"); hi.append(el("h4", "", "🛡️ 고위험 경로 — 항상 되돌림·격리"), chips(sr.high));
  const lo = el("div", "rbox"); lo.append(el("h4", "", "🧯 완충 구역 — 범위 밖이어도 필요하면 유지"), chips(sr.low));
  $("rules").replaceChildren(hi, lo, listBox("🔐 민감 경로 — 워커 읽기·쓰기 차단 (기본 + 추가)", rs.guard.sensitive_paths, "sensitive_paths_extra", "rmsg"));
  const st = el("div", "rbox");
  st.append(el("h4", "", "✅ 상시 승인"), el("p", "note", `읽기 전용 워커 · 작업당 ${rs.readonly_per_task ?? "?"}회까지 (모델 배정은 🧩 화면)`));
  const ap = el("div", "rbox");
  ap.append(el("h4", "", "📦 저장소별 사전 승인 (외부 쓰기)"));
  if (rs.approvals_error) ap.append(el("p", "warn", rs.approvals_error));
  if (!rs.approvals.length) ap.append(el("p", "note", "없음 — 외부 쓰기는 작업마다 사람 승인"));
  for (const e of rs.approvals) {
    const row = el("div", "hrow");
    row.append(el("span", "what", e.repo), el("span", "badge", (e.roles || []).join(", ")), el("code", "", e.write_scope),
      el("span", "note", e.allowed_commands ? "명령: " + e.allowed_commands : "명령 없음"));
    if (pEdit) { const x = el("button", "btn", "철회"); x.onclick = () => approvalsOp({op: "remove", repo: e.repo, write_scope: e.write_scope}); row.append(x); }
    ap.append(row);
  }
  if (pEdit) {
    const f = el("div", "pact");
    const inp = (ph) => { const i = el("input", "btn"); i.placeholder = ph; return i; };
    const repo = inp("저장소 절대경로"), roles = inp("codex-main,claude-main"), scope = inp("src/**, tests/**"), cmds = inp("허용 명령(없으면 비움)");
    const add = el("button", "btn primary", "추가");
    add.onclick = () => approvalsOp({op: "add", repo: repo.value, roles: roles.value, write_scope: scope.value, allowed_commands: cmds.value});
    f.append(repo, roles, scope, cmds, add);
    ap.append(f, el("p", "note", "처음 쓰는 저장소는 첫 반영을 사람이 승인해야 적용된다. 고위험 범위는 하네스가 거부한다."));
  }
  $("perms").replaceChildren(listBox("⛔ 항상 차단 명령 (기본 + 추가)", rs.guard.blocked_commands, "blocked_commands_extra", "permmsg"), st, ap);
}
async function approvalsOp(body) {
  const r = await api("/api/rules/approvals", {method: "POST", headers: {"content-type": "application/json"}, body: JSON.stringify(body)});
  const d = await r.json().catch(() => ({}));
  if (r.ok && !d.error) { setMsg("permmsg", body.op === "add" ? "추가됨" : "철회됨", "ok"); loadRules(); } else setMsg("permmsg", d.error || "실패", "warn");
}
$("redit").onclick = () => { rEdit = !rEdit; renderRules(); };
$("pedit").onclick = () => { pEdit = !pEdit; renderRules(); };
