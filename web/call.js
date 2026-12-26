// One side of a two-device call. The link says which side: /r/<room>?as=elder or ?as=grandchild.
//
// Tap to speak, tap again to send. The finished recording (16 kHz WAV) goes over the
// WebSocket; the server translates it and sends the translated speech to the other
// device and the captions to both. Turn-aware: while a turn is being translated or
// played on either device, both microphones stay paused. If the socket drops, the
// page reconnects to the same room by itself.

const params = new URLSearchParams(location.search);
const ROLE = params.get("as");
const PEER = ROLE === "elder" ? "grandchild" : "elder";
const ROOM = decodeURIComponent(location.pathname.split("/").filter(Boolean).pop() || "");
const MIN_SECONDS = 0.4;
const MAX_SECONDS = 25;          // the speech-to-text request takes up to 30 s
const RETRY_MS = [500, 1000, 2000, 3000, 5000];
const PING_MS = 15000;
const DEAD_MS = 40000;           // nothing heard for this long: treat the socket as dead
const ERROR_SHOW_MS = 7000;

const $ = (id) => document.getElementById(id);

const call = {
  ws: null,
  conn: "idle",                  // idle | connecting | open | reconnecting | ended | elsewhere | badlink
  retries: 0,
  retryTimer: null,
  lastSeen: 0,
  info: null,                    // the room's two sides, from /api/rooms/<id>
  peerOnline: false,
  peerSpeaking: false,
  mock: false,
  floor: "open",                 // open | translating | playing (set by the server)
  speaker: null,
  queued: 0,
  recording: false,
  recorder: null,
  stream: null,
  chunks: [],
  autoStop: null,
  sending: false,
  playing: false,
  playingId: null,
  playedIds: new Set(),
  held: [],                      // translations that arrived while this person was recording
  outbox: [],                    // messages and recordings waiting for the socket
  audio: null,                   // AudioContext, unlocked by the first tap
  history: [],
  audioById: new Map(),          // for "Play again" on the grandchild's screen
  callInr: 0,
  lastError: null,               // {code, message, mine, at}
};

let W = ELDER_WORDS["hi-IN"];    // the elder's words, set once the room's languages are known

// ---- start: find the room, then wait for the first tap -------------------------

async function boot() {
  if (ROLE !== "elder" && ROLE !== "grandchild") {
    call.conn = "badlink";
    $("gate-btn").hidden = true;
    $("gate-note").textContent = "This link is missing ?as=elder or ?as=grandchild.";
    return;
  }
  document.body.dataset.role = ROLE;
  try {
    const r = await fetch(`/api/rooms/${encodeURIComponent(ROOM)}`);
    if (r.status === 404) call.conn = "ended";
    else if (r.ok) call.info = await r.json();
  } catch { /* offline for now: the socket will retry */ }

  const elderLang = call.info?.elder.lang;
  W = ELDER_WORDS[elderLang] || ELDER_WORDS["hi-IN"];
  if (ROLE === "elder" && elderLang) document.documentElement.lang = elderLang.slice(0, 2);

  const btn = $("gate-btn");
  btn.textContent = ROLE === "elder" ? W.start : "Join the call";
  if (call.conn === "ended") {
    btn.disabled = true;
    $("gate-note").textContent = ROLE === "elder" ? W.ended
      : "This call link no longer works. Please start a new call.";
    return;
  }
  btn.addEventListener("click", join, { once: true });
}

async function join() {
  // Sound can only start from a tap, so open the audio output now.
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    call.audio = new Ctx();
    await call.audio.resume();
    const b = call.audio.createBuffer(1, 1, 22050);
    const s = call.audio.createBufferSource();
    s.buffer = b; s.connect(call.audio.destination); s.start();
  } catch { call.audio = null; }

  // Ask for the microphone once now, so the first real turn doesn't stop at a prompt.
  try {
    const st = await navigator.mediaDevices.getUserMedia({ audio: true });
    st.getTracks().forEach((t) => t.stop());
  } catch {
    showError("mic", micHelp(), true);
  }

  $("gate").hidden = true;
  $(ROLE).hidden = false;
  setupView();
  keepAwake();
  connect();
  setInterval(heartbeat, PING_MS);
  window.addEventListener("online", () => { if (needsReconnect()) reconnectNow(); });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      keepAwake();
      if (needsReconnect()) reconnectNow();
    }
  });
}

function micHelp() {
  if (!window.isSecureContext) return "The microphone only works over https (or on localhost).";
  return "Microphone permission is needed. Please allow it in the browser.";
}

async function keepAwake() {
  try { await navigator.wakeLock?.request("screen"); } catch { /* not supported or not allowed */ }
}

