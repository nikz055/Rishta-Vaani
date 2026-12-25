// Family setup: who is in the family, how the grandchildren address them, and the
// language each person reads and hears in. Creates the chat and shows one link each.

const RELATIONS = {
  nani:          { label: "Grandmother (mother's side)", gender: "female", generation: 0, called: "Nani" },
  dadi:          { label: "Grandmother (father's side)", gender: "female", generation: 0, called: "Dadi" },
  nana:          { label: "Grandfather (mother's side)", gender: "male",   generation: 0, called: "Nana" },
  dadaji:        { label: "Grandfather (father's side)", gender: "male",   generation: 0, called: "Dadaji" },
  mother:        { label: "Mother",  gender: "female", generation: 1, called: "Mummy" },
  father:        { label: "Father",  gender: "male",   generation: 1, called: "Papa" },
  aunt:          { label: "Aunt",    gender: "female", generation: 1, called: "Mausi" },
  uncle:         { label: "Uncle",   gender: "male",   generation: 1, called: "Mama" },
  granddaughter: { label: "Granddaughter", gender: "female", generation: 2, called: "" },
  grandson:      { label: "Grandson",      gender: "male",   generation: 2, called: "" },
};

const STARTER = [
  { name: "Meena",   relation: "nani",          lang: "hi-IN", pet: "" },
  { name: "Priya",   relation: "mother",        lang: "en-IN", pet: "" },
  { name: "Ananya",  relation: "granddaughter", lang: "en-IN", pet: "Annu" },
  { name: "Karthik", relation: "grandson",      lang: "ta-IN", pet: "Kannu" },
];

const $ = (s, el = document) => el.querySelector(s);
let LANGS = {};

function addRow(p = { name: "", relation: "granddaughter", lang: "en-IN", pet: "" }) {
  const li = $("#person-tpl").content.firstElementChild.cloneNode(true);
  const rel = $(".p-relation", li), lang = $(".p-lang", li), called = $(".p-called", li);
  for (const [k, r] of Object.entries(RELATIONS)) rel.add(new Option(r.label, k));
  for (const [k, name] of Object.entries(LANGS)) lang.add(new Option(name, k));
  $(".p-name", li).value = p.name;
  rel.value = p.relation;
  lang.value = p.lang;
  called.value = RELATIONS[p.relation].called;
  $(".p-pet", li).value = p.pet;
  rel.addEventListener("change", () => { called.value = RELATIONS[rel.value].called; });
  $(".p-remove", li).addEventListener("click", () => li.remove());
  $("#people").append(li);
}

function readPeople() {
  return [...document.querySelectorAll(".person-row")].map((li) => {
    const r = RELATIONS[$(".p-relation", li).value];
    const pet = $(".p-pet", li).value.trim();
    return {
      name: $(".p-name", li).value.trim(),
      gender: r.gender,
      generation: r.generation,
      address_as: $(".p-called", li).value.trim(),
      lang: $(".p-lang", li).value,
      pet_names: pet ? [pet] : [],
    };
  });
}

function showLinks(fam) {
  const ul = $("#links");
  ul.replaceChildren();
  for (const m of fam.members) {
    const url = new URL(fam.links[m.id], location.origin).href;
    const li = document.createElement("li");
    li.className = m.is_elder ? "link elder" : "link";
    li.innerHTML = `<div><b></b><span class="muted"></span></div>
      <div class="link-buttons"><button type="button" class="ghost copy">Copy link</button>
      <a class="ghost open" target="_blank" rel="noopener">Open</a></div>`;
    $("b", li).textContent = m.address_as ? `${m.name} (${m.address_as})` : m.name;
    $("span", li).textContent = ` · ${m.lang_name}${m.is_elder ? " · simple screen" : ""}`;
    $(".open", li).href = url;
    $(".copy", li).addEventListener("click", async (e) => {
      try { await navigator.clipboard.writeText(url); e.target.textContent = "Copied"; }
      catch { prompt("Copy this link", url); }
    });
    ul.append(li);
  }
  $("#setup").hidden = true;
  $("#ready").hidden = false;
}

$("#add").addEventListener("click", () => addRow());
$("#again").addEventListener("click", () => { $("#ready").hidden = true; $("#setup").hidden = false; });

$("#setup").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#error").textContent = "";
  const body = { name: $("#family-name").value.trim(), members: readPeople() };
  const res = await fetch("/api/families", {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) { $("#error").textContent = data.error || "Couldn't create the chat. Please try again."; return; }
  showLinks(data);
});

(async () => {
  LANGS = (await (await fetch("/api/config")).json()).languages;
  STARTER.forEach(addRow);
})();
