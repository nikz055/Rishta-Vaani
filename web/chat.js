// Family chat page. Everyone sees each message in their own language.
// Elders get a simple screen: new messages play aloud by themselves (the sender's real
// voice first, then the translation), and one big button records a reply that sends
// itself when they stop talking.

const $ = (s, el = document) => el.querySelector(s);
const famId = location.pathname.split("/").filter(Boolean).pop();
const params = new URLSearchParams(location.search);

const MAX_SECONDS = 180;         // up to 3 minutes: long stories go through Dictate
const SILENCE_MS = 1400;         // stop by itself after this much quiet, once speech was heard
const MIN_SPEECH_MS = 400;
const SPEECH_LEVEL = 0.035;      // RMS above this counts as speech

let fam = null, me = null, words = null, ws = null;
const seen = new Map();          // message id -> element
let lastIncoming = null;
let playing = Promise.resolve();

const EN = {
  start: "Open the family chat", tap: "Tap to talk", listening: "Listening… tap to send",
  sending: "Sending…", incoming: "A message is coming…", listen: "Play again",
  reconnecting: "Reconnecting…", retry: "Couldn't hear that clearly. Please try again.",
  failed: "Something went wrong. Please try again.", mic: "Please allow the microphone.",
  ended: "This family chat link no longer works.", you_said: "You said", news: "Today's family news", helper: "Talk to your helper", helper_end: "End the talk",
  question: "Today's question",
  unsent: "Not sent yet. Your message is kept.", resend: "Send again",
};
const w = (k) => (words && words[k]) || EN[k];

// ---- startup -------------------------------------------------------------

async function boot() {
  const res = await fetch(`/api/families/${famId}`);
  if (!res.ok) { return fatal(EN.ended); }
  fam = await res.json();
  let stored = null;
  try { stored = localStorage.getItem(`rv:${famId}`); } catch {}
  me = fam.members.find((m) => m.id === params.get("m")) || fam.members.find((m) => m.id === stored);
  if (!me) return showPick();
  rememberMe(famId, me.id);
  if (params.get("m") !== me.id) history.replaceState(null, "", `?m=${me.id}`);

  words = me.is_elder && typeof ELDER_WORDS !== "undefined" ? ELDER_WORDS[me.lang] : null;
  document.documentElement.lang = me.lang.slice(0, 2);
  document.body.classList.toggle("elder", me.is_elder);
  $("#gate-title").textContent = `${me.address_as || me.name} (${fam.name})`;
  $("#gate-sub").textContent = me.is_elder ? "" : `You'll read and hear everything in ${me.lang_name}.`;
  $("#gate-go").textContent = w("start");
  $("#gate").hidden = false;
  $("#gate-go").addEventListener("click", enter, { once: true });
}

async function showPick() {
  $("#pick-title").textContent = `Join ${fam.name}`;
  const langs = (await (await fetch("/api/config")).json()).languages;
  const sel = $("#j-lang");
  for (const [k, name] of Object.entries(langs)) sel.add(new Option(name, k));
  sel.value = guessLanguage(langs);
  relationChips($("#j-rel"), "jrel", "");
  if (fam.members.length) {
    const ul = $("#pick-list");
    for (const m of fam.members) {
      const li = document.createElement("li");
      const a = document.createElement("a");
      a.href = `?m=${m.id}`;
      a.textContent = m.address_as ? `${m.name} (${m.address_as})` : m.name;
      li.append(a);
      ul.append(li);
    }
    $("#pick-old").hidden = false;
  }
  $("#join").addEventListener("submit", async (e) => {
    e.preventDefault();
    const rel = document.querySelector('input[name="jrel"]:checked');
    const err = $("#j-err");
    err.textContent = "";
    if (!rel) { err.textContent = "Tap who you are in the family."; return; }
    const btn = $("#j-go");
    btn.disabled = true;
    try {
      const res = await fetch(`/api/families/${famId}/members`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(memberFrom($("#j-name").value, rel.value, sel.value, $("#j-pet").value, $("#j-bday").value)),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Couldn't join.");
      rememberMe(famId, data.member.id);
      location.href = data.link;
    } catch (x) {
      err.textContent = x.message;
      btn.disabled = false;
    }
  });
  $("#pick").hidden = false;
}

function waText() {
  const link = `${location.origin}/f/${famId}`;
  return `Join our family chat on Rishta Vaani. Talk in your own language, everyone hears you in theirs: ${link}`;
}

let inviteReady = false;
function showInvite() {
  $("#invite").hidden = false;
  if (inviteReady) return;
  inviteReady = true;
  const link = `${location.origin}/f/${famId}`;
  $("#invite-wa").href = `https://wa.me/?text=${encodeURIComponent(waText())}`;
  $("#invite-qr").src = `/api/qr?link=${encodeURIComponent(link)}`;
  $("#invite-copy").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(link); $("#invite-copy").textContent = "Copied ✓"; }
    catch { prompt("Copy this link:", link); }
  });
  $("#invite-close").addEventListener("click", () => { $("#invite").hidden = true; });
}

// ---- Before you call: what the elder shared lately, and a line to say to them ----
function prepTarget() {
  return me.is_elder ? null : fam.members.find((m) => m.is_elder && m.id !== me.id) || null;
}

function updatePrep() {
  const t = prepTarget();
  $("#prep-open").hidden = !t;
  if (t) {
    // the full label on wide screens, a short one on phones (see .pl/.ps in chat.css)
    const who = t.address_as || t.name, long = document.createElement("span"), short = document.createElement("span");
    long.className = "pl"; long.textContent = `Before you call ${who}`;
    short.className = "ps"; short.textContent = `${who}'s week`;
    $("#prep-open").replaceChildren(long, short);
    $("#prep-open").setAttribute("aria-label", `Before you call ${who}`);
  }
}

