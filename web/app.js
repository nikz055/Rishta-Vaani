// Tap to speak, tap again to send. The recording is turned into 16 kHz mono WAV
// in the browser, sent to the server, and the translation is played back.
// While a turn is being translated or played, both microphones are paused so
// the translated audio is never picked up and translated again.

const SIDES = {
  elder: { label: "Elder", defaults: { lang: "hi-IN", gender: "Female" } },
  child: { label: "Grandchild", defaults: { lang: "en-IN", gender: "Female" } },
};
const TARGET_RATE = 16000;
const MIN_SECONDS = 0.4;

const $ = (sel, root = document) => root.querySelector(sel);
const state = { busy: false, recorder: null, stream: null, chunks: [], side: null };

async function init() {
  const cfg = await fetch("/api/config").then((r) => r.json());
  $("#mock-badge").hidden = !cfg.mock;
  for (const [side, info] of Object.entries(SIDES)) {
    const card = $(`.person[data-side="${side}"]`);
    const lang = $(".lang", card);
    const gender = $(".gender", card);
    for (const [code, name] of Object.entries(cfg.languages)) lang.add(new Option(name, code));
    for (const g of cfg.genders) gender.add(new Option(g, g));
    lang.value = info.defaults.lang;
    gender.value = info.defaults.gender;
    $(".mic", card).addEventListener("click", () => onMic(side));
  }
  refreshSpend();
}

function card(side) { return $(`.person[data-side="${side}"]`); }
function setHint(side, text) { $(".hint", card(side)).textContent = text; }
function notice(text) { $("#notice").textContent = text || ""; }

function setBusy(busy) {
  state.busy = busy;
  for (const side of Object.keys(SIDES)) {
    const mic = $(".mic", card(side));
    mic.disabled = busy && state.side !== side;
    if (busy && !state.recorder) mic.disabled = true;
  }
}

async function onMic(side) {
  if (state.recorder) {
    if (state.side === side) stopRecording();
    return;
  }
  if (state.busy) return;
  notice("");
  try {
    state.stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
    });
  } catch (e) {
    notice("Microphone permission is needed. Please allow it in the browser and try again.");
    return;
  }
  state.side = side;
  state.chunks = [];
  state.recorder = new MediaRecorder(state.stream);
  state.recorder.ondataavailable = (e) => e.data.size && state.chunks.push(e.data);
  state.recorder.onstop = () => sendTurn(side);
  state.recorder.start();
  $(".mic", card(side)).classList.add("recording");
  setHint(side, "Listening… tap to send");
  setBusy(true);
}

function stopRecording() {
  state.recorder.stop();
  state.stream.getTracks().forEach((t) => t.stop());
  $(".mic", card(state.side)).classList.remove("recording");
}

async function sendTurn(side) {
  const other = side === "elder" ? "child" : "elder";
  const blob = new Blob(state.chunks, { type: state.recorder.mimeType });
  state.recorder = null;
  setHint(side, "Translating…");
  setBusy(true);
  try {
    const { wav, seconds } = await toWav(blob);
    if (seconds < MIN_SECONDS) throw new Error("That was too short. Tap, speak, then tap again.");
    const form = new FormData();
    form.append("audio", new Blob([wav], { type: "audio/wav" }), "turn.wav");
    form.append("source", $(".lang", card(side)).value);
    form.append("target", $(".lang", card(other)).value);
    form.append("gender", $(".gender", card(side)).value);
    const res = await fetch("/api/turn", { method: "POST", body: form });
    const body = await res.json();
    if (!res.ok) throw new Error(body.error || `Something went wrong (${res.status}).`);
    const audio = addTurn(side, body);
    setHint(side, "");
    setHint(other, "Playing…");
    await play(audio);
  } catch (e) {
    notice(e.message);
  } finally {
    state.side = null;
    setBusy(false);
    for (const s of Object.keys(SIDES)) setHint(s, "Tap to speak");
    refreshSpend();
  }
}

function addTurn(side, t) {
  const li = $("#turn-tpl").content.firstElementChild.cloneNode(true);
  li.classList.add(side === "elder" ? "from-elder" : "from-child");
  $(".who", li).textContent = `${SIDES[side].label} said`;
  $(".heard", li).textContent = t.heard;
  $(".heard", li).lang = t.source.slice(0, 2);
  $(".translated", li).textContent = t.translated;
  $(".translated", li).lang = t.target.slice(0, 2);
  const s = t.stages_ms;
  const tag = t.mock ? " · mock" : t.cached ? " · cached" : "";
  $(".meta", li).textContent =
    `heard ${ms(s.stt)} · translated ${ms(s.translate)} · voiced ${ms(s.tts)} · ` +
    `total ${ms(t.total_ms)} · ₹${t.inr.toFixed(3)}${tag}`;
  const audio = new Audio("data:audio/wav;base64," + t.audio_b64);
  $(".replay", li).addEventListener("click", () => {
    if (!state.busy) play(audio).then(() => setBusy(false));
  });
  $("#feed").prepend(li);
  $("#empty").hidden = true;
  return audio;
}

function ms(v) { return v >= 1000 ? `${(v / 1000).toFixed(1)} s` : `${Math.round(v)} ms`; }

function play(audio) {
  return new Promise((resolve) => {
    setBusy(true);
    audio.onended = audio.onerror = () => resolve();
    audio.currentTime = 0;
    audio.play().catch(() => resolve());
  });
}

async function refreshSpend() {
  try {
    const s = await fetch("/api/spend").then((r) => r.json());
    $("#spend").textContent = `Today ₹${s.today_inr.toFixed(2)} of ₹${s.daily_cap_inr.toFixed(0)}`;
  } catch { /* the page still works without it */ }
}

// ---- recording -> 16 kHz mono 16-bit WAV --------------------------------

async function toWav(blob) {
  const ctx = new AudioContext();
  const decoded = await ctx.decodeAudioData(await blob.arrayBuffer());
  ctx.close();
  const frames = Math.ceil(decoded.duration * TARGET_RATE);
  const offline = new OfflineAudioContext(1, frames, TARGET_RATE);
  const src = offline.createBufferSource();
  src.buffer = decoded;
  src.connect(offline.destination);
  src.start();
  const rendered = await offline.startRendering();
  return { wav: encodeWav(rendered.getChannelData(0), TARGET_RATE), seconds: decoded.duration };
}

function encodeWav(samples, rate) {
  const buf = new ArrayBuffer(44 + samples.length * 2);
  const v = new DataView(buf);
  const str = (o, s) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
  str(0, "RIFF"); v.setUint32(4, 36 + samples.length * 2, true); str(8, "WAVE");
  str(12, "fmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true);
  v.setUint16(34, 16, true); str(36, "data"); v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const x = Math.max(-1, Math.min(1, samples[i]));
    v.setInt16(44 + i * 2, x < 0 ? x * 0x8000 : x * 0x7fff, true);
  }
  return buf;
}

init();
