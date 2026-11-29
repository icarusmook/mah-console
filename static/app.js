// mah-console 화면 동작: 콘솔 세션(오케스트레이터·PowerShell) 탭과 WebSocket 중계, 콘솔 숨기기, 사용량 막대 30초 갱신, 경계선 끌기, 테마 전환.
const COLORS = {Claude: "var(--claude)", Codex: "var(--codex)", Gemini: "var(--gemini)"};
const $ = (id) => document.getElementById(id);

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
    const r = await fetch("/api/usage");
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
    g.append(bar, el("div", "greset", w.pct === null ? (v.note || "") : w.reset + " · " + w.remain));
    d.append(g);
  }
  return d;
}

// 콘솔 세션: 이름마다 xterm 하나와 WS 하나. 탭을 바꿔도 둘 다 연결을 유지해 화면 내용이 남는다.
const enc = new TextEncoder();
const sessions = {};
let active = "claude";

function makeSession(name) {
  const term = new Terminal({fontFamily: "Consolas, 'D2Coding', monospace", fontSize: 13, cursorBlink: true,
    theme: {background: "#0f1117", foreground: "#d1d5db"}});
  const fit = new FitAddon.FitAddon();
  term.loadAddon(fit);
  term.open($("term-" + name));
  const s = {name, term, fit, ws: null, state: "연결 중", exitCode: null};
  term.onData((d) => { if (s.ws && s.ws.readyState === 1) s.ws.send(enc.encode(d)); });
  s.resize = () => {
    if ($("term-" + name).hidden || document.body.classList.contains("noconsole")) return;
    fit.fit();
    if (s.ws && s.ws.readyState === 1) s.ws.send(JSON.stringify({type: "resize", cols: term.cols, rows: term.rows}));
  };
  s.connect = () => {
    const ws = new WebSocket("ws://" + location.host + "/ws/console/" + name);
    s.ws = ws;
    ws.binaryType = "arraybuffer";
    ws.onopen = () => { setState(s, "연결됨"); term.reset(); s.resize(); };
    ws.onmessage = (e) => {
      if (typeof e.data !== "string") return term.write(new Uint8Array(e.data));
      const m = JSON.parse(e.data);
      if (m.type === "exit") { s.exitCode = m.code; setState(s, "종료됨"); }
    };
    ws.onclose = (e) => {
      if (e.code === 4000) return setState(s, "다른 창에서 연결함");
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
  s.connect();
  return s;
}

function setState(s, text) {
  s.state = text;
  if (s.name === active) showChrome();
}

function showChrome() {
  const s = sessions[active];
  $("cstate").textContent = s.state;
  $("ended").hidden = s.exitCode === null;
  $("code").textContent = s.exitCode ?? "";
}

function switchTo(name) {
  active = name;
  for (const b of document.querySelectorAll(".ctab")) b.classList.toggle("on", b.dataset.s === name);
  for (const t of document.querySelectorAll(".term")) t.hidden = t.id !== "term-" + name;
  if (!sessions[name]) sessions[name] = makeSession(name);  // PowerShell은 처음 열 때 시작
  showChrome();
  sessions[name].resize();
  sessions[name].term.focus();
}

for (const b of document.querySelectorAll(".ctab")) b.onclick = () => switchTo(b.dataset.s);
$("restart").onclick = $("restart2").onclick = () => sessions[active].restart();
new ResizeObserver(() => sessions[active] && sessions[active].resize()).observe($("console"));

// 콘솔 숨기기·보이기: 세션은 서버에서 계속 돈다
function setConsoleVisible(show) {
  document.body.classList.toggle("noconsole", !show);
  try { localStorage.setItem("mah.console.hidden", show ? "" : "1"); } catch (e) {}
  if (show) setTimeout(() => { sessions[active].resize(); sessions[active].term.focus(); }, 0);
}
$("ctoggle").onclick = () => setConsoleVisible(document.body.classList.contains("noconsole"));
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

sessions.claude = makeSession("claude");
let hidden = false;
try { hidden = localStorage.getItem("mah.console.hidden") === "1"; } catch (e) {}
setConsoleVisible(!hidden);
loadUsage();
setInterval(loadUsage, 30000);
