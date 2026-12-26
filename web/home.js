// Landing page: the animated example and the one-step start form.

const $ = (s) => document.querySelector(s);

// Real outputs from the app (live runs), not mock-ups.
const SCENES = [
  {
    src: { av: "A", who: "Ananya (English, typed)", say: "Nani, did you eat? Come visit us soon.", lang: "en", voice: false },
    a: { av: "न", who: "Nani (हिन्दी)", say: "नानी, क्या आपने खाना खाया? जल्दी ही हमारे यहाँ आइएगा।", lang: "hi", note: "respectful आप, kept: Nani", elder: true },
    b: { av: "K", who: "Karthik (தமிழ்)", say: "நானி, சாப்பிட்டீங்களா? சீக்கிரம் வந்து பாருங்க.", lang: "ta", note: "kept: Nani" },
  },
  {
    src: { av: "न", who: "Nani (Hindi, voice)", say: "बेटा, पढ़ाई कैसी चल रही है? दवाई मत भूलना।", lang: "hi", voice: true },
    a: { av: "A", who: "Ananya (English)", say: "Annu, how are you doing in your studies? Don't forget the medicine.", note: "बेटा → Annu, kept: medicine" },
    b: { av: "K", who: "Karthik (தமிழ்)", say: "மகனே, உன் படிப்புகள் எப்படி போய்க்கொண்டிருக்கின்றன? மருந்தை மறக்காதே.", lang: "ta", note: "மகளே → மகனே (to a grandson)" },
  },
];

let at = 0, timer = null;

function fill(prefix, d) {
  $(`#${prefix}-av`).textContent = d.av;
  $(`#${prefix}-av`).classList.toggle("a-elder", !!d.elder || d.av === "न");
  $(`#${prefix}-who`).textContent = d.who;
  const say = $(`#${prefix}-say`);
  say.textContent = d.say;
  say.lang = d.lang || "en";
  if (prefix !== "src") $(`#${prefix}-note`).textContent = d.note || "";
}

function play(i) {
  const s = SCENES[i % SCENES.length];
  const scene = $("#scene");
  scene.classList.remove("go");
  fill("src", s.src);
  $("#src").classList.toggle("typed", !s.src.voice);
  fill("a", s.a);
  fill("b", s.b);
  void scene.offsetWidth; // restart the animation
  scene.classList.add("go");
}

function next() {
  at += 1;
  play(at);
  clearInterval(timer);
  timer = setInterval(() => { at += 1; play(at); }, 7000);
}

// ---- start form ----

async function start() {
  const langs = (await (await fetch("/api/config")).json()).languages;
  const sel = $("#s-lang");
  for (const [k, name] of Object.entries(langs)) sel.add(new Option(name, k));
  sel.value = guessLanguage(langs);
  relationChips($("#s-rel"), "rel", "");

  $("#start-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const rel = document.querySelector('input[name="rel"]:checked');
    const err = $("#s-err");
    err.textContent = "";
    if (!rel) { err.textContent = "Tap who you are in the family."; return; }
    const me = memberFrom($("#s-name").value, rel.value, sel.value, $("#s-pet").value);
    const btn = $("#s-go");
    btn.disabled = true;
    btn.textContent = "Starting…";
    try {
      const res = await fetch("/api/families", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: $("#s-fam").value.trim() || `${me.name}'s family`, members: [me] }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Couldn't start the chat.");
      const myId = data.members[0].id;
      rememberMe(data.id, myId);
      location.href = `/f/${data.id}?m=${myId}&new=1`;
    } catch (x) {
      err.textContent = x.message;
      btn.disabled = false;
      btn.textContent = "Start and get the family link";
    }
  });
}

play(0);
timer = setInterval(() => { at += 1; play(at); }, 7000);
$("#next-scene").addEventListener("click", next);
start();

// "Try a sample family": a ready-made family, opened as Ananya, for people testing the app.
document.querySelectorAll("[data-sample]").forEach((b) => b.addEventListener("click", async () => {
  const label = b.textContent;
  b.disabled = true;
  b.textContent = "Opening…";
  try {
    const res = await fetch("/api/families/sample", { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Couldn't open the sample family.");
    const first = data.members[0].id;
    rememberMe(data.id, first);
    location.href = `/f/${data.id}?m=${first}`;
  } catch (x) {
    b.textContent = x.message;
    setTimeout(() => { b.textContent = label; b.disabled = false; }, 3500);
  }
}));
