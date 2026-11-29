// mah-console 화면 동작: 콘솔 WebSocket 중계(xterm), 사용량 막대 30초 갱신, 경계선 끌기, 테마 전환.
const COLORS = {Claude: "var(--claude)", Codex: "var(--codex)", Gemini: "var(--gemini)"};

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

// 사용량 막대 (값은 textContent로만 넣는다)
async function loadUsage() {
  const stamp = document.getElementById("updated");
  try {
    const r = await fetch("/api/usage");
    const data = await r.json();
    if (!r.ok) throw new Error(data.error || r.status);
    document.getElementById("usage").replaceChildren(...data.map(vendorEl));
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

// 콘솔
const term = new Terminal({fontFamily: "Consolas, 'D2Coding', monospace", fontSize: 13, cursorBlink: true,
  theme: {background: "#0f1117", foreground: "#d1d5db"}});
const fit = new FitAddon.FitAddon();
term.loadAddon(fit);
term.open(document.getElementById("term"));
let ws;

function setState(text) { document.getElementById("cstate").textContent = text; }

function sendResize() {
  fit.fit();
  if (ws && ws.readyState === 1) ws.send(JSON.stringify({type: "resize", cols: term.cols, rows: term.rows}));
}

function connect() {
  ws = new WebSocket("ws://" + location.host + "/ws/console");
  ws.binaryType = "arraybuffer";
  ws.onopen = () => { setState("연결됨"); term.reset(); sendResize(); };
  ws.onmessage = (e) => {
    if (typeof e.data !== "string") return term.write(new Uint8Array(e.data));
    const m = JSON.parse(e.data);
    if (m.type === "exit") {
      document.getElementById("code").textContent = m.code;
      document.getElementById("ended").hidden = false;
      setState("종료됨");
    }
  };
  ws.onclose = (e) => {
    if (e.code === 4000) return setState("다른 창에서 연결함");
    setState("연결 끊김 · 3초 뒤 재연결");
    setTimeout(connect, 3000);
  };
}

const enc = new TextEncoder();
term.onData((d) => { if (ws && ws.readyState === 1) ws.send(enc.encode(d)); });

function restart() {
  document.getElementById("ended").hidden = true;
  term.reset();
  ws.send(JSON.stringify({type: "restart"}));
  setState("연결됨");
  setTimeout(sendResize, 300);
}
document.getElementById("restart").onclick = restart;
document.getElementById("restart2").onclick = restart;
new ResizeObserver(() => sendResize()).observe(document.getElementById("term"));

// 경계선 끌기, 테마
const split = document.getElementById("split"), con = document.getElementById("console");
split.onmousedown = () => {
  document.onmousemove = (e) => { con.style.width = (innerWidth - e.clientX) + "px"; };
  document.onmouseup = () => { document.onmousemove = null; };
};
document.getElementById("theme").onclick = () => {
  const r = document.documentElement, dark = matchMedia("(prefers-color-scheme: dark)").matches;
  const cur = r.dataset.theme || (dark ? "dark" : "light");
  r.dataset.theme = cur === "dark" ? "light" : "dark";
};

connect();
loadUsage();
setInterval(loadUsage, 30000);
