/* LocalTC app page. Talks to the local server (ui/server.py): JSON calls under /api, live events on /api/events. */
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// A microphone or output list: each device once (its whole name), and the one chosen kept even when it isn't plugged in.
const deviceOptions = (list, cur, marks) => {
  const chosen = cur ? String(cur).toLowerCase() : "";
  const found = chosen && list.some((d) => d.name.toLowerCase().includes(chosen));
  return `<option value="" ${!cur ? "selected" : ""}>System default</option>` +
    (cur && !found ? `<option value="${esc(cur)}" selected>${esc(cur)}</option>` : "") +
    list.map((d) => `<option value="${esc(d.name)}" ${chosen && d.name.toLowerCase().includes(chosen) ? "selected" : ""}>${esc(d.label || d.name)}${marks && d.default ? " (default)" : ""}</option>`).join("");
};
const mhz = (f) => (f == null ? "---.---" : Number(f).toFixed(3));
const clock = (t) => {
  if (t == null) return "";
  const s = Math.max(0, Math.floor(t)), m = Math.floor(s / 60);
  return m >= 60 ? `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}` : `${String(m).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
};

const S = { state: {}, flight: {}, own: null, traffic: [], alerts: [], settings: null, models: null, devices: null, radioLines: 0 };

async function api(path, body) {
  const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(`/api/${path}`, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `${res.status}`);
  return data;
}

let toastTimer;
// Why an address can't be your own cloud service's ("" when it can): as localtc.llm.cloud.custom_url_problem says it.
function customUrlProblem(url) {
  let u;
  try { u = new URL(url); } catch { return "That's not an address: it starts with https://"; }
  if (!["http:", "https:"].includes(u.protocol) || !u.hostname) return "That's not an address: it starts with https://";
  const host = u.hostname.replace(/^\[|\]$/g, "").toLowerCase();
  const local = host === "localhost" || /\.(local|lan|home\.arpa|localhost)$/.test(host) || !host.includes(".") && !host.includes(":")
    || /^(127\.|10\.|192\.168\.|169\.254\.|172\.(1[6-9]|2\d|3[01])\.)/.test(host) || host === "::1" || /^f[cd]/.test(host);
  if (u.protocol === "http:" && !local) return "Over the internet the address starts with https:// (http:// only on this PC or your network)";
  return "";
}

function toast(text, error = false, ms = null) {
  const el = $("#toast");
  el.textContent = text;
  el.className = "toast" + (error ? " error" : "");
  el.hidden = false;
  // In the top layer, shown after (so over) any dialog open: an error in the setup was hidden behind it.
  try { el.hidePopover?.(); el.showPopover?.(); } catch { /* no popovers here: a plain toast */ }
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; try { el.hidePopover?.(); } catch { /* already gone */ } }, ms ?? (error ? 6000 : 3000));
}
const fail = (e) => toast(e.message || String(e), true);

/* ---------- live events ---------- */

function connect() {
  const es = new EventSource("/api/events");
  const on = (kind, fn) => es.addEventListener(kind, (e) => fn(JSON.parse(e.data)));
  on("state", setState);
  on("traffic_control", (s) => { if (S.state) S.state.traffic_control = s; const el = $("#traffic-status"); if (el) el.innerHTML = trafficStatus(s); });
  on("radio_history", (lines) => { clearLog(); lines.forEach(addLine); });
  on("trail", (points) => MapView.setTrail(points));
  on("radio", addLine);
  on("radio_repeat", (r) => {  // the same warning again: counted on its line
    const row = [...document.querySelectorAll("#log .line.system")].reverse().find((x) => x.dataset.text === r.text);
    if (row) row.querySelector(".times").textContent = ` (${r.count})`;
  });
  on("own", setOwn);
  on("traffic", (t) => { S.traffic = t; MapView.traffic(t); });
  on("network_traffic", (t) => { S.networkTraffic = t; MapView.network(t); });
  on("flight", (f) => { setFlight(f); MapView.flightChanged(f); });
  on("cleared", clearFlight);
  on("ptt", (p) => $(p.cabin ? "#btn-cab" : p.intercom ? "#btn-ic" : "#btn-ptt").classList.toggle("down", p.down));
  on("thinking", thinking);
  on("online", (v) => { if (S.state) S.state.online = { ...(S.state.online || {}), ...v }; Online.render(); FreqTable.render(); });
  on("efb", (d) => Efb.update(d));  // efb.js: the checklist, Airport Ops, ATC's hold and conditions, the notes
  on("jobs", (jobs) => { S.state.jobs = jobs; Settings.jobs(jobs); Setup.jobs(jobs); });
  on("update", (u) => { S.state.update = u; Settings.update(u); UpdatePopup.update(u); });
  on("account", (a) => { S.account = a; Settings.account(); });
  on("sharing", (v) => { if (S.account) { S.account.sharing = v; Settings.liveShare(); } });
  on("dev", (d) => Dev.event(d));
  on("airport", ({ icao }) => {  // the flight fetched an airport's layout: on the map, with a plan or without one
    MapView.fetched.add(icao);
    MapView.airport(icao);
  });
  es.onerror = () => setStatus({ status: "error", detail: "LocalTC isn't answering" });
  es.onopen = () => setStatus(S.state);
}

const THEMES = [["radio", "Radio panel (dark)"], ["midnight", "Midnight blue"], ["oled", "Black (OLED)"],
  ["amber", "Amber avionics"], ["slate", "Slate"], ["daylight", "Daylight (light)"]];
function applyTheme(theme) {
  const t = THEMES.some(([v]) => v === theme) ? theme : "radio";
  if (t === "radio") delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = t;
  try { localStorage.setItem("theme", t); } catch { /* storage unavailable: the setting still applies */ }
}

function setState(st) {
  applyTheme(st.theme);
  S.state = st;
  document.documentElement.classList.toggle("mac", st.platform === "darwin");  // (what only MSFS has isn't shown: app.css)
  setStatus(st);
  if (typeof showSolo === "function") showSolo();  // (a popped-out view: drawn now, with the state in)
  if (st.flight && Object.keys(st.flight).length) setFlight(st.flight);
  $("#sw-copilot").classList.toggle("on", st.copilot && st.copilot !== "off");
  $("#sw-copilot").setAttribute("aria-checked", String(!!(st.copilot && st.copilot !== "off")));
  $("#sw-atc").setAttribute("aria-checked", String(!st.muted));
  const radioMode = st.copilot_mode === "assist" ? "reads back and changes frequencies" : "works the whole radio";
  $("#sw-copilot").title = st.copilot && st.copilot !== "off" ? `Copilot on: ${radioMode}` : `Copilot off: ${radioMode}`;
  $("#sw-atc").classList.toggle("on", !st.muted);
  document.querySelectorAll(".devbar").forEach((bar) => {
    bar.hidden = !st.dev_mode || (bar.classList.contains("mapdev") && st.map_mark === false);
  });
  Online.render();
  $("#btn-coffee").hidden = !!st.coffee_clicked;
  if (st.language && st.language !== I18n.lang) I18n.set(st.language);
  Flight.label();
  // The popups that open by themselves, each once a session (saved as seen when it's closed), one at a time and never
  // over a dialog that's open (Popups): a new install's setup holds the welcome and the language.
  if (st.setup) {
    if (!S.setupAsked) { S.setupAsked = true; Popups.want("setup"); }
  } else {
    if (st.language_asked === false && !S.languageAsked) { S.languageAsked = true; Popups.want("language"); }
    if (st.welcome && !S.welcomed) { S.welcomed = true; Popups.want("welcome"); }
    if (st.whats_new && !S.whatsNew) { S.whatsNew = true; Popups.want("whatsnew"); }
    if (st.account_prompt && !S.accountAsked) { S.accountAsked = true; Popups.want("account"); }
    if (st.model_move && !S.modelAsked) { S.modelAsked = true; Popups.want("model"); }
    if (st.voice_update && !S.voicesAsked) { S.voicesAsked = true; Popups.want("voices"); }
    UpdatePopup.update(st.update);
  }
  $("#btn-ptt").classList.toggle("off", !st.voice);
  $("#help-ptt").textContent = pttName(st.ptt);
  $("#btn-ptt").title = st.voice ? `Hold to talk (or ${pttName(st.ptt)})` : "Voice input is off (Settings > Push-to-talk)";
  $("#btn-ic").classList.toggle("off", !st.voice);
  $("#btn-ic").title = st.voice ? `Hold to talk to the copilot${st.ptt && st.ptt.intercom ? ` (or ${keyLabel(st.ptt.intercom)})` : ""}` : "Voice input is off (Settings > Push-to-talk)";
  $("#btn-cabin").hidden = $("#btn-cab").hidden = !st.cabin;  // (a button of their own: "cabin, ..." on the intercom wasn't to be found)
  $("#btn-cab").classList.toggle("off", !st.voice);
  $("#btn-cab").title = st.voice ? `Hold to talk to the cabin crew${st.ptt && st.ptt.cabin ? ` (or ${keyLabel(st.ptt.cabin)})` : ""}` : "Voice input is off (Settings > Push-to-talk)";
  if (!S.flight.callsign) planHeader(st.plan);
  MapView.plan(st.plan);
  MapView.syncRules();
  Settings.jobs(st.jobs || {});
}

function pttName(p) {
  if (!p) return "Right Ctrl";
  if (p.mode === "joystick") return joyLabel(p.joystick);
  if (p.mode === "enter") return "the headset button";
  return keyLabel(p.key);
}

function setStatus(st) {
  const el = $("#status"), text = $("#status-text"), btn = $("#btn-startstop");
  el.className = "status " + (st.status || "idle");
  const label = { idle: "Not flying", starting: "Starting ...", running: "Connected", stopping: "Stopping ...", error: "Error" }[st.status] || st.status;
  text.textContent = label;
  el.title = st.detail || label;
  const flying = st.status === "running" || st.status === "starting";
  btn.textContent = flying ? "Stop" : "Start";
  btn.classList.toggle("danger", flying);
  btn.disabled = st.status === "stopping";
  if (st.status === "error" && st.detail) toast(st.detail, true);
}

/* ---------- the radio log ---------- */

function clearLog() {
  $$("#log .line").forEach((l) => l.remove());
  S.radioLines = 0;
  S.alerts = [];
  $("#log-empty").hidden = false;
  updateAlerts();
}

// The controller working out an answer (the language model has the call): shown until the answer is on the air.
function thinking(t) {
  $("#log .line.thinking")?.remove();
  if (!t.busy) return;
  const log = $("#log");
  const stick = log.scrollHeight - log.scrollTop - log.clientHeight < 60;
  const row = document.createElement("div");
  row.className = "line atc thinking";
  row.innerHTML = `<span class="t"></span><div><span class="who">ATC</span><span class="st">${esc(t.station)} ${mhz(t.mhz)}</span>`
    + `<div class="body"><span class="dots" aria-label="thinking"><i></i><i></i><i></i></span></div></div>`;
  log.appendChild(row);
  $("#log-empty").hidden = true;
  if (stick) log.scrollTop = log.scrollHeight;
}

// The model's words turned away, the script's said instead (the same instruction): never on screen, the pilot found
// them a nuisance. They're in the flight's recording and its report.
const QUIET_ALERTS = new Set(["llm_rejected"]);

function addLine(l) {
  if (l.kind === "alert" && QUIET_ALERTS.has(l.code)) return;
  const log = $("#log");
  if (l.kind === "readback" && l.heard) {  // your last call, its frequency written as ATC took it ("Tower on 118.775")
    const yours = [...log.querySelectorAll(".line.pilot .body")].pop();
    if (yours) yours.textContent = l.heard;
  }
  if (l.kind === "atc") $("#log .line.thinking")?.remove();
  const stick = log.scrollHeight - log.scrollTop - log.clientHeight < 60;
  const row = document.createElement("div");
  row.className = `line ${l.kind}` + (l.level ? ` ${l.level}` : "") + (l.kind === "readback" && !l.ok ? " bad" : "");
  row.setAttribute("translate", "no");  // the radio's words: aviation English in every language
  let body;
  switch (l.kind) {
    case "atc":
      body = `<span class="who">ATC</span><span class="st">${esc(l.station)} ${mhz(l.mhz)}</span><div class="body">${esc(l.text)}</div>`; break;
    case "pilot":
      body = `<span class="who">YOU</span><span class="body">${esc(l.text)}</span>${l.unclear ? '<span class="unclear">(unclear)</span>' : ""}`; break;
    case "copilot":
      body = `<span class="who">COPILOT</span><span class="body">${esc(l.text)}</span>`; break;
    case "intercom":  // you, to the copilot
      body = `<span class="who">YOU</span><span class="ic">${l.to === "cabin" ? "interphone" : "intercom"}</span><span class="body">${esc(l.text)}</span>${l.unclear ? '<span class="unclear">(unclear)</span>' : ""}`; break;
    case "crew":  // the copilot, to you
      body = `<span class="who">COPILOT</span><span class="ic">intercom</span><span class="body">${esc(l.text)}</span>`; break;
    case "cabin":  // the cabin crew: an announcement, or to you on the interphone
      body = `<span class="who">${esc((l.who || "Cabin").toUpperCase())}</span><span class="ic">${l.channel === "pa" ? "PA" : "interphone"}</span><span class="body"${l.summary ? ` title="${esc(l.text)}"` : ""}>${esc(l.summary || l.text)}</span>`; break;
    case "ramp":  // the ground crew: on their frequency, or the headset
      body = `<span class="who">RAMP</span><span class="ic">${l.channel === "radio" ? "radio" : "interphone"}</span><span class="body">${esc(l.text)}</span>`; break;
    case "chatter":  // somebody else on the frequency
      if ((l.live || S.settings?.traffic?.enabled) && l.callsign) {
        // LocalTC's traffic (real flights): shown like a real transmission, by its callsign in its airline's colour.
        row.classList.add("live");
        const cs = `<span class="cs" style="color:${airlineColour(l.ident || l.callsign)}">${esc(l.callsign)}</span>`;
        body = l.atc ? `<span class="who">ATC</span><span class="st">${esc(l.station)} ${mhz(l.mhz)}</span> <span class="st">to</span> ${cs}<div class="body">${esc(l.text)}</div>`
          : `<span class="who">${cs}</span><span class="st">${mhz(l.mhz)}</span><div class="body">${esc(l.text)}</div>`;
        break;
      }
      body = `<span class="who">${l.atc ? "ATC" : "OTHER"}</span><span class="st">${esc(l.station)}</span><div class="body">${esc(l.text)}</div>`; break;
    case "atis":
      body = `<span class="who">ATIS</span><span class="st">${esc(l.station)}</span><div class="body">${esc(l.text)}</div>`; break;
    case "tuned":
      body = `<span class="body">COM${l.radio || 1} ${mhz(l.mhz)} &nbsp;${esc(l.text)}</span>`; break;
    case "note":
      body = `<span class="body">&#9873; ${esc(l.text)}</span>`; break;
    default:
      if (l.kind === "system") row.dataset.text = l.text;
      body = `<span class="body">${l.kind === "phase" ? "&mdash; " : ""}${esc(l.text)}<span class="times">${l.count > 1 ? ` (${l.count})` : ""}</span></span>`;
  }
  // A play button where the audio was kept: everyone who spoke (Settings → ATC voice → Play buttons).
  const play = l.audio ? `<button class="play" data-audio="${esc(l.audio)}" data-kind="${esc(l.kind)}" title="Play it again" aria-label="Play">&#9654;</button>` : "";
  row.innerHTML = `<span class="t">${clock(l.t)}</span><div>${play}${body}</div>`;
  log.appendChild(row);
  $("#log-empty").hidden = true;
  if (++S.radioLines > 500) log.querySelector(".line")?.remove();
  if (stick) log.scrollTop = log.scrollHeight;
  if (l.kind === "alert") { S.alerts.push(l); updateAlerts(); }
  // The model running out of time changes what ATC said: always shown, with where to give it longer.
  if (l.kind === "alert" && l.code === "llm_timeout") toast(`${l.text}. ATC waits longer for it as it learns how quick it is on this PC.`, true, 12000);
}

// Each airline in its own colour (its livery's, where known), each of its flights a shade of it.
const AIRLINE_HUES = {
  RYR: 215, BAW: 355, EZY: 28, DLH: 45, AFR: 225, KLM: 200, UAE: 0, QTR: 330, AAL: 210, DAL: 350, UAL: 230,
  SWA: 40, JBU: 220, ASA: 190, ACA: 0, WJA: 175, IBE: 5, VLG: 50, SAS: 220, FIN: 210, THY: 0, AUA: 0, SWR: 0,
  EIN: 140, WZZ: 300, NKS: 55, FFT: 130, VIR: 340, QFA: 0, ANA: 210, JAL: 0, CPA: 170, SIA: 40, ETD: 35,
};
function airlineColour(ident) {
  const id = String(ident || "").toUpperCase().replace(/\s+/g, "");
  const m = id.match(/^([A-Z]{3})(\d.*)$/);
  const prefix = m ? m[1] : id.slice(0, 3);
  let h = 0;
  for (const c of prefix) h = (h * 31 + c.charCodeAt(0)) % 360;
  const hue = AIRLINE_HUES[prefix] ?? h;
  let n = 0;
  for (const c of (m ? m[2] : id)) n = (n * 17 + c.charCodeAt(0)) % 997;
  const light = 50 + (n % 5) * 6;  // 50-74%: a shade per flight
  return `hsl(${hue} ${m ? 75 : 25}% ${light}%)`;
}

let playing = null;
$("#log").addEventListener("click", async (e) => {
  const btn = e.target.closest(".play");
  if (!btn) return;
  if (playing) {
    if (playing.audio) playing.audio.pause(); else api("clip/stop", {}).catch(() => {});
    clearTimeout(playing.timer);
    playing.btn.classList.remove("on");
  }
  if (playing && playing.btn === btn) { playing = null; return; }
  btn.classList.add("on");
  try {
    // On the radio's own speakers or headset (Settings → Voice), as it was heard: the browser's default
    // device was the speakers, with the radio in the headset.
    const { seconds } = await api("clip/play", { id: btn.dataset.audio, kind: btn.dataset.kind || "" });
    const timer = setTimeout(() => { btn.classList.remove("on"); if (playing && playing.btn === btn) playing = null; },
      (seconds + 0.3) * 1000);
    playing = { audio: null, btn, timer };
    return;
  } catch { /* not played there (an older app, no device): the browser plays it */ }
  try {
    const res = await fetch(`/api/clip?id=${encodeURIComponent(btn.dataset.audio)}`);
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || "Not kept");
    const audio = new Audio(URL.createObjectURL(await res.blob()));
    playing = { audio, btn };
    audio.onended = () => { btn.classList.remove("on"); if (playing && playing.audio === audio) playing = null; };
    await audio.play();
  } catch (err) {
    btn.classList.remove("on");
    btn.disabled = true;
    btn.title = err.message;
    playing = null;
  }
});

function updateAlerts() {
  const n = S.alerts.length, badge = $("#alert-count");
  badge.hidden = n === 0;
  badge.textContent = n;
  $("#alerts-list").innerHTML = n ? S.alerts.map((a) => `<div class="al"><span class="muted">${clock(a.t)}</span> ${esc(a.text)}</div>`).join("")
    : '<p class="muted">None this flight.</p>';
}

/* ---------- top bar and the ATC tab ---------- */

function setOwn(o) {
  S.own = o;
  S.ownAt = Date.now();
  $("#com1").textContent = mhz(o.com1);
  // LocalTC's own radio (Settings > ATC): COM1 here is LocalTC's, not the aircraft's; the aircraft's two are the network's.
  const own = !!S.state?.online?.own_radio;
  $("#pick-com1 .rlabel").textContent = own ? "LocalTC" : "COM1";
  $("#pick-com1").title = own ? "LocalTC's own radio: click a frequency to set it, or type one in" : "Transmit on COM1";
  FreqTable.now();
  $("#com2").textContent = o.com2 ? mhz(o.com2) : "OFF";
  $("#com1").classList.toggle("active", o.tx !== 2);
  $("#com2").classList.toggle("active", o.tx === 2);
  $("#squawk").textContent = o.squawk || "----";
  $("#xmode").textContent = { alt: "ALT", on: "ON", standby: "STBY", off: "OFF", ground: "GND", test: "TST" }[o.xpdr] || "";
  markTuned();
  MapView.own(o);
}

/* Zulu time in the radio bar: the sim's while it's sending (its clock can be set to any time), this computer's
   otherwise. Ticks each second, between the sim's updates too. */
function zulu() {
  const fresh = S.own && S.own.zulu != null && Date.now() - (S.ownAt || 0) < 10000;
  const secs = fresh ? S.own.zulu + (Date.now() - S.ownAt) / 1000 : (Date.now() / 1000) % 86400;
  const m = Math.floor(secs / 60) % 1440;
  $("#zulu").textContent = `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}Z`;
}
zulu();
setInterval(zulu, 1000);

/* The plan's off-block time beside it, while the flight's at the gate: "2300Z +12" (late), "2300Z -8" (to go); its on-block
   time after that. A plan hours from the sim's clock isn't held to (crew.turnaround), and isn't shown. */
function blockTime(box, label, when, zulu, near = 0) {
  // The sim's clock is only a time of day: the day is the one that puts it nearest to ``near`` seconds to go (a flight of
  // more than 12 hours was "+610" late at its on-block time as it left the gate).
  const secs = ((when % 86400) - zulu - near + 129600 + 86400) % 86400 - 43200 + near;
  const m = Math.round(-secs / 60), of = Math.floor((when % 86400) / 60), far = Math.abs(m);
  const off = far < 60 ? String(far) : `${Math.floor(far / 60)}:${String(far % 60).padStart(2, "0")}`;
  label.textContent = `${String(Math.floor(of / 60)).padStart(2, "0")}${String(of % 60).padStart(2, "0")}Z ${m > 0 ? "+" : m < 0 ? "-" : ""}${off}`;
  box.classList.toggle("late", m > 0);
  return secs;
}
function offBlock() {
  const perf = S.state && S.state.plan && S.state.plan.perf;
  const out = perf && perf.sched_out_s, into = perf && perf.sched_in_s;
  const own = S.own, box = $("#offblock"), inBox = $("#onblock");
  // Off blocks is a flight that's been rolling: not a moment of speed while the sim loads, and a new flight starts afresh.
  if (own && S.offBlockT != null && own.t < S.offBlockT) { S.offBlockGone = null; S.offBlockRolled = 0; }
  if (own) S.offBlockT = own.t;
  S.offBlockRolled = own && own.gs > 2 ? (S.offBlockRolled || 0) + 1 : 0;
  if (out && S.offBlockRolled >= 3) S.offBlockGone = out;
  const gone = !!out && S.offBlockGone === out;
  const known = own && own.zulu != null;
  const secs = out && known && !gone ? blockTime(box, $("#offblock-time"), out, own.zulu) : null;
  box.hidden = secs == null || Math.abs(secs) > 3 * 3600;
  if (!box.hidden) S.offBlockHeld = out;  // the sim's clock is on the plan's: its on-block time means something too
  // Leaving the gate it's the whole flight off; from then on, as far off as it was a moment ago
  if (!gone || S.inFor !== into) { S.inFor = into; S.inSecs = null; }
  const inSecs = into && known && gone && S.offBlockHeld === out
    ? blockTime(inBox, $("#onblock-time"), into, own.zulu, S.inSecs ?? into - out) : null;
  S.inSecs = inSecs;
  inBox.hidden = inSecs == null;
}
setInterval(offBlock, 5000);

/* The last flight gone from the screen (10 minutes after it ended): the aircraft, its path, the traffic, the radio
   log and the flight's details. The state with the plan (or none) follows. */
function clearFlight() {
  S.own = null;
  S.traffic = [];
  clearLog();
  $("#com1").textContent = "---.---";
  $("#com2").textContent = "OFF";
  $("#squawk").textContent = "----";
  $("#xmode").textContent = "";
  setFlight({});
  MapView.clear();
}

function planHeader(plan) {
  $("#fl-callsign").textContent = plan?.callsign || "—";
  $("#fl-type").textContent = plan?.aircraft ? `[${plan.aircraft}]` : "";
  $("#fl-plan-ok").hidden = !plan;
  $("#fl-dest").textContent = plan?.destination || "—";
}

function setFlight(f) {
  S.flight = f || {};
  const plan = S.state.plan;
  $("#fl-callsign").textContent = f.callsign || plan?.callsign || "—";
  $("#fl-type").textContent = plan?.aircraft ? `[${plan.aircraft}]` : "";
  $("#fl-plan-ok").hidden = !plan;
  $("#fl-dest").textContent = f.destination || plan?.destination || "—";
  $("#fl-squawk").textContent = f.squawk || "—";
  $("#fl-alt").textContent = f.altitude_ft ? Number(f.altitude_ft).toLocaleString() : "—";
  $("#fl-rwy-label").textContent = f.approach ? "Appr" : "Rwy";
  $("#fl-rwy").textContent = f.approach || f.runway || "—";
  let phase = f.phase_label || "—";
  if (f.ete) phase += `  ·  ${f.ete.nm} nm, ${f.ete.min} min`;
  $("#fl-phase").textContent = phase;
  let next = "—";
  // (Nothing required, as clearance's "readback correct, contact ground when ready": not a readback, a call to make)
  if (f.pending && (f.pending.required || []).length) next = `Read back: ${Object.values(f.pending.expected).join(", ")}`;
  else if (f.expected) next = `Contact ${f.expected.station} ${mhz(f.expected.mhz)}`;
  else if (f.tuned) next = `On ${f.tuned.station}`;
  $("#fl-next").textContent = next;
  enRoute(f.status);
  const ap = f.airport;
  $("#ap-icao").textContent = ap?.icao || "----";
  $("#ap-name").textContent = ap?.name || (ap ? "" : "No airport yet");
  // The ATIS, where it's from and how old ([atc] atis_source): "ATIS W · real ATIS 1756Z, 12 min old".
  const atisLine = $("#ap-atis");
  atisLine.hidden = !f.atis;
  atisLine.textContent = f.atis ? `ATIS ${f.atis}${f.atis_source ? " · " + f.atis_source : ""}` : "";
  const freqs = $("#ap-freqs");
  if (ap?.frequencies?.length) {
    const key = JSON.stringify(ap.frequencies) + ap.icao;
    if (freqs.dataset.key !== key) {
      freqs.dataset.key = key;
      freqs.innerHTML = ap.frequencies.map((q) => `<div class="fq" data-mhz="${q.mhz}" title="Tune COM1 to ${mhz(q.mhz)}${q.others.length ? " (also " + q.others.map(mhz).join(", ") + ")" : ""}">
        <span class="fl">${esc(q.label)}</span><span class="fv">${mhz(q.mhz)}</span></div>`).join("");
    }
  } else if (!ap && freqs.dataset.key) {
    freqs.innerHTML = '<div class="muted small">Frequencies appear when the flight starts.</div>';
    freqs.dataset.key = "";
  }
  markTuned();
}

/* A logo's white background made see-through, so it sits on the app's own colours: the white joined to the
   picture's edges goes (flood fill), the white inside the letters stays. */
function clearWhite(img) {
  try {
    const c = document.createElement("canvas"), w = (c.width = img.naturalWidth), h = (c.height = img.naturalHeight);
    const g = c.getContext("2d");
    g.drawImage(img, 0, 0);
    const d = g.getImageData(0, 0, w, h), px = d.data, seen = new Uint8Array(w * h), stack = [];
    const white = (i) => px[i * 4 + 3] > 0 && px[i * 4] > 235 && px[i * 4 + 1] > 235 && px[i * 4 + 2] > 235;
    for (let x = 0; x < w; x++) stack.push(x, (h - 1) * w + x);
    for (let y = 0; y < h; y++) stack.push(y * w, y * w + w - 1);
    while (stack.length) {
      const i = stack.pop();
      if (seen[i]) continue;
      seen[i] = 1;
      if (px[i * 4 + 3] > 0) {  // (see-through already: passed through to the white beyond it)
        if (!white(i)) continue;
        px[i * 4 + 3] = 0;
      }
      const x = i % w, y = (i - x) / w;
      if (x > 0) stack.push(i - 1);
      if (x < w - 1) stack.push(i + 1);
      if (y > 0) stack.push(i - w);
      if (y < h - 1) stack.push(i + w);
    }
    g.putImageData(d, 0, 0);
    return c.toDataURL("image/png");
  } catch (e) {
    return img.src;  // (unreadable: as it came)
  }
}

/* En route (``flight.status``): the flight's status in place of the airport box, the airline's logo (else its
   colour), the way along the route, and how it's going. */
function enRoute(s) {
  $("#airport-box").hidden = !!s;
  $("#status-box").hidden = !s;
  $("#flight-box").hidden = $('.splitter[data-for="flight-box"]').hidden = !!s;  // (all of it's in the status, or a tab away)
  if (!s) return;
  const logo = $("#er-logo"), badge = $("#er-badge");
  if (logo.dataset.src !== s.logo) {
    logo.dataset.src = s.logo || "";
    logo.hidden = true;
    if (s.logo) {
      const img = new Image();
      img.onload = () => { logo.src = clearWhite(img); logo.hidden = false; badge.textContent = ""; };
      img.onerror = () => { logo.hidden = true; };
      img.src = s.logo;
    }
  }
  if (logo.hidden) {
    badge.textContent = s.iata || s.airline_icao || "";
    badge.style.background = airlineColour(s.callsign);
  }
  $("#er-flight").textContent = s.flight || s.callsign || "—";
  $("#er-airline").textContent = [s.airline, s.callsign && s.callsign !== s.flight ? s.callsign : ""].filter(Boolean).join(" · ");
  $("#er-aircraft").textContent = s.aircraft || s.type || "—";
  $("#er-with").textContent = s.with ? `With ${s.with}` : s.phase || "";
  $("#er-orig").textContent = s.origin || "----";
  $("#er-orig-name").textContent = s.origin_name || "";
  $("#er-dest").textContent = s.destination || "----";
  $("#er-dest-name").textContent = s.destination_name || "";
  const pct = Math.round((s.progress || 0) * 1000) / 10;
  $("#er-fill").style.width = `${pct}%`;
  $("#er-plane").style.left = `${pct}%`;
  const hm = (m) => (m >= 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min` : `${m} min`);
  const facts = [
    ["To go", `${Number(s.to_go_nm).toLocaleString()} nm`], ["Flown", `${Number(s.flown_nm).toLocaleString()} nm`],
    ["Time left", hm(s.ete_min)], ["ETA", s.eta || "—"], ["Alt", s.altitude], ["GS", `${s.gs_kt} kt`],
    ["IAS", `${s.ias_kt} kt`], ["V/S", `${s.vs_fpm > 0 ? "+" : ""}${s.vs_fpm} fpm`], ["Hdg", String(s.heading).padStart(3, "0")],
    ["Wind", s.wind || "—"], ["OAT", s.temp_c != null ? `${s.temp_c} °C` : "—"],
    ["Fuel", s.fuel_lb ? `${Number(s.fuel_lb).toLocaleString()} lb` : "—"],
  ];
  $("#er-facts").innerHTML = facts.map(([k, v]) => `<div class="kv"><span class="k">${esc(k)}</span><span class="v">${esc(v)}</span></div>`).join("");
}

function markTuned() {
  const tx = S.own?.tx === 2 ? S.own?.com2 : S.own?.com1;
  $$("#ap-freqs .fq").forEach((el) => el.classList.toggle("tuned", tx != null && Math.abs(Number(el.dataset.mhz) - tx) < 0.004));
}

$("#ap-freqs").addEventListener("click", (e) => {
  const fq = e.target.closest(".fq");
  if (fq) tune(Number(fq.dataset.mhz));
});

async function tune(f) {
  const radio = S.own?.tx === 2 ? 2 : 1;
  const name = S.state?.online?.own_radio ? "LocalTC" : radio === 2 ? "COM2" : "COM1";
  try { await api("radio/tune", { mhz: f, radio }); toast(`${name} ${mhz(f)}`); } catch (e) { fail(e); }
}
for (const radio of [1, 2]) {
  $(`#pick-com${radio}`).onclick = async () => {
    if (S.state?.online?.own_radio) {
      if (radio !== 1) return;  // the aircraft's COM2 is the network's: nothing of LocalTC's to transmit on
      const typed = prompt("LocalTC's radio: frequency (118.000-136.990)", S.own?.com1 ? S.own.com1.toFixed(3) : "");
      const f = Number(String(typed || "").replace(",", "."));
      if (typed && f >= 118 && f <= 137) {
        try { await api("radio/tune", { mhz: f, radio: 1 }); toast(`LocalTC ${mhz(f)}`); } catch (e) { fail(e); }
      } else if (typed) toast(`${typed} isn't a COM frequency`);
      return;
    }
    try { await api("radio/select", { radio }); } catch (e) { fail(e); }
  };
}