// ---- the socket, with automatic reconnect ---------------------------------------

function connect() {
  clearTimeout(call.retryTimer);
  if (call.ws) {
    call.ws.onclose = null;
    try { call.ws.close(); } catch { /* already closed */ }
  }
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws/${encodeURIComponent(ROOM)}?as=${ROLE}`);
  call.ws = ws;
  if (call.conn !== "reconnecting") call.conn = "connecting";
  render();
  ws.onopen = () => { call.lastSeen = Date.now(); };
  ws.onmessage = (e) => {
    call.lastSeen = Date.now();
    let msg;
    try { msg = JSON.parse(e.data); } catch { return; }
    onMessage(msg);
  };
  ws.onclose = (e) => onClose(ws, e.code);
}

function onClose(ws, code) {
  if (ws !== call.ws) return;
  call.ws = null;
  if (code === 4404) call.conn = "ended";
  else if (code === 4000) call.conn = "elsewhere";
  else if (code === 4400) call.conn = "badlink";
  else {
    call.conn = "reconnecting";
    const wait = RETRY_MS[Math.min(call.retries, RETRY_MS.length - 1)];
    call.retries += 1;
    call.retryTimer = setTimeout(connect, wait);
  }
  render();
}

function needsReconnect() {
  return call.conn === "reconnecting" || call.conn === "connecting";
}

function reconnectNow() {
  call.retries = 0;
  call.conn = "reconnecting";
  connect();
}

function heartbeat() {
  const ws = call.ws;
  if (!ws || ws.readyState !== WebSocket.OPEN) return;
  if (Date.now() - call.lastSeen > DEAD_MS) {
    // A dead network can take minutes to report a close; don't wait for it.
    ws.onclose = null;
    try { ws.close(); } catch { /* ignore */ }
    onClose(ws, 1006);
    return;
  }
  ws.send(JSON.stringify({ type: "ping" }));
}

function send(msg) {
  const data = msg instanceof ArrayBuffer ? msg : JSON.stringify(msg);
  if (call.ws && call.ws.readyState === WebSocket.OPEN) call.ws.send(data);
  else if (msg instanceof ArrayBuffer || msg.type === "played") call.outbox.push(data);
}

function flushOutbox() {
  const items = call.outbox.splice(0);
  for (const data of items) call.ws.send(data);
}

// ---- messages from the server ----------------------------------------------------

function onMessage(m) {
  switch (m.type) {
    case "hello": {
      const wasOnline = call.peerOnline && call.conn === "open";
      call.conn = "open";
      call.retries = 0;
      call.mock = m.mock;
      call.peerOnline = m.peer.online;
      call.peerSpeaking = m.peer.speaking;
      call.floor = m.floor; call.speaker = m.speaker; call.queued = m.queued;
      call.history = m.history;
      call.callInr = m.call_inr;
      call.sending = false;
      if (call.peerOnline && !wasOnline) chime();
      if (ROLE === "grandchild") renderFeed();
      flushOutbox();
      break;
    }
    case "state":
      call.floor = m.floor; call.speaker = m.speaker; call.queued = m.queued;
      call.sending = false;
      break;
    case "peer":
      if (m.online && !call.peerOnline) chime();
      call.peerOnline = m.online;
      if (!m.online) call.peerSpeaking = false;
      break;
    case "peer_speaking":
      call.peerSpeaking = m.on;
      break;
    case "turn":
      onTurn(m);
      break;
    case "error":
      call.sending = false;
      showError(m.code, m.message, m.from === ROLE);
      break;
    default:
      break; // pong
  }
  render();
}

function onTurn(m) {
  if (typeof m.call_inr === "number") call.callInr = m.call_inr;
  if (!call.history.some((t) => t.id === m.id)) {
    const { audio_b64, replay, call_inr, type, ...caption } = m;
    call.history.push(caption);
    if (ROLE === "grandchild") addTurn(caption);
  }
  if (!m.audio_b64) return;
  call.audioById.set(m.id, m.audio_b64);
  if (call.playedIds.has(m.id) || call.playingId === m.id || call.held.some((t) => t.id === m.id)) return;
  if (call.recording || call.playing) call.held.push(m);
  else playTurn(m);
}

// ---- playback ---------------------------------------------------------------------

async function playTurn(m) {
  call.playing = true;
  call.playingId = m.id;
  render();
  try { await playB64(m.audio_b64); } catch { /* still report it, so the call goes on */ }
  call.playing = false;
  call.playingId = null;
  call.playedIds.add(m.id);
  send({ type: "played", turn: m.id });
  render();
  drainHeld();
}

function drainHeld() {
  if (call.recording || call.playing || !call.held.length) return;
  playTurn(call.held.shift());
}

async function playB64(b64) {
  const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  const ctx = call.audio;
  if (ctx && ctx.state !== "running") await ctx.resume().catch(() => {});
  if (ctx && ctx.state === "running") {
    const buf = await ctx.decodeAudioData(bytes.buffer);
    return new Promise((resolve) => {
      const src = ctx.createBufferSource();
      src.buffer = buf;
      src.connect(ctx.destination);
      src.onended = resolve;
      setTimeout(resolve, (buf.duration + 2) * 1000); // in case "ended" never fires
      src.start();
    });
  }
  return new Promise((resolve) => {
    const a = new Audio("data:audio/wav;base64," + b64);
    a.onended = a.onerror = () => resolve();
    a.play().catch(() => resolve());
  });
}

function chime() {
  if (navigator.vibrate) navigator.vibrate(150);
  const ctx = call.audio;
  if (!ctx || ctx.state !== "running") return;
  const t = ctx.currentTime;
  for (const [freq, at] of [[660, 0], [880, 0.18]]) {
    const o = ctx.createOscillator();
    const g = ctx.createGain();
    o.type = "sine";
    o.frequency.value = freq;
    g.gain.setValueAtTime(0.0001, t + at);
    g.gain.exponentialRampToValueAtTime(0.35, t + at + 0.02);
    g.gain.exponentialRampToValueAtTime(0.0001, t + at + 0.4);
    o.connect(g).connect(ctx.destination);
    o.start(t + at);
    o.stop(t + at + 0.45);
  }
}

// ---- recording --------------------------------------------------------------------

function canSpeak() {
  return call.conn === "open" && call.peerOnline && call.floor === "open" &&
    !call.playing && !call.sending && !call.recording && !call.held.length;
}

function onMic() {
  if (call.recording) stopRecording();
  else startRecording();
}

async function startRecording() {
  if (!canSpeak()) return;
  call.lastError = null;
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
    });
  } catch {
    showError("mic", micHelp(), true);
    render();
    return;
  }
  if (!canSpeak()) { // the other person's turn started while the browser was asking
    stream.getTracks().forEach((t) => t.stop());
    render();
    return;
  }
  call.stream = stream;
  call.chunks = [];
  const rec = new MediaRecorder(stream);
  rec.ondataavailable = (e) => e.data.size && call.chunks.push(e.data);
  rec.onstop = () => finishRecording(rec);
  call.recorder = rec;
  rec.start();
  call.recording = true;
  send({ type: "speaking", on: true });
  call.autoStop = setTimeout(stopRecording, MAX_SECONDS * 1000);
  render();
}

function stopRecording() {
  clearTimeout(call.autoStop);
  if (call.recorder && call.recorder.state !== "inactive") call.recorder.stop();
}

async function finishRecording(rec) {
  call.stream?.getTracks().forEach((t) => t.stop());
  const blob = new Blob(call.chunks, { type: rec.mimeType });
  call.recorder = null;
  call.recording = false;
  call.sending = true;
  render();
  try {
    const { wav, seconds } = await toWav(blob);
    if (seconds < MIN_SECONDS) throw new RangeError("That was too short. Tap, speak, then tap again.");
    send(wav);
  } catch (e) {
    call.sending = false;
    send({ type: "speaking", on: false });
    const short = e instanceof RangeError;
    showError(short ? "retry" : "failed", short ? e.message : "Couldn't read the recording. Please try again.", true);
  }
  render();
  drainHeld();
}

// ---- what the screens show ---------------------------------------------------------

function showError(code, message, mine) {
  call.lastError = { code, message, mine, at: Date.now() };
  setTimeout(render, ERROR_SHOW_MS + 50);
}

function freshError() {
  const e = call.lastError;
  return e && Date.now() - e.at < ERROR_SHOW_MS ? e : null;
}

function setupView() {
  if (ROLE === "elder") {
    $("e-mic").addEventListener("click", onMic);
    $("e-reconnect").addEventListener("click", reconnectNow);
    $("e-reconnect").textContent = W.reconnect;
    $("e-message").lang = $("e-mine").lang = (call.info?.elder.lang || "hi-IN").slice(0, 2);
  } else {
    $("c-mic").addEventListener("click", onMic);
    $("c-reconnect").addEventListener("click", reconnectNow);
    $("c-copy").addEventListener("click", copyElderLink);
    $("c-qr-btn").addEventListener("click", toggleElderQr);
    $("c-cancel").addEventListener("click", cancelRecording);
  }
  mountVisuals();
}

function render() {
  if (ROLE === "elder") renderElder();
  else if (ROLE === "grandchild") renderChild();
}

function renderElder() {
  const conn = {
    open: call.peerOnline ? W.joined : W.waiting,
    connecting: W.reconnecting, reconnecting: W.reconnecting, idle: W.reconnecting,
    ended: W.ended, elsewhere: W.elsewhere, badlink: W.ended,
  }[call.conn];
  const el = $("e-conn");
  el.textContent = conn;
  el.className = "e-conn " + (call.conn === "open" && call.peerOnline ? "ok" : "wait");

  let status, sub = "";
  if (["ended", "elsewhere", "badlink"].includes(call.conn)) status = conn;
  else if (call.conn !== "open") status = W.reconnecting;
  else if (call.recording) { status = W.listening; sub = W.again; }
  else if (call.playing) status = W.listen;
  else if (call.sending || (call.floor === "translating" && call.speaker === ROLE)) status = W.sending;
  else if (call.floor === "translating") status = W.incoming;
  else if (call.floor === "playing" && call.speaker === ROLE) status = W.peer_listening;
  else if (call.floor === "playing") status = W.listen;
  else if (!call.peerOnline) status = W.waiting;
  else if (call.peerSpeaking) status = W.peer_speaking;
  else status = W.tap;

  const err = freshError();
  const mic = $("e-mic");
  if (err && err.mine && !call.recording) {
    sub = W[err.code] || W.failed;
    $("e-sub").classList.add("error");
  } else {
    $("e-sub").classList.remove("error");
  }
  $("e-status").textContent = status;
  $("e-sub").textContent = sub;
  mic.disabled = !call.recording && !canSpeak();
  mic.classList.toggle("recording", call.recording);
  mic.classList.toggle("playing", call.playing);
  mic.setAttribute("aria-label", status);

  const fromPeer = [...call.history].reverse().find((t) => t.from === PEER);
  const mine = [...call.history].reverse().find((t) => t.from === ROLE);
  $("e-message").textContent = fromPeer ? fromPeer.translated : "";
  $("e-mine").textContent = mine ? `${W.you_said}: ${mine.heard}` : "";
  renderVisuals();
}

function renderChild() {
  $("c-mock").hidden = !call.mock;
  const conn = {
    open: "Connected", connecting: "Connecting…", reconnecting: "Reconnecting…", idle: "Connecting…",
    ended: "This call has ended. Start a new one.", elsewhere: "Opened on another screen",
    badlink: "This link isn't right",
  }[call.conn];
  const c = $("c-conn");
  c.textContent = conn;
  c.className = "c-conn " + (call.conn === "open" ? "ok" : "wait");
  $("c-peer").textContent = call.conn !== "open" ? ""
    : !call.peerOnline ? "Elder not here yet"
    : call.peerSpeaking ? "Elder is speaking…" : "Elder is here";

  const me = langLabel(call.info?.grandchild.lang_name);
  const them = langLabel(call.info?.elder.lang_name);
  const out = me && them ? `${me} → ${them}` : "";
  const back = me && them ? `${them} → ${me}` : "";
  let head, sub = "", detail = "";
  if (["ended", "elsewhere", "badlink"].includes(call.conn)) head = conn;
  else if (call.conn !== "open") { head = "Reconnecting"; detail = "Your recording is kept and sent when back."; }
  else if (call.recording) { head = "Listening"; sub = me; detail = "Tap the arrow to send, or the cross to cancel."; }
  else if (call.playing) { head = "Hearing the elder"; sub = back; }
  else if (call.sending || (call.floor === "translating" && call.speaker === ROLE)) { head = "Translating"; sub = out; }
  else if (call.floor === "translating") { head = "Translating"; sub = back; detail = "The elder's words are on the way."; }
  else if (call.floor === "playing" && call.speaker === ROLE) { head = "The elder is hearing you"; sub = them; }
  else if (call.floor === "playing") { head = "Hearing the elder"; sub = back; }
  else if (!call.peerOnline) {
    head = "Waiting for the elder";
    sub = them;
    detail = call.history.length ? "They dropped off. Waiting for them to come back." : "Send them the elder's link.";
  }
  else if (call.peerSpeaking) { head = "The elder is speaking"; sub = them; }
  else { head = "Tap to speak"; sub = out; }
  if (call.queued && call.floor !== "open") detail = `${call.queued} more waiting`;
  $("c-head").textContent = head;
  $("c-langs").textContent = sub;
  $("c-status").textContent = detail;
  $("c-cancel").hidden = !call.recording;

  const err = freshError();
  $("c-notice").textContent = !err ? ""
    : err.mine ? err.message : `The elder's last turn couldn't be translated: ${err.message}`;

  const mic = $("c-mic");
  mic.disabled = !call.recording && !canSpeak();
  mic.classList.toggle("recording", call.recording);
  mic.setAttribute("aria-label", call.recording ? "Tap to send" : "Tap to speak");

  const n = call.history.length;
  $("c-total").textContent = n ? `${n} turn${n === 1 ? "" : "s"} this call` : "";
  $("c-empty").hidden = n > 0;
  renderVisuals();
}

function langLabel(name) { return name ? name.replace(/^.*\(|\)$/g, "") : ""; }

// ---- live visuals: the thread, the timer and whose colour fills the screen --------

let thread = null;
let timer = null;

function mountVisuals() {
  const id = ROLE === "elder" ? "e" : "c";
  if (window.RVThread) thread = RVThread.mount($(`${id}-thread`));
  if (window.RVTimer) timer = RVTimer($(`${id}-timer`), { limit: MAX_SECONDS });
}

function renderVisuals() {
  const voice = call.recording || call.sending ? ROLE
    : call.playing ? PEER
    : call.floor !== "open" && call.speaker ? call.speaker
    : call.peerSpeaking ? PEER : null;
  document.body.dataset.voice = voice || ROLE;
  document.body.toggleAttribute("data-live", Boolean(voice));
  timer?.run(call.recording);
  if (!thread) return;
  const mode = call.recording ? "live"
    : call.playing ? "hearing"
    : call.sending || call.floor === "translating" ? "transit"
    : call.floor === "playing" || call.peerSpeaking ? "speaking"
    : "idle";
  const flow = voice === "elder" ? 1 : voice === "grandchild" ? -1 : 0;
  thread.setStream(call.recording ? call.stream : null).setState({ mode, flow });
}

// The grandchild's cross: stop listening and throw the recording away.
function cancelRecording() {
  const rec = call.recorder;
  if (!call.recording || !rec) return;
  clearTimeout(call.autoStop);
  rec.onstop = () => {
    call.stream?.getTracks().forEach((t) => t.stop());
    call.recorder = null;
    call.recording = false;
    send({ type: "speaking", on: false });
    render();
    drainHeld();
  };
  if (rec.state !== "inactive") rec.stop();
}

function renderFeed() {
  $("c-feed").replaceChildren();
  for (const t of call.history) addTurn(t);
}

function addTurn(t) {
  const li = $("c-turn-tpl").content.firstElementChild.cloneNode(true);
  const mine = t.from === ROLE;
  li.classList.add(mine ? "from-me" : "from-peer", t.from === "elder" ? "from-elder" : "from-child");
  li.querySelector(".who").textContent = mine ? "You said" : "Elder said";
  const heard = li.querySelector(".heard");
  heard.textContent = t.heard;
  heard.lang = t.source.slice(0, 2);
  const tr = li.querySelector(".translated");
  tr.textContent = t.translated;
  tr.lang = t.target.slice(0, 2);
  window.RVStages?.render(li.querySelector(".meta"), t);
  const replay = li.querySelector(".replay");
  replay.dataset.turn = t.id;
  replay.addEventListener("click", () => replayTurn(t.id));
  $("c-feed").prepend(li);
  updateReplays();
}

function updateReplays() {
  for (const b of document.querySelectorAll(".replay")) {
    b.hidden = !call.audioById.has(Number(b.dataset.turn));
  }
}

async function replayTurn(id) {
  const b64 = call.audioById.get(id);
  if (!b64 || call.playing || call.recording) return;
  call.playing = true;   // keeps the microphone paused while it plays
  render();
  try { await playB64(b64); } catch { /* ignore */ }
  call.playing = false;
  render();
  drainHeld();
}

function toggleElderQr() {
  const fig = $("c-qr"), btn = $("c-qr-btn");
  const url = `${location.origin}/r/${encodeURIComponent(ROOM)}?as=elder`;
  const img = fig.querySelector("img");
  if (!img.src) img.src = `/api/qr?link=${encodeURIComponent(url)}`;
  fig.hidden = !fig.hidden;
  btn.setAttribute("aria-expanded", String(!fig.hidden));
}

async function copyElderLink() {
  const url = `${location.origin}/r/${encodeURIComponent(ROOM)}?as=elder`;
  const btn = $("c-copy");
  try {
    await navigator.clipboard.writeText(url);
    btn.textContent = "Copied";
  } catch {
    window.prompt("Copy the elder's link:", url);
  }
  setTimeout(() => { btn.textContent = "Copy elder's link"; }, 2000);
}

boot();
