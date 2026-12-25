// Create a call room and hand out its two links.

const $ = (id) => document.getElementById(id);
const DEFAULTS = { elder: ["hi-IN", "Female"], child: ["en-IN", "Female"] };

async function init() {
  const cfg = await fetch("/api/config").then((r) => r.json());
  $("mock-badge").hidden = !cfg.mock;
  for (const side of ["elder", "child"]) {
    const lang = $(`${side}-lang`);
    const gender = $(`${side}-gender`);
    for (const [code, name] of Object.entries(cfg.languages)) lang.add(new Option(name, code));
    for (const g of cfg.genders) gender.add(new Option(g, g));
    [lang.value, gender.value] = DEFAULTS[side];
  }
  $("new-call").addEventListener("submit", create);
  $("again").addEventListener("click", () => { $("links").hidden = true; $("new-call").hidden = false; });
  for (const b of document.querySelectorAll("[data-copy]")) b.addEventListener("click", () => copy(b));
}

async function create(e) {
  e.preventDefault();
  $("error").textContent = "";
  const body = {
    elder: { lang: $("elder-lang").value, gender: $("elder-gender").value },
    grandchild: { lang: $("child-lang").value, gender: $("child-gender").value },
  };
  try {
    const res = await fetch("/api/rooms", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const out = await res.json();
    if (!res.ok) throw new Error(out.error || `Something went wrong (${res.status}).`);
    const elder = location.origin + out.links.elder;
    const child = location.origin + out.links.grandchild;
    $("elder-link").textContent = elder;
    $("child-link").textContent = child;
    $("elder-open").href = elder;
    $("child-open").href = child;
    $("new-call").hidden = true;
    $("links").hidden = false;
  } catch (err) {
    $("error").textContent = err.message;
  }
}

async function copy(button) {
  const text = $(button.dataset.copy).textContent;
  try {
    await navigator.clipboard.writeText(text);
    button.textContent = "Copied";
  } catch {
    window.prompt("Copy this link:", text);
  }
  setTimeout(() => { button.textContent = "Copy"; }, 2000);
}

// A quiet demo of the thread: the elder speaks, the words cross over, then the
// grandchild answers. Under reduced motion it stays as one still frame.
function demoThread() {
  const canvas = $("s-thread");
  if (!canvas || !window.RVThread) return;
  const thread = window.RVThread.mount(canvas);
  const beats = [
    ["speaking", 1, "elder"], ["transit", 1, "grandchild"], ["idle", 0, null],
    ["speaking", -1, "grandchild"], ["transit", -1, "elder"], ["idle", 0, null],
  ];
  const still = window.matchMedia("(prefers-reduced-motion: reduce)");
  let i = 0;
  const step = () => {
    const [mode, flow, voice] = still.matches ? ["idle", 0, null] : beats[i++ % beats.length];
    thread.setState({ mode, flow });
    if (voice) document.body.dataset.voice = voice;
    else delete document.body.dataset.voice;
  };
  step();
  setInterval(step, 2600);
}

init();
demoThread();