/* ---------- footer: talk, type, switches ---------- */

async function transmit() {
  const input = $("#tx-text"), text = input.value.trim();
  if (!text) return;
  try { await api("radio/say", { text }); input.value = ""; } catch (e) { fail(e); }
}
$("#tx-text").addEventListener("keydown", (e) => { if (e.key === "Enter") transmit(); });
$("#btn-send").onclick = transmit;
$("#btn-crew").onclick = async () => {
  const input = $("#tx-text"), text = input.value.trim();
  if (!text) return;
  try { await api("radio/crew", { text }); input.value = ""; } catch (e) { fail(e); }
};
$("#btn-cabin").onclick = async () => {
  const input = $("#tx-text"), text = input.value.trim();
  if (!text) return;
  try { await api("radio/crew", { text, to: "cabin" }); input.value = ""; } catch (e) { fail(e); }
};

const held = { radio: false, intercom: false, cabin: false };
async function ptt(down, which = "radio") {
  const btn = $({ radio: "#btn-ptt", intercom: "#btn-ic", cabin: "#btn-cab" }[which]);
  if (down === held[which]) return;
  held[which] = down;
  btn.classList.toggle("down", down);
  try { await api("radio/ptt", { down, intercom: which === "intercom", cabin: which === "cabin" }); } catch (e) { held[which] = false; btn.classList.remove("down"); if (down) fail(e); }
}
for (const [id, which] of [["#btn-ptt", "radio"], ["#btn-ic", "intercom"], ["#btn-cab", "cabin"]]) {
  const btn = $(id);
  btn.addEventListener("pointerdown", (e) => { e.preventDefault(); btn.setPointerCapture(e.pointerId); ptt(true, which); });
  btn.addEventListener("pointerup", () => ptt(false, which));
  btn.addEventListener("pointercancel", () => ptt(false, which));
}

$("#sw-atc").onclick = async () => {
  try { await api("radio/mute", { muted: !S.state.muted }); } catch (e) { fail(e); }
};
$("#sw-copilot").onclick = async () => {
  const on = !(S.state.copilot && S.state.copilot !== "off");
  try { await api("radio/copilot", { on }); } catch (e) { fail(e); }
};

$("#btn-startstop").onclick = async () => {
  const flying = S.state.status === "running" || S.state.status === "starting";
  try { await api(flying ? "flight/stop" : "flight/start", {}); } catch (e) { fail(e); }
};

/* ---------- VATSIM/IVAO beside LocalTC ---------- */

// [atc] online_integration on: the ATC tab has which ATC the flight is flown with (Only LocalTC unless another is
// chosen; changed in flight, it applies at once) and says where things stand. Who works what is on the Live Map's frequency table.
const Online = {
  NAMES: { local: "LocalTC", vatsim: "VATSIM", ivao: "IVAO" },
  async choose(network) {
    try {
      await api("settings", { settings: { atc: { online_network: network } } });
      if (S.state.online) S.state.online.network = network;
      if (S.settings) S.settings.settings.atc.online_network = network;
      this.render();
      const flying = S.state.status === "running" || S.state.status === "starting";
      if (flying) toast(network === "local" ? "Only LocalTC from now" : `${this.NAMES[network]} hybrid from now`);
    } catch (e) { fail(e); }
  },
  render() {
    const o = S.state?.online, box = $("#online-box");
    if (!box) return;
    box.hidden = !(o && o.integration);
    if (box.hidden) return;
    const network = o.network || "local";
    $$("[data-online]", box).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.online === network)));
    const note = $("#online-note");
    const net = this.NAMES[o.active] || "";
    if (network === "local") note.textContent = "LocalTC's controllers for the whole flight.";
    else if (o.active && o.muted) note.textContent = `With ${net}: LocalTC's ATC is quiet.`;
    else if (o.active) note.textContent = o.error ? `${net} not reached: ${o.error}` : `Looking for ${net} controllers each minute.`;
    else if (S.state.status === "running" || S.state.status === "starting") note.textContent = `Looking for ${this.NAMES[o.network]} controllers each minute.`;
    else note.textContent = `${this.NAMES[o.network]}: its controllers are looked up once the flight starts.`;
    const rule = $("#online-rule"), chosen = this.NAMES[o.network];
    rule.hidden = !(o.network === "vatsim" || o.network === "ivao");
    rule.textContent = rule.hidden ? "" : `When a ${chosen} controller is online, they work their position and, top-down, every position below it that nobody's on. In airspace nobody on ${chosen} covers, you're asked to go back to LocalTC. Once the flight plan is loaded, the Live Map shows each airspace, its frequency and who works it.`;
  },
};
$$("[data-online]").forEach((b) => (b.onclick = () => Online.choose(b.dataset.online)));

// The Live Map's table of the flight's frequencies: each airspace in the order it's flown, its frequency, and who works
// it (LocalTC, or the network's controller, top-down: one above working a position below that nobody's on). Worked out
// by the ATC with the same rule it flies by; the row COM1 is on is lit.
const FreqTable = {
  PARTS: { departure: "Departure", enroute: "En route", arrival: "Arrival" },
  render() {
    const box = $("#map-freqs"), rows = S.state?.online?.frequencies || [];
    if (!box) return;
    box.hidden = !rows.length;
    if (!rows.length) return;
    const folded = box.classList.contains("folded");
    let part = "";
    const body = rows.map((r) => {
      const head = r.part !== part ? `<tr class="fq-part"><td colspan="3">${esc(this.PARTS[r.part] || r.part)}</td></tr>` : "";
      part = r.part;
      const who = r.online
        ? `<span class="fq-online" title="${r.top_down ? "Top-down: works this position too, nobody's on it" : "Online controller"}">${esc(r.who)} <span translate="no">${esc(r.station)}</span>${r.top_down ? " &#8595;" : ""}</span>`
        : `<span class="fq-local">LocalTC <span translate="no">${esc(r.station)}</span></span>`;
      return `${head}<tr data-mhz="${r.mhz}"><td translate="no">${esc(r.space)}</td><td class="fq-mhz">${Number(r.mhz).toFixed(3)}</td><td>${who}</td></tr>`;
    }).join("");
    box.innerHTML = `<button type="button" class="fq-fold" aria-expanded="${!folded}" title="Show or hide the flight's frequencies">Flight frequencies</button>
      <table><thead><tr><th>Airspace</th><th>Frequency</th><th>Who works it</th></tr></thead><tbody>${body}</tbody></table>`;
    box.querySelector(".fq-fold").onclick = () => {
      const now = !box.classList.contains("folded");
      box.classList.toggle("folded", now);
      box.querySelector(".fq-fold").setAttribute("aria-expanded", String(!now));
      try { localStorage.setItem("map-freqs", now ? "folded" : "open"); } catch { /* kept for this window only */ }
    };
    this.now();
  },
  now() {
    const com1 = S.own?.com1;
    $$("#map-freqs tr[data-mhz]").forEach((tr) => tr.classList.toggle("fq-now", com1 != null && Math.abs(Number(tr.dataset.mhz) - com1) < 0.004));
  },
};
try { $("#map-freqs").classList.toggle("folded", localStorage.getItem("map-freqs") !== "open"); }
catch { $("#map-freqs").classList.add("folded"); } // folded until it's opened

/* ---------- tabs and dialogs ---------- */

function showTab(name) {
  $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
  $$(".page").forEach((p) => p.classList.toggle("active", p.id === `page-${name}`));
  if (name === "settings") Settings.load();
  if (name === "map") MapView.show();
  if (name === "efb") Efb.show();
  if (name === "logbook") Logbook.load().then(() => (Logbook.player ? Logbook.player.fit() : Logbook.map?.fit()));
  else Logbook.player?.pause();
}
$$(".tab").forEach((t) => (t.onclick = () => showTab(t.dataset.tab)));
// The gear: the Settings tab, at its App section (the account, appearance, updates, support and developer mode are
// sections of it now, beside what changes how a flight goes).
function openSettings(section) {
  Settings.section = section;
  Settings.sharingAsked = false;  // Live Flights' choices asked again: they may have changed on the dashboard
  showTab("settings");  // (loaded fresh: the account, the update state)
}

$("#btn-alerts").onclick = () => $("#dlg-alerts").showModal();
// Getting Started: a section at a time, the last one read opened again next time.
function guideShow(name) {
  if (!$(`.guide-sec[data-guide="${name}"]`)) name = "start";
  document.querySelectorAll("#guide-nav button").forEach((b) => b.classList.toggle("active", b.dataset.guide === name));
  document.querySelectorAll(".guide-sec").forEach((s) => s.classList.toggle("active", s.dataset.guide === name));
  $("#guide-body").scrollTop = 0;
  try { localStorage.setItem("guide", name); } catch (e) { /* not kept */ }
}
$("#guide-nav").addEventListener("click", (e) => { const b = e.target.closest("button[data-guide]"); if (b) guideShow(b.dataset.guide); });
$("#btn-help").onclick = () => {
  let last = "start";
  try { last = localStorage.getItem("guide") || "start"; } catch (e) { /* the first section */ }
  guideShow(last);
  $("#dlg-help").showModal();
};
$("#dlg-help").addEventListener("click", (e) => { if (e.target === $("#dlg-help")) $("#dlg-help").close(); });
// The welcome notes: shown once ever (existing installs included), seen for good once closed. This version's notes
// count as seen with it: a new install has nothing to catch up on.
$("#dlg-welcome")?.addEventListener("close", () => {
  if (S.state) { S.state.welcome = false; S.state.whats_new = null; }
  Popups.drop("whatsnew");  // (this version's notes count as seen with it)
  api("settings", { settings: { ui: { welcome_seen: true, notes_seen: S.state?.version || "" } } }).catch(() => {});
});
// What's new: once after each update, this version's CHANGELOG section.
$("#dlg-whatsnew")?.addEventListener("close", () => {
  const version = S.state?.whats_new?.version;
  if (S.state) S.state.whats_new = null;
  if (version) api("settings", { settings: { ui: { notes_seen: version } } }).catch(() => {});
});
/** The CHANGELOG's Markdown (### headings, "- " items, **bold**, `code`) as HTML. */
function notesHtml(md) {
  const inline = (t) => esc(t).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
    .replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, '$1<a href="$2" target="_blank" rel="noopener">$2</a>');  // (a bare link too)
  const out = [];
  let item = null, list = false;
  const flush = () => { if (item !== null) out.push(`<li>${inline(item)}</li>`); item = null; };
  const close = () => { flush(); if (list) out.push("</ul>"); list = false; };
  for (const line of String(md || "").split("\n")) {
    if (/^#{1,3} /.test(line)) { close(); out.push(`<h3>${inline(line.replace(/^#+ /, ""))}</h3>`); }  // (a release's notes may use # and ##)
    else if (line.startsWith("- ")) { flush(); if (!list) { out.push("<ul>"); list = true; } item = line.slice(2).trim(); }
    else if (line.startsWith("  ") && item !== null) item += " " + line.trim();
    else if (line.trim()) { close(); out.push(`<p>${inline(line.trim())}</p>`); }
    else flush();
  }
  close();
  return out.join("");
}
// Live Flights: nothing is shared until Share in the dialog that lists what goes.
$("#dlg-live-share").addEventListener("close", () => {
  const dlg = $("#dlg-live-share");
  if (dlg.returnValue !== "share") return;
  const body = {
    live_share: dlg.querySelector('input[name="ls-mode"]:checked').value, live_hide_route: $("#ls-hide-route").checked,
    live_hide_name: $("#ls-hide-name").checked, live_delay_min: Number($("#ls-delay").value),
  };
  api("account/sharing", body).then((v) => {
    S.account.sharing = v; Settings.liveShare();
    toast(body.live_share === "always" ? "Sharing every flight on Live Flights" : "Sharing this flight on Live Flights");
  }).catch(fail);
});

// The account suggestion: answered either way, it's never shown again; yes opens the account card in Settings.
$("#dlg-account").addEventListener("close", () => {
  const yes = $("#dlg-account").returnValue === "yes";
  if (S.state) S.state.account_prompt = false;
  api("account/prompt", {}).catch(() => {});
  if (!yes) return;
  openSettings("account");
  const find = (tries = 20) => {
    const card = $("#s-account-card");
    if (card) { card.scrollIntoView({ block: "start", behavior: "smooth" }); $("#a-email")?.focus(); }
    else if (tries) setTimeout(() => find(tries - 1), 150);
  };
  find();
});

// Buy me a coffee: shown until it's been clicked once, then never again.
$("#btn-coffee").addEventListener("click", () => {
  $("#btn-coffee").hidden = true;
  S.state.coffee_clicked = true;
  api("settings", { settings: { ui: { coffee_clicked: true } } }).catch(() => {});
});

// Links open in the real browser, not inside the app window.
document.addEventListener("click", (e) => {
  const a = e.target.closest("a[href^='http']");
  if (!a) return;
  e.preventDefault();
  api("open", { what: "url", url: a.href }).catch(fail);
});

/* ---------- the Mixer: everything you hear at its own volume, and the microphone ---------- */

const SPEAKER_ON = '<svg viewBox="0 0 24 24"><path fill="currentColor" d="M3 9v6h4l5 5V4L7 9zm13.5 3a4.5 4.5 0 0 0-2.5-4v8a4.5 4.5 0 0 0 2.5-4zM14 3.2v2.1a7 7 0 0 1 0 13.4v2.1a9 9 0 0 0 0-17.6z"/></svg>';
const SPEAKER_OFF = '<svg viewBox="0 0 24 24"><path fill="currentColor" d="M3 9v6h4l5 5V4L7 9zm18.6 3-2.3-2.3-1.4 1.4 2.3 2.3-2.3 2.3 1.4 1.4 2.3-2.3 2.3 2.3 1.4-1.4-2.3-2.3 2.3-2.3-1.4-1.4z" transform="translate(-2 0)"/></svg>';

const Mixer = {
  // [section, key, label, hint, max]: each row's setting. The microphone's gain is its own (no mute).
  GROUPS: [
    ["You", [
      ["mixer", "mic_gain", "Microphone gain", "How loud your microphone reaches speech-to-text. Test it: you'll hear yourself as ATC does.", 3],
    ]],
    ["Master", [["tts", "volume", "Everything", "", 1]]],
    ["Radio", [
      ["mixer", "atc", "ATC", "The controllers talking to you.", 1.5],
      ["mixer", "atis", "ATIS", "The recording while its frequency is tuned.", 1.5],
      ["mixer", "chatter", "Other flights", "Other aircraft on the frequency and ATC's calls to them.", 1.5],
    ]],
    ["Copilot", [
      ["mixer", "copilot", "On the intercom", "The copilot beside you.", 1.5],
      ["mixer", "copilot_radio", "On the radio", "Its readbacks and calls to ATC.", 1.5],
    ]],
    ["Cabin", [["mixer", "cabin", "Cabin crew", "Their announcements and calls, the chimes and the boarding music.", 1.5]]],
    ["Radio sounds", [["mixer", "effects", "Clicks and squelch", "Your push-to-talk's click and the receiver's rush when you let go.", 1.5]]],
  ],
  async open() {
    try { S.settings = await api("settings"); } catch (e) { fail(e); return; }
    this.render();
    const dlg = $("#dlg-mixer");
    if (!dlg.open) dlg.showModal();
  },
  value(section, key) { return Number(S.settings.settings[section][key]); },
  muted(key) { return (S.settings.settings.mixer.muted || []).includes(key); },
  render() {
    const st = S.settings.settings;
    const pct = (v) => `${Math.round(v * 100)}%`;
    const row = ([section, key, label, hint, max]) => {
      const v = this.value(section, key), mutable = key !== "mic_gain" && section === "mixer", off = mutable && this.muted(key);
      return `<div class="mixrow ${off ? "muted-row" : ""}" data-row="${key}">
        <div class="mixlabel"><b>${esc(label)}</b>${hint ? `<span class="muted small">${esc(hint)}</span>` : ""}</div>
        <input type="range" min="0" max="${max}" step="0.05" value="${v}" data-mix="${section}.${key}" aria-label="${esc(label)}">
        <span class="mixval" id="mixval-${key}">${pct(v)}</span>
        ${mutable ? `<button type="button" class="iconbtn mixmute" data-mute="${key}" title="${off ? "Unmute" : "Mute"}" aria-pressed="${off}">${off ? SPEAKER_OFF : SPEAKER_ON}</button>` : '<span class="mixmute"></span>'}
      </div>`;
    };
    $("#mixer-body").innerHTML = this.GROUPS.map(([title, rows]) => `<div class="mixgroup"><div class="mixhead">${esc(title)}</div>
      ${rows.map(row).join("")}
      ${title === "You" ? `<div class="mixtest"><button type="button" class="btn small" id="mix-test">&#127908; Test my microphone</button>
        <span class="muted small" id="mix-test-note">Speaks for 4 seconds, then plays you back through the radio.</span></div>` : ""}
      </div>`).join("") +
      `<div class="mixgroup"><div class="mixhead">The radio's sound</div>
        <div class="mixrow"><div class="mixlabel"><b>Static</b><span class="muted small">The receiver's hiss and squelch under the voices (from the next line).</span></div>
          <input type="range" min="0" max="1" step="0.05" value="${st.tts.static}" data-static aria-label="Static"><span class="mixval" id="mixval-static">${pct(st.tts.static)}</span><span class="mixmute"></span></div>
        <label class="check-row"><input type="checkbox" id="mix-effect" ${st.tts.radio_effect ? "checked" : ""}> Radio effect: the voices as over a real aircraft radio (off: clean)</label>
      </div>`;
    let timer = null;
    $$("[data-mix]").forEach((input) => {
      const [section, key] = input.dataset.mix.split(".");
      const send = (save) => {
        const value = Number(input.value);
        S.settings.settings[section][key] = value;
        $(`#mixval-${key}`).textContent = pct(value);
        return api("mixer", { settings: { [section]: { [key]: value } }, save }).catch(fail);
      };
      input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => send(false), 60); });  // heard while dragged
      input.addEventListener("change", () => { clearTimeout(timer); send(true); });  // kept once let go
    });
    $$("[data-mute]").forEach((b) => (b.onclick = async () => {
      const key = b.dataset.mute, muted = new Set(st.mixer.muted || []);
      if (muted.has(key)) muted.delete(key); else muted.add(key);
      st.mixer.muted = [...muted];
      await api("mixer", { settings: { mixer: { muted: st.mixer.muted } }, save: true }).catch(fail);
      this.render();
    }));
    const stat = $("[data-static]");
    stat.addEventListener("input", () => ($("#mixval-static").textContent = pct(Number(stat.value))));
    stat.addEventListener("change", () => Settings.save("tts", "static", Number(stat.value)));
    $("#mix-effect").onchange = (e) => Settings.save("tts", "radio_effect", e.target.checked);
    $("#mix-test").onclick = () => this.test();
  },
  async test() {
    const b = $("#mix-test"), note = $("#mix-test-note");
    b.disabled = true;
    note.textContent = "Listening ... say a call, as to ATC.";
    try {
      const r = await api("voice/mic_test", { seconds: 4 });
      note.innerHTML = {
        silent: `<b class="bad">Nothing heard</b> from ${esc(r.microphone)}. Check it's the microphone you talk into (Settings &gt; Push-to-talk) and that it isn't muted.`,
        quiet: `<b class="warn">Quiet</b> (${esc(r.microphone)}): raise the gain, or speak closer to the microphone.`,
        loud: `<b class="warn">Too loud</b>, it clips (${esc(r.microphone)}): lower the gain a little.`,
        good: `<b class="ok">Good level</b> (${esc(r.microphone)}). That's how ATC hears you.`,
      }[r.verdict] || "";
    } catch (e) { note.textContent = e.message; }
    b.disabled = false;
  },
};
$("#btn-mixer").onclick = () => Mixer.open();

/* ---------- Language: the window's, and the one the copilot talks with you in ---------- */

const Language = {
  list() { return S.state?.languages?.length ? S.state.languages : [{ code: "en", native: "English", english: "English" }]; },
  current() { return S.state?.language || "en"; },
  /** The languages as cards, and whether the copilot talks with you in the one chosen (``id``: the ids' prefix). */
  picker(id) {
    const cur = this.current(), crew = S.settings?.settings?.crew?.language || S.state?.crew_language || "";
    return `<div class="wlangs">${this.list().map((l) => `<button type="button" class="wcard ${l.code === cur ? "current" : ""}"
        data-lang="${esc(l.code)}" translate="no"><b>${esc(l.native)}</b><span>${esc(l.english)}</span></button>`).join("")}</div>
      <div ${cur === "en" ? "hidden" : ""}><label class="check-row"><input type="checkbox" id="${id}-crew-lang" ${crew && crew === cur ? "checked" : ""}>
        The copilot talks with me in my language</label>
        <span class="hint">What it says to you and what it hears on the intercom. Its callouts, checklists and radio calls stay
          in aviation English, as ATC does. It needs speech recognition that knows the language and a voice that speaks
          it: downloaded once, by itself (the voices of your language: Settings &rarr; Models).</span></div>
      <p class="muted small">Call ATC in your language and they answer in it.</p>`;
  },
  wire(id, after) {
    $$("[data-lang]").forEach((b) => (b.onclick = async () => {
      const code = b.dataset.lang;
      if (!await Settings.save("ui", "language", code)) return;
      if (S.state) S.state.language = code;
      I18n.set(code);
      // The copilot in the language picked too, unless it's English (or the pilot turns it off below).
      await Settings.save("crew", "language", code === "en" ? "" : code);
      if (S.state) S.state.crew_language = code === "en" ? "" : code;
      this.fetchVoices(code === "en" ? "" : code);
      after?.();
    }));
    const crew = $(`#${id}-crew-lang`);
    if (crew) crew.onchange = async () => {
      const code = crew.checked ? this.current() : "";
      if (await Settings.save("crew", "language", code) && S.state) S.state.crew_language = code;
      this.fetchVoices(code);
    };
  },
  /** The voice pack of the language the copilot talks in, and the speech recognition that knows it, downloaded
   *  meanwhile (each once: skipped when it's there). */
  fetchVoices(code) {
    if (code && S.settings?.settings?.crew?.enabled !== false) api("models/install", { kinds: ["voice_lang", "whisper"] }).catch(() => {});
  },
  /** Asked once of a pilot who had LocalTC before it came in other languages. */
  ask() {
    const dlg = $("#dlg-language");
    const draw = () => {
      $("#language-body").innerHTML = `<p>LocalTC now comes in your language. Which would you like? You can change it any time
        in Settings.</p>${this.picker("l")}<div class="row welcome-go"><button class="btn primary" value="ok">Done</button></div>`;
      this.wire("l", draw);
    };
    // Open at once (the next popup due waits for it: opened a moment later, "what's new" came up underneath it).
    draw();
    if (!dlg.open) dlg.showModal();
    if (!S.settings) api("settings").then((s) => { S.settings = s; if (dlg.open) draw(); }).catch(() => {});
  },
};
// However the question's closed, it's been asked: never again.
$("#dlg-language").addEventListener("close", () => {
  if (S.state) S.state.language_asked = true;
  api("settings", { settings: { ui: { language_asked: true } } }).catch(() => {});
});

/* ---------- Popups: the ones that open by themselves, one at a time and never over another ---------- */

const Popups = {
  // The order they come in when more than one is due: the setup (a new install), the language (once), the welcome
  // notes (once), what's new (after an update), the new language model (once), new voices (until they're in), the
  // account (after the third flight).
  ORDER: ["setup", "language", "welcome", "whatsnew", "model", "voices", "update", "account"],
  wanted: new Set(),
  want(id) { this.wanted.add(id); this.next(); },
  drop(...ids) { ids.forEach((id) => this.wanted.delete(id)); },
  /** The next one due, once nothing else is open (a dialog the pilot opened, or another of these). */
  next() {
    if ($$("dialog[open]").length) return;
    const id = this.ORDER.find((k) => this.wanted.has(k));
    if (!id) return;
    this.wanted.delete(id);
    ({
      setup: () => Setup.open(),
      language: () => Language.ask(),
      welcome: () => $("#dlg-welcome").showModal(),
      whatsnew: () => {
        if (!S.state?.whats_new) return this.next();
        $("#wn-version").textContent = S.state.whats_new.version;
        $("#wn-notes").innerHTML = notesHtml(S.state.whats_new.notes);
        $("#dlg-whatsnew").showModal();
      },
      update: () => (UpdatePopup.due() ? UpdatePopup.open() : this.next()),
      model: () => (S.state?.model_move ? ModelMove.open(S.state.model_move) : this.next()),
      voices: () => (S.state?.voice_update ? VoiceUpdate.open(S.state.voice_update) : this.next()),
      account: () => (S.state?.account_prompt ? $("#dlg-account").showModal() : this.next()),
    })[id]();
  },
};

/* ---------- The new language model: Qwen3 1.7B for Llama 3.2 3B, asked once (controller.api_model_move) ---------- */

const ModelMove = {
  open(m) {
    const fetch = m.download ? ` It's a ${m.new_mb / 1000} GB download, once.` : "";
    $("#mm-body").innerHTML = `<p>LocalTC now uses ${esc(m.new_label)}: lighter and quicker than ${esc(m.old_label)}, the
      one it used before, and as good at what pilots say off the script.${fetch}</p>
      <p>${esc(m.old_label)} is still on this PC (${m.old_gb} GB). Keep it to go back to it in Settings, or remove it.</p>
      <div class="row welcome-go"><button class="btn primary" value="remove">Use ${esc(m.new_label)}, remove ${esc(m.old_label)}</button>
        <button class="btn" value="keep">Use ${esc(m.new_label)}, keep ${esc(m.old_label)}</button>
        <button class="btn" value="old">Stay with ${esc(m.old_label)}</button></div>`;
    $("#dlg-model").showModal();
  },
};
// Answered, never asked again; closed without an answer, asked again the next time LocalTC starts.
$("#dlg-model").addEventListener("close", () => {
  const choice = $("#dlg-model").returnValue;
  if (!["remove", "keep", "old"].includes(choice)) return;
  if (S.state) S.state.model_move = null;
  api("models/move", { choice }).then(() => {
    toast(choice === "old" ? "Staying with Llama 3.2 3B" : choice === "remove" ? "Qwen3 1.7B it is: Llama 3.2 3B goes once it's in"
      : "Qwen3 1.7B it is: Llama 3.2 3B kept");
  }).catch(fail);
});

/* ---------- New voices: added to LocalTC since this PC downloaded its own (controller.api_voice_update) ---------- */

const VoiceUpdate = {
  open(u) {
    const items = u.parts.map((x) => x.kind === "kokoro"
      ? "<li>The LocalTC voice library: its new voices</li>"
      : `<li>${x.count === 1 ? `A new voice in ${esc(x.language)}, for your copilot, ATC and the cabin crew when they speak it`
        : `${x.count} new voices in ${esc(x.language)}, for your copilot, ATC and the cabin crew when they speak it`}</li>`).join("");
    $("#vu-body").innerHTML = `<p>LocalTC has new voices for what's on this PC:</p><ul class="benefits">${items}</ul>
      <p>It's a ${u.mb} MB download, once. Until then the voices you have stand in.</p>
      <div class="row welcome-go"><button class="btn primary" value="install">Install (${u.mb} MB)</button>
        <button class="btn" value="later">Later</button></div>`;
    $("#dlg-voices").showModal();
  },
};
// Install: downloaded now (Settings > Voices shows them coming). Later, or closed: asked again at the next start.
$("#dlg-voices").addEventListener("close", () => {
  const choice = $("#dlg-voices").returnValue === "install" ? "install" : "later";
  if (S.state) S.state.voice_update = null;
  api("voices/update", { choice }).then(() => {
    if (choice === "install") toast("Downloading the new voices ...");
  }).catch(fail);
});

/* ---------- The update popup: a new version found, said in a window of its own (Settings > Updates has it too) ---------- */