async function openPrep() {
  const t = prepTarget();
  if (!t) return;
  const who = t.address_as || t.name;
  $("#invite").hidden = true;
  $("#prep").hidden = false;
  $("#prep-title").textContent = `Before you call ${who}`;
  $("#prep-status").textContent = `Reading what ${who} shared this week…`;
  $("#prep-hl").replaceChildren();
  $("#prep-say").hidden = true;
  let p;
  try {
    const res = await fetch(`/api/families/${famId}/prep?m=${me.id}&about=${t.id}`);
    p = await res.json();
    if (!res.ok) throw new Error(p.error || "Could not get ready right now.");
  } catch (e) {
    $("#prep-status").textContent = e.message || "Could not get ready right now.";
    return;
  }
  $("#prep-status").textContent = p.highlights.length
    ? `What ${who} shared this week`
    : `${who} hasn't shared anything this week. A good way to start:`;
  for (const h of p.highlights) {
    const li = document.createElement("li");
    li.textContent = h;
    $("#prep-hl").append(li);
  }
  $("#prep-label").textContent = `Say this to ${who}, in ${p.lang_name.replace(/^.*\(|\)$/g, "")}`;
  $("#prep-native").textContent = p.say;
  $("#prep-native").lang = p.lang.slice(0, 2);
  $("#prep-roman").textContent = p.roman;
  $("#prep-roman").hidden = !p.roman;
  $("#prep-meaning").textContent = p.meaning;
  $("#prep-say").hidden = false;
  const url = (slow) => `/api/families/${famId}/prep/voice?m=${me.id}&about=${t.id}&slow=${slow}`;
  $("#prep-hear").onclick = () => queue(() => play(url(0), $("#prep-hear")));
  $("#prep-slow").onclick = () => queue(() => play(url(1), $("#prep-slow")));
}

// ---- line icons for the elder's buttons: one style, one colour ----
const ICONS = {
  news: '<path d="M11 5 6 9H3v6h3l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13"/>',
  helper: '<path d="M4 14v-2a8 8 0 0 1 16 0v2"/><rect x="3" y="13" width="4" height="6" rx="1.5"/><rect x="17" y="13" width="4" height="6" rx="1.5"/><path d="M19 19c0 1.5-2 2.5-5 2.5"/>',
  pandit: '<path d="M12 3c2.2 2.6 2.6 4.8 0 7.2C9.4 7.8 9.8 5.6 12 3z"/><path d="M3 13.5h18c0 3.1-4 5.5-9 5.5s-9-2.4-9-5.5z"/><path d="M9 21.5h6"/>',
  more: '<circle cx="5.5" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="18.5" cy="12" r="1.6" fill="currentColor" stroke="none"/>',
  replay: '<path d="M3.5 12a8.5 8.5 0 1 0 2.5-6"/><path d="M3 4v4.5h4.5"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2.5" fill="currentColor" stroke="none"/>',
  rec: '<circle cx="12" cy="12" r="5.5" fill="currentColor" stroke="none"/>',
};

function iconLabel(btn, icon, text) {
  btn.replaceChildren();
  if (icon) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    svg.classList.add("bi");
    svg.innerHTML = ICONS[icon];
    btn.append(svg);
  }
  const span = document.createElement("span");
  span.textContent = text;
  btn.append(span);
}

// ---- the daily bulletin: today's family news, retold and read aloud ----
async function playBulletin() {
  const btn = $("#elder-news");
  btn.disabled = true;
  try {
    const res = await fetch(`/api/families/${famId}/bulletin?m=${me.id}`);
    const b = await res.json();
    if (!res.ok) throw new Error(b.error || w("failed"));
    if (!b.text) { notice(me.is_elder ? "" : "Nothing new from the family today."); return; }
    await queue(() => play(`/api/families/${famId}/bulletin/voice?m=${me.id}`, btn));
  } catch (e) {
    notice(e.message || w("failed"));
  } finally {
    btn.disabled = false;
  }
}

// ---- the voice helper: a Sarvam voice agent reads the elder today's news and sends her reply ----
let helper = null;          // the live conversation, while she is talking to it
let helperInfo = null;
const SDK_URL = "https://cdn.jsdelivr.net/npm/@sarvam/voice-agents-sdk@0.0.42/dist/browser.js/+esm";

async function setupHelper() {
  try {
    const res = await fetch(`/api/families/${famId}/helper?m=${me.id}`);
    helperInfo = res.ok ? await res.json() : null;
  } catch { helperInfo = null; }
  const btn = $("#elder-helper");
  if (!helperInfo || !helperInfo.talk) return;
  btn.hidden = false;
  iconLabel(btn, "helper", w("helper"));
  btn.addEventListener("click", () => (helper ? stopHelper() : startHelper()));
}

async function startHelper() {
  const btn = $("#elder-helper");
  btn.disabled = true;
  btn.classList.add("busy");
  try {
    const sdk = await import(SDK_URL);
    const h = helperInfo;
    const config = {
      user_identifier_type: "custom", user_identifier: `${h.family}-${h.member}`,
      org_id: h.org_id, workspace_id: h.workspace_id, app_id: h.app_id,
      interaction_type: sdk.InteractionType.CALL, input_sample_rate: 16000, output_sample_rate: 22050,
      agent_variables: { family: h.family, member: h.member, key: h.key, name: h.name },
    };
    // The key stays on our server: the SDK asks our server for the signed address.
    helper = await sdk.createConversation(config, "kept-on-server", {
      platform: "browser",
      baseUrl: `${location.origin}/api/families/${famId}/rt/${me.id}/`,
      audioInterface: new sdk.BrowserAudioInterface(16000),
    });
    const ok = await helper.waitForConnect(8.0);
    if (!ok) throw new Error(w("failed"));
    iconLabel(btn, "stop", w("helper_end"));
    btn.classList.add("live");
    helper.waitForDisconnect().then(endHelper);
  } catch (e) {
    endHelper();
    notice(e.message || w("failed"));
  } finally {
    btn.disabled = false;
    btn.classList.remove("busy");
  }
}

async function stopHelper() {
  try { await helper?.stop(); } catch { /* already gone */ }
  endHelper();
}

function endHelper() {
  helper = null;
  const btn = $("#elder-helper");
  btn.classList.remove("live");
  iconLabel(btn, "helper", w("helper"));
}

