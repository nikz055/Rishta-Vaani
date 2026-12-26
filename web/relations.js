// Who someone is in the family, as the grandchildren see it. One tap gives the
// app their gender (for voices and kin words), their generation (for respect)
// and the word the younger ones call them by.

const RELATIONS = {
  nani:          { label: "Nani",          hint: "mother's mother", gender: "female", generation: 0, called: "Nani" },
  dadi:          { label: "Dadi",          hint: "father's mother", gender: "female", generation: 0, called: "Dadi" },
  nana:          { label: "Nana",          hint: "mother's father", gender: "male",   generation: 0, called: "Nana" },
  dadaji:        { label: "Dadaji",        hint: "father's father", gender: "male",   generation: 0, called: "Dadaji" },
  mother:        { label: "Mum",           hint: "mother",          gender: "female", generation: 1, called: "Mummy" },
  father:        { label: "Dad",           hint: "father",          gender: "male",   generation: 1, called: "Papa" },
  aunt:          { label: "Aunt",          hint: "aunt",            gender: "female", generation: 1, called: "Mausi" },
  uncle:         { label: "Uncle",         hint: "uncle",           gender: "male",   generation: 1, called: "Mama" },
  granddaughter: { label: "Granddaughter", hint: "grandchild",      gender: "female", generation: 2, called: "" },
  grandson:      { label: "Grandson",      hint: "grandchild",      gender: "male",   generation: 2, called: "" },
};

// The language the browser is set to, if the app speaks it.
function guessLanguage(langs) {
  for (const l of navigator.languages || [navigator.language || "en-IN"]) {
    const base = l.slice(0, 2).toLowerCase();
    const hit = Object.keys(langs).find((k) => k.slice(0, 2) === base);
    if (hit) return hit;
  }
  return "en-IN";
}

// Fills a radio-chip group with the relations.
function relationChips(container, name, selected) {
  container.textContent = "";
  for (const [key, r] of Object.entries(RELATIONS)) {
    const label = document.createElement("label");
    label.className = "chip";
    const input = document.createElement("input");
    input.type = "radio";
    input.name = name;
    input.value = key;
    input.required = true;
    if (key === selected) input.checked = true;
    const span = document.createElement("span");
    span.textContent = r.label;
    span.title = r.hint;
    label.append(input, span);
    container.append(label);
  }
}

function memberFrom(name, relationKey, lang, pet, birthday) {
  const r = RELATIONS[relationKey];
  return {
    name: name.trim(),
    gender: r.gender,
    generation: r.generation,
    lang,
    address_as: r.called,
    pet_names: pet && pet.trim() ? [pet.trim()] : [],
    birthday: birthday || "",
  };
}

function rememberMe(famId, memberId) {
  try { localStorage.setItem(`rv:${famId}`, memberId); } catch {}
}