const UpdatePopup = {
  shown: new Set(),  // the versions shown this session: "Later" asks again the next time LocalTC starts
  /** A new version to tell the pilot about: found, not skipped, not shown yet this session, and no flight on. */
  due(u = S.state?.update) {
    const v = u?.release?.version;
    return !!v && ["available", "downloading", "ready", "failed"].includes(u.state) && v !== S.state?.update_skipped
      && !this.shown.has(v) && !["running", "starting", "stopping"].includes(S.state?.status);
  },
  update(u) {
    if ($("#dlg-update")?.open) return this.render(u);
    if (this.due(u)) Popups.want("update");
  },
  open() {
    const u = S.state.update;
    this.shown.add(u.release.version);
    $("#up-notes").innerHTML = u.release.notes ? notesHtml(u.release.notes) : "";
    this.render(u);
    $("#dlg-update").showModal();
  },
  render(u) {
    if (!u?.release) return;
    const go = $("#up-go"), stateLine = $("#up-state");
    $("#up-line").innerHTML = `<b>LocalTC ${esc(u.release.version)} is out.</b> You have ${esc(u.current)}.`;
    stateLine.classList.toggle("error", u.state === "failed");
    stateLine.classList.toggle("muted", u.state !== "failed");
    go.hidden = !u.can_apply;
    go.disabled = u.state === "downloading";
    if (!u.can_apply) {
      stateLine.textContent = u.why_not || "";
    } else if (u.state === "downloading") {
      go.textContent = "Downloading ...";
      stateLine.textContent = "";
    } else if (u.state === "ready") {
      go.textContent = "Install and restart";
      stateLine.textContent = "Downloaded. LocalTC closes, installs it and opens again in a minute.";
    } else if (u.state === "failed") {
      go.textContent = "Try again";
      stateLine.textContent = u.message || "";
    } else {
      go.textContent = "Update now";
      stateLine.textContent = "";
    }
  },
};
$("#up-go")?.addEventListener("click", () => {
  const u = S.state?.update;
  api(u?.state === "ready" ? "update/install" : "update/download", {}).catch(fail);
});
$("#up-skip")?.addEventListener("click", () => {
  const v = S.state?.update?.release?.version;
  if (v) {
    S.state.update_skipped = v;
    api("settings", { settings: { ui: { update_skipped: v } } }).catch(() => {});
  }
  $("#dlg-update").close();
});
// Each dialog closed (any of them, the share card's too): the next one due, if any.
document.addEventListener("close", (e) => { if (e.target instanceof HTMLDialogElement) setTimeout(() => Popups.next(), 0); }, true);

/* ---------- Components: Ollama, Whisper on the GPU and WebView2, installed from the app (the setup leaves them) ---------- */

const COMPONENT_KINDS = ["ollama", "gpu", "webview2"];
const COMPONENT_NAMES = { ollama: "Ollama", gpu: "Graphics card", webview2: "WebView2" };
/** The components worth showing here (`only`: these ids), each with its state and an Install button. */
function componentsPart(m, only = COMPONENT_KINDS) {
  const jobs = S.state?.jobs || {};
  const parts = (m.components || []).filter((c) => only.includes(c.id) && c.supported && (c.needed || c.installed));
  if (!parts.length) return "";
  return `<div class="components">${parts.map((c) => {
    const running = jobs[c.id]?.state === "running";
    const state = c.installed ? '<span class="mstatus ok">&#10003; installed</span>'
      : `<button type="button" class="btn small" data-install="${c.id}" ${running ? "disabled" : ""}>${running ? "Installing ..." : `Install (${esc(c.size)})`}</button>`;
    return `<div class="row comp"><div><b>${esc(c.label)}</b>${c.detail ? `<div class="muted small">${esc(c.detail)}</div>` : ""}</div><div>${state}</div></div>
      <div class="progress" id="p-${c.id}" hidden><div></div></div>`;
  }).join("")}</div>`;
}

/* ---------- Setup: the guide a new install opens with (and Settings > Developer mode shows again) ---------- */

const Setup = {
  STEPS: [
    ["language", "Welcome"], ["account", "Your account"], ["computer", "Your computer"], ["talk", "Talking to ATC"],
    ["hear", "Hearing"], ["copilot", "Your copilot"], ["people", "Who flies with you"], ["cabin", "Cabin crew"],
    ["flight", "Your flights"], ["traffic", "Traffic"], ["done", "Ready"],
  ],
  step: 0,
  /** The steps shown: who flies with you only with a copilot, LocalTC's traffic not on a Mac (it's MSFS's only). */
  steps() {
    return this.STEPS.filter(([id]) => (id !== "people" || S.settings?.settings?.crew?.enabled !== false) && (id !== "traffic" || !onMac()));
  },
  async open() {
    const dlg = $("#dlg-setup");
    $("#setup-body").innerHTML = '<div class="muted pad">Loading ...</div>';
    if (!dlg.open) dlg.showModal();
    try {
      const [s, m, d, c] = await Promise.all([api("settings"), api("models"), api("devices"), api("cloud").catch(() => null)]);
      S.settings = s; S.models = m; S.devices = d; S.cloud = c;
    } catch (e) { fail(e); dlg.close(); return; }
    this.step = 0;
    this.render();
  },
  go(delta) {
    const steps = this.steps();
    this.step = Math.max(0, Math.min(steps.length - 1, this.step + delta));
    this.render();
    $("#setup-body").scrollTop = 0;
  },
  save(section, key, value) { return Settings.save(section, key, value); },
  render() {
    this.shown = true;
    const steps = this.steps();
    this.step = Math.min(this.step, steps.length - 1);
    const [id, title] = steps[this.step];
    $("#setup-steps").innerHTML = steps.map(([, t], i) =>
      `<span class="wdot ${i < this.step ? "done" : ""} ${i === this.step ? "now" : ""}" title="${esc(t)}"></span>`).join("");
    $("#setup-title").textContent = title;
    $("#setup-count").textContent = `Step ${this.step + 1} of ${steps.length}`;
    $("#setup-body").innerHTML = this[id]();
    $("#setup-back").hidden = this.step === 0;
    $("#setup-skip").hidden = this.step === steps.length - 1;
    $("#setup-next").textContent = this.step === 0 ? "Let's set it up" : this.step === steps.length - 1 ? "Let's fly" : "Next";
    this["wire_" + id]?.();
  },
  finish() { $("#dlg-setup").close(); },
  devices(list, cur) { return deviceOptions(list, cur, false); },

  language() {
    return `<div class="whero"><img src="/static/logo.svg" alt="" width="64" height="64">
      <h2>Welcome to LocalTC</h2>
      <p>ATC and a first officer for MSFS 2020 and 2024 and X-Plane 12, running on this computer. A couple of minutes here sets up what's worth
        choosing before your first flight. First, your language:</p></div>
      ${Language.picker("w")}
      <p class="muted small">Everything here saves as you go, and all of it can be changed later in Settings.</p>`;
  },
  wire_language() { Language.wire("w", () => this.render()); },

  /** A LocalTC account, or skip it: an email and the code sent to it (no password), as in Settings > Account. */
  account() {
    const a = S.account;
    if (a && a.signed_in) {
      return `<p>Signed in as <b>${esc(a.email || "")}</b>. Your logbook is copied to localtc.tech, the companion app
        shows your flights, and you can share them on the Live Flights map.</p>
        <p class="muted small">Everything about it is in Settings &rarr; Account.</p>`;
    }
    return `<p>A free LocalTC account copies your logbook to <a href="https://localtc.tech" target="_blank" rel="noopener">localtc.tech</a>,
        shows your flights in the companion app on your phone, and lets you share a flight on the public Live Flights map.
        LocalTC works fully without one, and your logbook stays on this computer either way.</p>
      <div class="row"><label>Email<input id="w-email" type="email" autocomplete="email" spellcheck="false" value="${esc(this.pendingEmail || "")}"></label>
        <div><button class="btn small primary" id="w-email-go">${this.pendingEmail ? "Send a new code" : "Email me a code"}</button></div></div>
      <div class="row" id="w-code-row" ${this.pendingEmail ? "" : "hidden"}><label>6-digit code from the email
        <input id="w-code" inputmode="numeric" autocomplete="one-time-code" maxlength="7" placeholder="123456"></label>
        <div><button class="btn small primary" id="w-code-go">Sign in</button></div></div>
      <p class="small muted">No password: each sign-in is a code sent to your email. The first one creates the account,
        which means agreeing to the <a href="https://localtc.tech/terms#account" target="_blank" rel="noopener">terms</a>
        and <a href="https://localtc.tech/privacy#account" target="_blank" rel="noopener">privacy policy</a> (16 or over).
        Not now? Skip it: you can make one any time in Settings &rarr; Account.</p>
      <p class="small muted" id="w-account-msg"></p>`;
  },
  wire_account() {
    if (!S.account && !this.accountAsked) {  // (asked once: the setup may come before Settings has fetched it)
      this.accountAsked = true;
      api("account").then((a) => { S.account = a; if (this.steps()[this.step]?.[0] === "account") this.render(); }).catch(() => {});
    }
    const signedIn = !!(S.account && S.account.signed_in);
    $("#setup-next").textContent = signedIn ? "Next" : "Skip";
    if (signedIn) return;
    const msg = (t, err) => { $("#w-account-msg").textContent = t; $("#w-account-msg").className = `small ${err ? "error" : "muted"}`; };
    $("#w-email-go").onclick = () => {
      const email = $("#w-email").value.trim();
      api("account/start", { email }).then((v) => { this.pendingEmail = email; this.render(); $("#w-code")?.focus(); msg(v.message); })
        .catch((e) => msg(e.message, true));
    };
    const finish = () => api("account/finish", { email: this.pendingEmail, code: $("#w-code").value })
      .then((v) => { this.pendingEmail = null; S.account = v; this.render(); toast("Signed in"); })
      .catch((e) => msg(e.message, true));
    $("#w-code-go").onclick = finish;
    $("#w-code").onkeydown = (e) => { if (e.key === "Enter") finish(); };
  },

  /** Optional, at the end of "Your computer": a model in the cloud, with the pilot's own free Mistral key. */
  cloud() {
    const st = S.settings.settings, mistral = (S.cloud?.providers || []).find((p) => p.id === "mistral");
    const on = mistral?.has_key && st.cloud?.enabled;
    const link = mistral?.signup || "https://console.mistral.ai/";
    const talking = (st.crew?.language || "") !== "" && st.crew?.enabled !== false && !on;
    return `<h3 class="wsub">Optional: a model in the cloud</h3>
      <p>ATC and the copilot understand what you say, and word what they say back, with a language model. The one on
      this PC works offline but is small enough to run beside the sim; a large one in the cloud understands far more of
      what you say, and its replies sound like people.</p>
      <div class="wbox"><b>Optional: Mistral, free with your own key</b>
        <ol class="small">
          <li>Sign up at <a href="${esc(link)}" target="_blank" rel="noopener">console.mistral.ai</a>: the free plan, no card needed.</li>
          <li>Open <b>API Keys</b> and create a key.</li>
          <li>Paste it here and press <b>Save and use it</b>.</li>
        </ol>
        <div class="row"><input type="password" id="w-mistral" placeholder="${mistral?.has_key ? "A key is saved" : "Paste your Mistral key"}" autocomplete="off" spellcheck="false">
          <button type="button" class="btn primary small" id="w-mistral-save">Save and use it</button></div>
        <span class="small" id="w-mistral-note">${on ? '<span class="ok">&#10003; The cloud model is on.</span>' : ""}</span>
        <p class="muted small">The key is kept in this computer's own credential store, never in a file. While the cloud model is on, what
          you say and your flight's details go to Mistral to be understood.</p></div>
      ${talking ? `<div class="wbox warnbox"><b>${esc(I18n.t("Recommended for talking with the copilot in your language"))}</b>
        <p class="small">${esc(I18n.t("The model on this PC understands and speaks your language only roughly: the copilot's commands and short answers work, but its conversation is better in English. Mistral speaks your language well."))}</p></div>` : ""}
      <p class="muted small">No key? Press <b>Next</b>: everything works offline with the model on this PC, just more strictly.
        You can add one any time in Settings &rarr; Language models.</p>`;
  },
  wire_cloud() {
    $("#w-mistral-save").onclick = async () => {
      const key = $("#w-mistral").value.trim();
      if (!key) { toast("Paste the key first", true); return; }
      try {
        S.cloud = await api("cloud/key", { provider: "mistral", key });
        await this.save("cloud", "enabled", true);
        $("#w-mistral").value = "";
        $("#w-mistral-note").innerHTML = '<span class="ok">&#10003; Saved. The cloud model is on from the next flight.</span>';
      } catch (e) { fail(e); }
    };
  },

  computer() {
    const m = S.models, hw = m.hardware, st = S.settings.settings;
    const missing = m.status.filter((s) => !s.installed);
    const gpu = hw.gpu ? `${esc(hw.gpu)} (${hw.gpu_vram_gb} GB)` : hw.chip ? esc(hw.chip) : "no NVIDIA graphics card";
    return `<p>LocalTC understands you with speech recognition and a language model, and speaks with voices, all on this
      computer beside the sim. It picks them for this computer and downloads them by itself (Settings, Models changes them).</p>
      <div class="hw">This computer: ${hw.cpu_cores} CPU threads, ${hw.ram_gb} GB RAM, ${gpu}.</div>
      <div class="wbox">${missing.length
        ? `<b>${missing.length === 1 ? "1 download still to do" : `${missing.length} downloads still to do`}</b>: once, and flights then work offline.
           ${missing.some((s) => s.kind === "llm") && !m.ollama.running ? '<span class="muted small">The language model comes with Ollama, its engine, installed first.</span>' : ""}
           <div class="row"><button type="button" class="btn primary small" id="w-install">Download now</button><span class="muted small" id="w-jobs"></span></div>`
        : '<span class="ok">&#10003; Everything is downloaded.</span>'}</div>
      ${componentsPart(m, ["gpu", "webview2"])}
      ${this.cloud()}`;
  },
  wire_computer() {
    this.wire_cloud();
    $$("#setup-body [data-install]").forEach((b) => (b.onclick = () => api("models/install", { kinds: [b.dataset.install] })
      .then(() => { b.disabled = true; b.textContent = "Installing ..."; }).catch(fail)));
    const install = $("#w-install");
    if (install) install.onclick = () => api("models/install", { kinds: S.models.status.filter((s) => !s.installed).map((s) => s.kind) })
      .then(() => ($("#w-jobs").textContent = "Downloading: carry on meanwhile.")).catch(fail);
  },
  jobs(jobs) {
    if (!$("#dlg-setup").open || this.steps()[this.step]?.[0] !== "computer") return;
    const running = Object.entries(jobs || {}).filter(([, j]) => j.state === "running");
    const names = { llm: "the language model", whisper: "Whisper", voice: "the voice", voice_lang: "the copilot's voices",
      kokoro: "Kokoro", ...COMPONENT_NAMES };
    const el = $("#w-jobs");
    if (el) el.innerHTML = running.length ? running.map(([k, j]) => `<span>${esc(names[k] || k)}</span>: <span>${esc(j.message)}</span>`).join(" · ") : "Done.";
    for (const kind of COMPONENT_KINDS) {
      const bar = $(`#p-${kind}`), j = jobs?.[kind];
      if (bar) bar.hidden = !j || j.state !== "running";
      if (bar && j?.state === "running") bar.firstElementChild.style.width = j.fraction == null ? "" : `${Math.round(j.fraction * 100)}%`;
    }
    const key = Object.entries(jobs || {}).map(([k, j]) => `${k}:${j.state}`).join(",");
    if (!running.length && key !== this.doneJobs) {  // all finished: show what's installed now
      this.doneJobs = key;
      api("models").then((m) => { S.models = m; if (this.steps()[this.step]?.[0] === "computer") this.render(); }).catch(() => {});
    }
  },

  talk() {
    const v = S.settings.settings.voice;
    return `<p>Talk to ATC as on a real radio: hold your push-to-talk, say the call, let go. Typing a call works too.</p>
      <label class="check-row"><input type="checkbox" id="w-voice" ${v.enabled ? "checked" : ""}> Talk to ATC with a microphone</label>
      <div class="row"><label>Microphone<select id="w-mic">${this.devices(S.devices.inputs || [], v.input_device)}</select></label></div>
      ${Settings.inputBox("radio", "w-key", "Transmit key")}
      <div class="mac-access"></div>
      ${Settings.inputBox("intercom", "w-ic-key", "Intercom key (talk to the copilot)")}`;
  },
  wire_talk() {
    $("#w-voice").onchange = (e) => this.save("voice", "enabled", e.target.checked);
    $("#w-mic").onchange = () => this.save("voice", "input_device", $("#w-mic").value);
    Settings.bindInput("radio", "w-key");
    Settings.bindInput("intercom", "w-ic-key");
  },

  hear() {
    const st = S.settings.settings, t = st.tts;
    return `<p>ATC, the other flights and your copilot come through a radio, as in a real aircraft.</p>
      <div class="row"><label>Speakers or headset<select id="w-out">${this.devices(S.devices.outputs || [], t.output_device)}</select></label></div>
      <p class="muted small">The voices are the LocalTC voice library: every controller with the accent of where they are
        (a 340 MB download, with the others). Until it's here, a simpler voice speaks.</p>
      <div class="row"><button type="button" class="btn small" id="w-hear">&#9654; Hear ATC</button>
        <span class="muted small">The mixer (the sliders at the top of the window) sets the volume of each.</span></div>`;
  },
  wire_hear() {
    $("#w-out").onchange = () => this.save("tts", "output_device", $("#w-out").value);
    $("#w-hear").onclick = async (e) => {
      e.target.disabled = true;
      try { await api("voice/preview", { accent: "gb" }); } catch (err) { fail(err); }
      e.target.disabled = false;
    };
  },

  copilot() {
    const st = S.settings.settings, on = st.crew.enabled !== false;
    const verbosity = [["quiet", "Quiet: only what's safety"], ["standard", "Standard: callouts, ATC relays and reminders"],
      ["chatty", "Chatty: also status updates and small talk"]];
    return `<p>A first officer beside you: it makes the callouts, runs the checklists, answers you on the intercom and, with the
      Copilot switch, works the radio with ATC. Do you want one?</p>
      <div class="wchoice">
        <button type="button" class="wcard ${on ? "current" : ""}" data-wcrew="on"><b>Fly with a copilot</b>
          <span class="muted small">Callouts, checklists and the intercom; the radio with ATC when you flip the Copilot switch.</span></button>
        <button type="button" class="wcard ${on ? "" : "current"}" data-wcrew="off"><b>Fly alone</b>
          <span class="muted small">No copilot. You can bring one in any time in Settings.</span></button>
      </div>
      ${on ? `<label class="check-row"><input type="checkbox" id="w-hands" ${st.crew.hands === "pm" ? "checked" : ""}> Let it work the aircraft's controls</label>
        <span class="hint">Its own side of the cockpit, by itself: the radios in standby, the transponder, the altimeter, the lights, the
          gear and flaps after takeoff, the altitude and heading ATC gives. Off: it says what's due and does only what you ask it
          to ("flaps 2"). Only in aircraft it knows; your side (the engines, the autopilot, flaps for takeoff and landing) it never
          touches either way.</span>
        <div class="row"><label>When the Copilot switch is on, it
          <select id="w-copilot"><option value="full" ${st.ui.copilot === "full" ? "selected" : ""}>works the whole radio: requests, check-ins, readbacks</option>
          <option value="assist" ${st.ui.copilot === "assist" ? "selected" : ""}>reads back and changes frequencies; you make the calls</option></select></label></div>
        <div class="row"><label>What it says by itself<select id="w-verbosity">${verbosity.map(([v, l]) =>
          `<option value="${v}" ${st.crew.verbosity === v ? "selected" : ""}>${l}</option>`).join("")}</select></label></div>` : ""}`;
  },
  wire_copilot() {
    $$("[data-wcrew]").forEach((b) => (b.onclick = async () => {
      if (await this.save("crew", "enabled", b.dataset.wcrew === "on")) this.render();
    }));
    const on = (id, fn) => { if ($(id)) $(id).onchange = fn; };
    on("#w-hands", (e) => this.save("crew", "hands", e.target.checked ? "pm" : "calls"));
    on("#w-copilot", () => this.save("ui", "copilot", $("#w-copilot").value));
    on("#w-verbosity", () => this.save("crew", "verbosity", $("#w-verbosity").value));
  },

  people() {
    const cur = S.settings.settings.crew.personality || "neutral";
    return `<p>Choose who's in the right seat. Each has a voice and a manner of their own; the safety calls are the standard
      ones whoever you pick.</p>
      <div class="wpeople">${(S.settings.personalities || []).map((p) => `<div class="wcard person ${p.id === cur ? "current" : ""}" data-person="${esc(p.id)}" role="button" tabindex="0">
        <b translate="no">${esc(p.name)}</b><span class="muted small">${esc(p.style)}</span><i class="small" translate="no">&ldquo;${esc(p.sample)}&rdquo;</i>
        <button type="button" class="wplay" data-hear="${esc(p.id)}" title="Hear ${esc(p.name)}">&#9654;</button></div>`).join("")}</div>`;
  },
  wire_people() {
    $$("[data-hear]").forEach((b) => (b.onclick = (e) => {
      e.stopPropagation();
      api("voice/crew_preview", { personality: b.dataset.hear }).catch(fail);
    }));
    $$("[data-person]").forEach((card) => {
      const pick = async () => {
        await this.save("crew", "personality", card.dataset.person);
        $$("[data-person]").forEach((x) => x.classList.toggle("current", x === card));
      };
      card.onclick = pick;
      card.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } };
    });
  },

  cabin() {
    const c = S.settings.settings.cabin || {}, on = !!c.enabled;
    return `<p>A cabin crew behind the flight deck door: boarding music and the welcome at the gate, the safety demonstration,
      the seatbelt sign, the drinks, the descent and the arrival, in the airline's own languages. They call you on the
      interphone, and answer when you start with "cabin": "cabin, could I get a coffee?". Do you want them?</p>
      <div class="wchoice">
        <button type="button" class="wcard ${on ? "current" : ""}" data-wcabin="on"><b>Fly with a cabin crew</b>
          <span class="muted small">On airline flights and in airliners. Change it any time in Settings.</span></button>
        <button type="button" class="wcard ${on ? "" : "current"}" data-wcabin="off"><b>No cabin crew</b>
          <span class="muted small">A quiet cabin. You can bring them in any time in Settings.</span></button>
      </div>
      ${on ? `<p class="small">Who leads the cabin? Their accent follows the airline: on Lufthansa, a German crew. Auto gives them a local name too.</p>
        <div class="wpeople">${[{ id: "auto", name: "A different one each flight", brief: "One of them, chosen for each flight", sample: "" },
          ...(S.settings.cabin_crew || [])].map((p) => `<div class="wcard person ${p.id === (c.crew || "auto") ? "current" : ""}" data-cabin-person="${esc(p.id)}" role="button" tabindex="0">
          <b translate="no">${esc(p.name)}</b><span class="muted small">${esc(p.brief)}</span>${p.sample ? `<i class="small" translate="no">&ldquo;${esc(p.sample)}&rdquo;</i>
          <button type="button" class="wplay" data-cabin-hear="${esc(p.id)}" title="Hear them">&#9654;</button>` : ""}</div>`).join("")}</div>` : ""}`;
  },
  wire_cabin() {
    $$("[data-wcabin]").forEach((b) => (b.onclick = async () => {
      if (await this.save("cabin", "enabled", b.dataset.wcabin === "on")) this.render();
    }));
    $$("[data-cabin-hear]").forEach((b) => (b.onclick = (e) => {
      e.stopPropagation();
      api("voice/cabin_preview", { crew: b.dataset.cabinHear }).catch(fail);
    }));
    $$("[data-cabin-person]").forEach((card) => {
      const pick = async () => {
        await this.save("cabin", "crew", card.dataset.cabinPerson);
        $$("[data-cabin-person]").forEach((x) => x.classList.toggle("current", x === card));
      };
      card.onclick = pick;
      card.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } };
    });
  },

  flight() {
    const ui = S.settings.settings.ui;
    return `<p>LocalTC clears you as filed: put in your SimBrief username and <b>New Flight</b> imports your latest plan, with
      your callsign, route and runways. You can type a plan in instead, or just press Start and fly.</p>
      <div class="row"><label>SimBrief username or Pilot ID<input id="w-simbrief" value="${esc(ui.simbrief_user)}" autocomplete="off" spellcheck="false"></label></div>
      <label class="check-row"><input type="checkbox" id="w-require-plan" ${ui.require_plan !== false ? "checked" : ""}> <span>Require a flight
        plan to start a flight. Off: press <b>Start</b> and fly, and <b>File Plan</b> gives ATC your plan whenever you have it.</span></label>
      <div class="wbox"><b>Each flight</b><ol class="small">
        <li>Load your aircraft in MSFS 2020 or 2024 or X-Plane 12, at a gate, cold and dark or ready to go.</li>
        <li><b>New Flight</b> imports your plan; then <b>Start</b>. The light turns green when the sim's connected.</li>
        <li>Tune COM1 and call clearance: "Request IFR to Denver". Read back what ATC gives you, and check in after each handoff.</li>
      </ol></div>
      <div class="wbox"><b>X-Plane 12</b>
        <p class="small">Version 12.1.4 or later, with nothing to install: LocalTC talks to X-Plane's own web API and reads its
          airports, procedures and gates from X-Plane's folder. While it's connected, X-Plane's own ATC can't retune your radios:
          call on LocalTC's push-to-talk key, not in X-Plane's ATC window. LocalTC's own traffic needs MSFS for now; in X-Plane,
          ATC sees X-Plane's AI or a traffic plugin's (LiveTraffic, for example).</p></div>`;
  },
  wire_flight() {
    $("#w-simbrief").onchange = () => this.save("ui", "simbrief_user", $("#w-simbrief").value.trim());
    $("#w-require-plan").onchange = (e) => requirePlan(e.target.checked);
  },

  traffic() {
    const on = !!S.settings.settings.traffic?.enabled;
    return `<p>The other aircraft around you: the sim's own traffic, or LocalTC's.</p>
      <div class="wbox wwarn"><b class="exp-badge">EXPERIMENTAL</b> <b class="exp-badge">MSFS ONLY</b>
        <p><b>LocalTC's traffic</b> (MSFS 2020 and 2024 only): the real flights around you, live from free ADS-B sources, flown in the sim with their
          airline's FSLTL model; the gates filled with the airlines that fly there; and ATC controlling them, holding them
          short or sending them around when you have the runway and stopping them to give way to you on the ground.</p>
        <p><b>It's still in progress:</b> now and then an aircraft stops somewhere odd, turns late or holds the others up.
          Each report you send in helps it along.</p>
        <p><b>Before you turn it on, turn off every other traffic</b>: MSFS's own (Options &rarr; General &rarr; Traffic: air
          traffic and parked aircraft off) and any traffic add-on (FSLTL's injector, AIG and the like). With both on you'll see
          aircraft twice.</p>
        <label class="check-row"><input type="checkbox" id="w-traffic" ${on ? "checked" : ""}> Turn on LocalTC's traffic</label></div>
      <p class="muted small"><b>With X-Plane</b> LocalTC adds no aircraft: ATC works with X-Plane's own traffic, or a traffic
        plugin's (LiveTraffic and the like). It sees them, takes the runways in use from them, spaces you with them and talks
        to them on the frequency, as it does with MSFS's own traffic.</p>
      <p class="muted small">FSLTL's free models give each aircraft its airline's colours; without them the sim's own models stand
        in. Turn it on or off any time in Settings &rarr; Traffic.</p>`;
  },
  wire_traffic() {
    $("#w-traffic").onchange = (e) => this.save("traffic", "enabled", e.target.checked);
  },

  done() {
    const st = S.settings.settings, v = st.voice;
    const who = (S.settings.personalities || []).find((p) => p.id === (st.crew.personality || "neutral"));
    const copilot = who && who.sex ? who.name : "your copilot";
    const ptt = v.ptt === "joystick" ? "your yoke or joystick button" : v.ptt === "enter" ? "the headset button" : keyLabel(v.ptt_key);
    // One sentence each way, so it's one sentence in every language ("Hold" alone was a holding pattern).
    const ic = st.crew.enabled && v.intercom_key ? keyLabel(v.intercom_key) : "";
    const named = who && who.sex;  // (one with a name, else "your copilot": a sentence of its own, for the grammar)
    const said = v.enabled
      ? (!ic ? `Hold ${ptt} to talk to ATC.` : named ? `Hold ${ptt} to talk to ATC, and ${ic} to talk to ${copilot}.`
        : `Hold ${ptt} to talk to ATC, and ${ic} to talk to your copilot.`)
      : (!ic ? "Type your calls to ATC." : named ? `Type your calls to ATC, and hold ${ic} to talk to ${copilot}.`
        : `Type your calls to ATC, and hold ${ic} to talk to your copilot.`);
    return `<div class="whero"><img src="/static/logo.svg" alt="" width="56" height="56"><h2>You're set</h2><p>${esc(said)}</p></div>
      <ul class="benefits small">
        <li><b>Talk like on a real radio.</b> Hold the key a moment before you speak and until you've finished, say your callsign, and read back what ATC gives you.</li>
        <li><b>ATC and the copilot aren't perfect.</b> When something goes wrong, send it in (Settings &rarr; Account &rarr; Support &amp; feedback): each report makes them better.</li>
        <li><b>The mixer</b> (the sliders at the top) sets the volume of ATC, the other flights, the copilot and your microphone.</li>
        <li><b>Settings</b> has all of this and more: the voices, the language models, the copilot's hands, checklists, LocalTC's traffic, the taxi guidance.</li>
      </ul>
      <div class="wbox" id="w-live-box">${this.live()}</div>`;
  },
  // Live Flights on the last page: the pilot's flight on the public map at localtc.tech/live, only after the dialog
  // that lists what's sent (Settings' own), and only with an account.
  live() {
    const a = S.account, sh = (a && a.sharing) || {};
    if (!a || !a.signed_in) {
      return `<label class="check-row disabled" title="Needs a LocalTC account"><input type="checkbox" id="w-live" disabled>
        <span>Show my flight on the public Live Flights map</span></label>
      <p class="muted small">Needs a free LocalTC account: sign in on the account page of this guide, or in Settings &rarr; Account.</p>`;
    }
    const on = sh.live_share === "flight" || sh.live_share === "always";
    return `<label class="check-row"><input type="checkbox" id="w-live" ${on ? "checked" : ""} ${sh.live_blocked ? "disabled" : ""}>
        <span>Show my flight on the public Live Flights map</span></label>
      <p class="muted small">Change it any time in Settings &rarr; Account. <a href="https://localtc.tech/live" target="_blank" rel="noopener">See the Live Flights map</a></p>`;
  },
  wire_done() {
    const box = $("#w-live-box");
    if (!box) return;
    if (!S.account && !this.accountAsked) {  // (Settings fetches it when it opens: the setup may come first)
      this.accountAsked = true;
      api("account").then((a) => { S.account = a; this.wire_done(); }).catch(() => {});
    }
    box.innerHTML = this.live();
    if ($("#w-live") && !$("#w-live").disabled) $("#w-live").onchange = (e) => {
      if (e.target.checked) { e.target.checked = false; Settings.liveDialog(); }
      else Settings.stopSharing();
    };
  },
};
$("#setup-next").onclick = () => (Setup.step === Setup.steps().length - 1 ? Setup.finish() : Setup.go(1));
$("#setup-back").onclick = () => Setup.go(-1);
$("#setup-skip").onclick = () => Setup.finish();
// However it's closed (finished, skipped, Esc), it's done: never shown by itself again, nor the welcome notes it holds
// or the language question (its first step).
$("#dlg-setup").addEventListener("close", () => {
  if (!Setup.shown) return;  // it never loaded: shown again next time
  if (S.state) { S.state.setup = false; S.state.welcome = false; S.state.whats_new = null; S.state.language_asked = true; }
  Popups.drop("welcome", "whatsnew", "language");
  api("settings", { settings: { ui: { setup_done: true, welcome_seen: true, language_asked: true, notes_seen: S.state?.version || "" } } }).catch(() => {});
});