function fatal(text) {
  document.body.innerHTML = "";
  const p = document.createElement("p");
  p.className = "fatal";
  p.textContent = text;
  document.body.append(p);
}

async function enter() {
  // This tap is what lets the browser play incoming messages later without another tap.
  $("#gate").hidden = true;
  $("#app").hidden = false;
  $("#fam-name").textContent = fam.name;
  $("#who").textContent = me.address_as ? `${me.name} (${me.address_as})` : me.name;
  if (me.is_elder) {
    $("#composer").hidden = true;
    $("#elder-bar").hidden = false;
    setElderMic("idle");
    iconLabel($("#elder-replay"), "replay", w("listen").replace("…", ""));
    $("#elder-replay").disabled = true;
    iconLabel($("#elder-news"), "news", w("news"));
    $("#elder-news").addEventListener("click", playBulletin);
    const more = $("#elder-more"), sheet = $("#elder-sheet");
    iconLabel(more, "more", w("more"));
    more.addEventListener("click", () => {
      sheet.hidden = !sheet.hidden;
      more.setAttribute("aria-expanded", String(!sheet.hidden));
      more.classList.toggle("on", !sheet.hidden);
    });
    setPandit("idle");
    setupHelper();
  }
  if (!me.is_elder) {
    updatePrep();
    $("#prep-open").addEventListener("click", openPrep);
    $("#prep-close").addEventListener("click", () => { $("#prep").hidden = true; });
    $("#invite-open").hidden = false;
    $("#wa-open").href = `https://wa.me/?text=${encodeURIComponent(waText())}`;
    $("#wa-open").hidden = false;
    $("#invite-open").addEventListener("click", showInvite);
    $("#voice-open").hidden = false;
    $("#voice-open").addEventListener("click", showOwnVoice);
    $("#letter-open").hidden = false;
    $("#letter-open").addEventListener("click", showLetter);
    if (params.get("new") || fam.members.length < 2) showInvite();
  }
  if (fam.sample) showSampleBar();
  if (fam.sample && !me.is_elder) showDifference();
  await loadHistory();
  connect();
  loadQuestion();
  loadDays();
  loadNudge();
}

// ---- family days: festivals, fasting days and birthdays coming up ----------------

// ---- a gentle nudge when you haven't written to Nani in a few days ----
async function loadNudge() {
  if (me.is_elder) return;
  try {
    const r = await fetch(`/api/families/${famId}/nudge?m=${me.id}`);
    const n = r.ok ? await r.json() : {};
    if (!n.elder) return;
    const key = `rv:nudge:${famId}:${me.id}:${new Date().toDateString()}`;
    if (localStorage.getItem(key)) return;
    localStorage.setItem(key, "1");
    const hasPrep = !$("#prep-open").hidden;
    toast(`You haven't written to ${n.elder} since ${n.since}. ${hasPrep ? "Tap for a line to say to her." : "Say hello?"}`,
      { ms: 8000, onOpen: hasPrep ? () => $("#prep-open").click() : () => $("#text").focus() });
  } catch (_) { /* a nudge is never worth an error */ }
}

async function loadDays() {
  if (me.is_elder) return;   // she hears these in her daily news; her screen keeps room for messages
  let d;
  try {
    const res = await fetch(`/api/families/${famId}/days?m=${me.id}`);
    d = await res.json();
    if (!res.ok) return;
  } catch { return; }
  d.items = d.items || [];
  const hideKey = `rv:days-told:${famId}:${d.items.map((i) => i.date + i.key).join(",")}`;
  const list = $("#days-list");
  list.replaceChildren();
  for (const it of d.items) {
    const li = document.createElement("li");
    li.className = `day ${it.kind}${it.in_days === 0 ? " today" : ""}`;
    const t = document.createElement("p");
    t.className = "day-text";
    t.lang = me.lang.slice(0, 2);
    t.textContent = it.text;
    li.append(t);
    if (it.wish) {
      const box = document.createElement("div");
      box.className = "day-wish";
      const lab = document.createElement("p");
      lab.className = "prep-label";
      lab.textContent = `Say it to ${it.wish.to}`;
      const native = document.createElement("p");
      native.className = "prep-native";
      native.lang = it.wish.lang.slice(0, 2);
      native.textContent = it.wish.text;
      box.append(lab, native);
      if (it.wish.roman) {
        const r = document.createElement("p");
        r.className = "prep-roman";
        r.textContent = it.wish.roman;
        box.append(r);
      }
      const hear = document.createElement("button");
      hear.type = "button";
      hear.className = "invite-btn";
      hear.textContent = "▶ Hear it";
      hear.onclick = () => queue(() => play(`/api/families/${famId}/days/voice?m=${me.id}&k=${encodeURIComponent(it.key)}`, hear));
      box.append(hear);
      li.append(box);
    }
    list.append(li);
  }
  $("#days-label").textContent = d.items.some((i) => i.in_days === 0) ? "Today in the family"
    : d.items.length ? "Coming up in the family" : "Ask Pandit ji";
  $("#days").dataset.ready = "1";
  $("#days-close").onclick = () => { $("#days").hidden = true; };
  showTodayButton();
  if (d.items.length && !localStorage.getItem(hideKey)) {
    try { localStorage.setItem(hideKey, "1"); } catch {}
    setTimeout(() => toast(`📅 ${d.items[0].text}`, { onOpen: openToday }), 1600);
  }
}

// "Today": the day's question for Nani, family days and Ask Pandit ji, in one panel.
function showTodayButton() { if (!me.is_elder) $("#today-open").hidden = false; }
function openToday() {
  const open = !$("#question").hidden || !$("#days").hidden;
  for (const id of ["#question", "#days"]) {
    const el = $(id);
    if (el.dataset.ready) el.hidden = open;
  }
}
$("#today-open").addEventListener("click", openToday);

