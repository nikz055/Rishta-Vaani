// The living example at the top of the landing page: Ananya writes in English, the message
// travels to Nani and arrives in Hindi, and Nani's reply comes back in English.
// Every line and voice here is a real output of the app (a sample family, voices by Bulbul).
// Nothing is sent anywhere and no model is called while it plays.

(() => {
  const $ = (s) => document.querySelector(s);
  const live = $("#live");
  if (!live) return;

  const LINES = [
    { en: "Nani, did you eat? Please take your medicine at 8.",
      hi: "नानी, आपने खाना खाया? कृपया 8 बजे अपनी दवा ले लीजिएगा।",
      mark: ["नानी", "आपने", "ले लीजिएगा", "8"], tags: ["Nani stays Nani", "respectful आप", "8 kept"], audio: "a1" },
    { en: "Nani, did you eat? Come visit us soon.",
      hi: "नानी, आपने खाना खाया? जल्दी से हमसे मिलने आइए।",
      mark: ["नानी", "आपने", "आइए"], tags: ["Nani stays Nani", "respectful आप"], audio: "a2" },
    { en: "Nani, I miss you so much. When can I call you?",
      hi: "नानी, मैं आपको बहुत याद करती हूँ। मैं आपको कब कॉल कर सकती हूँ?",
      mark: ["नानी", "आपको"], tags: ["Nani stays Nani", "respectful आप"], audio: "a3" },
  ];
  const REPLY = {
    hi: "हाँ बेटा, मैंने खाना खा लिया। आज मैंने सबके लिए खीर बनाई है। तुम कब आओगी?",
    en: "Yes dear, I've eaten. Today I made kheer for everyone. When will you come?",
    mark: ["kheer", "dear"], tags: ["kheer kept", "बेटा → dear"],
  };

  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const clip = (n) => { const a = new Audio(`/static/hero/${n}.mp3`); a.preload = "none"; return a; };
  const audio = { a1: clip("a1"), a2: clip("a2"), a3: clip("a3"), nani: clip("nani"), voice: clip("nani_voice") };
  let sound = false, run = 0, auto = 0, timer = null, side = "ana";

  const bub = $("#bub"), who = $("#bub-who"), text = $("#bub-text"), tags = $("#bub-tags");
  const nani = $("#p-nani"), ana = $("#p-ana");
  const wait = (ms) => new Promise((r) => setTimeout(r, reduce ? Math.min(ms, 200) : ms));

  function marked(s, words) {
    const esc = (x) => x.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
    let out = esc(s);
    for (const w of words) out = out.split(esc(w)).join(`<mark>${esc(w)}</mark>`);
    return out;
  }
  function put(where) {   // where the bubble sits: "ana" (right), "mid", "nani" (left)
    side = where;
    const lane = $("#lane").clientWidth, w = bub.offsetWidth;
    const x = where === "nani" ? 0 : where === "mid" ? (lane - w) / 2 : lane - w;
    bub.style.transform = `translateX(${Math.max(0, x)}px)`;
  }
  async function swap(html, lang) {
    text.classList.add("out");
    await wait(260);
    text.innerHTML = html;
    text.lang = lang;
    text.classList.remove("out");
  }
  function setTags(list) {
    tags.innerHTML = "";
    list.forEach((t, i) => {
      const s = document.createElement("span");
      s.textContent = t;
      s.style.animationDelay = `${i * 140}ms`;
      tags.append(s);
    });
  }
  function play(a) { if (sound && a) { a.currentTime = 0; a.play().catch(() => {}); } }
  function speak(el, ms) { el.classList.add("talk"); setTimeout(() => el.classList.remove("talk"), ms); }
  function bounce(el) { el.classList.remove("got"); void el.offsetWidth; el.classList.add("got"); }

  async function send(i) {
    const id = ++run, L = LINES[i];
    const still = () => id === run;
    document.querySelectorAll(".live-lines button").forEach((b, k) => b.classList.toggle("on", k === i));
    // Ananya writes it
    bub.className = "bub from-ana"; tags.innerHTML = "";
    who.textContent = "Ananya writes";
    text.innerHTML = ""; text.lang = "en";
    bub.style.transition = "none"; put("ana"); void bub.offsetWidth; bub.style.transition = "";
    bub.classList.add("show");
    speak(ana, 1200);
    for (const word of L.en.split(" ")) { if (!still()) return; text.textContent += (text.textContent ? " " : "") + word; await wait(70); }
    await wait(500); if (!still()) return;
    // it travels, and becomes Hindi on the way
    put("mid"); bub.classList.add("moving");
    who.textContent = "Rishta Vaani";
    await wait(450); if (!still()) return;
    await swap(marked(L.hi, L.mark), "hi");
    setTags(L.tags);
    await wait(700); if (!still()) return;
    put("nani"); bub.classList.remove("moving");
    await wait(650); if (!still()) return;
    who.textContent = "Nani hears, in हिन्दी";
    bounce(nani); play(audio[L.audio]);
    await wait(sound ? 4800 : 3200); if (!still()) return;
    await reply(id);
  }

  async function reply(id = ++run, withVoice = false) {
    const still = () => id === run;
    bub.className = "bub from-nani show"; tags.innerHTML = "";
    bub.style.transition = "none"; put("nani"); void bub.offsetWidth; bub.style.transition = "";
    who.textContent = "Nani speaks";
    await swap(REPLY.hi, "hi");
    speak(nani, 2600);
    if (withVoice && sound) { play(audio.voice); await wait(6900); } else await wait(1800);
    if (!still()) return;
    put("mid"); bub.classList.add("moving"); who.textContent = "Rishta Vaani";
    await wait(450); if (!still()) return;
    await swap(marked(REPLY.en, REPLY.mark), "en");
    setTags(REPLY.tags);
    await wait(700); if (!still()) return;
    put("ana"); bub.classList.remove("moving");
    await wait(650); if (!still()) return;
    who.textContent = "Ananya hears, in English";
    bounce(ana); play(audio.nani);
    await wait(sound ? 5600 : 3400); if (!still()) return;
    if (!timer) return;               // the visitor took over: stop here
    auto = (auto + 1) % LINES.length;
    send(auto);
  }

  const box = $("#live-lines");
  LINES.forEach((L, i) => {
    const b = document.createElement("button");
    b.type = "button"; b.className = "live-line"; b.textContent = L.en;
    b.addEventListener("click", () => { stopAuto(); send(i); });
    box.append(b);
  });
  function stopAuto() { timer = null; }
  $("#live-hear").addEventListener("click", () => {
    stopAuto();
    if (!sound) toggleSound(true);
    reply(++run, true);
  });
  function toggleSound(on = !sound) {
    sound = on;
    const b = $("#live-sound");
    b.textContent = sound ? "🔊 Sound on" : "🔇 Sound off";
    b.setAttribute("aria-pressed", String(sound));
    if (!sound) Object.values(audio).forEach((a) => a.pause());
  }
  $("#live-sound").addEventListener("click", () => toggleSound());

  // Plays by itself, without sound, once it is on screen; any tap hands control to the visitor.
  let started = false;
  const go = () => { if (started) return; started = true; timer = true; send(0); };
  if ("IntersectionObserver" in window) {
    new IntersectionObserver((e, o) => { if (e.some((x) => x.isIntersecting)) { o.disconnect(); go(); } }, { threshold: 0.3 }).observe(live);
  } else go();
  addEventListener("resize", () => { bub.style.transition = "none"; put(side); void bub.offsetWidth; bub.style.transition = ""; });
})();