/* ---------- New Flight ---------- */

const Flight = {
  fetched: null,
  /** Without a plan required ([ui] require_plan off), the plan is filed with ATC whenever it's ready: the flight
   * starts without one and goes on. */
  get filing() { return S.state?.require_plan === false; },
  label() {
    $("#btn-newflight").textContent = this.filing ? "File Plan" : "New Flight";
    $("#btn-newflight").title = this.filing ? "Give ATC your flight plan (SimBrief or typed in): the flight goes on" : "";
  },
  open() {
    const plan = S.state.plan;
    $("#plan-error").hidden = true;
    const running = S.state.status === "running" || S.state.status === "starting";
    $("#plan-title").textContent = this.filing ? "File Flight Plan" : "New Flight";
    $("#plan-start").hidden = this.filing;
    $("#plan-save").textContent = this.filing ? "File plan" : "Save plan";
    $("#plan-save").classList.toggle("primary", this.filing);
    $("#sb-user").value = S.state.simbrief_user || S.settings?.settings?.ui?.simbrief_user || localStorage.getItem("sbUser") || "";
    if (plan && plan.source === "manual") this.fill(plan);
    this.rules();
    this.fetched = null;
    $("#sb-result").hidden = true;
    this.sub(plan?.source === "manual" ? "manual" : "simbrief");
    $("#plan-note").textContent = this.filing
      ? (running ? "ATC has it at once; a clearance already given stands." : "ATC has it when you start the flight.")
      : (S.state.status === "running" ? "Starting a new flight ends the current one." : "");
    $("#dlg-flight").showModal();
  },
  fill(p) {
    for (const k of ["callsign", "aircraft", "origin", "destination", "alternate", "route"]) $(`#mp-${k}`).value = p[k] || "";
    $("#mp-rules").value = p.rules || "IFR";
    $("#mp-cruise").value = p.cruise_ft || "";
    this.rules();
  },
  /** VFR asks for less: no cruise, alternate or route, and the destination may be blank (a local flight). */
  rules() {
    const vfr = $("#mp-rules").value === "VFR";
    $$("#sub-manual .ifr-only").forEach((el) => { el.hidden = vfr; });
    $$("#sub-manual .vfr-only").forEach((el) => { el.hidden = !vfr; });
    $("#mp-destination").required = !vfr;
    $("#mp-destination").placeholder = vfr ? "blank = a local flight" : "e.g. KBFI";
  },
  sub(name) {
    this.mode = name;
    $$(".subtab").forEach((b) => b.classList.toggle("active", b.dataset.sub === name));
    $$("#dlg-flight .sub").forEach((s) => s.classList.toggle("active", s.id === `sub-${name}`));
  },
  async fetch() {
    const user = $("#sb-user").value.trim();
    const btn = $("#sb-fetch");
    btn.disabled = true; btn.textContent = "Fetching ...";
    $("#plan-error").hidden = true;
    try {
      const r = await api("flight/simbrief", { user });
      try { localStorage.setItem("sbUser", user); } catch {}
      this.fetched = r.plan;
      const p = r.plan;
      const alt = p.cruise_ft >= 18000 ? `FL${String(Math.round(p.cruise_ft / 100)).padStart(3, "0")}` : `${p.cruise_ft.toLocaleString()} ft`;
      $("#sb-result").innerHTML = `<h3>${esc(p.callsign)} &nbsp; ${esc(p.origin)} &rarr; ${esc(p.destination)}</h3>
        <div>${esc(p.aircraft)} ${p.registration ? "(" + esc(p.registration) + ")" : ""} &middot; cruise ${alt}${p.alternate ? " &middot; alternate " + esc(p.alternate) : ""}</div>
        <div class="muted small">${p.sid ? "SID " + esc(p.sid) + " &middot; " : ""}${p.star ? "STAR " + esc(p.star) + " &middot; " : ""}${p.dep_runway ? "departing " + esc(p.dep_runway) : ""}${p.arr_runway ? ", arriving " + esc(p.arr_runway) : ""} &middot; ${p.fixes.length} fixes</div>
        <div class="route">${esc(p.route)}</div>`;
      $("#sb-result").hidden = false;
    } catch (e) {
      $("#plan-error").textContent = e.message; $("#plan-error").hidden = false;
    } finally { btn.disabled = false; btn.textContent = "Fetch"; }
  },
  async save(start) {
    $("#plan-error").hidden = true;
    let body;
    if (this.mode === "simbrief") {
      if (!this.fetched) { $("#plan-error").textContent = "Fetch your SimBrief plan first."; $("#plan-error").hidden = false; return; }
      body = { plan: this.fetched };
    } else {
      body = Object.fromEntries(["callsign", "aircraft", "origin", "destination", "alternate", "route", "cruise", "rules"].map((k) => [k, $(`#mp-${k}`).value]));
    }
    body.start = start;
    body.file = this.filing;
    try {
      const r = await api("flight/plan", body);
      $("#dlg-flight").close();
      toast(start ? `Starting ${r.summary}` : r.filed ? `Plan filed with ATC: ${r.summary}` : `Plan saved: ${r.summary}`);
    } catch (e) { $("#plan-error").textContent = e.message; $("#plan-error").hidden = false; }
  },
};
$("#btn-newflight").onclick = () => Flight.open();
/** [ui] require_plan, from Settings or the setup guide: saved, and the button renamed at once. */
function requirePlan(on) {
  if (S.state) S.state.require_plan = on;
  Flight.label();
  return Settings.save("ui", "require_plan", on);
}
$$(".subtab").forEach((b) => (b.onclick = () => Flight.sub(b.dataset.sub)));
$("#sb-fetch").onclick = () => Flight.fetch();
$("#sb-user").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); Flight.fetch(); } });
$("#plan-save").onclick = () => Flight.save(false);
$("#mp-rules").onchange = () => Flight.rules();
$("#plan-start").onclick = () => Flight.save(true);

/* ---------- Dev mode ---------- */

const Dev = {
  event() {},  // raw events arrive here in dev mode; the log file has them too
};
// The dev Mark box: under the ATC log and on the Live Map (each its own).
document.querySelectorAll(".devbar").forEach((bar) => {
  const input = bar.querySelector(".note-text"), mark = bar.querySelector(".note-mark");
  mark.onclick = async () => {
    const text = input.value.trim();
    try { await api("dev/note", { text }); input.value = ""; toast("Marked in the recording"); } catch (e) { fail(e); }
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") mark.click(); });
  bar.querySelector(".note-export").onclick = () => exportSession();
});
async function exportSession(session) {
  try {
    toast("Packing the session ...");
    const r = await api("dev/export", session ? { session } : {});
    toast(`Saved ${r.path} (${r.size_mb} MB)`);
  } catch (e) { fail(e); }
}

/* ---------- push-to-talk keys: browser key codes -> the names LocalTC uses (pynput) ---------- */

const KEYS = {
  ControlRight: "ctrl_r", ControlLeft: "ctrl_l", AltRight: "alt_r", AltLeft: "alt_l", ShiftRight: "shift_r", ShiftLeft: "shift_l",
  CapsLock: "caps_lock", ScrollLock: "scroll_lock", Pause: "pause", Insert: "insert", Home: "home", End: "end",
  PageUp: "page_up", PageDown: "page_down", Delete: "delete", Space: "space", Tab: "tab", ContextMenu: "menu",
  MetaRight: "cmd_r", MetaLeft: "cmd", Enter: "enter", NumpadEnter: "enter", Backspace: "backspace", NumLock: "num_lock",
  PrintScreen: "print_screen", ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right",
  MediaPlayPause: "media_play_pause", MediaStop: "media_stop", MediaTrackNext: "media_next",
  MediaTrackPrevious: "media_previous", AudioVolumeMute: "media_volume_mute", AudioVolumeUp: "media_volume_up",
  AudioVolumeDown: "media_volume_down",
  NumpadAdd: "num_add", NumpadSubtract: "num_subtract", NumpadMultiply: "num_multiply", NumpadDivide: "num_divide",
  NumpadDecimal: "num_decimal",
};
// Any key: a named one, a function key, the keypad's, a character as this keyboard types it (a letter, a digit, a
// sign: matched by its key whatever the layout, Shift or Ctrl), else the key's own code ("vk_186").
const onMac = () => S.state?.platform === "darwin";
// A Mac's own key codes, for the keys that type no character by themselves there (an accent waiting for its letter).
const MAC_CODES = { Backquote: 50, Minus: 27, Equal: 24, BracketLeft: 33, BracketRight: 30, Backslash: 42, Semicolon: 41,
  Quote: 39, Comma: 43, Period: 47, Slash: 44, IntlBackslash: 10, NumpadEqual: 81 };
// Caps Lock can't be held there (macOS only tells its light), and the keypad's Enter is a key of its own.
const MAC_FIRST = { CapsLock: null, NumpadEnter: "vk_76" };
function keyName(e) {
  if (onMac() && e.code in MAC_FIRST) return MAC_FIRST[e.code];
  if (KEYS[e.code]) return KEYS[e.code];
  let m = /^F(\d{1,2})$/.exec(e.code);
  if (m && Number(m[1]) <= 24) return `f${m[1]}`;
  m = /^Numpad(\d)$/.exec(e.code);
  if (m) return `num_${m[1]}`;
  if (e.key && [...e.key].length === 1 && e.key.trim()) return e.key.toLowerCase();
  m = /^Key([A-Z])$/.exec(e.code);
  if (m) return m[1].toLowerCase();
  m = /^Digit(\d)$/.exec(e.code);
  if (m) return m[1];
  if (onMac()) return MAC_CODES[e.code] === undefined ? null : `vk_${MAC_CODES[e.code]}`;
  if (e.keyCode > 0 && e.keyCode < 255) return `vk_${e.keyCode}`;
  return null;
}
// A yoke or joystick button as people say it: "Button 4, controller 1" (not "joystick:0:button:3").
function joyLabel(name) {
  const m = /^joystick:(\d+):button:(\d+)$/.exec(name || "");
  return m ? `Button ${Number(m[2]) + 1}, controller ${Number(m[1]) + 1}` : (name || "none");
}
function keyLabel(name) {
  const labels = { ctrl_r: "Right Ctrl", ctrl_l: "Left Ctrl", alt_r: "Right Alt", alt_l: "Left Alt", shift_r: "Right Shift",
    shift_l: "Left Shift", caps_lock: "Caps Lock", scroll_lock: "Scroll Lock", page_up: "Page Up", page_down: "Page Down",
    cmd_r: "Right Win", cmd: "Left Win", menu: "Menu", space: "Space", tab: "Tab", enter: "Enter", backspace: "Backspace",
    num_lock: "Num Lock", print_screen: "Print Screen", up: "Up", down: "Down", left: "Left", right: "Right",
    num_add: "Num +", num_subtract: "Num -", num_multiply: "Num *", num_divide: "Num /", num_decimal: "Num ." };
  if (onMac()) Object.assign(labels, { cmd_r: "Right Cmd", cmd: "Left Cmd", alt_r: "Right Option", alt_l: "Left Option" });
  if (!name) return "none";
  if (labels[name]) return labels[name];
  if (/^num_\d$/.test(name)) return `Num ${name.slice(4)}`;
  if (/^vk_\d+$/.test(name)) return `Key ${name.slice(3)}`;
  return name.length === 1 ? name.toUpperCase() : name.replace(/^f(\d+)$/, "F$1").replace(/_/g, " ");
}

/** macOS: what it doesn't let LocalTC do yet (hear keys, use the microphone), with the way to allow it. */
async function macAccess() {
  const boxes = document.querySelectorAll(".mac-access");
  if (!onMac() || !boxes.length) return;
  let p;
  try { p = await api("permissions"); } catch { return; }
  const row = (pane, text) => `<div class="row"><span class="small error">${text}</span>
    <button type="button" class="btn small" data-pane="${pane}">Open System Settings</button></div>`;
  const rows = (["denied", "unknown"].includes(p.keys) ? row("keys", `macOS doesn't let LocalTC hear your keys while the sim is in front: allow ${esc(p.app)} under Input Monitoring, then start LocalTC again.`) : "")
    + (p.microphone === "denied" ? row("microphone", `macOS doesn't let LocalTC use the microphone: allow ${esc(p.app)} under Microphone, then start LocalTC again.`) : "");
  for (const box of boxes) {
    box.innerHTML = rows;
    box.querySelectorAll("[data-pane]").forEach((b) => { b.onclick = () => api("permissions/open", { which: b.dataset.pane }).catch(fail); });
  }
}

/** On a Mac, a microphone or headset connected (AirPods put in) or gone while its list is on the page: the list follows.
 *  LocalTC looks at macOS' own list, so asking costs next to nothing when nothing has changed. */
async function followDevices() {
  const lists = [["#s-mic", "inputs", true], ["#w-mic", "inputs", false], ["#s-out", "outputs", true], ["#w-out", "outputs", false]]
    .filter(([id]) => $(id)?.offsetParent);
  if (!onMac() || document.hidden || !lists.length) return;
  let now;
  try { now = await api("devices"); } catch { return; }
  if (now.error || JSON.stringify(now) === JSON.stringify(S.devices)) return;
  S.devices = now;
  for (const [id, kind, marks] of lists) {
    const box = $(id);
    if (!box) continue;
    const chosen = box.value;
    box.innerHTML = deviceOptions(now[kind] || [], chosen, marks);
  }
}
setInterval(followDevices, 3000);

/* ---------- Logbook ---------- */

const Logbook = {
  map: null,
  player: null,
  async load() {
    const body = $("#logbook-body");
    try { this.render(await api("logbook")); } catch (e) { body.innerHTML = `<div class="error">${esc(e.message)}</div>`; }
  },
  render(r) {
    const t = r.totals;
    const hm = (min) => (min == null ? "—" : `${Math.floor(min / 60)}:${String(Math.round(min % 60)).padStart(2, "0")}`);
    const day = (iso) => new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
    const stat = (v, k) => `<div class="stat"><b>${v}</b><span>${k}</span></div>`;
    if (this.map) { this.map.map.remove(); this.map = null; }
    $("#logbook-body").innerHTML = `
      <div class="stats">
        ${stat(t.flights, "flights")}${stat(t.air_hours, "hours flown")}${stat(t.airports.length, "airports")}
        ${stat(t.distance_nm.toLocaleString(), "nm")}${stat(t.average_landing_fpm == null ? "—" : `${t.average_landing_fpm}`, "avg landing fpm")}
        ${stat(t.readback_accuracy == null ? "—" : `${Math.round(t.readback_accuracy * 100)}%`, "readbacks right")}
        ${S.account?.signed_in && r.flights.length ? '<button class="btn small lb-wrapped" id="lb-wrapped" title="A week, a month or a year of your flying, as a story">Wrapped</button>' : ""}
      </div>
      ${r.flights.length ? '<div class="lb-map" id="lb-map" aria-label="Map of every flight in the logbook"></div>' : ""}
      ${r.flights.length ? `<table class="lb"><thead><tr><th>Date</th><th>Flight</th><th>Route</th><th>Air</th><th>Block</th><th>Landing</th><th></th></tr></thead><tbody>
        ${r.flights.map((f) => `<tr data-route="${esc(`${f.origin}>${f.destination}`)}" title="${esc([f.aircraft, f.departure_gate && `from ${f.departure_gate}`, f.arrival_gate && `to ${f.arrival_gate}`, f.max_alt_ft && `max ${f.max_alt_ft.toLocaleString()} ft`, `${f.distance_nm} nm`].filter(Boolean).join(" · "))}">
          <td>${esc(day(f.started_at))}</td><td class="mono">${esc(f.callsign || "—")}</td>
          <td class="mono">${esc(f.origin || "?")} → ${esc(f.destination || "?")}${f.landed ? "" : ' <span class="muted small">(no landing)</span>'}</td>
          <td class="mono">${hm(f.air_min)}</td><td class="mono">${hm(f.block_min)}</td>
          <td class="mono">${f.landing_vs_fpm == null ? "—" : `${f.landing_vs_fpm} fpm`}</td>
          <td class="lb-actions">${f.has_recording ? `<button class="btn small" data-replay="${esc(f.id)}" title="Watch the flight again: the map and the radio, in step">&#9654; Replay</button>`
              : '<span class="muted small" title="The recording of this flight is not on this computer (recording was off, or it was deleted)">no recording</span>'}
            ${f.has_recording && S.account?.signed_in ? (f.replay_uploaded_at
              ? `<button class="linkbtn up on" data-unshare="${esc(f.id)}" title="The replay is in your account (localtc.tech and the phone). Click to remove it from the account.">&#9729;&#9654;</button>`
              : `<button class="linkbtn up" data-share="${esc(f.id)}" title="Upload the replay (the track and the radio transcript, no audio) so it plays on localtc.tech and your phone">Upload</button>`) : ""}
            ${S.account?.signed_in ? `<button class="linkbtn up${f.share_url ? " on" : ""}" data-card="${esc(f.id)}" title="${f.share_url ? "Shared: anyone with the link sees this flight's card" : "Share this flight: a public card with the route and the numbers"}">${f.share_url ? "Shared" : "Share flight"}</button>` : ""}
            <span class="sync ${f.synced_at ? "on" : ""}" title="${f.synced_at ? "In your account" : "Only on this computer"}">${f.synced_at ? "&#9729;" : ""}</span>
            ${f.has_recording ? `<button class="linkbtn" data-rebuild="${esc(f.id)}" title="Measure this line again from its recording: times, landing rate, distance, aircraft">Rebuild</button>` : ""}
            <button class="linkbtn" data-del="${esc(f.id)}" title="Delete from this computer">&times;</button></td></tr>`).join("")}
      </tbody></table>` : `<p class="muted pad">No flights yet. Every live flight gets a line here when it ends: airports, times, the landing.</p>`}
      <p class="muted small pad">The logbook is kept on this computer (${t.flights} flight${t.flights === 1 ? "" : "s"}).
        An optional account in Settings can copy it to localtc.tech.</p>`;
    $$("[data-del]").forEach((b) => (b.onclick = (e) => {
      e.stopPropagation();
      if (confirm("Delete this flight from the logbook on this computer?")) api("logbook/delete", { id: b.dataset.del }).then((v) => this.render(v)).catch(fail);
    }));
    $$("[data-rebuild]").forEach((b) => (b.onclick = (e) => {
      e.stopPropagation();
      if (!confirm("Measure this flight again from its recording? Its times, landing rate, distance and aircraft are replaced.")) return;
      b.disabled = true;
      b.textContent = "Rebuilding ...";
      api("logbook/rebuild", { id: b.dataset.rebuild }).then((v) => { this.render(v); toast("Rebuilt from the recording"); })
        .catch((err) => { fail(err); b.disabled = false; b.textContent = "Rebuild"; });
    }));
    $$("[data-replay]").forEach((b) => (b.onclick = (e) => { e.stopPropagation(); this.replay(b.dataset.replay); }));
    $$("[data-share]").forEach((b) => (b.onclick = (e) => {
      e.stopPropagation();
      b.disabled = true;
      b.textContent = "Uploading ...";
      api("replay/upload", { id: b.dataset.share }).then((v) => { this.render(v); toast("Replay uploaded: it plays on localtc.tech and your phone"); })
        .catch((err) => { fail(err); b.disabled = false; b.textContent = "Upload"; });
    }));
    $$("[data-unshare]").forEach((b) => (b.onclick = (e) => {
      e.stopPropagation();
      if (confirm("Remove this flight's replay from your account? It still plays here.")) api("replay/remove", { id: b.dataset.unshare }).then((v) => this.render(v)).catch(fail);
    }));
    $$("[data-card]").forEach((b) => (b.onclick = (e) => { e.stopPropagation(); this.share(r.flights.find((f) => f.id === b.dataset.card)); }));
    if ($("#lb-wrapped")) $("#lb-wrapped").onclick = () => this.wrapped();
    if (!r.flights.length) return;
    // Every flight on a map; a click on a route marks its rows, a click on a row shows its route.
    const pick = (o, d) => $$("#logbook-body tr[data-route]").forEach((tr) => tr.classList.toggle("picked", tr.dataset.route === `${o}>${d}`));
    this.map = new FlightsMap($("#lb-map"), { tiles: S.state.map_tiles !== false, onRoute: pick });
    this.map.show(FlightsMap.summarize(r.flights));
    $$("#logbook-body tr[data-route]").forEach((tr) => (tr.onclick = () => {
      const [o, d] = tr.dataset.route.split(">");
      pick(o, d);
      this.map.focus(o, d);
    }));
  },
};

// A flight to rewatch (replayplayer.js): built from its recording by the app the first time, then kept.
Object.assign(Logbook, {
  async replay(id) {
    $("#logbook-body").hidden = true;
    $("#replay-page").hidden = false;
    $("#replay-note").textContent = "Loading the flight ...";
    this.closePlayer();
    try {
      const r = await api(`replay?id=${encodeURIComponent(id)}`);
      $("#replay-note").textContent = "Space plays and pauses, J and K go to the previous and next call, the arrows skip 10 seconds.";
      this.player = new ReplayPlayer($("#replay-player"), r, { tiles: S.state.map_tiles !== false });
      setTimeout(() => this.player?.fit(), 0);
    } catch (e) {
      $("#replay-note").textContent = "";
      fail(e);
      this.back();
    }
  },
  closePlayer() {
    if (this.player) { this.player.destroy(); this.player = null; }
  },
  back() {
    this.closePlayer();
    $("#replay-page").hidden = true;
    $("#logbook-body").hidden = false;
    this.map?.fit();
  },
});
$("#replay-back").onclick = () => Logbook.back();

// Sharing a flight (a public card at localtc.tech/f/...) and Wrapped: sharecard.js and wrapped.js, the
// website's own files, through the account.
Object.assign(Logbook, {
  model: null,
  async share(f) {
    if (!f) return;
    this.model = this.model || await import("/static/cardmodel.js");
    let moments = [], names = {};
    if (f.has_recording) {
      try {
        const r = await api(`replay?id=${encodeURIComponent(f.id)}`);
        moments = this.model.moments(r.radio);
        names = this.model.airportNames(r.airports);
      } catch (_) { /* no quote to pick from, then */ }
    }
    const toDataUrl = (blob) => new Promise((ok) => { const fr = new FileReader(); fr.onload = () => ok(fr.result); fr.readAsDataURL(blob); });
    ShareCard.dialog({
      base: "/static/", moments, shared: f.share_url, slug: f.share_url ? f.share_url.split("/").pop() : null,
      replay: !!(f.has_recording || f.replay_uploaded_at),
      card: (quote) => this.model.flightCard(f, { quote, names }),
      share: (quote, replay) => api("share", { id: f.id, quote, names, replay }),
      putImage: async (slug, blob) => api("share/image", { slug, png: await toDataUrl(blob) }),
      unshare: () => api("share/remove", { id: f.id }),
      onClose: () => this.load(),
    });
  },
  wrappedView: null,
  wrapped() {
    $("#logbook-body").hidden = true;
    $("#wrapped-page").hidden = false;
    if (!this.wrappedView) {
      const toDataUrl = (blob) => new Promise((ok) => { const fr = new FileReader(); fr.onload = () => ok(fr.result); fr.readAsDataURL(blob); });
      const q = (r) => new URLSearchParams({ period: r.period, from: r.from, to: r.to, tz: r.tz, label: r.label });
      this.wrappedView = new WrappedView($("#wrapped-view"), {
        base: "/static/",
        load: (r) => api(`wrapped?${q(r)}`),
        share: (r) => api("wrapped/share", Object.fromEntries(q(r))),
        timeline: (period, tz) => api(`wrapped/timeline?${new URLSearchParams({ period, tz })}`),
        putImage: async (slug, blob) => api("share/image", { slug, png: await toDataUrl(blob) }),
      });
      this.wrappedView.open("month", -1);
    }
  },
});
$("#wrapped-back").onclick = () => {
  Logbook.wrappedView?.stop();
  $("#wrapped-page").hidden = true;
  $("#logbook-body").hidden = false;
  Logbook.map?.fit();
};

/* ---------- Settings ---------- */

/** EXPERIMENTAL traffic control's last status, in a line. */
/** LocalTC's traffic now, in a line or two (Settings). */
function trafficStatus(s) {
  if (!s || s.mode === "off") return "";
  const still = s.static ?? 0, gates = Math.max(0, s.parked - still);  // (only there to fill a stand, and real ones at theirs)
  const parts = [`${s.live + gates} real flights (${gates} at their gates)`, `${still} static`];
  if (s.source) parts.push(`positions from ${s.source}`);
  parts.push(s.fsltl ? "FSLTL models" : "the sim's models (FSLTL isn't installed)");
  if (s.light_models === 0) parts.push("no light aircraft or business jet models installed, so the GA ramps stay empty");
  const recent = (s.recent || []).slice(0, 4);
  return `<br><b>Now:</b> ${esc(parts.join(", "))}.${s.note ? `<br><b style="color:var(--amber)">${esc(s.note)}</b>` : ""}` +
    `${recent.length ? `<br><span class="muted">${recent.map(esc).join("<br>")}</span>` : ""}`;
}

/** The copilot's personality: a select of them (crew/personalities.py), with the chosen one's manner and a line. */
function personalityRow(list, current, idPrefix = "s-crew") {
  const cur = current || "neutral";
  return `<div class="row"><label>Copilot's personality<select id="${idPrefix}-personality">${(list || []).map((p) =>
    // translate="no": put into the language here, piece by piece (as a whole it is no text the dictionary has).
    `<option value="${esc(p.id)}" translate="no" ${p.id === cur ? "selected" : ""}>${esc(p.name)}${p.sex ? ` (${I18n.t(p.sex === "F" ? "she" : "he")})` : ""}${p.brief ? ` · ${esc(I18n.t(p.brief))}` : ""}</option>`).join("")}</select>
    <span class="hint" id="${idPrefix}-persona-hint">${personalityHint(list, cur)}</span></label>
    <div><button type="button" class="btn small" id="${idPrefix}-preview">&#9654; Preview</button></div></div>`;
}
function personalityHint(list, id) {
  const p = (list || []).find((x) => x.id === id);
  return p ? `${esc(p.style)} <i translate="no">&ldquo;${esc(p.sample)}&rdquo;</i>` : "";  // (its words: aviation English)
}