// The "⋯" menu: this week's letter, your voice, invite, light or dark.
$("#more-open").addEventListener("click", (e) => {
  e.stopPropagation();
  const menu = $("#more-menu");
  menu.hidden = !menu.hidden;
  $("#more-open").setAttribute("aria-expanded", String(!menu.hidden));
});
document.addEventListener("click", (e) => {
  const menu = $("#more-menu");
  if (!menu.hidden && (!menu.contains(e.target) || e.target.closest(".menu-item:not([data-theme-toggle])"))) {
    menu.hidden = true;
    $("#more-open").setAttribute("aria-expanded", "false");
  }
});

// In a sample family, anyone can open another person's screen in a new tab and talk to themselves.
function showSampleBar() {
  const bar = $("#sample-bar");
  bar.textContent = "";
  const lead = document.createElement("span");
  lead.textContent = "Sample family. Open as";
  bar.append(lead);
  for (const m of fam.members) {
    if (m.id === me.id) continue;
    const a = document.createElement("a");
    a.href = `/f/${famId}?m=${m.id}`;
    a.target = "_blank";
    a.rel = "noopener";
    a.textContent = `${m.address_as || m.name}, ${m.lang_name}`;
    bar.append(a);
  }
  bar.hidden = false;
}

// ---- sample family: what an ordinary translator does to the same messages.
// Real outputs from our 60-message test (ordinary translator = Mayura, default settings).
const DIFF = [
  { said: "अपनी कविता मौसी से बात हुई? वो पूछ रही थी तेरे बारे में।",
    plain: "Did you talk to your aunt about poetry? She was asking about you.",
    ours: "Did you talk to your Mausi, Kavita? She was asking about you." },
  { said: "बेटा, दवाई मत भूलना, रोज़ सुबह 8 बजे एक गोली लेनी है।",
    plain: "Beta, apni khud ko rokne ja rahe hain, isliye dawai ka sehla nahi lena chahiye.",
    ours: "Annu, don't forget the medicine, take one pill every morning at 8 o'clock." },
  { said: "तेरी बुआ आई थी कल, तेरे लिए लड्डू छोड़ गई है।",
    plain: "Your aunt came yesterday, she left sweets for you.",
    ours: "Your Bua came yesterday, she left laddoos for you." },
];

function showDifference() {
  if (sessionStorage.getItem("rv-diff-off")) return;
  const box = document.createElement("section");
  box.className = "diff";
  box.setAttribute("aria-label", "What an ordinary translator does to the same messages");
  const head = document.createElement("div");
  head.className = "diff-head";
  const t = document.createElement("b");
  t.textContent = "Nani said this. Here is what arrived.";
  const x = document.createElement("button");
  x.type = "button"; x.className = "invite-x"; x.setAttribute("aria-label", "Hide"); x.textContent = "×";
  x.addEventListener("click", () => { box.remove(); sessionStorage.setItem("rv-diff-off", "1"); });
  head.append(t, x);
  box.append(head);
  for (const d of DIFF) {
    const row = document.createElement("div");
    row.className = "diff-row";
    const said = document.createElement("p"); said.className = "diff-said"; said.lang = "hi"; said.textContent = d.said;
    const plain = document.createElement("p"); plain.className = "diff-plain";
    const x2 = document.createElement("s"); x2.textContent = d.plain;
    plain.innerHTML = "<span>Ordinary translator</span>"; plain.append(x2);
    const ours = document.createElement("p"); ours.className = "diff-ours";
    ours.innerHTML = "<span>Rishta Vaani</span>"; ours.append(document.createTextNode(d.ours));
    row.append(said, plain, ours);
    box.append(row);
  }
  const fine = document.createElement("p");
  fine.className = "diff-fine";
  fine.textContent = "Real outputs from our test. Now send a message and see it for yourself.";
  box.append(fine);
  $("#thread").prepend(box);
}

// ---- a question a day for the elder: her answer reaches everyone in their language ----

let todayQ = null, answering = "";

async function loadQuestion() {
  try {
    const res = await fetch(`/api/families/${famId}/question?m=${me.id}`);
    const q = await res.json();
    if (!res.ok || !q.id) return;
    todayQ = q;
    showQuestion();
  } catch { /* the chat works without it */ }
}

function showQuestion() {
  const q = todayQ;
  if (!q) return;
  if (me.is_elder) {
    const b = $("#elder-q");
    b.hidden = false;
    b.classList.toggle("done", q.answered);
    $("#elder-q-label").textContent = `${q.answered ? "✓ " : ""}${w("question")}`;
    $("#elder-q-text").textContent = q.text;
    return;
  }
  $("#question").dataset.ready = "1";
  showTodayButton();
  const told = `rv:q-told:${q.id}:${q.answered ? 1 : 0}`;
  if (!localStorage.getItem(told)) {
    try { localStorage.setItem(told, "1"); } catch {}
    toast(q.answered ? `✓ ${q.about} answered today's question` : `💬 Today's question for ${q.about}: ${q.text}`,
          { onOpen: openToday });
  }
  $("#question").classList.toggle("done", q.answered);
  $("#q-label").textContent = `Today's question for ${q.about}`;
  $("#q-text").textContent = q.text;
  $("#q-status").textContent = q.answered
    ? `${q.about} answered. The answer is in the chat below.`
    : `Not answered yet. When ${q.about} answers, everyone hears it in their own language.`;
}

$("#q-close").addEventListener("click", () => { $("#question").hidden = true; });

$("#elder-q").addEventListener("click", () => {
  if (!todayQ) return;
  answering = todayQ.id;           // her next recording is the answer
  $("#elder-q").classList.add("answering");
  queue(() => play(todayQ.voice_url, $("#elder-q")));
});

async function loadHistory() {
  const res = await fetch(`/api/families/${famId}/messages?m=${me.id}`);
  if (!res.ok) return;
  const { messages } = await res.json();
  messages.forEach((m) => render(m));
  const last = [...messages].reverse().find((m) => !m.mine);
  if (last) { lastIncoming = last; $("#elder-replay") && ($("#elder-replay").disabled = false); }
}

// ---- live updates --------------------------------------------------------

