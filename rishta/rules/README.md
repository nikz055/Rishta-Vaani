# Respect and kinship rules

Word lists and three checks that run on every translated turn. No model, no
network: `check.py` reads the JSON files in this folder.

- `check_respect(text, lang, direction)` flags the familiar or rude form of
  "you", familiar verb forms, mixed registers, rude ways to address an elder, and
  wording that is correct but stiff. `direction` is `"to_elder"` (a grandchild
  speaking to a grandparent) or `"to_younger"` (an elder speaking to a child,
  where familiar forms are warm and fine).
- `check_kinship(source, translation, source_lang, target_lang, profile_terms)`
  lists kin words, pet names and profile names that did not survive. Into
  English the word itself must stay: नानी is "Nani", not "Grandma"; बेटा is
  "beta". Only mother, father and grandchild words may become the English word.
- `check_preserved(before, after)` compares two translations of one turn and
  reports changed numbers, negation and names, so a politeness rewrite can be
  checked against the version it replaced.

Two more lists in each file are used by `rishta/meaning.py`, which compares
every translation with what the sender actually said:

- `actions` (Hindi and English only): words for doing something (take, eat, drink),
  neglecting it (forget, skip, stop) and remembering it. They show which verb a "don't"
  belongs to, so "don't forget your medicine" can't pass as "don't take your medicine".
- `health`: words for medicine, doctor, hospital, pain and fever, by `concept`.
  Indian-language forms match as word beginnings (மருந்தை counts as மருந்);
  English forms match whole words, also inside Indian-language text.
- `vocative_gender`: a kin word used to call a child, as a `female` / `male`
  pair (Tamil மகளே / மகனே). When the listener's gender contradicts the word,
  it is swapped. `fix_for: ["male"]` limits the swap to one direction (Hindi
  बेटा is said lovingly to girls too, so only बेटी to a boy is changed).

Each finding has `kind`, `found`, `why`, `suggestion`, `severity` and
`confidence`. `error` and `warning` mean the turn should be rewritten; `info`
is a style note only.

## Nothing here is verified yet

**All ten languages are unverified by a native speaker:** Hindi, Bengali, Tamil,
Telugu, Kannada, Malayalam, Marathi, Gujarati, Punjabi and Odia. Every file
says `"verified_by_native_speaker": false`. Hindi was written with the most
care; the other nine are smaller and more cautious. `en.json` only lists English
kin, negation and number words.

## How to review a file

1. List the entries to look at first (least sure first):

   ```bash
   python -m rishta.rules ta
   ```

2. Open `rishta/rules/ta.json`. Each entry has `forms` (the exact words),
   `confidence` (`high`, `medium`, `low`) and often a `note`. For each entry ask:
   - Is every form spelled the way people write it?
   - Is the label right? For pronouns and verbs, `register` is `intimate`
     (तू-like), `familiar` (तुम-like) or `respectful` (आप-like). For address
     words, would this really be rude to a grandparent? `to_younger: true` means it
     is harsh even to a child.
   - For kin words: is the `concept` right (whose mother, whose sister), and are
     the `translit` spellings the ones families use in English?
3. Fix, add or delete entries. If you are sure of an entry, set its confidence to
   `high`. When the whole file is checked, set `"verified_by_native_speaker"` to
   `true` and write your name in the commit message.
4. Run `python -m pytest -q`. The tests check the file shape and a respectful and
   a familiar example sentence per language in `tests/test_rules.py`; correct those
   sentences too if they sound wrong.

## How matching works

- Whole words only. Words are runs of letters plus their vowel signs, viramas and
  joiners, so `तुम` does not match inside `तुमुल`.
- Before matching, text is NFC-normalised, nukta and joiners are dropped, `ँ`
  becomes `ं` and Gurmukhi tippi becomes bindi, so common spelling variants
  match.
- `"match": "suffix"` entries match word endings (`ोगे` in करोगे); `except` and
  `except_endings` list words that end the same way but mean something else.
- Languages that attach case endings to nouns (Bengali, Tamil, Telugu, Kannada,
  Malayalam, Marathi, Gujarati, Odia) use `"affix_mode": "prefix"` for kin words,
  so பாட்டிக்கு and आजीला still count. A vowel sign right after the word blocks the
  match (ಮಾವು, mango, is not ಮಾವ, uncle); `except_prefixes` blocks the rest
  (பாட்டில், bottle).
- The longest kin word wins: అమ్మమ్మ (grandmother) is not also read as అమ్మ
  (mother).

## Known gaps

- Verb forms are listed only where a written ending is a reliable sign. Hindi तू
  verb forms (आएगा) look the same as third person and are not flagged; the
  pronoun is.
- Bengali past negation attached as -নি (খাইনি) and Telugu prohibitives (రాకు,
  రాకండి) are not counted as negation.
- Names written in an Indian script are only checked when passed in
  `protected_terms` or `profile_terms`. Latin words inside Indian-language text
  (often medicine names) and capitalised words inside English are checked
  automatically.
- Hindi दो counts as "two" only when a word follows it in the same clause, since
  दे दो means "give".