const Settings = {
  seenJobs: new Set(),
  async load() {
    const body = $("#settings-body");
    try {
      const [s, m, d, c, v] = await Promise.all([api("settings"), api("models"), api("devices"),
        api("cloud").catch(() => null), api("tts").catch(() => null)]);
      S.settings = s; S.models = m; S.devices = d; S.cloud = c; S.tts = v;
      this.render();
    } catch (e) { body.innerHTML = `<div class="error">${esc(e.message)}</div>`; }
  },
  async save(section, key, value) {
    try {
      const changes = typeof key === "string" ? { [key]: value } : key;
      const r = await api("settings", { settings: { [section]: changes } });
      if (S.settings) Object.assign(S.settings.settings[section], changes);
      if ($("#restart-bar")) $("#restart-bar").hidden = !r.restart;
      if ($("#saved-note")) {
        $("#saved-note").textContent = "Saved";
        setTimeout(() => ($("#saved-note").textContent = ""), 1500);
      }
      return true;
    } catch (e) { fail(e); return false; }
  },
  async refreshModels() {
    S.models = await api("models");
    this.render();
  },
  statusOf(kind) { return S.models.status.find((x) => x.kind === kind); },
  // Cloud language models: optional, off by default, recommended for quality. Keys go to the system's credential
  // store through the app and never come back to the page.
  hasCloud(st) {
    if (!st.cloud?.enabled) return false;
    return (S.cloud?.providers || []).some((p) => this.cloudServiceEnabled(st, p) && this.cloudServiceReady(p));
  },
  cloudServiceEnabled(st, p) {
    return !st.cloud.disabled.includes(p.id) && (p.subscription || p.custom || st.cloud.order.includes(p.id));
  },
  cloudServiceReady(p) {
    if (p.subscription) return S.cloud.chatgpt?.state === "connected";
    return p.custom ? p.set_up : p.has_key;
  },
  chatgptControls(chatgpt, cloud) {
    const state = chatgpt.state;
    const busy = ["signing-in", "cancelling", "disconnecting"].includes(state);
    const ready = state === "connected";
    const efforts = [["model", "Model default"],
      ["none", "None"], ["minimal", "Minimal"], ["low", "Low"], ["medium", "Medium"], ["high", "High"],
      ["xhigh", "Extra high"], ["max", "Maximum"]];
    const effortOptions = (selected) => efforts.map(([value, label]) =>
      `<option value="${value}" ${value === selected ? "selected" : ""}>${esc(label)}</option>`).join("");
    const statuses = {
      connected: "Connected", disconnected: "Not connected", consent: "Plan usage needs approval",
      unreadable: "Saved connection unavailable", unsupported: "Available on Windows",
      "signing-in": "Finish signing in in your browser…", cancelling: "Cancelling…", disconnecting: "Disconnecting…",
    };
    return `<div id="cloud-chatgpt">
        <div class="small muted">Use your ChatGPT plan for eligible AI requests.</div>
        <div class="small" role="status">${esc(statuses[state] || "Not connected")}${chatgpt.detail ? ` · ${esc(chatgpt.detail)}` : ""}</div>
        <div class="cloud-key">
          ${(!busy && ["connected", "disconnected", "consent"].includes(state)) ? `<button class="btn small" data-chatgpt-action="sign-in">${ready ? "Sign in again" : "Sign in with ChatGPT"}</button>` : ""}
          ${state === "signing-in" ? '<button class="btn small" data-chatgpt-action="cancel">Cancel</button>' : ""}
          ${ready ? '<button class="btn small" data-cloud-test="chatgpt-plan">Test connection</button>' : ""}
          ${["connected", "consent", "unreadable"].includes(state) ? '<button class="btn small" data-chatgpt-action="disconnect">Disconnect</button>' : ""}
          ${state !== "unsupported" ? '<a class="small" href="https://chatgpt.com/settings/usage" target="_blank" rel="noopener noreferrer">Manage usage</a>' : ""}
        </div>
        <div class="small cloud-test" id="cloud-test-chatgpt-plan" role="status"></div>
        ${state === "unsupported" ? "" : `<form class="chatgpt-model-settings" id="chatgpt-model-settings">
          <div class="chatgpt-model-fields">
            <label class="chatgpt-model-name">Model name<input id="chatgpt-model" value="${esc(cloud.chatgpt_model)}" maxlength="200" spellcheck="false" required></label>
            <label class="chatgpt-effort">ATC effort<select id="chatgpt-atc-effort">${effortOptions(cloud.chatgpt_atc_effort)}</select></label>
            <label class="chatgpt-effort">Copilot / crew effort<select id="chatgpt-crew-effort">${effortOptions(cloud.chatgpt_crew_effort)}</select></label>
            <button type="submit" class="btn small">Save settings</button>
            ${ready ? '<button type="button" id="chatgpt-load-models" class="btn small" aria-controls="chatgpt-model-picker" aria-expanded="false">Load available models</button>' : ""}
          </div>
          <label class="chatgpt-model-picker" id="chatgpt-model-picker" hidden>Available models<select id="chatgpt-models" size="6"></select></label>
        </form>
        <div class="small muted" id="chatgpt-model-status" role="status">Save to apply from the next flight. Test connection uses the saved settings.</div>`}
      </div>`;
  },
  cloudCard(st) {
    const c = S.cloud;
    if (!c) return "";
    const on = !!st.cloud?.enabled;
    const chatgpt = c.chatgpt || { state: "unsupported" };
    const kinds = { free: ["Free key", ""], required: ["Paid key", "muted"], optional: ["Your own", ""] };
    const enabled = (p) => this.cloudServiceEnabled(st, p);
    const ready = (p) => enabled(p) && this.cloudServiceReady(p);
    const live = Object.fromEntries((c.live || []).map((r) => [r.route.split("/")[0], r]));
    const state = (p) => {
      const r = live[p.id];
      if (!enabled(p)) return '<span class="mstatus muted">disabled</span>';
      if (r?.dead) return `<span class="mstatus missing">${esc(r.dead)}</span>`;
      if (r?.resting_s) return `<span class="mstatus missing">resting ${r.resting_s} s</span>`;
      if (r?.ok) return `<span class="mstatus ok">&#10003; ${r.ok} answers</span>`;
      if (ready(p)) return '<span class="mstatus ok">ready</span>';
      if (p.subscription) return '<span class="mstatus muted">needs ChatGPT sign-in</span>';
      return p.custom ? '<span class="mstatus muted">needs an address and a model</span>' : '<span class="mstatus muted">needs a key</span>';
    };
    return `<div class="card" id="cloud-card" data-section="models">
        <h3>Cloud language model <span class="rec-badge">Recommended for quality</span></h3>
        <p class="muted small">A large model in the cloud understands your calls and words ATC's and the copilot's replies far
          better than one small enough to run beside the sim, and it's given the whole flight (the route, every clearance,
          the ATIS, what was said) where the model on this PC gets only the essentials. Off unless you turn it on: while it's
          on, what you say and your flight's details go to the service answering. One that's
          busy, out of allowance or down steps aside and the next answers.</p>
        <label class="check-row"><input type="checkbox" id="s-cloud" ${on ? "checked" : ""}> Use cloud language models (from the next flight)</label>
        <label class="check-row"><input type="checkbox" id="s-cloud-local" ${st.cloud?.local_fallback ? "checked" : ""}> When every cloud service fails, the model on this PC answers (if Ollama is running)</label>
        ${c.via ? `<p class="small">This flight's last answer came from <b>${esc(c.via)}</b>.</p>` : ""}
        <details class="cloud-services" ${this.cloudOpen?.has("_all") ? "open" : ""} data-cloud-fold="_all">
          <summary><b>Services</b> <span class="muted small">${c.providers.filter(ready).length} of ${c.providers.length} ready</span></summary>
        <div class="cloud-list">${c.providers.map((p) => `<details class="cloud-row" data-provider="${p.id}" data-cloud-fold="${p.id}" ${this.cloudOpen?.has(p.id) ? "open" : ""}>
          <summary class="cloud-name"><b>${esc(p.name)}</b> ${p.subscription ? '<span class="cloud-kind">Subscription</span>' : `<span class="cloud-kind ${kinds[p.key][1]}">${kinds[p.key][0]}</span>`} ${state(p)}</summary>
          <div class="cloud-body">
            <label class="check-row"><input type="checkbox" data-cloud-enabled="${esc(p.id)}" ${enabled(p) ? "checked" : ""} ${p.subscription && chatgpt.state === "unsupported" ? "disabled" : ""}> Use ${esc(p.name)} for cloud requests</label>
            ${p.subscription ? this.chatgptControls(chatgpt, st.cloud) : `${p.custom ? this.customCloud(p) : `<div class="small muted">${esc(p.note)} ${p.signup ? `<a href="${esc(p.signup)}">Get a key</a>` : ""}</div>
            <div class="small muted">Models, in order: ${p.models.map(esc).join(", ")}</div>`}
          <div class="cloud-key"><input type="password" autocomplete="off" spellcheck="false"
              placeholder="${p.has_key ? "Key saved: paste a new one to replace it" : p.id === "cloudflare" ? "ACCOUNT_ID:API_TOKEN" : p.custom ? "Its API key, if it needs one" : "Paste your API key"}" data-key="${p.id}">
            <button class="btn small" data-key-save="${p.id}">Save</button>${p.has_key ? `<button class="btn small" data-key-clear="${p.id}">Remove</button>` : ""}
            <button class="btn small" data-cloud-test="${p.id}" ${ready(p) ? "" : "disabled"}>Test</button></div>
          <div class="small cloud-test" id="cloud-test-${p.id}"></div>`}</div></details>`).join("")}</div>
        </details>
        <p class="muted small">Service changes apply from the next flight. Only enabled services can answer or act as a fallback.
          Change the provider order and configured models in the settings file ([cloud] order, models).</p>
      </div>`;
  },
  // Your own service speaking the OpenAI chat-completions API: its address, its models and a name (the key below, kept
  // with the others in the system's credential store).
  customCloud(p) {
    return `<div class="small muted">Any service that speaks the OpenAI chat-completions API: OpenAI, OpenRouter, Together,
        DeepInfra, your company's gateway, or LM Studio, vLLM or llama.cpp's server on this PC or your network. Tried first.</div>
      <div class="cloud-custom">
        <label>Address<input type="text" id="cloud-custom-url" spellcheck="false" value="${esc(p.url || "")}" placeholder="https://api.openai.com/v1"></label>
        <label>Models, first to last<input type="text" id="cloud-custom-models" spellcheck="false" value="${esc(p.models.join(", "))}" placeholder="gpt-4.1-mini, gpt-4.1"></label>
        <label>Name<input type="text" id="cloud-custom-name" value="${esc(p.label || "")}" placeholder="Your own (OpenAI-compatible)"></label>
        <button class="btn small" id="cloud-custom-save">Save</button>
      </div>
      <div class="small muted">The address up to and including the version (".../v1"). http:// only on this PC or your network.</div>`;
  },
  // Who speaks for ATC and the copilot: the LocalTC voice library (Kokoro on this PC, each region in its accent), with
  // an accent to hear, Piper standing in until it's downloaded; and the voices of the language the copilot talks in.
  /** A Mac beside X-Plane: everything that saves its CPU and memory at once (models.PROFILES' "least"). */
  leastPart(st) {
    const on = st.tts.light && !st.llm.enabled;
    return `<div class="master-row"><div><b>Least load on this Mac</b><div class="muted small">The simpler voices, and no language
        model on this Mac: ATC understands standard phraseology only, unless a cloud model is on. From the next flight.</div></div>
      ${on ? '<span class="mstatus ok">&#10003; In use</span>' : '<button type="button" class="btn small" id="s-least">Use it</button>'}</div>`;
  },
  voicesPart(st) {
    const v = S.tts;
    if (!v) return "";
    const by = Object.fromEntries((v.providers || []).map((p) => [p.id, p]));
    const state = (id) => {
      const p = by[id];
      if (!p) return "";
      if (!p.ready) return `<span class="mstatus missing">${esc(p.why)}</span>`;
      if (p.resting_s) return `<span class="mstatus missing">resting ${p.resting_s} s (${esc(p.last_error)})</span>`;
      const speed = p.latency_ms != null ? ` · ${p.latency_ms} ms a line, ${p.rtf}× real time` : "";
      return `<span class="mstatus ok">&#10003; ${p.ok ? `${p.ok} lines` : "ready"}${speed}</span>`;
    };
    const lib = v.library, kjob = (v.jobs || {}).kokoro, lang = v.language, ljob = (v.jobs || {}).voice_lang;
    const piper = this.statusOf("voice");
    const libState = lib.package ? `<span class="mstatus missing">${esc(lib.package)}</span>`
      : !lib.installed ? `<button class="btn small primary" id="s-kokoro-get" ${kjob?.state === "running" ? "disabled" : ""}>Download (${lib.size_mb} MB)</button>`
      : state("kokoro") || '<span class="mstatus ok">&#10003; Downloaded</span>';
    this.accent ??= lib.here || "fr";
    // The language's own voices: the copilot speaks with the best of its sex, ATC and the cabin crew with the rest
    // (the voice library's where it speaks the language well, the pack's Piper voices beside them and in their place).
    const langRow = !lang ? "" : `<div class="voice-row"><div><b translate="no">${esc(lang.native)}</b> <span class="muted small">Its own
          voices, for your copilot, ATC and the cabin crew when they speak it: each a voice of their own.</span></div>
          <div>${["F", "M"].map((sex) => `<button class="btn small" data-preview-lang="${sex}" ${lang.installed || (lang.kokoro && lib.installed) ? "" : "disabled"}>&#9654; ${sex === "F" ? "Woman" : "Man"}</button>`).join(" ")}
            ${lang.installed ? '<span class="mstatus ok">&#10003; installed</span>'
            : `<span class="mstatus missing">${lang.count} voices not downloaded</span> <button class="btn small" data-install="voice_lang" ${ljob?.state === "running" ? "disabled" : ""}>Download (${lang.size_mb} MB)</button>`}</div></div>
        <div class="progress" id="p-voice_lang" hidden><div></div></div>`;
    return `<p class="sub-h">Voices</p>
      <div class="voice-list">
        <div class="voice-row"><div><b>The LocalTC voice library</b> <span class="muted small">Every controller, the ATIS,
          the other crews and your copilot, each with the accent of where they're from: French in Paris, Japanese in Tokyo,
          Australian in Sydney, an Air France crew French wherever it flies. All on this PC.</span></div>
          <div>${libState}</div></div>
        <div class="progress busy" id="p-kokoro" hidden><div></div></div>
        <div class="row"><label>Hear an accent<select id="s-accent">${lib.accents.map((a) => `<option value="${esc(a.id)}" ${a.id === this.accent ? "selected" : ""}>${esc(a.name)}</option>`).join("")}</select></label>
          <button class="btn small" id="s-accent-play">&#9654; Preview</button></div>
        ${langRow}
      </div>
      ${onMac() ? `<label class="check-row"><input type="checkbox" id="s-tts-light" ${st.tts.light ? "checked" : ""}> Simpler voices (Piper): about a ninth of the work for the CPU, less natural. From the next flight</label>` : ""}
      <div class="small voices-status">
        ${v.text_only ? `<div class="mstatus missing">${v.text_only} lines this flight had no voice (text only)</div>` : ""}
        <div class="muted">${lib.installed ? "If the library can't speak a line, a simpler voice (Piper) does; with neither, it's text."
          : "Until the library is downloaded, a simpler voice (Piper) speaks, with the same accents."}</div>
        ${piper && !piper.installed ? '<div><span class="mstatus missing">Piper not downloaded</span> <button class="btn small" data-install="voice">Download</button></div>' : ""}
        <div class="progress" id="p-voice" hidden><div></div></div>
      </div>`;
  },
  // One box per key: clicked, it takes the next keyboard key or yoke/joystick button pressed (LocalTC reads the
  // controllers itself, as during a flight). A key replaces the button and a button the key. The radio's key
  // also says which kind it is (the push-to-talk switch); joystick buttons as MSFS names them, joystick:<device>:button:<n>.
  INPUTS: { radio: ["ptt_key", "ptt_joystick"], intercom: ["intercom_key", "intercom_joystick"], cabin: ["cabin_key", "cabin_joystick"] },
  inputLabel(role) {
    const v = S.settings.settings.voice, [key, joy] = this.INPUTS[role];
    if (role === "radio") return v.ptt === "joystick" ? joyLabel(v.ptt_joystick) : v.ptt === "enter" ? "none" : keyLabel(v.ptt_key);
    return v[joy] ? joyLabel(v[joy]) : keyLabel(v[key]);
  },
  inputBox(role, id, label) {
    return `<div class="row"><span>${esc(label)}</span>
      <button type="button" class="keycap keybind" id="${id}" title="Click, then press a key or a yoke or joystick button">${esc(this.inputLabel(role))}</button>
      <span class="muted small" id="${id}-hint">Click it, then press a key or a yoke or joystick button.</span></div>`;
  },
  bindInput(role, id) {
    const box = $(`#${id}`), hint = $(`#${id}-hint`);
    if (!box) return;
    if (role === "radio") macAccess();
    const [key, joy] = this.INPUTS[role];
    let listening = null;  // the capture under way: { stop }
    const done = (text = "Click it, then press a key or a yoke or joystick button.") => {
      if (!listening) return;
      document.removeEventListener("keydown", listening.onKey, true);
      listening = null;
      box.classList.remove("listening");
      box.textContent = this.inputLabel(role);
      hint.textContent = text;
    };
    const take = async (changes, text) => {
      try {
        await api("settings", { settings: { voice: changes } });
        Object.assign(S.settings.settings.voice, changes);
        if (role === "radio") {
          if (S.state.ptt) Object.assign(S.state.ptt, { mode: changes.ptt, key: changes.ptt_key ?? S.state.ptt.key, joystick: changes.ptt_joystick ?? S.state.ptt.joystick });
          $("#help-ptt").textContent = this.inputLabel("radio");
        }
        if ($("#restart-bar")) $("#restart-bar").hidden = true;
      } catch (err) { fail(err); }
      done(text);
    };
    box.onclick = async (e) => {
      e.preventDefault();
      if (listening) { done(); return; }
      const me = {};
      me.onKey = (ev) => {
        ev.preventDefault(); ev.stopPropagation();
        if (ev.code === "Escape") { done(); return; }
        const name = keyName(ev);
        if (!name) { toast(`${ev.code} can't be a push-to-talk key`, true); return; }
        take(role === "radio" ? { ptt: "keyboard", ptt_key: name } : { [key]: name, [joy]: "" });
      };
      listening = me;
      box.classList.add("listening");
      box.textContent = "press a key or button";
      hint.textContent = onMac() ? "Esc cancels. Pick one the sim doesn't use (Right Cmd, F13, a spare button ...)."
        : "Esc cancels. Pick one the sim doesn't use (Right Ctrl, F13, Scroll Lock, a spare button ...).";
      document.addEventListener("keydown", me.onKey, true);
      try {
        const r = await api("joystick/detect", {});
        if (listening !== me) return;  // a key came first, or cancelled
        if (!r.button) { done("Nothing pressed in 15 s: click it, then press a key or button."); return; }
        take(role === "radio" ? { ptt: "joystick", ptt_joystick: r.button } : { [joy]: r.button, [key]: "" },
          `Got it: button ${r.number + 1} on ${r.device}.`);
      } catch (err) {
        if (listening === me) done();
      }
    };
  },
  bindCloud() {
    const on = (id, ev, fn) => $(id)?.addEventListener(ev, fn);
    this.chatgptPickerEvents?.abort();
    this.chatgptPickerEvents = null;
    on("#s-cloud", "change", (e) => this.save("cloud", "enabled", e.target.checked));
    on("#chatgpt-model-settings", "submit", async (event) => {
      event.preventDefault();
      const button = event.submitter || $("#chatgpt-model-settings button[type=submit]");
      const input = $("#chatgpt-model");
      const status = $("#chatgpt-model-status");
      const model = input.value.trim();
      if (!model || /\s/.test(model)) {
        status.textContent = "Enter a model name without spaces.";
        input.focus();
        return;
      }
      button.disabled = true;
      if (await this.save("cloud", { chatgpt_model: model, chatgpt_atc_effort: $("#chatgpt-atc-effort").value,
        chatgpt_crew_effort: $("#chatgpt-crew-effort").value })) {
        input.value = model;
        status.textContent = "Model settings saved. Test the connection now or use them from the next flight.";
        $("#cloud-test-chatgpt-plan").textContent = "";
      }
      button.disabled = false;
    });
    const picker = $("#chatgpt-model-picker"), modelsButton = $("#chatgpt-load-models");
    const list = $("#chatgpt-models"), modelStatus = $("#chatgpt-model-status");
    const closePicker = (message = "Save to apply from the next flight. Test connection uses the saved settings.") => {
      this.chatgptPickerEvents?.abort();
      this.chatgptPickerEvents = null;
      picker.hidden = true;
      modelsButton.setAttribute("aria-expanded", "false");
      modelStatus.textContent = message;
    };
    const chooseModel = () => {
      if (!list.value) return;
      const input = $("#chatgpt-model");
      input.value = list.value;
      closePicker("Model selected. Save settings to apply it.");
      input.focus();
    };
    on("#chatgpt-models", "click", (event) => {
      // Native listboxes can dispatch clicks to the select itself. Leave its scrollbar alone.
      if (event.target.tagName === "OPTION" || event.clientX < list.getBoundingClientRect().left + list.clientLeft + list.clientWidth) {
        chooseModel();
      }
    });
    on("#chatgpt-models", "keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        chooseModel();
      } else if (event.key === "Escape") {
        event.preventDefault();
        closePicker();
        modelsButton.focus();
      }
    });
    on("#chatgpt-load-models", "click", async () => {
      if (!picker.hidden) { closePicker(); return; }
      const button = modelsButton, status = modelStatus;
      button.disabled = true;
      status.textContent = "Loading models…";
      try {
        const { models } = await api("cloud/chatgpt/models", {});
        if (!list.isConnected) return;
        list.replaceChildren(...models.map(({ label, slug }) => new Option(label === slug ? slug : `${label} (${slug})`, slug)));
        list.selectedIndex = -1;
        list.size = Math.max(2, Math.min(6, models.length));
        status.textContent = models.length ? `${models.length} available. Choose a model or enter its name.` : "No models were listed for this account.";
        if (models.length) {
          picker.hidden = false;
          button.setAttribute("aria-expanded", "true");
          this.chatgptPickerEvents = new AbortController();
          const dismissOutside = (event) => {
            if (!picker.contains(event.target) && !button.contains(event.target)) closePicker();
          };
          document.addEventListener("click", dismissOutside, { signal: this.chatgptPickerEvents.signal });
          document.addEventListener("focusin", dismissOutside, { signal: this.chatgptPickerEvents.signal });
          list.focus();
        }
      } catch (err) { status.textContent = err.message; }
      finally { button.disabled = false; }
    });
    const renderCloud = () => {
      if ($("#cloud-card")) {
        const restart = $("#restart-bar")?.hidden === false;
        this.render();
        if (restart) $("#restart-bar").hidden = false;
      }
    };
    let savingService = false;
    $$('[data-cloud-enabled]').forEach((input) => (input.onchange = async () => {
      if (savingService) { input.checked = !input.checked; return; }
      savingService = true;
      const id = input.dataset.cloudEnabled;
      const { disabled, order } = S.settings.settings.cloud;
      const changes = { disabled: input.checked ? disabled.filter((pid) => pid !== id) : [...new Set([...disabled, id])] };
      if (input.checked && !order.includes(id) && id !== "chatgpt-plan" && id !== "custom") changes.order = [...order, id];
      if (await this.save("cloud", changes)) renderCloud();
      else input.checked = !input.checked;
      savingService = false;
    }));
    const refreshChatgpt = (status) => {
      S.cloud.chatgpt = status;
      renderCloud();
    };
    const pollChatgpt = () => {
      if (this.chatgptPoll || !["signing-in", "cancelling", "disconnecting"].includes(S.cloud?.chatgpt?.state)) return;
      this.chatgptPoll = setTimeout(async () => {
        try {
          const status = await api("cloud/chatgpt");
          if (status.state !== S.cloud.chatgpt.state || status.detail !== S.cloud.chatgpt.detail) refreshChatgpt(status);
        } catch (err) { fail(err); return; }
        finally { this.chatgptPoll = null; }
        if ($("#cloud-chatgpt")) pollChatgpt();
      }, 1000);
    };
    pollChatgpt();
    $$("[data-chatgpt-action]").forEach((b) => (b.onclick = async () => {
      b.disabled = true;
      try { refreshChatgpt(await api("cloud/chatgpt", { action: b.dataset.chatgptAction })); }
      catch (err) { fail(err); }
      finally { b.disabled = false; }
    }));
    const ttsRefresh = async (v) => { S.tts = v || await api("tts"); this.render(); };
    on("#s-kokoro-get", "click", async () => {
      try { await api("models/install", { kinds: ["kokoro"] }); toast("Downloading the voice library ..."); } catch (e) { fail(e); }
    });
    on("#s-accent", "change", (e) => { this.accent = e.target.value; });
    const preview = async (b, args) => {
      const label = b.innerHTML;
      b.disabled = true; b.textContent = "Speaking ...";
      try { await api("voice/preview", args); } catch (err) { fail(err); }
      finally { b.disabled = false; b.innerHTML = label; }
    };
    on("#s-accent-play", "click", (e) => preview(e.currentTarget, { accent: $("#s-accent").value }));
    $$("[data-preview-lang]").forEach((b) => (b.onclick = () => preview(b, { language: S.tts.language.code, sex: b.dataset.previewLang })));
    on("#s-cloud-local", "change", (e) => this.save("cloud", "local_fallback", e.target.checked));
    this.cloudOpen ??= new Set();
    $$("[data-cloud-fold]").forEach((d) => d.addEventListener("toggle", () => {
      this.cloudOpen[d.open ? "add" : "delete"](d.dataset.cloudFold);  // stays as it was when the card is drawn again
    }));
    const refresh = (c) => { S.cloud = c; this.render(); };
    on("#cloud-custom-save", "click", async () => {
      const url = $("#cloud-custom-url").value.trim(), name = $("#cloud-custom-name").value.trim();
      const models = $("#cloud-custom-models").value.split(",").map((m) => m.trim()).filter(Boolean);
      if (url && !models.length) { toast("Give at least one model", true); return; }
      const problem = url && customUrlProblem(url);
      if (problem) { toast(problem, true); return; }
      try {
        await api("settings", { settings: { cloud: { custom_url: url, custom_models: models, custom_name: name } } });
        Object.assign(S.settings.settings.cloud, { custom_url: url, custom_models: models, custom_name: name });
        refresh(await api("cloud"));
        toast(url ? "Your service saved" : "Your service removed");
      } catch (e) { fail(e); }
    });
    $$("[data-key-save]").forEach((b) => (b.onclick = async () => {
      const id = b.dataset.keySave, key = $(`[data-key="${id}"]`).value.trim();
      if (!key) { toast("Paste the key first", true); return; }
      try { refresh(await api("cloud/key", { provider: id, key })); toast("Key saved"); } catch (e) { fail(e); }
    }));
    $$("[data-key-clear]").forEach((b) => (b.onclick = async () => {
      try { refresh(await api("cloud/key", { provider: b.dataset.keyClear, key: "" })); toast("Key removed"); } catch (e) { fail(e); }
    }));
    $$("[data-cloud-test]").forEach((b) => (b.onclick = async () => {
      const id = b.dataset.cloudTest, out = $(`#cloud-test-${id}`);
      b.disabled = true; out.textContent = "Asking ...";
      try {
        const { results } = id === "chatgpt-plan" ? await api("cloud/chatgpt/test", {}) : await api("cloud/test", { provider: id });
        out.innerHTML = results.length ? results.map((r) => r.ok
          ? `<span class="ok">&#10003; ${esc(r.route)} answered in ${(r.ms / 1000).toFixed(1)} s</span>`
          : `<span class="bad">&#10007; ${esc(r.route)}: ${esc(r.detail)}</span>`).join("<br>") : "Nothing to test: it needs a key.";
      } catch (e) { out.textContent = e.message; }
      b.disabled = false;
    }));
  },
  render() {
    const st = S.settings.settings, m = S.models, cat = m.catalog, hw = m.hardware;
    const opt = (list, cur) => list.map((o) => `<option value="${esc(o.id)}" ${o.id === cur ? "selected" : ""}>${esc(o.label)}${o.tested ? "" : ""} — ${esc(o.speed)}, ${esc(o.quality)} (${o.size_mb >= 1000 ? (o.size_mb / 1000).toFixed(1) + " GB" : o.size_mb + " MB"})</option>`).join("");
    const llmIds = new Set(cat.llm.map((o) => o.id));
    const extra = (m.ollama.installed || []).filter((n) => !llmIds.has(n) && !llmIds.has(n.replace(/:latest$/, "")));
    const llmCur = st.llm.enabled ? st.llm.model : "__off";
    const devOpts = (list, cur) => deviceOptions(list, cur, true);
    const note = (list, id) => esc(list.find((o) => o.id === id)?.note || "");
    const status = (kind) => {
      const s = this.statusOf(kind);
      if (!s) return '<span class="mstatus muted">off</span>';
      return s.installed ? '<span class="mstatus ok">&#10003; installed</span>'
        : `<span class="mstatus missing">${esc(s.detail || "not downloaded")}</span> <button class="btn small" data-install="${kind}">Download</button>`;
    };
    const missing = m.status.filter((s) => !s.installed).length;
    const sections = [
      ["app", "App", "Language, appearance, the simulator, updates and developer mode."],
      ["account", "Account", "Your LocalTC account, the accounts and keys LocalTC reads from, and support."],
      ["models", "AI & models", "What listens, speaks and thinks, and how much your computer does."],
      ["atc", "ATC", "How the controllers work."],
      ["traffic", "Traffic", "The other aircraft around you."],
      ["crew", "Crew", "Your copilot, the cabin crew and the ground crew."],
      ["voice", "Voice & radio", "Your microphone and what you hear."],
    ].filter(([id]) => id !== "traffic" || !onMac());  // (LocalTC's traffic is MSFS's only)
    this.section = this.section || (missing ? "models" : "app");
    $("#settings-body").innerHTML = `
      <div class="setnav">
        <div class="setnav-row">
          <div class="seg" role="group" aria-label="Settings">${sections.map(([id, name]) => `<button class="btn small" data-section-tab="${id}">${esc(name)}</button>`).join("")}</div>
          <input id="s-find" type="search" placeholder="Find a setting" autocomplete="off" spellcheck="false">
        </div>
        <div class="muted small" id="s-section-about"></div>
      </div>
      <div class="muted pad" id="s-find-none" hidden>Nothing here matches.</div>
      <div class="card" data-section="models">
        <h3>Models</h3>
        <p class="muted small">Speech recognition and the voices. Bigger models hear better but answer more slowly. All run on
          this computer. The language models are in their own section, below.</p>
        ${componentsPart(m)}
        ${onMac() ? this.leastPart(st) : ""}
        <div class="row"><label>Speech recognition (Whisper)
          <select id="s-whisper"><option value="auto" ${st.voice.model === "auto" ? "selected" : ""}>Automatic (${esc(m.whisper_model)})</option>${opt(cat.whisper, st.voice.model)}</select>
          <span class="hint">${note(cat.whisper, st.voice.model === "auto" ? m.whisper_model : st.voice.model)}</span></label>
          <label style="flex:0 1 120px">Runs on<select id="s-device">${["auto", "cpu", onMac() ? "metal" : "cuda"].map((d) => `<option ${st.voice.device === d ? "selected" : ""} value="${d}">${{ auto: "Automatic", cpu: "CPU", cuda: "NVIDIA GPU", metal: "Apple GPU" }[d]}</option>`).join("")}</select></label>
          <div>${status("whisper")}</div></div>
        <div class="progress" id="p-whisper" hidden><div></div></div>
        ${onMac() ? `<span class="hint">Automatic is the CPU. The Apple GPU (experimental) hears a call with far less work for the CPU, but X-Plane draws with the same GPU: try both and keep the smoother one. If it fails, the CPU takes over.</span>` : ""}
        ${this.voicesPart(st)}
        ${missing ? `<div class="row"><button class="btn primary" id="s-install-all">Download everything missing</button><span class="muted small">Once; flights then work offline.</span></div>` : ""}
        <div class="muted small" id="job-msg"></div>
      </div>
      <div class="card" id="llm-card" data-section="models">
        <h3>Language models</h3>
        <p class="muted small">How ATC and the copilot understand what you say and word what they say back: the model on this
          PC, or a <a href="#cloud-card" class="jump">cloud model</a> (recommended for quality, below). LocalTC decides
          what each call needs: the model reads and words them, and everything it says is checked against the script.</p>
        <p class="sub-h">The model on this PC</p>
        <div class="row"><label>Language model (reads your calls)
          <select id="s-llm"><option value="__off" ${llmCur === "__off" ? "selected" : ""}>Off: grammar only (fastest, strict phrasing)</option>${opt(cat.llm, llmCur)}
          ${extra.map((n) => `<option value="${esc(n)}" ${n === llmCur ? "selected" : ""}>${esc(n)} (installed in Ollama, untested)</option>`).join("")}</select>
          <span class="hint">${note(cat.llm, st.llm.model)}${m.ollama.running ? "" : " Ollama isn't running."}</span></label>
          <div>${st.llm.enabled ? status("llm") : ""}</div></div>
        <div class="progress" id="p-llm" hidden><div></div></div>
        <label class="check-row"><input type="checkbox" id="s-cpu-only" ${st.llm.cpu_only ? "checked" : ""}> Run it on the CPU only: leaves the graphics card and its memory to the sim. Answers take several times longer (its timeouts are doubled). From the next flight</label>
        <div class="row"><label>After a flight, keep the language model loaded for
          <select id="s-keepalive">${["0", "5m", "30m", "1h", "24h"].map((v) => `<option value="${v}" ${st.llm.keep_alive === v ? "selected" : ""}>${{ "0": "Unload it at once", "5m": "5 minutes", "30m": "30 minutes", "1h": "1 hour", "24h": "All day" }[v]}</option>`).join("")}</select>
          <span class="hint">During a flight it always stays loaded: a model that has to load mid-flight misses the call. <span>${esc(m.ollama.loaded || "")}</span></span></label></div>
        <p class="sub-h">ATC</p>
        <label class="check-row"><input type="checkbox" id="s-beyond-facts" ${st.llm.beyond_facts ? "checked" : ""}> Let the model answer beyond the sim's data: its answers may use what it knows itself (a runway length, an airport's layout, what's usual), not only what the sim tells it. They can be wrong. It still never gives an instruction, and a clearance is still checked against the script</label>

        <p class="sub-h">Copilot</p>
        <p class="muted small">The copilot uses the same language model as ATC: the cloud model when it's on (a connection of
          its own, never holding up ATC), else the one on this PC. Its answers may use what a first officer would know
          beyond the sim and ATC (how a system works, what's usual); commands are still read back and checked. How long it
          and ATC wait for the model follows how quick it is on this PC.</p>
      </div>
      ${this.cloudCard(st)}

      <div class="card" data-section="voice">
        <h3>Push-to-talk</h3>
        <label class="check-row"><input type="checkbox" id="s-voice-on" ${st.voice.enabled ? "checked" : ""}> Talk to ATC with a microphone</label>
        ${this.inputBox("radio", "s-key", "Transmit key")}
        <div class="mac-access"></div>
        <div class="row"><label>Microphone<select id="s-mic">${devOpts(S.devices.inputs || [], st.voice.input_device)}</select></label></div>
      </div>

      <div class="card" data-section="voice">
        <h3>ATC voice</h3>
        <div class="row"><label>Speakers or headset<select id="s-out">${devOpts(S.devices.outputs || [], st.tts.output_device)}</select></label></div>
      </div>

      <div class="card" data-section="crew">
        <h3>Copilot</h3>
        <div class="row"><label>When the Copilot switch is on, it
          <select id="s-copilot"><option value="full" ${st.ui.copilot === "full" ? "selected" : ""}>works the whole radio: requests, check-ins, readbacks</option>
          <option value="assist" ${st.ui.copilot === "assist" ? "selected" : ""}>reads back and changes frequencies; you make the calls</option></select></label></div>
        <div class="master-row">
          <div><b>Intercom copilot</b><div class="muted small">Talk to the copilot on a key of its own. It works the aircraft for you
            ("flaps two", "gear down", "set heading 270", "squawk 4521"), makes the callouts, runs checklists and answers
            questions. Off: none of it, and only the radio copilot above.</div></div>
          <label class="toggle" title="Intercom copilot on or off"><input type="checkbox" id="s-crew" ${st.crew.enabled ? "checked" : ""}><span></span></label>
        </div>
        <div id="crew-opts" class="${st.crew.enabled ? "" : "off"}">
        ${this.inputBox("intercom", "s-ic-key", "Intercom key")}
        ${personalityRow(S.settings.personalities, st.crew.personality)}
        <div class="row" id="crew-voice-row" ${(st.crew.personality || "neutral") === "neutral" ? "" : "hidden"}>
          <label>Copilot's voice<select id="s-crew-sex">${["female", "male", "any"].map((s) => `<option value="${s}" ${st.crew.voice_sex === s ? "selected" : ""}>${{ female: "Female", male: "Male", any: "Either" }[s]}</option>`).join("")}</select></label>
          <label style="flex:0 1 120px">Voice<select id="s-crew-pick">${[0, 1, 2, 3, 4, 5, 6, 7].map((i) => `<option value="${i}" ${st.crew.voice_pick === i ? "selected" : ""}>${i + 1}</option>`).join("")}</select></label>
        </div>
        <span class="hint">The same voice reads back on the radio. Needs the multi-speaker ATC voice (LibriTTS). A personality changes only the routine and conversational lines: the safety calls (stall, overspeed, wind shear, minimums, "not cleared to land") keep their standard words for every one.</span>
        <div class="row"><label>What it says by itself<select id="s-crew-verbosity">
          <option value="quiet" ${st.crew.verbosity === "quiet" ? "selected" : ""}>Quiet: only what's safety (config, gear, not cleared to land, speed)</option>
          <option value="standard" ${st.crew.verbosity === "standard" ? "selected" : ""}>Standard: callouts, ATC relays and reminders</option>
          <option value="chatty" ${st.crew.verbosity === "chatty" ? "selected" : ""}>Chatty: also status updates and small talk (never below 10,000 ft)</option></select></label></div>
        <label class="check-row"><input type="checkbox" id="s-crew-first" ${st.crew.talks_first !== false ? "checked" : ""}> Talks to you first: the greeting, reminders, what it heard, offers. Off: it only answers you</label>
        <label class="check-row"><input type="checkbox" id="s-crew-checklists" ${st.crew.checklists !== "off" ? "checked" : ""}> Checklists: offered when each is due. Off: only when you ask for one</label>
        <label class="check-row"><input type="checkbox" id="s-crew-callouts" ${st.crew.callouts !== false ? "checked" : ""}> Callouts: "eighty knots", "rotate", "positive rate", "minimums" and the rest</label>
        <span class="hint">Warnings (gear, flaps, speed, "not cleared to land") are always said.</span>
        <label class="check-row"><input type="checkbox" id="s-crew-hands" ${st.crew.hands === "pm" ? "checked" : ""}> Let it work the aircraft's controls: its own side by itself (the radios in standby, the transponder, the altimeter, lights, gear and flaps after takeoff, the altitude and heading ATC gives). Off: it says what's due and does only what you ask it to</label>
        <span class="hint">Your side (parking brake, engines, the autopilot, flaps for takeoff and landing) it never touches: it tells you when something's missed. Say "quiet please" or "keep me posted" to change how much it talks mid-flight.</span>

        </div>
      </div>

      <div class="card" data-section="crew">
        <h3>Cabin crew</h3>
        <div class="master-row">
          <div><b>Cabin crew</b><div class="muted small">A cabin manager who makes the announcements, calls you on the
            interphone and answers on their own key, on the CABIN and CAB buttons beside the transmission box, or when you
            start with "cabin" on the intercom: "could I get a coffee?", "prepare for landing", "tell the passengers ...",
            "are we on time?". Only on airline flights and in airliners.</div></div>
          <label class="toggle" title="Cabin crew on or off"><input type="checkbox" id="s-cabin" ${st.cabin.enabled ? "checked" : ""}><span></span></label>
        </div>
        <div id="cabin-opts" class="${st.cabin.enabled ? "" : "off"}">
        ${this.inputBox("cabin", "s-cab-key", "Cabin key")}
        <div class="row"><label>Who leads the cabin<select id="s-cabin-crew">
          <option value="auto" ${(st.cabin.crew || "auto") === "auto" ? "selected" : ""}>A different one each flight</option>
          ${(S.settings.cabin_crew || []).map((p) =>  // (translate="no": put together here, its manner in the language)
            `<option value="${esc(p.id)}" translate="no" ${st.cabin.crew === p.id ? "selected" : ""}>${esc(p.name)} (${I18n.t(p.sex === "F" ? "she" : "he")}) · ${esc(I18n.t(p.brief))}</option>`).join("")}</select></label>
          <button type="button" class="btn small" id="s-cabin-hear">Hear them</button></div>
        <div class="row"><label>Cabin incidents<select id="s-cabin-incidents" title="Occasional problems in the cabin for you to decide on, played by the cabin crew. When they come depends on the flight, and a replay has the same ones.">${[
          ["off", "Off"], ["rare", "Rare"], ["normal", "Normal"], ["frequent", "Frequent"]]
          .map(([v, t]) => `<option value="${v}" ${(st.cabin.incidents || "off") === v ? "selected" : ""}>${t}</option>`).join("")}</select></label></div>
        <span class="hint" ${this.hasCloud(st) ? "hidden" : ""}>Needs a cloud language model. Without one, they use the script's words.</span>
        <span class="hint">Their name and accent follow the airline: on Lufthansa a German crew, on Air France a French one, each announcing in the airline's languages, then in yours (the copilot's language). To you they always talk in yours.</span>
        <label class="check-row"><input type="checkbox" id="s-cabin-announcements" ${st.cabin.announcements ? "checked" : ""}> Announcements: boarding, the welcome, the seatbelt sign, the descent and the arrival</label>
        <label class="check-row"><input type="checkbox" id="s-cabin-safety" ${st.cabin.safety_demo ? "checked" : ""}> Safety demonstration during the taxi out, with this aircraft's exits</label>
        <label class="check-row"><input type="checkbox" id="s-cabin-service" ${st.cabin.service ? "checked" : ""}> Food and drink: a call to the flight deck first, then the trolley</label>
        <label class="check-row"><input type="checkbox" id="s-cabin-interphone" ${st.cabin.interphone ? "checked" : ""}> Calls to the flight deck: boarding complete, cabin secure for takeoff and landing</label>
        <label class="check-row"><input type="checkbox" id="s-cabin-chime" ${st.cabin.chime ? "checked" : ""}> Cabin chime: before an announcement, and when the seatbelt sign changes</label>
        <label class="check-row"><input type="checkbox" id="s-cabin-music" ${st.cabin.boarding_music ? "checked" : ""}> Boarding music: quietly in the cabin while people get on and off</label>
        <span class="hint" translate="no">Music: "Airport Lounge", "Lobby Time", "Bossa Antigua", "Smooth Lovin", "Easy Lemon", "Jazz Brunch", "George Street Shuffle", "Laid Back Guitars", "Cool Vibes", "Breaktime", Kevin MacLeod (incompetech.com), licensed under Creative Commons: By Attribution 3.0. Chime: "Airplane Chime Sound Effect" by Sharelk (CC0).</span>
        </div>
      </div>

      <div class="card msfs-only" data-section="crew">
        <h3>Ground crew</h3>
        <div class="master-row">
          <div><b>Ground crew</b><div class="muted small">The turnaround and the push by voice, with no menus: on the ramp
            frequency, or on the intercom starting with "ramp": "catering, fuel and a GPU please", "what's still outstanding?",
            "cancel catering", "pushback, nose left". The cabin crew look after boarding and deboarding. MSFS only for now:
            with X-Plane there's no ground crew yet.</div></div>
          <label class="toggle" title="Ground crew on or off"><input type="checkbox" id="s-ground" ${st.ground.enabled ? "checked" : ""}><span></span></label>
        </div>
        <div id="ground-opts" class="${st.ground.enabled ? "" : "off"}">
        <div class="row"><label>Ramp frequency</label> <b class="mono">119.990</b></div>
        <span class="hint">The same at every airport. Say "tune ramp" and the copilot sets it.</span>
        <div class="row"><label>What they say by themselves<select id="s-ground-verbosity">${[
          ["quiet", "Only what needs you"], ["standard", "When each service is done"], ["chatty", "Everything"]]
          .map(([v, t]) => `<option value="${v}" ${st.ground.verbosity === v ? "selected" : ""}>${t}</option>`).join("")}</select></label></div>
        <div class="row"><label>Without GSX<select id="s-ground-nogsx">${[
          ["standalone", "The sim's own tug and jetway"], ["tell", "Just say there's no GSX"], ["off", "No ground crew"]]
          .map(([v, t]) => `<option value="${v}" ${st.ground.without_gsx === v ? "selected" : ""}>${t}</option>`).join("")}</select></label></div>
        <span class="hint" ${this.hasCloud(st) ? "hidden" : ""}>Needs a cloud language model. Without one, they understand the grammar's phrases only.</span>
        <div class="row"><label>Turnaround schedule<select id="s-turn-mode">${[
          ["off", "Off"], ["advisory", "Times and reminders only"], ["realistic", "Realistic: services keep to their slots"]]
          .map(([v, t]) => `<option value="${v}" ${(st.turnaround?.mode || "realistic") === v ? "selected" : ""}>${t}</option>`).join("")}</select></label></div>
        <label class="check-row"><input type="checkbox" id="s-ground-clearance" ${st.ground.wait_for_clearance ? "checked" : ""}> Hold the push until ATC has cleared it</label>
        </div>
      </div>

      <div class="card" data-section="atc">
        <h3>ATC</h3>
        <label class="check-row"><input type="checkbox" id="s-strict" ${st.atc.strict_callsign ? "checked" : ""}> Readbacks must include the callsign</label>
        <label class="check-row"><input type="checkbox" id="s-fpln-rwy" ${st.atc.enforce_fpln_runways ? "checked" : ""}> Enforce FPLN runway assignments: ATC gives the flight plan's departure and arrival runways. Off: the runways in use, from the ATIS</label>
        <label class="check-row"><input type="checkbox" id="s-real-gates" ${st.atc.real_gates !== false ? "checked" : ""}> Real gate names: gates as the airport numbers them (E9, not the scenery's 88), and international flights to international gates. Downloaded from OpenStreetMap and kept; off: the scenery's names</label>
        <div class="row"><label>ATIS source<select id="s-atis-source">${[
            ["hybrid", "Real world: the airport's real ATIS, else LocalTC's from its real METAR, the simulator's only where there's neither (recommended)"],
            ["sim", "Simulator only: LocalTC's ATIS from the sim's weather, nothing downloaded"],
          ].map(([v, t]) => `<option value="${v}" ${({real: "hybrid"}[st.atc.atis_source] || st.atc.atis_source || "hybrid") === v ? "selected" : ""}>${t}</option>`).join("")}</select>
          <span class="hint">The real ATIS is the FAA's digital ATIS (atis.info) in the US; elsewhere it's the airport's own digital ATIS from ATIS.guru, at about 560 airports in 68 countries (its letter, runways and approaches; the weather is the real METAR's).
            The METAR is aviationweather.gov's; only the airport codes are sent. Once you're at or near an airport, the weather the sim has there wins over any real-world
            report, so ATC never gives you conditions you aren't flying in; the ATIS says when the two differ. Each ATIS shows
            where it's from and how old it is. Takes effect on the next flight.</span></label></div>
        <label class="check-row"><input type="checkbox" id="s-online" ${st.atc.online_integration ? "checked" : ""}> VATSIM/IVAO controller integration: on the ATC tab you choose Only LocalTC, VATSIM hybrid or IVAO hybrid for each flight. With a network, its controllers on your route are looked up each minute, the copilot tells you when one covers your airspace and the frequency to set on COM1, and LocalTC's ATC stays quiet while you're on theirs. Where nobody covers you, LocalTC's ATC takes over again. The choice can be changed in flight too, and applies at once</label>
        <label class="check-row"><input type="checkbox" id="s-own-radio" ${st.atc.own_radio ? "checked" : ""}> LocalTC's own radio, for flying beside VATSIM or IVAO: LocalTC's ATC gets a frequency of its own, a third radio shown in place of COM1 at the top (click it to type one in, or click a frequency on the ATC tab). LocalTC hears you whichever COM your aircraft transmits on and never touches the aircraft's radios, so they stay free for the network (unicom, guard). The copilot, and a handoff you read back, change LocalTC's radio. Takes effect on the next flight</label>
        <label class="check-row msfs-only"><input type="checkbox" id="s-taxi-ribbon" ${st.atc.taxi_guide ? "checked" : ""}> Taxi guidance: green arrows on the ground along the route ground gave you, a red stop bar short of a runway you aren't cleared onto or across. LocalTC puts its arrows in the sim's Community folder when you turn this on; they show from the sim's next start</label>
        <label class="check-row msfs-only"><input type="checkbox" id="s-sim-panel" ${st.ui.sim_panel !== false ? "checked" : ""}> LocalTC button on the sim's toolbar: the radio log and the radios in a window inside the sim, for VR. Its package goes in the sim's Community folder; the button shows from the sim's next start, with LocalTC running</label>
      </div>

      <div class="card msfs-only" data-section="traffic">
        <h3>Traffic</h3>
        <div class="master-row"><div><b>LocalTC's traffic</b> <span class="exp-badge">EXPERIMENTAL</span> <span class="exp-badge">MSFS ONLY</span>
          <div class="muted small">On: the real flights around you (live from free ADS-B sources) fly in the sim with their own
            airline's FSLTL model, the gates fill with the airlines that fly there, as busy as the airport is at that hour, and
            ATC controls them: sent around or held short when you have the runway, stopped to give way to you on the ground,
            and the gate you're given kept clear. <b>Turn MSFS's own air traffic and parked aircraft off</b>
            (Options &gt; General &gt; Traffic) or both are there. Off: MSFS's traffic as it is. With X-Plane this does
            nothing: ATC works with X-Plane's own traffic, or a traffic plugin's.
            <span id="traffic-status">${trafficStatus(S.state.traffic_control)}</span></div></div>
          <label class="toggle" title="LocalTC's traffic on or off"><input type="checkbox" id="s-traffic" ${st.traffic?.enabled ? "checked" : ""}><span></span></label>
        </div>
        <div id="traffic-opts" class="${st.traffic?.enabled ? "" : "off"}">
          ${(() => {
            const t = st.traffic || {};
            const fill = t.parked === false ? "none" : t.parked_fill === "fixed" ? "fixed" : "auto";
            const pick = (cur, list) => [...new Set([...list, cur])].sort((x, y) => x - y)
              .map((n) => `<option value="${n}" ${n === cur ? "selected" : ""}>${n}</option>`).join("");
            return `<div class="row"><label>Static aircraft on the ramps<select id="s-traffic-parked">${[["auto", "Auto: as busy as the airport is at that hour"],
              ["fixed", "Fixed: always the most below"], ["none", "None"]].map(([v, label]) =>
              `<option value="${v}" ${v === fill ? "selected" : ""}>${label}</option>`).join("")}</select></label>
              <label>Up to<select id="s-traffic-max-parked">${pick(t.max_parked ?? 30, [5, 12, 20, 30, 40, 60, 80])}</select></label></div>
            <div class="row"><label>Parked airliners at the gates<select id="s-traffic-gates">${[["auto", "Auto: as busy as the airport is at that hour, never every gate"],
              ["fixed", "Fixed: always the most below"], ["none", "None: the real aircraft only"]].map(([v, label]) =>
              `<option value="${v}" ${v === (t.gates || "auto") ? "selected" : ""}>${label}</option>`).join("")}</select></label>
              <label>Up to<select id="s-traffic-max-gates">${pick(t.max_gates ?? 30, [5, 12, 20, 30, 40, 60, 80])}</select></label></div>
            <span class="hint">Auto goes by the airport's size, the local time there (busy mornings and evenings, a quiet night) and how busy the live traffic shows it today.</span>
            <span class="hint">At the gates, Auto counts the real aircraft already there and always leaves a quarter of the gates free for the arrivals and you.</span>
            <span class="hint">The first “Up to” is every static aircraft, on the ramps and at the gates together; the second, how many of them at the gates at most. Real flights at their gates are never counted in it.</span>
            <span class="hint">LocalTC manages the real aircraft itself: how many by the sim's frame rate, and which by where you are, with arrivals, departures and the gates all kept in. Static aircraft cost frames too: fewer if it suffers. From the next flight.</span>
            <div class="row"><label>Today's real departures, replayed<select id="s-traffic-replay">${[["auto", "Auto: where the live feed has nobody moving on the ground"],
              ["on", "On: at every airport"], ["off", "Off"]].map(([v, label]) =>
              `<option value="${v}" ${v === (t.replay_departures || "auto") ? "selected" : ""}>${label}</option>`).join("")}</select></label></div>
            <span class="hint">Most airports' receivers don't hear the aircraft on the ground, so nothing pushes back or taxis out there. There, the flights that really left the airport today come back 75 minutes later: at a gate 45 minutes before their push, with their own callsign, aircraft, livery and destination, then pushed back, taxied and flown out on their real track. From OpenSky and the live feed, no account.</span>
            <label class="check-row"><input type="checkbox" id="s-traffic-vehicles" ${t.ground_vehicles ? "checked" : ""}> Ground vehicles: ops cars, tugs, buses and trucks driving about the airport you're at; one crossing a runway asks the tower first (MSFS 2024)</label>
            <label class="check-row"><input type="checkbox" id="s-traffic-jetways" ${t.jetways ? "checked" : ""}> Jetways for the traffic at the gates (experimental, MSFS 2024)</label>
            <span class="hint">Each airliner at a gate is parked by the sim's own ATC, so the gate's jetway comes to it, and the sim picks the gate. The arrivals LocalTC lands taxi in to the gate the sim gives them, and a departure's jetway goes back before its push. From the next aircraft made.</span>
            <div class="row"><label>With VATSIM or IVAO<select id="s-traffic-network">${[["off", "Off: the network's aircraft only"],
              ["static", "Static aircraft: parked at the gates and on the ramps, nothing moving"], ["all", "All of it: the live flights too"]].map(([v, label]) =>
              `<option value="${v}" ${v === (t.with_network || "off") ? "selected" : ""}>${label}</option>`).join("")}</select></label></div>
            <span class="hint">For flights with VATSIM or IVAO hybrid chosen on the ATC tab. Only you see LocalTC's aircraft: the network's controllers and other pilots don't. A static one goes when a pilot of the network comes to its stand. Applies at once, in flight too.</span>`;
          })()}
        </div>
      </div>

      <div class="savebar"><span class="muted small" title="${esc(S.settings.path)}">Changes save as you make them.</span><span class="small green" id="saved-note"></span>
        <span id="restart-bar" hidden><button class="btn small primary" id="s-restart">Restart flight to apply</button></span></div>`;
    // What isn't about flying (it was the gear's dialog): the same tab, sections of their own, before the save bar.
    $("#settings-body .savebar").insertAdjacentHTML("beforebegin", `
      <div class="card" id="s-language-card" data-section="app">
        <h3>Language</h3>
        ${Language.picker("s")}
      </div>


      <div class="card" data-section="account">
        <h3>Third party</h3>
        <p class="muted small">Accounts LocalTC reads flight plans from. Nothing is sent anywhere else.</p>
        <div class="row"><label>SimBrief username or Pilot ID<input id="s-simbrief" value="${esc(st.ui.simbrief_user)}"
          placeholder="e.g. 1207576" autocomplete="off" spellcheck="false"></label>
          <div><button class="btn small" id="s-simbrief-fetch">Import latest plan</button></div></div>
        <span class="hint">Your Pilot ID is on the SimBrief Account Settings page. <b>New Flight</b> uses this too.</span>
        <label class="check-row"><input type="checkbox" id="s-require-plan" ${st.ui.require_plan !== false ? "checked" : ""}> <span>Require a
          flight plan to start a flight (<b>New Flight</b>: the plan, then the flight). Off: <b>Start</b> flies without one, and
          <b>File Plan</b> gives ATC your plan whenever you have it, the flight going on.</span></label>
      </div>

      <div class="card" data-section="app">
        <h3>Appearance</h3>
        <div class="row theme-row">${THEMES.map(([v, label]) => `<button type="button" class="theme-pick${(st.ui.theme || "radio") === v ? " on" : ""}" data-theme-pick="${v}" title="${label}">
          <span class="swatch sw-${v}"><i></i><i></i><i></i></span><span>${label}</span></button>`).join("")}</div>
      </div>

      <div class="card" data-section="app">
        <h3>Sim</h3>
        <div class="row"><label>Connect to<select id="s-source"><option value="live" ${st.ui.source === "live" ? "selected" : ""}>A simulator (live)</option>
          <option value="replay" ${st.ui.source === "replay" ? "selected" : ""}>A recorded flight (replay, for development)</option></select></label></div>
        <div class="row" ${st.ui.source === "replay" ? "hidden" : ""}><label class="msfs-only">Simulator<select id="s-sim">${[["auto", "Whichever is running"], ["msfs", "MSFS 2020 or 2024"], ["xplane", "X-Plane 12"]]
          .map(([v, label]) => `<option value="${v}" ${(st.live.sim || "auto") === v ? "selected" : ""}>${label}</option>`).join("")}</select></label>
          <label style="flex:0 1 160px" ${(st.live.sim || "auto") === "msfs" ? "hidden" : ""}>X-Plane web API port<input id="s-xp-port" type="number" min="1" max="65535" value="${st.live.xplane_port || 8086}"></label></div>
        <span class="hint" ${st.ui.source === "replay" ? "hidden" : ""}>LocalTC finds the simulator running and connects to it. X-Plane 12.1.4 or later: its web API is on by default (if it's been turned off: X-Plane's Settings, Network, allow incoming connections). While connected, LocalTC keeps X-Plane's own ATC from retuning your radios.</span>
        <div class="row" ${st.ui.source === "replay" ? "" : "hidden"}><label>Recording<input id="s-replay" value="${esc(st.replay.path)}"></label>
          <label style="flex:0 1 100px">Speed<input id="s-replay-speed" type="number" step="0.5" min="0" value="${st.replay.speed}"></label></div>
        <label class="check-row"><input type="checkbox" id="s-tiles" ${st.ui.map_tiles ? "checked" : ""}> Map background from OpenStreetMap (needs the internet)</label>
        <div class="row"><label>Keep LocalTC above other windows<select id="s-on-top">${[["off", "Never"], ["flying", "While flying (above the sim)"], ["always", "Always"]]
          .map(([v, label]) => `<option value="${v}" ${st.ui.on_top === v ? "selected" : ""}>${label}</option>`).join("")}</select></label></div>
        <span class="hint">Above the sim when it runs in a window or borderless full screen; exclusive full screen always covers it.</span>
        <label class="check-row"><input type="checkbox" id="s-discord" ${st.ui.discord ? "checked" : ""}> Show your flight on your Discord profile</label>
        <span class="hint">While you fly: your route, the phase and the frequency you're on, with a button to localtc.tech. Needs the Discord app open on this PC.</span>
      </div>

      <div class="card" id="s-account-card" data-section="account"></div>

      <div class="card" id="s-update-card" data-section="app"></div>

      <div class="card" id="s-support-card" data-section="account">
        <h3>Support &amp; feedback</h3>
        <div class="row"><a class="btn small discord-btn" href="https://discord.gg/fDKfMxfC9a" target="_blank" rel="noopener"><svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><path fill="currentColor" d="M19.3 5.4A16.6 16.6 0 0 0 15.2 4l-.5 1a15.4 15.4 0 0 0-5.4 0l-.5-1a16.6 16.6 0 0 0-4.1 1.4C2.1 9.3 1.4 13.1 1.7 16.8a16.7 16.7 0 0 0 5 2.6l1.1-1.7a10.8 10.8 0 0 1-1.7-.8l.4-.3a11.9 11.9 0 0 0 11 0l.4.3c-.5.3-1.1.6-1.7.8l1.1 1.7a16.6 16.6 0 0 0 5-2.6c.4-4.3-.7-8-3-11.4ZM8.5 14.5c-1 0-1.8-.9-1.8-2s.8-2 1.8-2 1.8.9 1.8 2-.8 2-1.8 2Zm7 0c-1 0-1.8-.9-1.8-2s.8-2 1.8-2 1.8.9 1.8 2-.8 2-1.8 2Z"/></svg> Join the Discord</a>
          <span class="muted small">Ask other pilots, share flights, hear about new versions first.</span></div>
        <p class="muted small" id="sup-who">Sent to support@localtc.tech. Needs the account (above): the answer goes to its address.</p>
        <div class="row">
          <label>About <select id="sup-kind"><option value="feedback">Feedback or an idea</option><option value="bug">Something went wrong</option>
            <option value="support">Help setting it up</option></select></label>
        </div>
        <textarea id="sup-msg" rows="4" maxlength="8000" placeholder="What happened (the airport, what ATC said), or what would make LocalTC better?"></textarea>
        <label class="sup-files">Attach anything: a session export, logs, screenshots (up to 5 files, 25 MB) <input type="file" id="sup-files" multiple></label>
        <div class="row" style="margin-top:8px"><button class="btn small primary" id="sup-send">Send</button><span class="small" id="sup-note"></span></div>
        <p class="muted small">For a problem in a flight, turn on Developer mode (Settings &rarr; App) and fly it again: Export session makes a zip that shows exactly what happened. Attach it here.</p>
      </div>

      <div class="card" data-section="app">
        <h3>Developer mode</h3>
        <label class="check-row"><input type="checkbox" id="s-dev" ${st.ui.dev_mode ? "checked" : ""}> Record every flight with its audio, and show Mark and Export session</label>
        <label class="check-row"><input type="checkbox" id="s-map-mark" ${st.ui.map_mark !== false ? "checked" : ""} ${st.ui.dev_mode ? "" : "disabled"}> The Mark box on the Live Map too</label>
        <p class="muted small">A session export is a zip of a flight's recording, the log files, your settings and the flight plan: everything needed to replay the flight exactly and see why ATC did what it did.</p>
        <div class="row"><button class="btn small" data-open="recordings">Open recordings</button><button class="btn small" data-open="logs">Open logs</button>
          <button class="btn small" data-open="data">Open data folder</button></div>
        <div id="s-sessions"></div>
        ${st.ui.dev_mode ? `<div class="row"><button class="btn small" id="s-setup-again">Show the setup guide</button>
          <span class="muted small">As a new install opens with it. Your settings are what it shows, and change only as you change them in it.</span></div>` : ""}
      </div>
    `);
    this.wire();
    this.wireSections(sections);
    this.jobs(S.state.jobs || {});
    this.update(S.state.update);
    this.supportCard();
    api("account").then((a) => { S.account = a; this.account(); }).catch(() => {});
    if (st.ui.dev_mode) this.sessions();
    $("#sup-send").onclick = async () => {
      const note = $("#sup-note"), button = $("#sup-send");
      const body = { kind: $("#sup-kind").value, message: $("#sup-msg").value.trim() };
      if (!body.message) { note.className = "small error"; note.textContent = "Write a message first."; return; }
      button.disabled = true;
      try {
        // The files picked, as the server takes them: [{name, data (base64)}], 25 MB together.
        const files = [...$("#sup-files").files];
        if (files.length > 5) throw new Error("Attach up to 5 files.");
        if (files.reduce((t, f) => t + f.size, 0) > 25 * 1024 * 1024) throw new Error("The files are too big together: up to 25 MB.");
        body.attachments = await Promise.all(files.map((f) => new Promise((ok, fail) => {
          const r = new FileReader();
          r.onload = () => ok({ name: f.name, data: String(r.result).split(",", 2)[1] || "" });
          r.onerror = () => fail(new Error(`Couldn't read ${f.name}.`));
          r.readAsDataURL(f);
        })));
        if (files.length) { note.className = "small"; note.textContent = "Sending ..."; }
        const r = await api("support", body);
        note.className = "small green"; note.textContent = r.message;
        $("#sup-msg").value = "";
        $("#sup-files").value = "";
      } catch (e) { note.className = "small error"; note.textContent = e.message; }
      finally { button.disabled = false; }
    };
  },
  // One section at a time, or with words in the box, every card that has them. ``sections``: [id, name, what's in it].
  showSection(sections) {
    const find = ($("#s-find")?.value || "").trim().toLowerCase();
    const cards = $$("#settings-body > .card[data-section]");
    let shown = 0;
    for (const card of cards) {
      const show = find ? card.textContent.toLowerCase().includes(find) : card.dataset.section === this.section;
      card.hidden = !show;
      if (show) shown++;
    }
    $$("[data-section-tab]").forEach((b) => b.setAttribute("aria-pressed", String(!find && b.dataset.sectionTab === this.section)));
    $("#s-section-about").textContent = find ? "" : sections.find((s) => s[0] === this.section)?.[2] || "";
    $("#s-find-none").hidden = shown > 0;
  },
  wireSections(sections) {
    $$("[data-section-tab]").forEach((b) => (b.onclick = () => {
      this.section = b.dataset.sectionTab;
      $("#s-find").value = "";
      this.showSection(sections);
      $("#page-settings").scrollTop = 0;
      $("#settings-body").scrollTop = 0;
    }));
    $("#s-find").oninput = () => this.showSection(sections);
    this.showSection(sections);
  },
  wire() {
    const on = (id, ev, fn) => $(id)?.addEventListener(ev, fn);
    const val = (id) => $(id).value;
    on("#s-llm", "change", async () => {
      const v = val("#s-llm");
      if (v === "__off") await this.save("llm", "enabled", false);
      else { await this.save("llm", "enabled", true); await this.save("llm", "model", v); }
      this.refreshModels();
    });
    on("#s-whisper", "change", async () => { await this.save("voice", "model", val("#s-whisper")); this.refreshModels(); });
    on("#s-device", "change", async () => { await this.save("voice", "device", val("#s-device")); this.refreshModels(); });
    on("#s-tts-light", "change", async (e) => { await this.save("tts", "light", e.target.checked); this.refreshModels(); });
    on("#s-least", "click", async (e) => {
      e.target.disabled = true;
      try { await api("models/profile", { profile: "least" }); await this.load(); } catch (err) { e.target.disabled = false; fail(err); }
    });
    on("#s-preview", "click", async (e) => {
      const b = e.target; b.disabled = true; b.textContent = "Speaking ...";
      try { await api("voice/preview", {}); this.refreshModels(); } catch (err) { fail(err); }
      finally { b.disabled = false; b.innerHTML = "&#9654; Preview"; }
    });
    $$("[data-install]").forEach((b) => (b.onclick = () => api("models/install", { kinds: [b.dataset.install] }).catch(fail)));
    on("#s-install-all", "click", () => api("models/install", { kinds: S.models.status.filter((s) => !s.installed).map((s) => s.kind) }).catch(fail));
    on("#s-voice-on", "change", (e) => this.save("voice", "enabled", e.target.checked));
    this.bindInput("radio", "s-key");
    this.bindInput("intercom", "s-ic-key");
    this.bindInput("cabin", "s-cab-key");
    on("#s-crew", "change", (e) => { this.save("crew", "enabled", e.target.checked); $("#crew-opts")?.classList.toggle("off", !e.target.checked); });
    on("#s-crew-sex", "change", () => this.save("crew", "voice_sex", val("#s-crew-sex")));
    on("#s-crew-verbosity", "change", () => this.save("crew", "verbosity", val("#s-crew-verbosity")));
    on("#s-crew-hands", "change", (e) => this.save("crew", "hands", e.target.checked ? "pm" : "calls"));
    on("#s-crew-first", "change", (e) => this.save("crew", "talks_first", e.target.checked));
    on("#s-crew-checklists", "change", (e) => this.save("crew", "checklists", e.target.checked ? "offer" : "off"));
    on("#s-crew-callouts", "change", (e) => this.save("crew", "callouts", e.target.checked));
    on("#s-crew-pick", "change", () => this.save("crew", "voice_pick", Number(val("#s-crew-pick"))));
    on("#s-crew-preview", "click", async (e) => {
      e.target.disabled = true;
      try { await api("voice/crew_preview", { personality: val("#s-crew-personality"), sex: val("#s-crew-sex"), pick: Number(val("#s-crew-pick")) }); } catch (err) { fail(err); }
      e.target.disabled = false;
    });
    on("#s-crew-personality", "change", () => {
      const id = val("#s-crew-personality");
      $("#crew-voice-row").hidden = id !== "neutral";
      $("#s-crew-persona-hint").innerHTML = personalityHint(S.settings.personalities, id);
      this.save("crew", "personality", id);
    });
    on("#s-mic", "change", () => this.save("voice", "input_device", val("#s-mic")));
    on("#s-out", "change", () => this.save("tts", "output_device", val("#s-out")));
    on("#s-copilot", "change", () => api("radio/copilot", { mode: val("#s-copilot") }).then(() => this.save("ui", "copilot", val("#s-copilot"))).catch(fail));
    on("#s-cabin", "change", (e) => { this.save("cabin", "enabled", e.target.checked); $("#cabin-opts")?.classList.toggle("off", !e.target.checked); });
    on("#s-cabin-crew", "change", () => this.save("cabin", "crew", val("#s-cabin-crew")));
    on("#s-ground", "change", (e) => { this.save("ground", "enabled", e.target.checked); $("#ground-opts")?.classList.toggle("off", !e.target.checked); });
    on("#s-ground-verbosity", "change", () => this.save("ground", "verbosity", val("#s-ground-verbosity")));
    on("#s-ground-nogsx", "change", () => this.save("ground", "without_gsx", val("#s-ground-nogsx")));
    on("#s-ground-clearance", "change", (e) => this.save("ground", "wait_for_clearance", e.target.checked));
    on("#s-cabin-incidents", "change", () => this.save("cabin", "incidents", val("#s-cabin-incidents")));
    on("#s-turn-mode", "change", () => this.save("turnaround", "mode", val("#s-turn-mode")));
    for (const [id, key] of [["#s-cabin-announcements", "announcements"], ["#s-cabin-safety", "safety_demo"],
      ["#s-cabin-service", "service"], ["#s-cabin-interphone", "interphone"], ["#s-cabin-chime", "chime"],
      ["#s-cabin-music", "boarding_music"]])
      on(id, "change", (e) => this.save("cabin", key, e.target.checked));
    on("#s-cabin-hear", "click", async (e) => {
      e.target.disabled = true;
      const crew = val("#s-cabin-crew");
      try { await api("voice/cabin_preview", { crew: crew === "auto" ? "claire" : crew }); } catch (err) { fail(err); }
      e.target.disabled = false;
    });
    on("#s-strict", "change", (e) => this.save("atc", "strict_callsign", e.target.checked));
    on("#s-fpln-rwy", "change", (e) => this.save("atc", "enforce_fpln_runways", e.target.checked));
    on("#s-real-gates", "change", (e) => this.save("atc", "real_gates", e.target.checked));
    on("#s-own-radio", "change", async (e) => {
      if (await this.save("atc", "own_radio", e.target.checked)) S.state.online = { ...(S.state.online || {}), own_radio: e.target.checked };
    });
    on("#s-online", "change", async (e) => {
      if (!(await this.save("atc", "online_integration", e.target.checked))) return;
      S.state.online = { ...(S.state.online || {}), integration: e.target.checked, ...(e.target.checked ? { network: "local" } : {}) };
      if (S.settings && e.target.checked) S.settings.settings.atc.online_network = "local";
      Online.render();
    });
    on("#s-traffic", "change", (e) => {
      this.save("traffic", "enabled", e.target.checked);
      $("#traffic-opts")?.classList.toggle("off", !e.target.checked);
    });
    const parkedLimit = () => {
      if ($("#s-traffic-max-parked")) $("#s-traffic-max-parked").disabled = val("#s-traffic-parked") === "none";
      if ($("#s-traffic-max-gates")) $("#s-traffic-max-gates").disabled = val("#s-traffic-gates") === "none";
    };
    on("#s-traffic-gates", "change", (e) => { parkedLimit(); this.save("traffic", "gates", e.target.value); });
    on("#s-traffic-max-gates", "change", () => this.save("traffic", "max_gates", Number(val("#s-traffic-max-gates"))));
    on("#s-traffic-vehicles", "change", (e) => this.save("traffic", "ground_vehicles", e.target.checked));
    on("#s-traffic-jetways", "change", (e) => this.save("traffic", "jetways", e.target.checked));
    on("#s-traffic-network", "change", (e) => this.save("traffic", "with_network", e.target.value));
    on("#s-traffic-replay", "change", (e) => this.save("traffic", "replay_departures", e.target.value));
    parkedLimit();
    on("#s-traffic-parked", "change", (e) => {
      const fill = e.target.value;
      parkedLimit();
      this.save("traffic", "parked", fill !== "none").then(() => (fill !== "none" ? this.save("traffic", "parked_fill", fill) : null));
    });
    on("#s-traffic-max-parked", "change", () => this.save("traffic", "max_parked", Number(val("#s-traffic-max-parked"))));
    on("#s-atis-source", "change", () => this.save("atc", "atis_source", val("#s-atis-source")));
    on("#s-taxi-ribbon", "change", (e) => this.save("atc", "taxi_guide", e.target.checked));
    on("#s-sim-panel", "change", (e) => this.save("ui", "sim_panel", e.target.checked));
    on("#s-beyond-facts", "change", (e) => this.save("llm", "beyond_facts", e.target.checked));
    this.bindCloud();
    on("#s-keepalive", "change", () => this.save("llm", "keep_alive", val("#s-keepalive")));
    on("#s-cpu-only", "change", () => this.save("llm", "cpu_only", $("#s-cpu-only").checked));
    Language.wire("s", () => this.render());
    on("#s-simbrief", "change", () => this.save("ui", "simbrief_user", val("#s-simbrief").trim()));
    on("#s-require-plan", "change", (e) => requirePlan(e.target.checked));
    on("#s-simbrief-fetch", "click", async (e) => {
      const user = val("#s-simbrief").trim();
      if (!user) { toast("Enter your SimBrief username or Pilot ID first", true); return; }
      const b = e.target; b.disabled = true; b.textContent = "Fetching ...";
      try {
        const r = await api("flight/simbrief", { user });
        const saved = await api("flight/plan", { plan: r.plan });
        toast(`Plan imported: ${saved.summary}`);
      } catch (err) { fail(err); } finally { b.disabled = false; b.textContent = "Import latest plan"; }
    });
    on("#s-source", "change", async () => { await this.save("ui", "source", val("#s-source")); this.render(); });
    on("#s-on-top", "change", () => this.save("ui", "on_top", val("#s-on-top")));
    on("#s-discord", "change", (e) => this.save("ui", "discord", e.target.checked));
    $$("[data-theme-pick]").forEach((b) => (b.onclick = async () => {
      applyTheme(b.dataset.themePick);
      $$("[data-theme-pick]").forEach((x) => x.classList.toggle("on", x === b));
      await this.save("ui", "theme", b.dataset.themePick);
    }));
    on("#s-replay", "change", () => this.save("replay", "path", val("#s-replay").trim()));
    on("#s-replay-speed", "change", () => this.save("replay", "speed", Number(val("#s-replay-speed"))));
    on("#s-sim", "change", async (e) => { await this.save("live", "sim", e.target.value); this.render(); });
    on("#s-xp-port", "change", (e) => this.save("live", "xplane_port", Math.max(1, Math.min(65535, Number(e.target.value) || 8086))));
    on("#s-tiles", "change", async (e) => { await this.save("ui", "map_tiles", e.target.checked); S.state.map_tiles = e.target.checked; MapView.tiles(); });
    on("#s-dev", "change", async (e) => { await this.save("ui", "dev_mode", e.target.checked); this.render(); });
    on("#s-map-mark", "change", async (e) => {
      if (!await this.save("ui", "map_mark", e.target.checked)) return;
      if (S.state) S.state.map_mark = e.target.checked;
      document.querySelectorAll(".devbar.mapdev").forEach((bar) => { bar.hidden = !S.state?.dev_mode || !e.target.checked; });
    });
    on("#s-setup-again", "click", () => Setup.open());
    $$("[data-open]").forEach((b) => (b.onclick = () => api("open", { what: b.dataset.open }).catch(fail)));
    on("#s-restart", "click", async () => {
      try { await api("flight/stop", {}); await api("flight/start", {}); $("#restart-bar").hidden = true; showTab("atc"); } catch (e) { fail(e); }
    });
  },
  update(u) {
    const card = $("#s-update-card");
    if (!card || !u) return;
    const st = S.settings.settings.ui;
    const r = u.release;
    const busy = u.state === "checking" || u.state === "downloading";
    const action = u.state === "available" && u.can_apply ? `<button class="btn small primary" id="u-download">Download ${esc(r.version)}</button>`
      : u.state === "ready" && u.can_apply ? `<button class="btn small primary" id="u-install">Install and restart</button>` : "";
    card.innerHTML = `
      <h3>Updates</h3>
      <div class="row"><span>LocalTC <b>${esc(u.current)}</b></span>
        <button class="btn small" id="u-check" ${busy ? "disabled" : ""}>${u.state === "checking" ? "Checking ..." : "Check now"}</button> ${action}</div>
      ${u.message ? `<p class="small ${u.state === "failed" ? "error" : "muted"}">${esc(u.message)}</p>` : ""}
      ${r && !u.can_apply && u.why_not ? `<p class="muted small">${esc(u.why_not)}</p>` : ""}
      ${r ? `<details class="small"><summary>What's new in ${esc(r.version)}</summary><pre class="notes">${esc(r.notes || "No notes.")}</pre>
        ${r.page ? `<a href="${esc(r.page)}" target="_blank" rel="noopener">The release on GitHub</a>` : ""}</details>` : ""}
      <div class="row"><label>Look for new versions
        <select id="u-mode"><option value="notify" ${st.updates === "notify" ? "selected" : ""}>Tell me, and install when I say (recommended)</option>
        <option value="auto" ${st.updates === "auto" ? "selected" : ""}>Download by itself, install when LocalTC closes</option>
        <option value="off" ${st.updates === "off" ? "selected" : ""}>Never (LocalTC won't contact GitHub)</option></select></label></div>
      <span class="hint">Checks GitHub once a day at most, and never installs during a flight.</span>`;
    $("#u-check").onclick = () => api("update/check", {}).then((v) => this.update(v)).catch(fail);
    if ($("#u-download")) $("#u-download").onclick = () => api("update/download", {}).catch(fail);
    if ($("#u-install")) $("#u-install").onclick = () => api("update/install", {}).catch(fail);
    $("#u-mode").onchange = async (e) => { if (await this.save("ui", "updates", e.target.value)) this.update(u); };
  },
  /** Support messages need the account: the answer goes to its address. */
  supportCard() {
    const who = $("#sup-who"), signedIn = Boolean(S.account?.signed_in && S.account.email);
    if (!who) return;
    $("#sup-send").disabled = !signedIn;
    who.textContent = signedIn
      ? `Sent to support@localtc.tech. The answer comes to ${S.account.email}.`
      : "Sign in to the account (above) to send a message: the answer goes to its email address.";
  },
  account() {
    const card = $("#s-account-card"), a = S.account;
    this.supportCard();
    if (!card || !a) return;
    if (!a.signed_in) {
      card.innerHTML = `
        <h3>Account <span class="muted small">(optional)</span></h3>
        <p class="muted small">LocalTC works fully without one, and your logbook stays on this computer either way.
          An account copies the logbook to <a href="${esc(a.dashboard)}" target="_blank" rel="noopener">localtc.tech</a>
          and feeds the companion app. It sends flight summaries (airports, times, distance, landing rate) and, while
          you fly, the phase and frequencies: never your position (unless you turn on Live Flights), voice, transcripts or recordings.</p>
        <div class="row"><label>Email<input id="a-email" type="email" autocomplete="email" spellcheck="false" value="${esc(this.pendingEmail || "")}"></label>
          <div><button class="btn small primary" id="a-start">${this.pendingEmail ? "Send a new code" : "Email me a code"}</button></div></div>
        <div class="row" id="a-code-row" ${this.pendingEmail ? "" : "hidden"}><label>6-digit code from the email
          <input id="a-code" inputmode="numeric" autocomplete="one-time-code" maxlength="7" placeholder="123456"></label>
          <div><button class="btn small primary" id="a-finish">Sign in</button></div></div>
        <p class="small muted">No password: each sign-in is a code sent to your email. The first one creates the account,
          which means agreeing to the <a href="https://localtc.tech/terms#account" target="_blank" rel="noopener">terms</a>
          and <a href="https://localtc.tech/privacy#account" target="_blank" rel="noopener">privacy policy</a> (16 or over).</p>
        <p class="small muted" id="a-msg"></p>
        <label class="check-row disabled" title="Needs a LocalTC account"><input type="checkbox" disabled>
          <span>Show my flight on the public Live Flights map <span class="muted small">(needs an account)</span></span></label>
        <div class="row"><label>Pilot's name<input id="a-name" value="${esc(this.pilotName())}" maxlength="40" autocomplete="name" spellcheck="false" placeholder="Reyes"></label></div>
        <span class="hint">The cabin crew welcome you aboard with it ("Captain Reyes"). Signed in, it's your account's name too, as on the dashboard: your shared flights say who flew them.</span>
        <label class="check-row"><input type="checkbox" id="a-replay-audio" ${S.settings?.settings?.ui?.replay_audio ? "checked" : ""}> Play buttons on the radio log: everyone as you heard them (ATC, the ATIS, the copilot, the cabin crew, the ramp), you as the microphone took it (here, on the phone and on the website's Flight Tracker; the last 80, in memory only)</label>`;
      this.wirePilot();
      const msg = (t, err) => { $("#a-msg").textContent = t; $("#a-msg").className = `small ${err ? "error" : "muted"}`; };
      $("#a-start").onclick = () => {
        const email = $("#a-email").value.trim();
        api("account/start", { email }).then((v) => { this.pendingEmail = email; this.account(); $("#a-code").focus(); msg(v.message); })
          .catch((e) => msg(e.message, true));
      };
      const finish = () => api("account/finish", { email: this.pendingEmail, code: $("#a-code").value })
        .then((v) => { this.pendingEmail = null; S.account = v; this.account(); toast("Signed in"); })
        .catch((e) => msg(e.message, true));
      $("#a-finish").onclick = finish;
      $("#a-code").onkeydown = (e) => { if (e.key === "Enter") finish(); };
      return;
    }
    card.innerHTML = `
      <h3>Account</h3>
      <div class="row"><span>Signed in as <b>${esc(a.email || "")}</b></span>
        <a class="btn small" href="${esc(a.dashboard)}" target="_blank" rel="noopener">Open dashboard</a></div>
        <div class="row"><label>Pilot's name<input id="a-name" value="${esc(this.pilotName())}" maxlength="40" autocomplete="name" spellcheck="false" placeholder="Reyes"></label></div>
        <span class="hint">The cabin crew welcome you aboard with it ("Captain Reyes"). Signed in, it's your account's name too, as on the dashboard: your shared flights say who flew them.</span>
        <label class="check-row"><input type="checkbox" id="a-replay-audio" ${S.settings?.settings?.ui?.replay_audio ? "checked" : ""}> Play buttons on the radio log: everyone as you heard them (ATC, the ATIS, the copilot, the cabin crew, the ramp), you as the microphone took it (here, on the phone and on the website's Flight Tracker; the last 80, in memory only)</label>
      <label class="check-row"><input type="checkbox" id="a-sync" ${a.sync ? "checked" : ""}> Copy each flight's logbook line to my account</label>
      <label class="check-row"><input type="checkbox" id="a-companion" ${a.companion ? "checked" : ""}> Show the flight in the companion app (phase, frequencies, ATC's last call; the map, traffic and radio log, directly on the same Wi-Fi, through the server away from it, held in memory there, never stored)</label>
      <label class="check-row"><input type="checkbox" id="a-replays" ${a.upload_replays ? "checked" : ""}> Also upload each flight's replay (its track and radio transcript, never audio), so it plays on localtc.tech and the phone. Off: only the ones you upload from the Logbook</label>
      <div class="live-share" id="a-live"></div>
      <label class="check-row"><input type="checkbox" id="a-stats" ${a.stats ? "checked" : ""} ${a.sync ? "" : "disabled"}> Stats and metrics: collect a few more numbers from each flight (the northernmost and southernmost points, equator and date-line crossings, fuel burned, top speed, night landings, time in cloud) and show the Stats page on localtc.tech. Off: none of it is collected, and the account's copy is deleted</label>
      <div class="row"><button class="btn small" id="a-sync-now">Sync now</button>
        <span class="muted small">${a.unsynced ? `${a.unsynced} flight${a.unsynced === 1 ? "" : "s"} not synced yet.` : "Everything synced."} ${esc(a.last_sync || "")}</span></div>
      <div class="row"><button class="btn small" id="a-logout">Sign out</button>
        <button class="btn small danger" id="a-delete">Delete account</button></div>`;
    this.wirePilot();
    $("#a-sync").onchange = (e) => this.save("account", "sync", e.target.checked).then(() => (a.sync = e.target.checked));
    // (The phone's direct line on this Wi-Fi and the map through the server go with it, on and off)
    $("#a-companion").onchange = async (e) => {
      const on = e.target.checked;
      await this.save("account", "companion", on);
      await this.save("account", "companion_lan", on);
      await this.save("account", "companion_remote_map", on);
      a.companion = a.companion_lan = a.companion_remote_map = on;
      this.account();
      $("#restart-bar").hidden = false;
    };
    $("#a-replays").onchange = (e) => this.save("account", "upload_replays", e.target.checked).then(() => (a.upload_replays = e.target.checked));
    $("#a-stats").onchange = (e) => this.save("account", "stats", e.target.checked).then(() => { a.stats = e.target.checked; return api("account/sync", {}); })
      .then((v) => { if (v) { S.account = v; this.account(); } }).catch(fail);
    this.liveShare();
    if (!this.sharingAsked) {  // the choices can change on the dashboard: the server's, once each time Settings opens
      this.sharingAsked = true;
      api("account/sharing").then((v) => { a.sharing = v; this.liveShare(); }).catch(() => {});
    }
    $("#a-sync-now").onclick = () => api("account/sync", {}).then((v) => { S.account = v; this.account(); }).catch(fail);
    $("#a-logout").onclick = () => api("account/logout", {}).then((v) => { S.account = v; this.account(); toast("Signed out"); }).catch(fail);
    $("#a-delete").onclick = () => {
      const email = prompt("Deleting the account removes it and every flight synced to it from the server, for good. Your logbook on this computer stays.\n\nType the account's email address to delete it:");
      if (email) api("account/delete", { email }).then((v) => { S.account = v; this.account(); toast("Account deleted"); }).catch(fail);
    };
  },
  /** The pilot's name: the account's (it can be changed on the dashboard), else the one kept on this PC. */
  pilotName() {
    return (S.account?.signed_in && S.account.display_name) || S.settings?.settings?.cabin?.captain || "";
  },
  /** The name and the play buttons, in the Account card either way; a name changed on the dashboard comes here too. */
  wirePilot() {
    const a = S.account, kept = S.settings?.settings?.cabin?.captain || "";
    if (a?.signed_in && a.display_name && a.display_name !== kept) this.save("cabin", "captain", a.display_name).catch(() => {});
    const name = $("#a-name");
    if (name) name.onchange = async () => {
      const value = name.value.replace(/\s+/g, " ").trim();
      if (!await this.save("cabin", "captain", value)) return;
      if (a?.signed_in) {
        try { const v = await api("account/name", { name: value }); a.display_name = v.display_name; toast("Saved"); } catch (e) { fail(e); }
      } else toast("Saved");
    };
    const replay = $("#a-replay-audio");
    if (replay) replay.onchange = (e) => this.save("ui", "replay_audio", e.target.checked);
  },
  // Live Flights: the public map of pilots who chose to share. Off until the pilot says yes in the dialog, which lists
  // exactly what's sent; Stop sharing here, or on the dashboard. (Asked on the setup's last page too.)
  liveShare() {
    const box = $("#a-live"), a = S.account, sh = (a && a.sharing) || { live_share: "off" };
    if ($("#w-live-box")) Setup.wire_done();  // (the setup's last page, open behind the dialog)
    if (!box) return;
    const on = sh.live_share === "flight" || sh.live_share === "always";
    const what = [sh.live_share === "always" ? "every flight" : "this flight only", sh.live_hide_route ? "route hidden" : "",
      sh.live_hide_name ? "name hidden" : "", sh.live_delay_min ? `${sh.live_delay_min} min delay` : "live"].filter(Boolean).join(" · ");
    const blocked = sh.live_blocked ? `<p class="small error">Sharing on Live Flights has been turned off for this account.</p>` : "";
    const paused = sh.live_paused ? `<p class="small muted">Live Flights is paused for everyone right now.</p>` : "";
    box.innerHTML = `
      <label class="check-row"><input type="checkbox" id="a-live-on" ${on ? "checked" : ""} ${sh.live_blocked ? "disabled" : ""}>
        <span>Show my flight on the public Live Flights map</span></label>
      <p class="small muted"><a href="https://localtc.tech/live" target="_blank" rel="noopener">See the Live Flights map</a></p>
      ${on ? `<p class="ls-status muted">${sh.on_map ? "<b>&#9679; On the map now</b> " : ""}<span>Sharing: ${esc(what)}.</span>
        ${sh.state && sh.state !== "sharing" ? `<span class="error">${esc(sh.state)}</span>` : ""}</p>
        <div class="row"><button class="btn small danger" id="a-live-stop">Stop sharing</button>
          <button class="btn small" id="a-live-edit">Change</button></div>` : ""}${blocked}${paused}`;
    $("#a-live-on").onchange = (e) => {
      if (e.target.checked) { e.target.checked = false; this.liveDialog(); }
      else this.stopSharing();
    };
    if ($("#a-live-stop")) $("#a-live-stop").onclick = () => this.stopSharing();
    if ($("#a-live-edit")) $("#a-live-edit").onclick = () => this.liveDialog();
  },
  liveDialog() {
    const dlg = $("#dlg-live-share"), sh = (S.account && S.account.sharing) || {};
    dlg.querySelector(`input[name="ls-mode"][value="${sh.live_share === "flight" ? "flight" : "always"}"]`).checked = true;
    $("#ls-hide-route").checked = !!sh.live_hide_route;
    $("#ls-hide-name").checked = !!sh.live_hide_name;
    $("#ls-delay").value = String(sh.live_delay_min || 0);
    dlg.returnValue = "";
    dlg.showModal();
    $("#ls-share").focus();
  },
  stopSharing() {
    api("account/sharing/stop", {}).then((v) => { S.account.sharing = v; this.liveShare(); toast("Stopped sharing on Live Flights"); })
      .catch((e) => { fail(e); this.liveShare(); });
  },
  jobs(jobs) {
    if (!$("#settings-body .card")) return;
    let msg = [];
    for (const kind of ["llm", "whisper", "voice", "voice_lang", "kokoro", ...COMPONENT_KINDS]) {
      const bar = $(`#p-${kind}`), j = jobs[kind];
      if (!bar) continue;
      bar.hidden = !j || j.state !== "running";
      if (j && j.state === "running") {
        bar.classList.toggle("busy", j.fraction == null);
        bar.firstElementChild.style.width = j.fraction == null ? "" : `${Math.round(j.fraction * 100)}%`;
      }
      // (Each part its own text, so each is translated: "Whisper" "Ready".)
      if (j) msg.push(`<span>${esc({ llm: "Language model", whisper: "Whisper", voice: "Voice", voice_lang: "The copilot's voices", kokoro: "The voice library", ...COMPONENT_NAMES }[kind])}</span>: <span>${esc(j.message)}</span>`);
      const key = j ? `${kind}:${j.state}:${j.message}` : "";
      if (j && j.state !== "running" && !this.seenJobs.has(key)) {
        this.seenJobs.add(key);
        if (kind === "kokoro") setTimeout(async () => { S.tts = await api("tts").catch(() => S.tts); this.render(); }, 300);
        else if (S.models) setTimeout(() => this.refreshModels(), 300);
      }
    }
    const el = $("#job-msg");
    if (el) el.innerHTML = msg.join(" · ");
  },
  async sessions() {
    try {
      const r = await api("dev/sessions");
      $("#s-sessions").innerHTML = r.sessions.length ? `<table><tr><th>Recorded flight</th><th>Size</th><th></th></tr>${r.sessions.map((s) =>
        `<tr><td class="mono">${esc(s.name)}</td><td>${s.size_mb} MB</td><td><button class="btn small" data-export="${esc(s.path)}">Export</button></td></tr>`).join("")}</table>`
        : '<p class="muted small">No recorded flights yet.</p>';
      $$("[data-export]").forEach((b) => (b.onclick = () => exportSession(b.dataset.export)));
    } catch (e) { fail(e); }
  },
};