let retryMs = 1000, pinger = null;
function connect() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws/families/${famId}/${me.id}`);
  ws.onopen = () => {
    retryMs = 1000;
    notice("");
    clearInterval(pinger);
    pinger = setInterval(() => ws.readyState === 1 && ws.send("ping"), 25000);
  };
  ws.onmessage = (e) => {
    const ev = JSON.parse(e.data);
    if (ev.type === "message") onMessage(ev.message);
    else if (ev.type === "composing") composing(`${ev.from} ${ev.kind === "voice" ? "is sending a voice message…" : ev.kind === "photo" ? "is sending something to read…" : "is typing…"}`);
    else if (ev.type === "composing_done") composing("");
    else if (ev.type === "request") onRequest(ev.message_id, ev.request);
    else if (ev.type === "presence") presence(ev.online);
    else if (ev.type === "members") { fam.members = ev.members; updatePrep(); notice(`${ev.members[ev.members.length - 1].name} joined the chat`, true); }
    else if (ev.type === "error") fatal(ev.message);
  };
  ws.onclose = () => {
    clearInterval(pinger);
    notice(w("reconnecting"));
    setTimeout(async () => { await loadHistory(); connect(); }, retryMs);
    retryMs = Math.min(retryMs * 2, 15000);
  };
}

function onMessage(m) {
  const isNew = !seen.has(m.id);
  render(m);
  if (isNew) arrive(seen.get(m.id), m);
  if (m.answers && todayQ && !todayQ.answered) { todayQ.answered = true; showQuestion(); }
  if (m.mine || !isNew) return;
  composing("");
  lastIncoming = m;
  if (me.is_elder) {
    $("#elder-replay").disabled = false;
    if (!helper) playMessage(m);   // not over the helper's voice; ↻ plays it afterwards
  }
}

// A message that arrives live slides in, and its words appear one after another.
function arrive(el, m) {
  if (!el || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  el.classList.remove("fresh"); void el.offsetWidth; el.classList.add("fresh");
  const say = $(".say", el);
  const parts = (m.text || "").split(/(\s+)/);
  if (parts.length > 120) return;
  say.textContent = "";
  let n = 0;
  for (const p of parts) {
    if (!p) continue;
    if (/^\s+$/.test(p)) { say.append(p); continue; }
    const s = document.createElement("span");
    s.className = "wd"; s.style.setProperty("--i", n++); s.textContent = p;
    say.append(s);
  }
}

function presence(online) {
  const others = fam.members.filter((m) => m.id !== me.id && online.includes(m.id)).map((m) => m.name);
  $("#presence").textContent = others.length ? `● ${others.join(", ")}` : "";
}

function composing(text) { $("#composing").textContent = text; }
// Short side pop-ups: they slide in, stay 4 seconds and go. A tap opens what they point to.
function toast(text, { tone = "info", onOpen = null, ms = 4000 } = {}) {
  if (!text) return;
  const box = $("#toasts");
  const t = document.createElement(onOpen ? "button" : "div");
  t.className = `toast ${tone}`;
  if (onOpen) t.type = "button";
  t.textContent = text;
  const close = () => { t.classList.add("out"); setTimeout(() => t.remove(), 300); };
  if (onOpen) t.addEventListener("click", () => { onOpen(); close(); });
  box.append(t);
  while (box.children.length > 3) box.firstElementChild.remove();
  setTimeout(close, ms);
}

function notice(text, info = false) {
  $("#notice").textContent = "";
  toast(text, { tone: info ? "info" : "error" });
}

// ---- messages ------------------------------------------------------------

// A face for each family member, from their place in the family: the same faces as the
// landing page and the video. Nothing about the person is guessed beyond what they told us.
const FACES = { 0: ["👵🏽", "👴🏽"], 1: ["👩🏽", "👨🏽"], 2: ["👧🏽", "👦🏽"] };
function avatar(p) {
  const a = document.createElement("span");
  a.className = `av av-g${p.generation ?? 1}`;
  a.setAttribute("aria-hidden", "true");
  a.textContent = (FACES[p.generation] || FACES[1])[p.gender === "male" ? 1 : 0];
  return a;
}

function render(m) {
  let el = seen.get(m.id);
  if (!el) {
    el = $("#msg-tpl").content.firstElementChild.cloneNode(true);
    seen.set(m.id, el);
    $("#thread").append(el);
  }
  el.classList.toggle("mine", m.mine);
  el.classList.toggle("from-elder", m.from.generation === 0);
  const who = m.from.address_as ? `${m.from.name} (${m.from.address_as})` : m.from.name;
  const from = $(".from", el);
  from.textContent = "";
  if (!m.mine) from.append(avatar(m.from));
  from.append(m.mine ? w("you_said") : who);
  const pic = $(".photo", el), doc = $(".doc", el), isDoc = m.photo_kind === "pdf";
  pic.hidden = !m.photo_url || isDoc;
  doc.hidden = !m.photo_url || !isDoc;
  if (m.photo_url && isDoc) doc.href = m.photo_url;
  else if (m.photo_url && !pic.src) { pic.src = m.photo_url; pic.alt = "Photo read aloud"; }
  const qref = $(".qref", el);
  qref.hidden = !m.answers;
  if (m.answers) {
    qref.textContent = m.answers;
    qref.dataset.label = me.is_elder ? w("question") : "Answering today's question";
  }
  $(".say", el).textContent = m.text;
  $(".say", el).lang = m.lang.slice(0, 2);

  const orig = $(".orig", el);
  orig.hidden = !m.translated;
  if (m.translated) {
    orig.textContent = `${m.original_lang_name.replace(/^.*\(|\)$/g, "")}: ${m.original_text}`;
    orig.lang = m.original_lang.slice(0, 2);
  }

  romanize(el, m);

  const real = $(".play-real", el), voice = $(".play-voice", el);
  real.hidden = !m.original_url;
  real.textContent = m.mine ? "▶ My voice" : `▶ ${m.from.name}'s voice`;
  real.onclick = () => queue(() => play(m.original_url, real));
  voice.hidden = m.mine || (!m.translated && !!m.original_url);
  voice.textContent = me.is_elder ? `▶ ${w("listen").replace("…", "")}` : `▶ In ${m.lang_name.replace(/^.*\(|\)$/g, "")}`;
  voice.onclick = () => queue(() => play(m.voice_url, voice));

  el._m = m;
  renderAsk(el, m);

  const notes = $(".notes", el);
  notes.replaceChildren();
  for (const n of m.notes || []) {
    const li = document.createElement("li");
    li.className = `note ${n.kind || ""}`;
    li.textContent = n.text;
    notes.append(li);
  }
  notes.hidden = !notes.children.length;

  // What was checked and came through, so the care is visible on every translated message.
  let ok = $(".checked", el);
  if (!ok) { ok = document.createElement("p"); ok.className = "checked"; notes.after(ok); }
  const showOk = !m.mine && !me.is_elder && m.translated && !(m.may_have_lost || []).length;
  ok.hidden = !showOk;
  if (showOk) {
    const items = m.checked || [];
    ok.textContent = items.length ? `✓ Checked: ${items.join(", ")} came through` : "✓ Meaning checked";
    ok.title = "Every translation is compared word by word with what was said, and Sarvam Prism checks the meaning.";
  }

  const secs = (m.total_ms / 1000).toFixed(1);
  const sim = m.sample_reply ? "Sample reply, written by AI. " : "";
  el.classList.toggle("sim", !!m.sample_reply);
  $(".meta", el).textContent = me.is_elder ? sim.trim() :
    `${sim}${new Date(m.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}, ready in ${secs} s`;
  el.scrollIntoView({ behavior: "smooth", block: "end" });
}

