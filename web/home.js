// Landing page: the animated example and the one-step start form.

const $ = (s) => document.querySelector(s);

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