/* ---------- Live Map ---------- */


const MapView = {
  fetched: new Set(), map: null, ownMarker: null, trail: null, path: AtcMap.track(), tfc: new Map(), net: new Map(), route: null, routeLayer: null, follow: true, tileLayer: null, drawnAirports: new Set(),
  zoneLayer: null, zonesOn: true, zonesTimer: null, zonesAt: 0, zonesWho: "", drawnRef: null,
  wxLayer: null, wxOn: true, wxAt: 0, wxWhere: null, radarLayer: null, opsLayer: null, atcOps: null, notamLayer: null,
  zoneAirports: [],
  aptLayer: null, aptOn: true, aptTimer: null, aptView: null,  // the airports around you (airports/world.py)
  grounds: new Map(), groundRenderer: null, gateSeen: "",  // each airport's ground close in (AtcMap.ground), by ICAO
  mode: "ifr", rulesSeen: null,  // the IFR or VFR map: follows the flight's rules when they change, else the pilot's pick
  show() {
    if (!this.map) {
      this.init();
      this.fetched.forEach((icao) => this.airport(icao));
    }
    setTimeout(() => this.map.invalidateSize(), 0);
  },
  init() {
    this.map = L.map("map", { zoomControl: true, attributionControl: true, maxZoom: 19 }).setView([25, 0], 2);  // the whole world, until the aircraft is there
    this.map.createPane("ground").style.zIndex = 390;  // under the routes, the zones and the aircraft (400 and up)
    this.groundRenderer = L.canvas({ padding: 0.5, pane: "ground" });
    // (The traffic's labels by how close in the map is: drawn again for the new zoom.)
    this.map.on("zoomend", () => {
      this.map.getContainer().classList.toggle("map-far", this.map.getZoom() < 9);  // (the small airports' codes off)
      this.groundZoom(); this.traffic(this.lastTraffic); this.network(this.lastNetwork); this.declutter();
    });
    // atcmap.js: the same legend as the website's Flight Tracker, folded away with its header (who you talk to stays).
    const legend = $("#map-legend");
    legend.innerHTML = `<button type="button" class="lg-fold" aria-expanded="true" title="Show or hide the legend">Legend</button>${AtcMap.LEGEND}`;
    const fold = (folded) => {
      legend.classList.toggle("folded", folded);
      legend.querySelector(".lg-fold").setAttribute("aria-expanded", String(!folded));
    };
    try { fold(localStorage.getItem("map-legend") !== "open"); } catch { fold(true); } // folded until it's opened
    legend.querySelector(".lg-fold").onclick = () => {
      const folded = !legend.classList.contains("folded");
      fold(folded);
      try { localStorage.setItem("map-legend", folded ? "folded" : "open"); } catch { /* kept for this window only */ }
    };
    $$("#map-mode [data-mode]").forEach((b) => (b.onclick = () => this.setMode(b.dataset.mode)));
    this.syncRules();
    this.tiles();
    this.wxLayer = L.layerGroup().addTo(this.map);  // the real-world hazards, under the ATC zones
    this.zoneLayer = L.layerGroup().addTo(this.map);  // under the route, the track and the aircraft
    this.opsLayer = L.layerGroup().addTo(this.map);  // ATC's hold and route amendments
    this.notamLayer = L.layerGroup().addTo(this.map);  // the flight's airports' NOTAMs (with the weather toggle)
    this.map.createPane("apts").style.zIndex = 450;  // over the zones and routes, under the aircraft
    this.aptLayer = L.layerGroup().addTo(this.map);
    // The airports ATC fetched on the way (not the flight's own): their runways and codes, shown with the Airports
    // button as the airports around are (off, they had stayed as white dashes and codes all along the route)
    this.minorLayer = L.layerGroup();
    try { this.aptOn = localStorage.getItem("map-airports") !== "off"; } catch { /* default on */ }
    $("#map-airports").onclick = () => this.setAirports(!this.aptOn);
    this.setAirports(this.aptOn);
    try { this.wxOn = localStorage.getItem("map-wx") !== "off"; } catch { /* default on */ }
    $("#map-wx").onclick = () => this.setWx(!this.wxOn);
    this.setWx(this.wxOn);
    this.operations(this.atcOps);
    try { this.zonesOn = localStorage.getItem("map-zones") !== "off"; } catch { /* storage unavailable: default on */ }
    this.setZones(this.zonesOn);
    $("#map-zones").onclick = () => this.setZones(!this.zonesOn);
    this.map.on("moveend", () => this.viewChanged());
    this.trail = L.polyline(this.path.pts, { color: "#5fd068", weight: 2, opacity: 0.7 }).addTo(this.map);
    this.map.on("dragstart", () => this.setFollow(false));
    $("#map-follow").onclick = () => this.setFollow(!this.follow);
    $("#map-route").onclick = () => { this.setFollow(false); if (this.route) this.map.fitBounds(this.route.getBounds(), { padding: [30, 30] }); else toast("No flight plan route"); };
    if (S.own) this.own(S.own);
    this.traffic(S.traffic);
    this.network(S.networkTraffic || []);
    this.plan(S.state.plan);
  },
  tiles() {
    if (!this.map) return;
    if (this.tileLayer) { this.map.removeLayer(this.tileLayer); this.tileLayer = null; }
    const vfr = this.mode === "vfr";  // terrain, light like a paper chart; IFR stays dark
    $("#map").classList.toggle("tiles-dark", !!S.state.map_tiles && !vfr);
    if (S.state.map_tiles === false) return;
    const osm = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
    this.tileLayer = (vfr
      ? L.tileLayer("https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png", { maxZoom: 17, subdomains: "abc",
        attribution: `${osm}, SRTM | style &copy; <a href="https://opentopomap.org">OpenTopoMap</a> (CC-BY-SA)` })
      : L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, maxNativeZoom: 18, attribution: osm })).addTo(this.map);
  },
  /* IFR or VFR. The map opens on the flight's rules and follows them when a new plan changes them; the
     switch works any time, and the pick holds until the rules change again. */
  syncRules() {
    const rules = String(S.flight?.rules || S.state?.plan?.rules || "IFR").toLowerCase() === "vfr" ? "vfr" : "ifr";
    if (rules !== this.rulesSeen) { this.rulesSeen = rules; this.setMode(rules); }
  },
  setMode(mode) {
    this.mode = mode === "vfr" ? "vfr" : "ifr";
    $("#page-map").dataset.mode = this.mode;
    $$("#map-mode [data-mode]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.mode === this.mode)));
    this.tiles();
    this.zonesSoon(0);
  },
  /* Real-world weather and restrictions (EFB → Data): SIGMETs, TFRs and restricted areas, and the radar, around
     the aircraft (or the map's middle before a flight), fetched again every few minutes or after a long move. */
  setWx(on) {
    this.wxOn = on;
    $("#map-wx").setAttribute("aria-pressed", String(on));
    $$("#map-legend .lg-wx").forEach((r) => (r.hidden = !on));
    try { localStorage.setItem("map-wx", on ? "on" : "off"); } catch { /* not remembered */ }
    if (!on) { this.wxLayer?.clearLayers(); this.notamLayer?.clearLayers(); if (this.radarLayer) { this.map.removeLayer(this.radarLayer); this.radarLayer = null; } }
    else { this.weather(true); this.drawNotams(); }
  },
  async weather(force = false) {
    if (!this.map || !this.wxOn) return;
    const c = S.own ? [S.own.lat, S.own.lon] : [this.map.getCenter().lat, this.map.getCenter().lng];
    const moved = !this.wxWhere || Math.abs(c[0] - this.wxWhere[0]) + Math.abs(c[1] - this.wxWhere[1]) > 1.5;
    if (!force && !moved && Date.now() - this.wxAt < 300000) return;
    this.wxAt = Date.now(); this.wxWhere = c;
    let h;
    try { h = await api(`ops/around?lat=${c[0].toFixed(3)}&lon=${c[1].toFixed(3)}`); } catch { return; }
    if (!this.wxOn) return;
    this.wxLayer.clearLayers();
    AtcMap.hazards(this.wxLayer, h);
    if (this.radarLayer) { this.map.removeLayer(this.radarLayer); this.radarLayer = null; }
    if (h.radar && h.radar.url) {
      this.radarLayer = L.tileLayer(h.radar.url, { opacity: 0.5, maxNativeZoom: h.radar.max_zoom || 7, maxZoom: 18,
        attribution: h.radar.attribution || "RainViewer" }).addTo(this.map);
    }
    const why = [h.sigmets_meta, h.tfrs_meta, h.airspace_meta].filter((m) => m && !m.available && m.why).map((m) => m.why);
    $("#map-wx").title = why.length ? `Not shown: ${why.join("; ")}` : "Weather (SIGMETs, radar) and TFRs / restricted areas";
  },
  /** The flight's airports' NOTAMs (the EFB's briefings) on their airports, with the weather toggle. */
  drawNotams() {
    if (!this.notamLayer) return;
    this.notamLayer.clearLayers();
    if (this.wxOn) AtcMap.notams(this.notamLayer, Efb.state?.briefings, this.zoneAirports);
  },
  /** ATC's hold and route amendments (the "efb" message's ``atc``). */
  operations(ops) {
    this.atcOps = ops;
    if (!this.opsLayer) return;
    this.opsLayer.clearLayers();
    AtcMap.operations(this.opsLayer, ops);
    this.declutter();
    const min = ops && ops.minimum_altitude_ft;
    $("#map-mva").textContent = min ? `MIN ALT ${Number(min).toLocaleString()}` : "";
  },
  setFollow(on) {
    this.follow = on;
    $("#map-follow").setAttribute("aria-pressed", String(on));
    if (on && S.own) this.map.panTo([S.own.lat, S.own.lon]);
  },
  /* The path flown so far, from LocalTC itself: on opening, and whenever this page fell behind (a window the sim
     covered stops reading for a while; what it missed is in here, not drawn as one straight line). */
  setTrail(points) {
    if (!Array.isArray(points) || !points.length) return;
    this.path.set(points);
    if (S.own) this.path.pts.push([S.own.lat, this.path.lon(S.own.lon)]);
    if (this.trail) this.trail.setLatLngs(this.path.pts);
  },
  own(o) {
    // The track is kept whether or not the map has ever been opened, so opening it mid-flight shows
    // where the flight has been rather than starting a line from that moment.
    if (this.path.add(o.lat, o.lon, o.ground) && this.trail) this.trail.setLatLngs(this.path.pts);
    if (!this.map) return;
    // Past the date line the aircraft is drawn where the path goes on, and the route and zones are moved there.
    const at = [o.lat, this.path.lon(o.lon)];
    AtcMap.setRef(at[1]);
    if (this.drawnRef != null && Math.abs(at[1] - this.drawnRef) > 90) { this.planKey = null; this.plan(S.state.plan); this.zonesSoon(0); }
    if (this.drawnRef == null || Math.abs(at[1] - this.drawnRef) > 90) this.drawnRef = at[1];
    // Drawn as what's being flown (a Cessna as a Cessna), from the flight's aircraft type
    const kind = AtcMap.kindOf(S.flight?.aircraft || S.state.plan?.aircraft || "");
    const icon = L.divIcon({ className: "own-icon", html: `<div style="transform:rotate(${o.hdg}deg)">${AtcMap.PLANE(AtcMap.COLOURS.own, 30, kind)}</div>`, iconSize: [30, 30], iconAnchor: [15, 15] });
    if (!this.ownMarker) { this.ownMarker = L.marker(at, { icon, zIndexOffset: 1000 }).addTo(this.map); this.map.setView(at, 11); }
    else { this.ownMarker.setLatLng(at); this.ownMarker.setIcon(icon); }
    if (this.follow) this.map.panTo(at, { animate: false });
    this.weather();
    $("#map-info").textContent = `${o.alt.toLocaleString()} ft  ${o.gs} kt  HDG ${String(o.hdg_mag).padStart(3, "0")}  VS ${o.vs > 0 ? "+" : ""}${o.vs}`;
  },
  clear() {
    this.path = AtcMap.track();
    this.trail?.setLatLngs([]);
    if (this.ownMarker) { this.map.removeLayer(this.ownMarker); this.ownMarker = null; }
    this.traffic([]);
    this.drawnRef = null;
    $("#map-info").textContent = "";
  },
  traffic(list) {
    if (!this.map) return;
    this.lastTraffic = list;
    AtcMap.traffic(this.map, this.tfc, list);  // atcmap.js: the website's Flight Tracker draws them the same way
    this.declutter();  // (names that would sit on one another: the less important ones hidden)
  },
  // VATSIM / IVAO hybrid: the network's pilots around the flight that the sim doesn't show (its type says which
  // network), drawn as traffic too. The nearest are in the sim already, and drawn from there.
  network(list) {
    if (!this.map) return;
    this.lastNetwork = list;
    AtcMap.traffic(this.map, this.net, list);
    this.declutter();
  },
  plan(p) {
    if (!this.map) return;
    const key = p ? `${p.origin}-${p.destination}-${p.simbrief_id}-${p.fixes?.length}-${this.arrivalKey || ""}-${this.starKey || ""}` : "";
    if (key === this.planKey) return;
    this.planKey = key;
    if (this.routeLayer) { this.map.removeLayer(this.routeLayer); this.routeLayer = null; }
    this.route = null;
    if (!p) return;
    this.routeLayer = L.layerGroup().addTo(this.map);
    // ATC's runway, not the plan's: the route as planned up to the airport, then in to the final of the runway given
    // The STAR ATC gave in place of the plan's (another runway's): the route as ATC has it now, from the departure
    const given = this.star?.fixes?.length > 1 ? this.star.fixes : null;
    const fixes = given ? [...((p.fixes || [])[0]?.kind === "apt" ? [p.fixes[0]] : []), ...given] : (p.fixes || []);
    const arr = this.arrival;
    const shown = arr && fixes.length > 1 ? { ...p, fixes: [...fixes.filter((x, i) => !(i === fixes.length - 1 && x.kind === "apt")),
      { ident: `${arr.runway} final`, lat: arr.final[0], lon: arr.final[1], kind: "wpt" },
      { ident: p.destination, lat: arr.threshold[0], lon: arr.threshold[1], kind: "apt" }] } : { ...p, fixes };
    this.route = AtcMap.route(this.routeLayer, shown);
    this.declutter();
    this.zonesSoon();
    Promise.all([p.origin, p.destination].map((icao) => (icao ? this.airport(icao) : null))).then(([from, to]) => {
      if (!this.route && from && to && this.planKey === key)  // a typed plan: no fixes, a straight line
        this.route = AtcMap.straight(this.routeLayer, from, to);
    });
  },
  async airport(icao) {
    try {
      const a = await api(`airport?icao=${encodeURIComponent(icao)}`);
      this.drawAirport(a);
      return a;
    } catch { return null; /* not known yet: drawn when the flight fetches it */ }
  },
  drawAirport(a) {
    if (!this.map || this.drawnAirports.has(a.icao)) return;
    this.drawnAirports.add(a.icao);
    const plan = S.state.plan || {};
    const mine = [plan.origin, plan.destination, plan.alternate, S.flight?.origin, S.flight?.destination].includes(a.icao);
    AtcMap.runways(mine ? this.map : this.minorLayer, a, { minor: !mine });
    this.declutter();
    this.layout(a.icao);
  },
  /* An airport's ground, close in: taxiways and runways from zoom 13, their names from 15, the gates' names from 16
     (the map stays quick further out, and readable). Drawn again when ground gives a gate (yours, and who's where). */
  async layout(icao, again = false) {
    if (!this.map || (this.grounds.has(icao) && !again)) return;
    let a;
    try { a = await api(`airport/layout?icao=${encodeURIComponent(icao)}`); } catch { return; /* not known yet */ }
    const old = this.grounds.get(icao);
    if (old) Object.values(old).forEach((l) => l.remove?.());
    const g = { base: L.layerGroup(), labels: L.layerGroup(), gates: L.layerGroup(), gateLabels: L.layerGroup() };
    AtcMap.ground({ ...g, renderer: this.groundRenderer }, a);
    this.grounds.set(icao, g);
    this.layoutAtis = this.layoutAtis || {};
    this.layoutAtis[icao] = a.atis || "";  // (the ATIS its arrival and departure tags are from)
    this.groundZoom();
  },
  groundZoom() {
    const z = this.map.getZoom();
    for (const g of this.grounds.values()) {
      for (const [layer, from] of [[g.base, 13], [g.gates, 14], [g.labels, 15], [g.gateLabels, 16]]) {
        const on = z >= from;
        if (on && !this.map.hasLayer(layer)) layer.addTo(this.map);
        else if (!on && this.map.hasLayer(layer)) layer.remove();
      }
    }
  },
  focus(a) {
    showTab("map");
    this.drawAirport(a);
    this.setFollow(false);
    this.map.setView([a.lat, a.lon], 13);
  },

  /* ATC zones: the airspace the engine hands over at, drawn from the same data it uses. */
  /* The airports with airline service in view: a dot each and its code, the large ones only when zoomed far out.
     Fetched again when the view has really changed (following the aircraft pans it all the time). */
  setAirports(on) {
    this.aptOn = on;
    $("#map-airports").setAttribute("aria-pressed", String(on));
    try { localStorage.setItem("map-airports", on ? "on" : "off"); } catch { /* not remembered */ }
    this.aptView = null;
    if (this.minorLayer) { if (on) this.minorLayer.addTo(this.map); else this.minorLayer.remove(); }
    if (on) this.airportsSoon(0); else this.aptLayer?.clearLayers();
  },
  airportsSoon(delay = 500) {
    if (!this.map || !this.aptOn) return;
    const v = this.aptView;
    if (v && v.zoom === this.map.getZoom() && v.bounds.contains(this.map.getBounds())) return;
    clearTimeout(this.aptTimer);
    this.aptTimer = setTimeout(() => this.airports(), delay);
  },
  async airports() {
    if (!this.map || !this.aptOn) return;
    const zoom = this.map.getZoom(), b = this.map.getBounds().pad(0.25);
    let r;
    try {
      r = await api(`airports/around?south=${b.getSouth().toFixed(3)}&west=${b.getWest().toFixed(3)}&north=${b.getNorth().toFixed(3)}&east=${b.getEast().toFixed(3)}`);
    } catch { return; }
    if (!this.aptOn) return;
    this.aptView = { zoom, bounds: b };
    this.aptLayer.clearLayers();
    const mine = new Set((this.zonesOn ? this.zoneAirports : []).map((a) => a.icao));  // the flight's own: drawn already
    for (const a of r.airports) {
      if (mine.has(a.icao) || (zoom < 6 && !a.large)) continue;
      const code = a.iata || a.icao;
      const size = a.large ? "big" : zoom < 8 ? "small" : "";
      const icon = L.divIcon({ className: `apt-icon ${size}`, iconSize: [12, 12], iconAnchor: [6, 6],
        html: `<span class="apt-dot" data-rank="${a.large ? 40 : 20}"></span><span class="apt-code" translate="no">${esc(code)}</span>` });
      const m = L.marker([a.lat, this.path.lon(a.lon)], { icon, pane: "apts", keyboard: false, title: `${a.icao} ${a.name}` });
      m.bindPopup(() => this.airportPopup(a));
      m.addTo(this.aptLayer);
    }
    this.declutter();
  },
  /** The labels that would overlap, the less important hidden (atcmap.js), once the map has drawn them. */
  declutter() {
    if (!this.map || this.declutterSoon) return;
    this.declutterSoon = requestAnimationFrame(() => { this.declutterSoon = null; AtcMap.declutter(this.map.getContainer(), this.map.getZoom()); });
  },
  airportPopup(a) {
    let away = "";
    if (S.own) {  // how far and which way from the aircraft
      const rad = Math.PI / 180, f1 = S.own.lat * rad, f2 = a.lat * rad, dl = (a.lon - S.own.lon) * rad;
      const nm = 3440.065 * 2 * Math.asin(Math.sqrt(Math.sin((f2 - f1) / 2) ** 2 + Math.cos(f1) * Math.cos(f2) * Math.sin(dl / 2) ** 2));
      const brg = (Math.atan2(Math.sin(dl) * Math.cos(f2), Math.cos(f1) * Math.sin(f2) - Math.sin(f1) * Math.cos(f2) * Math.cos(dl)) / rad + 360) % 360;
      away = `<div class="muted small">${Math.round(nm)} nm, ${String(Math.round(brg) % 360).padStart(3, "0")}°</div>`;
    }
    return `<div translate="no"><b>${esc(a.icao)}${a.iata ? ` / ${esc(a.iata)}` : ""}</b><div>${esc(a.name)}</div>`
      + `${a.city ? `<div class="muted small">${esc(a.city)}</div>` : ""}${away}</div>`;
  },
  setZones(on) {
    this.zonesOn = on;
    $("#map-zones").setAttribute("aria-pressed", String(on));
    $("#map-legend").hidden = !on;
    try { localStorage.setItem("map-zones", on ? "on" : "off"); } catch { /* not remembered: fine */ }
    if (on) this.zonesSoon(0); else this.zoneLayer?.clearLayers();
  },
  zonesSoon(delay = 400) {
    if (!this.map) return;
    if (this.zonesTimer && delay) return;  // one is on its way already: never pushed back, or a moving map starves it
    clearTimeout(this.zonesTimer);
    this.zonesTimer = setTimeout(() => { this.zonesTimer = null; this.zones(); }, delay);
  },
  // Following the aircraft moves the map several times a second: the zones are fetched again only when the view
  // has really changed (another zoom, or panned out of the area last drawn), else the wait never ends.
  viewChanged() {
    this.airportsSoon();
    const v = this.zonesView;
    if (v && v.zoom === this.map.getZoom() && v.bounds.contains(this.map.getBounds())) return;
    this.zonesSoon();
  },
  flightChanged(f) {
    this.syncRules();
    const arr = f?.final && f.final.runway !== f.final.planned ? f.final : null;
    const star = f?.star || null;
    if ((arr?.runway || "") !== (this.arrivalKey || "") || (star?.name || "") !== (this.starKey || "")) {
      // A runway or a STAR other than the plan's: the route redrawn to it
      this.arrival = arr;
      this.arrivalKey = arr?.runway || "";
      this.star = star;
      this.starKey = star?.name || "";
      this.plan(S.state?.plan);
    }
    // A handoff changes who is highlighted, a taxi clearance the route drawn; otherwise the zones only need an
    // occasional refresh.
    const who = `${f?.tuned?.station || ""}|${f?.expected?.station || ""}|${f?.taxi || ""}`;
    if (who !== this.zonesWho || Date.now() - this.zonesAt > 20000) { this.zonesWho = who; this.zonesSoon(); }
  },
  async zones() {
    if (!this.map) return;  // (fetched with the zones off too: the runways in use follow the ATIS whatever's shown)
    const b = this.map.getBounds();
    let z;
    try {
      z = await api(`zones?south=${b.getSouth().toFixed(3)}&west=${b.getWest().toFixed(3)}&north=${b.getNorth().toFixed(3)}&east=${b.getEast().toFixed(3)}`);
    } catch { return; /* nothing to draw yet */ }
    this.zonesAt = Date.now();
    this.zonesView = { zoom: this.map.getZoom(), bounds: b.pad(0.3) };
    // The airports around the flight, with a plan or without one: their runways, taxiways and gates for when you zoom in.
    for (const ap of z.airports || []) {
      if (!this.drawnAirports.has(ap.icao)) this.airport(ap.icao);
      else if (!this.grounds.has(ap.icao)) this.layout(ap.icao);  // (not known when it was first asked for)
    }
    const gate = z.gate ? `${z.gate.icao}:${z.gate.name}` : "";
    if (gate !== this.gateSeen) {  // ground gave a gate: the gates drawn again, yours among them
      this.gateSeen = gate;
      if (z.gate) this.layout(z.gate.icao, true);
    }
    // An ATIS other than the one the ground was drawn with (a new letter, or the first one, come after the airport was
    // drawn without it): the runways in use and the closures again. Only a change of letter used to: drawn before the
    // real ATIS was in, Los Angeles showed no runways in use until the next letter, an hour on.
    this.layoutAtis = this.layoutAtis || {};
    for (const [icao, letter] of Object.entries(z.atis || {})) {
      if (this.grounds.has(icao) && (this.layoutAtis[icao] || "") !== (letter || "")) {
        this.layoutAtis[icao] = letter || "";
        this.layout(icao, true);
      }
    }
    if (!this.zonesOn) return;
    this.zoneLayer.clearLayers();
    AtcMap.zones(this.zoneLayer, z, { vfr: this.mode === "vfr" });  // atcmap.js, shared with the website
    this.zoneAirports = z.airports || [];
    this.declutter();
    this.drawNotams();
    $("#map-legend .lg-talk").innerHTML = AtcMap.talk(z);
  },
};