// ---- request cards: "Nani asks Karthik to…", with I'll do it / reply ----
function renderAsk(el, m) {
  const box = $(".ask", el), q = m.request;
  box.hidden = !q;
  if (!q) return;
  const yes = $(".ask-yes", box), reply = $(".ask-reply", box);
  const to = q.to.join(", ");
  if (q.status === "accepted") {
    $(".ask-what", box).textContent = `✓ ${q.accepted_by} will do it: ${q.task}`;
    box.classList.add("done");
  } else {
    $(".ask-what", box).textContent = q.for_me ? `📌 ${q.from} asks you: ${q.task}` : `📌 ${q.from} asks ${to}: ${q.task}`;
    box.classList.remove("done");
  }
  const open = q.status === "open" && q.for_me;
  yes.hidden = reply.hidden = !open;
  reply.textContent = `Reply to ${q.from}`;
  yes.onclick = async () => {
    yes.disabled = true;
    const res = await fetch(`/api/families/${famId}/messages/${m.id}/accept?m=${me.id}`, { method: "POST" });
    const data = await res.json().catch(() => ({}));
    yes.disabled = false;
    if (!res.ok) { notice(data.error || w("failed")); return; }
    render(data);
  };
  reply.onclick = () => {
    text.value = `${q.from}, `;
    text.dispatchEvent(new Event("input"));
    text.focus();
  };
}

function onRequest(id, q) {
  const el = seen.get(id);
  if (!el || !el._m) return;
  el._m.request = q;
  renderAsk(el, el._m);
}

// One sound at a time, in order.
function queue(fn) { playing = playing.then(fn, fn); return playing; }

function play(url, button) {
  return new Promise((resolve) => {
    const a = new Audio(url);
    button && button.classList.add("on");
    const done = () => { button && button.classList.remove("on"); resolve(); };
    a.onended = done;
    a.onerror = done;
    a.play().catch(done);
  });
}

function playMessage(m) {
  const el = seen.get(m.id);
  if (m.original_url) queue(() => play(m.original_url, el && $(".play-real", el)));
  if (m.translated || !m.original_url) queue(() => play(m.voice_url, el && $(".play-voice", el)));
}

async function send(form, after = null) {
  if (!form.has("m")) form.append("m", me.id);
  // One id per message, so sending it again after a failure never makes a second copy.
  if (!form.has("cid")) form.append("cid", Date.now().toString(36) + Math.random().toString(36).slice(2, 10));
  let res = null, data = {};
  try {
    res = await fetch(`/api/families/${famId}/messages`, { method: "POST", body: form });
    data = await res.json().catch(() => ({}));
  } catch { res = null; }          // offline, or the server is waking up
  if (res && res.ok) { notice(""); render(data); if (after) after(); return true; }
  const status = res ? res.status : 0;
  const media = form.has("audio") || form.has("photo");
  // 400: nothing could be heard or read in it. 413/404: too large, or the chat is gone.
  // Sending the same thing again won't help those, so say why instead.
  if (!media || [400, 404, 413].includes(status)) {
    notice(status === 400 ? w("retry") : (data.error || w("failed")));
    return false;
  }
  keepUnsent(form, after);         // a voice message or photo is never thrown away
  return false;
}

// A message that couldn't go through stays on screen, kept, with one button to send it again.
function keepUnsent(form, after) {
  const el = document.createElement("div");
  el.className = "unsent";
  el.innerHTML = '<p></p><div class="unsent-acts"><button type="button" class="unsent-go"></button>' +
    '<button type="button" class="unsent-x" aria-label="Discard">×</button></div>';
  el.querySelector("p").textContent = w("unsent");
  const go = el.querySelector(".unsent-go");
  go.textContent = w("resend");
  go.onclick = async () => {
    go.disabled = true;
    go.textContent = w("sending");
    el.remove();
    await send(form, after);
  };
  el.querySelector(".unsent-x").onclick = () => el.remove();
  $("#thread").append(el);
  el.scrollIntoView({ block: "end", behavior: "smooth" });
}

// ---- typing --------------------------------------------------------------

const text = $("#text");
text.addEventListener("input", () => {
  const has = !!text.value.trim();
  $("#send").hidden = !has;
  $("#mic").hidden = has;
});
$("#composer").addEventListener("submit", async (e) => {
  e.preventDefault();
  const value = text.value.trim();
  if (!value) return;
  text.value = "";
  text.dispatchEvent(new Event("input"));
  const f = new FormData();
  f.append("text", value);
  if (!(await send(f))) { text.value = value; text.dispatchEvent(new Event("input")); }
});

// ---- photos: a letter or invitation, read out to everyone in their language ----

async function shrink(file, max = 1600) {
  // Phone photos are large; a 1600 px JPEG reads just as well and uploads fast.
  const img = await createImageBitmap(file);
  const k = Math.min(1, max / Math.max(img.width, img.height));
  const c = document.createElement("canvas");
  c.width = Math.round(img.width * k);
  c.height = Math.round(img.height * k);
  c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
  return await new Promise((ok) => c.toBlob(ok, "image/jpeg", 0.85));
}

$("#photo").addEventListener("change", async (e) => {
  const file = e.target.files && e.target.files[0];
  e.target.value = "";
  if (!file) return;
  if (file.size > 8 * 1024 * 1024) { notice("That file is too large. Please send one under 8 MB."); return; }
  const pdf = file.type === "application/pdf" || /\.pdf$/i.test(file.name);
  notice(pdf ? "Reading the document…" : "Reading the photo…");
  let blob = file;
  if (!pdf) { try { blob = await shrink(file); } catch { blob = file; } }
  const f = new FormData();
  f.append("photo", blob, pdf ? "document.pdf" : "photo.jpg");
  await send(f);
});

// ---- recording -----------------------------------------------------------

let rec = null;

async function startRecording(onState, deliver = null) {
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
  } catch { notice(w("mic")); onState("idle"); return; }

  const chunks = [];
  const mr = new MediaRecorder(stream);
  const ctx = new AudioContext();
  const analyser = ctx.createAnalyser();
  analyser.fftSize = 1024;
  ctx.createMediaStreamSource(stream).connect(analyser);
  const buf = new Float32Array(analyser.fftSize);
  const t0 = performance.now();
  let speechMs = 0, quietSince = null, last = t0, raf = 0;

  rec = { stop: () => mr.state === "recording" && mr.stop() };
  mr.ondataavailable = (e) => e.data.size && chunks.push(e.data);
  mr.onstop = async () => {
    cancelAnimationFrame(raf);
    stream.getTracks().forEach((t) => t.stop());
    ctx.close();
    rec = null;
    document.body.style.setProperty("--level", 0);
    if (speechMs < MIN_SPEECH_MS) { onState("idle"); notice(w("retry")); return; }
    onState("sending");
    try {
      const { wav } = await toWav(new Blob(chunks, { type: mr.mimeType }));
      const f = new FormData();
      f.append("audio", new Blob([wav], { type: "audio/wav" }), "message.wav");
      if (deliver) { await deliver(f); onState("idle"); return; }
      if (answering) f.append("q", answering);
      await send(f, answering ? () => {
        answering = "";
        $("#elder-q").classList.remove("answering");
      } : null);
    } catch { notice(w("failed")); }
    onState("idle");
  };

  const tick = (now) => {
    analyser.getFloatTimeDomainData(buf);
    let sum = 0;
    for (const x of buf) sum += x * x;
    const rms = Math.sqrt(sum / buf.length);
    document.body.style.setProperty("--level", Math.min(1, rms * 8).toFixed(3));
    const dt = now - last; last = now;
    if (rms > SPEECH_LEVEL) { speechMs += dt; quietSince = null; }
    else if (speechMs >= MIN_SPEECH_MS) { quietSince ??= now; }
    const tooLong = now - t0 > MAX_SECONDS * 1000;
    const doneTalking = quietSince !== null && now - quietSince > SILENCE_MS;
    if (tooLong || doneTalking) { rec && rec.stop(); return; }
    raf = requestAnimationFrame(tick);
  };
  mr.start();
  onState("recording");
  raf = requestAnimationFrame(tick);
}

function setMic(state) {
  const b = $("#mic");
  b.dataset.state = state;
  b.disabled = state === "sending";
  b.setAttribute("aria-label", state === "recording" ? "Stop and send" : "Record a voice message");
  $("#text").disabled = state !== "idle";
  if (state === "sending") composing(w("sending"));
  else if (state === "idle") composing("");
}

function setElderMic(state) {
  const b = $("#elder-mic");
  b.dataset.state = state;
  b.disabled = state === "sending";
  $("#elder-mic-label").textContent =
    state === "recording" ? w("listening") : state === "sending" ? w("sending") : w("tap");
}

$("#mic").addEventListener("click", () => (rec ? rec.stop() : startRecording(setMic)));
$("#elder-mic").addEventListener("click", () => (rec ? rec.stop() : startRecording(setElderMic)));
$("#elder-replay").addEventListener("click", () => lastIncoming && playMessage(lastIncoming));

// ---- Ask Pandit ji: festivals, fasting days and family birthdays, from the family calendar ----

async function askPandit(form) {
  form.append("m", me.id);
  const res = await fetch(`/api/families/${famId}/pandit`, { method: "POST", body: form });
  const d = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(d.error || w("failed"));
  return d;
}

function showPanditInThread(d) {
  const el = document.createElement("article");
  el.className = "msg pandit";
  const who = document.createElement("p");
  who.className = "from";
  who.textContent = me.lang === "hi-IN" ? "🙏 पंडित जी" : "🙏 Pandit ji";
  const q = document.createElement("p");
  q.className = "qref";
  q.dataset.label = me.address_as || me.name;
  q.textContent = d.question;
  const a = document.createElement("p");
  a.className = "say";
  a.lang = me.lang.slice(0, 2);
  a.textContent = d.answer;
  el.append(who, q, a);
  $("#thread").append(el);
  el.scrollIntoView({ behavior: "smooth", block: "end" });
}

function setPandit(state) {
  const b = $("#elder-pandit");
  b.classList.toggle("on", state === "recording");
  b.disabled = state === "sending";
  if (state === "recording") iconLabel(b, "rec", w("listening"));
  else if (state === "sending") iconLabel(b, null, w("sending"));
  else iconLabel(b, "pandit", w("pandit"));
}