/* ---------- Airport Lookup ---------- */

const KINDS = [["international", "International"], ["airport", "Other airports"], ["heliport", "Helipads"]];

const Lookup = {
  shown: false,
  kinds: null,
  show() {
    if (!this.shown) { this.shown = true; this.kinds = null; this.filters(); this.search($("#lookup-q").value.trim()); }
    $("#lookup-q").focus();
  },
  chosen() {
    if (this.kinds === null) this.kinds = (S.state.lookup_kinds || ["international"]).slice();
    return this.kinds;
  },
  filters(counts) {
    const on = this.chosen();
    $("#lookup-filters").innerHTML = KINDS.map(([id, label]) => {
      const n = counts ? ` <span class="muted">${counts[id] || 0}</span>` : "";
      return `<button class="switch ${on.includes(id) ? "on" : ""}" data-kind="${id}">${label}${n}</button>`;
    }).join("");
    $$("#lookup-filters [data-kind]").forEach((b) => (b.onclick = () => this.toggle(b.dataset.kind)));
  },
  async toggle(kind) {
    const on = this.chosen();
    const next = on.includes(kind) ? on.filter((k) => k !== kind) : [...on, kind];
    this.kinds = next.length ? next : KINDS.map(([id]) => id);  // none chosen means show everything
    this.filters();
    await this.search($("#lookup-q").value.trim());
    Settings.save("ui", "lookup_kinds", this.kinds).catch(() => {});
  },
  async search(q) {
    try {
      const kinds = this.chosen().map((k) => `&kinds=${encodeURIComponent(k)}`).join("");
      const r = await api(`airports/search?q=${encodeURIComponent(q)}${kinds}`);
      this.filters(r.counts);
      $("#lookup-hint").textContent = `${r.matching} of ${r.known} airport${r.known === 1 ? "" : "s"} known on this computer (every airport a flight visits is saved). Any other ICAO is fetched from the sim during a flight.`;
      $("#lookup-results").innerHTML = r.airports.map((a) => `<span class="chip" data-icao="${esc(a.icao)}"><b>${esc(a.icao)}</b>${esc(a.name)}</span>`).join("")
        || '<p class="muted small">Nothing matches these filters.</p>';
    } catch (e) { fail(e); }
  },
  async open(icao) {
    const box = $("#lookup-detail");
    box.innerHTML = `<p class="muted">Looking up ${esc(icao)} ...</p>`;
    try {
      const a = await api(`airport?icao=${encodeURIComponent(icao)}`);
      this.current = a;
      const running = S.state.status === "running";
      box.innerHTML = `<div class="detail">
        <h2>${esc(a.icao)} &nbsp;${esc(a.name)}</h2>
        <div class="meta">Elevation ${a.elev_ft.toLocaleString()} ft &middot; ${a.lat.toFixed(4)}, ${a.lon.toFixed(4)} &middot; magnetic variation ${Math.abs(a.magvar).toFixed(1)}&deg;${a.magvar >= 0 ? "E" : "W"}
          &nbsp;<button class="btn small" id="lk-map">Show on map</button> <button class="btn small" id="lk-dest">Fly here</button></div>
        <h3>Frequencies</h3>
        <table><tr><th></th><th>MHz</th><th>Name</th></tr>${a.all_frequencies.map((f) => `<tr class="${running ? "tunable" : ""}" data-mhz="${f.mhz}" title="${running ? "Tune COM1" : ""}">
          <td><b>${esc(f.label)}</b></td><td class="mono">${mhz(f.mhz)}</td><td class="muted">${esc(f.name)}</td></tr>`).join("") || '<tr><td colspan="3" class="muted">None listed</td></tr>'}</table>
        <h3>Runways</h3>
        <table><tr><th>Runway</th><th>Length</th><th>Width</th><th>Heading</th><th>ILS</th><th>Approaches</th></tr>${a.runways.map((r) => `<tr>
          <td><b>${esc(r.name)}</b></td><td>${r.length_ft.toLocaleString()} ft</td><td>${r.width_ft} ft</td><td>${String(r.heading_mag).padStart(3, "0")}&deg;</td><td>${esc(r.ils.join(", ") || "—")}</td>
          <td>${esc(Object.entries(r.approaches || {}).filter(([, v]) => v.length).map(([end, v]) => `${end}: ${v.join(", ")}`).join("  ·  ") || "visual only")}</td></tr>`).join("")}</table>
        ${a.taxiways.length ? `<h3>Taxiways</h3><div class="muted small">${esc(a.taxiways.join(", "))}</div>` : ""}
        <div class="muted small" style="margin-top:8px">${a.parking} parking spots</div></div>`;
      $("#lk-map").onclick = () => MapView.focus(a);
      $("#lk-dest").onclick = () => { Flight.open(); Flight.sub("manual"); $("#mp-destination").value = a.icao; };
      $$("#lookup-detail tr.tunable").forEach((tr) => (tr.onclick = () => tune(Number(tr.dataset.mhz))));
    } catch (e) { box.innerHTML = `<div class="error" style="margin:0">${esc(e.message)}</div>`; }
  },
};
let searchTimer;
$("#lookup-q").addEventListener("input", (e) => { clearTimeout(searchTimer); searchTimer = setTimeout(() => Lookup.search(e.target.value), 200); });
$("#lookup-q").addEventListener("keydown", (e) => { if (e.key === "Enter") Lookup.open(e.target.value.trim().toUpperCase()); });
$("#lookup-go").onclick = () => Lookup.open($("#lookup-q").value.trim().toUpperCase());
$("#lookup-results").addEventListener("click", (e) => { const c = e.target.closest(".chip"); if (c) Lookup.open(c.dataset.icao); });