$("#elder-pandit").addEventListener("click", () => {
  if (rec) { rec.stop(); return; }
  startRecording(setPandit, async (f) => {
    try {
      const d = await askPandit(f);
      if (!d.answer) { notice(w("retry")); return; }
      showPanditInThread(d);
      queue(() => play(`/api/families/${famId}/pandit/voice?a=${d.id}`, $("#elder-pandit")));
    } catch (e) { notice(e.message || w("failed")); }
  });
});

$("#pandit-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = $("#pandit-q").value.trim();
  if (!text) return;
  const out = $("#pandit-a");
  out.hidden = false;
  out.textContent = "…";
  const f = new FormData();
  f.append("text", text);
  try {
    const d = await askPandit(f);
    out.lang = me.lang.slice(0, 2);
    out.textContent = d.answer;
    $("#pandit-q").value = "";
  } catch (err) { out.textContent = err.message; }
});

boot();

// Hindi, Tamil and the rest in English letters, under the text, for family who
// understand the language but can't read the script. Not on an elder's screen.
const NON_LATIN = /[^\x00-\x7f]/, ROMAN_LANGS = ["hi-IN"];
function romanize(el, m) {
  if (me.is_elder || el.dataset.roman) return;
  const sayNeeds = ROMAN_LANGS.includes(m.lang) && NON_LATIN.test(m.text);
  const origNeeds = m.translated && ROMAN_LANGS.includes(m.original_lang) && NON_LATIN.test(m.original_text);
  if (!sayNeeds && !origNeeds) return;
  el.dataset.roman = "1";
  fetch(`/api/families/${famId}/messages/${m.id}/roman?m=${me.id}`)
    .then(r => (r.ok ? r.json() : null))
    .then(d => {
      if (!d) return;
      for (const [slot, sel] of [["say", ".roman-say"], ["orig", ".roman-orig"]]) {
        const p = $(sel, el);
        if (d[slot]) { p.textContent = d[slot]; p.hidden = false; }
      }
    })
    .catch(() => {});
}

// ---- your own voice (consented voice cloning) --------------------------------

let ovReady = false;
function showOwnVoice() {
  const box = $("#ownvoice");
  box.hidden = false;
  const elder = fam.members.find((x) => x.is_elder);
  const call = elder ? (elder.address_as || elder.name) : "everyone";
  $("#ov-line").textContent =
    `“Hi ${call}! It's ${me.name}. I'm recording my voice so you can hear my messages in your own language. I miss you, and I'll call you very soon.”`;
  const on = () => fam.members.find((x) => x.id === me.id)?.own_voice;
  const sync = () => {
    $("#ov-off").hidden = !on();
    $("#ov-status").textContent = on() ? "Your voice is on ✓" : "";
    $("#voice-open").textContent = on() ? "🎙️ Your voice ✓" : "🎙️ Your voice";
  };
  sync();
  if (ovReady) return;
  ovReady = true;
  $("#ov-consent").addEventListener("change", (e) => { $("#ov-rec").disabled = !e.target.checked; });
  $("#ov-close").addEventListener("click", () => { box.hidden = true; });
  $("#ov-off").addEventListener("click", async () => {
    const r = await fetch(`/api/families/${famId}/members/${me.id}/own-voice`, { method: "DELETE" });
    if (r.ok) { fam.members.find((x) => x.id === me.id).own_voice = false; sync(); }
  });
  let ovRec = null;
  $("#ov-rec").addEventListener("click", async () => {
    if (ovRec) { ovRec.stop(); return; }
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); }
    catch { notice(w("mic")); return; }
    const chunks = [], mr = new MediaRecorder(stream), t0 = performance.now();
    ovRec = mr;
    $("#ov-rec").textContent = "■ Stop";
    const timer = setInterval(() => {
      const s = Math.round((performance.now() - t0) / 1000);
      $("#ov-status").textContent = `Recording… ${s} s`;
      if (s >= 15) mr.stop();
    }, 250);
    mr.ondataavailable = (e) => e.data.size && chunks.push(e.data);
    mr.onstop = async () => {
      clearInterval(timer);
      stream.getTracks().forEach((t) => t.stop());
      ovRec = null;
      $("#ov-rec").textContent = "● Record again";
      const secs = (performance.now() - t0) / 1000;
      if (secs < 8) { $("#ov-status").textContent = "A little longer, please: read the whole line."; return; }
      $("#ov-status").textContent = "Saving your voice…";
      try {
        const { wav } = await toWav(new Blob(chunks, { type: mr.mimeType }));
        const f = new FormData();
        f.append("audio", new Blob([wav], { type: "audio/wav" }), "voice.wav");
        f.append("consent", "yes");
        const r = await fetch(`/api/families/${famId}/members/${me.id}/own-voice`, { method: "POST", body: f });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) { $("#ov-status").textContent = d.detail || d.error || "Couldn't save. Please try again."; return; }
        fam.members.find((x) => x.id === me.id).own_voice = true;
        sync();
        $("#ov-status").textContent = "Saved ✓ Your next messages will be read in your voice.";
      } catch { $("#ov-status").textContent = "Couldn't save. Please try again."; }
    };
    mr.start();
  });
}

// ---- the weekly family letter --------------------------------------------------

async function showLetter() {
  const box = $("#letter");
  box.hidden = false;
  $("#letter-close").onclick = () => { box.hidden = true; };
  $("#letter-text").textContent = "Writing this week's letter…";
  $("#letter-text").lang = me.lang.slice(0, 2);
  $("#letter-by").textContent = "";
  try {
    const r = await fetch(`/api/families/${famId}/letter?m=${me.id}`);
    const d = await r.json();
    if (!r.ok) { $("#letter-text").textContent = d.error || "Couldn't write the letter. Please try again."; return; }
    $("#letter-text").textContent = d.text || "Nothing new from the family this week yet.";
    $("#letter-by").textContent = d.text ? "Written by a Sarvam agent from this week's messages, in your language. It only retells what was said." : "";
  } catch { $("#letter-text").textContent = "Couldn't write the letter. Please try again."; }
}