/* ---------- the ATC tab's boxes, resized ---------- */

const Split = {
  key: "atc-sizes",
  sizes() { try { return JSON.parse(localStorage.getItem(this.key) || "{}") || {}; } catch { return {}; } },
  keep(sizes) { try { localStorage.setItem(this.key, JSON.stringify(sizes)); } catch { /* not remembered: fine */ } },
  apply(ids, height) {
    for (const id of ids) {
      const el = document.getElementById(id);
      if (!el) continue;
      el.style.height = height ? `${height}px` : "";
      el.classList.toggle("sized", !!height);
    }
  },
  init() {
    const saved = this.sizes();
    $$(".splitter").forEach((bar) => {
      const ids = bar.dataset.for.split(",");
      this.apply(ids, saved[ids[0]]);
      bar.addEventListener("dblclick", () => { const s = this.sizes(); delete s[ids[0]]; this.keep(s); this.apply(ids, 0); });
      bar.addEventListener("pointerdown", (e) => {
        const shown = ids.map((id) => document.getElementById(id)).find((el) => el && !el.hidden);
        if (!shown) return;
        e.preventDefault();
        bar.setPointerCapture(e.pointerId);
        bar.classList.add("dragging");
        const y0 = e.clientY, h0 = shown.getBoundingClientRect().height;
        const room = $("#page-atc").getBoundingClientRect().height - 200; // the radio log keeps some room
        let h = h0;
        const move = (ev) => { h = Math.round(Math.max(48, Math.min(room, h0 + ev.clientY - y0))); this.apply(ids, h); };
        const up = () => {
          bar.classList.remove("dragging");
          bar.removeEventListener("pointermove", move);
          const s = this.sizes(); s[ids[0]] = h; this.keep(s);
        };
        bar.addEventListener("pointermove", move);
        bar.addEventListener("pointerup", up, { once: true });
        bar.addEventListener("pointercancel", up, { once: true });
      });
    });
  },
};
Split.init();

/* ---------- a view in a window of its own ---------- */

// "?view=map": this window shows the one view, popped out of the main window, with no tabs. ATC and the Live Map
// side by side, on the taxi and wherever it's busy, instead of going from tab to tab.
const SOLO = (() => {
  const view = new URLSearchParams(location.search).get("view");
  return $$(".tab").some((t) => t.dataset.tab === view) ? view : "";
})();
if (SOLO) {
  document.body.classList.add("solo");
  document.title = ["LocalTC", $$(".tab").find((t) => t.dataset.tab === SOLO).textContent].join(" - ");
}
let soloShown = false;
/** The popped-out view, once LocalTC's state is in (drawn before it, the map was the light one and the switches off),
    the map where the main window's was: the same place, zoom, IFR or VFR, and following or not. */
function showSolo() {
  if (!SOLO || soloShown) return;
  soloShown = true;
  showTab(SOLO);
  const q = new URLSearchParams(location.search);
  if (SOLO === "map" && MapView.map && q.has("lat")) {
    if (q.get("mode")) MapView.setMode(q.get("mode"));
    MapView.map.setView([Number(q.get("lat")), Number(q.get("lon"))], Number(q.get("z")) || MapView.map.getZoom());
    MapView.setFollow(q.get("follow") === "1");
  }
}
$("#btn-popout").onclick = async () => {
  const view = $(".tab.active")?.dataset.tab || "atc";
  const at = {};
  if (view === "map" && MapView.map) {  // the pop-out opens where this map is
    const c = MapView.map.getCenter();
    Object.assign(at, { lat: c.lat.toFixed(5), lon: c.lng.toFixed(5), z: String(MapView.map.getZoom()), mode: MapView.mode,
                        follow: MapView.follow ? "1" : "0" });
  }
  try {
    const r = await api("window/popout", { view, at });
    if (r.url) window.open(r.url, `localtc-${view}`, "width=620,height=700"); // (in the browser: its own window)
  } catch (e) { fail(e); }
};

/* ---------- start ---------- */

api("state").then(setState).catch(fail);
api("efb").then((d) => Efb.update(d)).catch(() => {});
api("settings").then((s) => (S.settings = s)).catch(() => {});
connect();
