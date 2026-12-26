# Rishta Vaani

[![Rishta Vaani landing page](docs/landing.png)](https://rishta-vaani.onrender.com)

**Stop translating for your family. Let them talk.**

Translation that knows who you are talking to.

**Try it:** https://rishta-vaani.onrender.com (free server: the first visit after a quiet spell takes about a minute to wake up)

India has the world's largest diaspora: about 18 million people born in India live in another
country (UN DESA, International Migrant Stock 2020). Their children often grow up in English,
while Nani and Nana still speak Hindi, Tamil or Malayalam at home, and the weekly call ends
up with a parent translating in the middle.

Rishta Vaani is one chat for the whole family. Anyone talks or types in their own language
(no language picker: it is detected), and everyone receives each message in theirs, as text
and as voice. The sender's real voice can always be played too.

- **It keeps the relationship, not just the words.** Family words survive ("Nani", not
  "Grandma"; a pet name instead of "Son" when Nani writes "बेटा" to a granddaughter), a
  grandparent is addressed with respect (आप), and kin words take the listener's gender.
  Every change comes with a short note saying what was kept and why.
- **It checks the meaning.** Each translation is compared with what was said. If a
  medicine, a "don't" or a number went missing, it is translated again sentence by sentence;
  if that still loses it, the message carries a visible warning instead of a confident
  wrong sentence.
- **Before you call Nani.** One tap shows what she shared this week, in your language, and a
  line to open the call with in hers, written in English letters underneath with audio at
  normal and slow speed, so a grandchild can say the first sentence to her themselves.
  Sarvam 105B writes it; Sarvam Transliterate gives the English letters; Bulbul speaks it.
- **Long stories.** Voice messages can run to 3 minutes. Anything over 30 seconds goes
  through Sarvam Dictate, so Nani can tell the whole story of her wedding and everyone
  hears it in their own language (a 44 s Hindi story: ready in about 8 s).
- **Photos read aloud.** Tap 📷 and send a photo of a letter, a wedding invitation or a note.
  Sarvam Document AI reads it, and each person gets it in their own language, as text and
  voice, with dates, times and names checked like any message.
- **Today's family news, for Nani.** One button on her screen: an open model on Sarvam Token
  Factory retells what everyone said today, warmly and in her language, and Bulbul reads it
  to her. If the retelling drops any number, time or date, she hears the messages as sent.
- **Requests don't get lost.** When a message asks someone to do something ("tell Mama to bring
  my BP medicine on Sunday"), Sarvam 105B spots it and that person gets a card in their own
  language with *I'll do it*. Tapping it sends the promise back, so Nani hears "I'll bring your
  BP medicine on Sunday" in Hindi. Ordinary chat never reaches the model.
- **A question a day for Nani.** Each day the family gets one warm question about her life
  ("Nani, what made you laugh the most when you were young?"), in each person's language. It
  goes through the same relationship layer as any message, so she hears it with आप and her own
  family word. She taps it to hear it, answers by voice, and the answer reaches everyone in
  their own language, marked as the answer to today's question.
- **A second opinion on meaning.** After the word rules, Sarvam Prism answers one question about
  each translation: does it say the same thing? If it isn't sure, the message says so. On
  the test lines it caught "throat" turned into "stomach", which the word rules missed.
- **See how each message was made.** Under every translated message: which Sarvam model heard,
  translated, checked and voiced it, Prism's score, and one tap to see what plain translation
  would have said instead.
- **Elders get a simple screen:** new messages play aloud by themselves, words are large,
  and one big button records a reply that sends itself when they stop talking. No typing,
  no app, no account.
- **One link for the family.** The first person types their name, taps who they are
  (Nani, Mum, Grandson...) and picks a language. Everyone else opens the same link, on
  WhatsApp if they like, and does the same for themselves. Each phone remembers its person.
- **Dark by default, light on request** (the sun/moon button, or `?theme=light` in a link).
- **Live call** (`/call`) and **one-screen mode** (`/one-screen`) use the same engine.

It works with 11 languages: Hindi, Bengali, Tamil, Telugu, Kannada, Malayalam, Marathi,
Gujarati, Punjabi, Odia and English.

## How it works

```
talk or type ─► Saaras v4 / text language ID   what was said, and in which language
             ─► for each language in the family, once:
                  Mayura (classic spoken style)  into Indian languages, speaker's gender
                  Sarvam Translate              into English, and between Indian languages
             ─► relationship layer              family words, respect, pet names; Sarvam 105B rewrite only when a check fails
             ─► meaning check                   medicine, "don't", numbers still there? if not, retry
             ─► Sarvam Prism                    a second opinion: does it still say the same thing?
             ─► Bulbul v3                        each person's voice version, made when they press play
             ─► pushed to every phone over WebSockets, with the "kept, and why" notes
```

- **Every step is timed and costed.** Each message records how long each step took and what
  it cost (about ₹0.10 for a short message); the cost sits in the folded
  "How this was made" line, out of the family's way.
- **Spending is capped.** Every paid call is checked against a daily cap and a per-run cap,
  logged, and cached so a repeated request costs nothing. Each visitor is also limited to a
  number of turns per few minutes.
- **Private by default.** The turn log keeps timings and costs only, never what was said.
  Audio is not stored.

Sarvam products used (8): Saaras (speech to text, and spoken-language detection), Dictate
(voice messages over 30 seconds), Document AI (photos of letters and invitations), Token Factory (GLM-5.3 Flash for the
elder's daily news), Mayura / Sarvam Translate (translation, transliteration for
the English-letters line, and language identification of typed messages), Sarvam 105B
(rewrites that keep family words and respect, and the Before-you-call summary), Bulbul
(text to speech), and Sarvam Prism (a second check that the meaning came through).

## Does it help? A first before-and-after test

60 Hindi ↔ English lines between grandparents and grandchildren (26 into Hindi, 34 into
English), each listing what must come through: family words, numbers, "don't", medicine,
and the forms that are wrong for an elder (तुम/तू). **Plain** is one Mayura call with its
default settings; **Rishta Vaani** is the full pipeline. Word rules written per line score
both, so the system doesn't grade itself.

| Lines where this came through | Plain | Rishta Vaani |
|---|---|---|
| Family words (Nani, Dadaji, Mausi, pet names) | 14 / 38 | **29 / 38** |
| … into Hindi | 3 / 22 | **18 / 22** |
| Respect (no तुम/तू to an elder, right gender) | 25 / 32 | **30 / 32** |
| Meaning (numbers, "don't", medicine, days) | 29 / 38 | **35 / 38** |
| **Every check on the line** | 26 / 60 | **47 / 60** |

Examples from the run:

- "बेटा, दवाई मत भूलना, रोज़ सुबह 8 बजे एक गोली लेनी है।" Plain: *"Beta, apni khud ko rokne ja
  rahe hain, isliye dawai ka sehla nahi lena chahiye."* Rishta Vaani: *"Annu, don't forget your
  medicine. Take one tablet every morning at 8 AM."*
- "Dadaji, Papa has a bad cold since yesterday." Plain: *"Dadaji, Papa को कल से bad cold है।"*
  Rishta Vaani: *"दादाजी, पापा को कल से ज़ुकाम है।"*

Where it still fails (13 lines): "खाली पेट गोली मत लेना" ("don't take the tablet on an empty
stomach") came out wrong in both, though Rishta Vaani flagged *"May have lost: medicine"*;
"गला" (throat) became "stomach"; "उसे बोल…" lost the "tell him to"; "भारी चीजें मत उठाओ" used
the तुम form for Dadaji; "Mausi" was written माउसी; laddoo and gujiya became "sweets".

How far to trust this:

- The lines were written for the test; recordings of real grandparents come next.
- Rule-based scoring on one run; no human ratings yet.
- **Not a blind result.** The first run scored 33 vs 25. It found three bugs: "son" was swapped
  for the pet name even when it meant a baby boy, names stayed in English letters inside Hindi,
  and the scorer missed "12th" and plurals. These were fixed and the same lines run again.
- Hindi and English only so far.

Run it: `python -m eval.before_after --lines <lines.jsonl> --max-inr 20` (about ₹13 the first
time, nearly free after, since answers are cached).

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env              # then put your Sarvam API key in .env
python -m uvicorn server.main:app --port 8000
```

Open http://localhost:8000, press **Start your family chat**, and answer three things: your
name, who you are in the family, and your language. Share the family link it gives you; each
relative who opens it does the same for themselves. `MOCK=1` runs everything with canned
answers, so the screens can be tried without an API key or any spending.

## Tests

```bash
python -m pytest                  # 189 tests, offline: no key, no network, no cost
```

## Try the APIs one by one

```bash
python -m spikes.run_spikes                # calls each API once, prints time and cost
python -m spikes.compare_hi_en --audio-dir recordings/ --terms recordings/terms.json
python -m rishta.cost                      # what has been spent today
```

## Layout

| Path | What it is |
|---|---|
| `rishta/sarvam.py` | One client for every Sarvam API: mock mode, cache, spending caps, cost log |
| `rishta/turn.py` | One spoken turn: speech → text → translation → speech. No web code |
| `rishta/languages.py` | The 11 supported languages |
| `rishta/message.py` | One family message: detect, translate per language, check, keep notes |
| `rishta/relationship.py` | The relationship layer: family words, respect, pet names, rewrite only when a check fails |
| `rishta/meaning.py` | Compares each translation with the original: health words, negation, numbers, kin-word gender |
| `rishta/second_check.py` | The Sarvam Prism second opinion on meaning |
| `rishta/prep.py` | Before you call: the week's summary and a line to open the call with |
| `rishta/bulletin.py` | Today's family news for the elder, with a fallback that never drops a number |
| `rishta/daily_question.py` | A question a day for the elder: picked per family and day, then translated like any message |
| `rishta/requests.py` | Request cards: who is asked to do what, and the promise sent back |
| `rishta/rules/` | Rule files and checks for respect, kinship words, and numbers or negation that must not change |
| `server/` | FastAPI app: family chats and joining, call rooms over WebSockets, the one-screen endpoint, per-visitor limits |
| `web/` | Landing page, family chat and elder screen, call screens, one-screen mode, shared theme |
| `eval/` | The before-and-after test (the test lines themselves are kept out of the repo) |
| `spikes/` | Small scripts that try each API and compare approaches |
| `tests/` | Offline tests |

## Status

Work in progress. Live and usable. Not yet done:

- recordings of real grandparents for the test, and human ratings of the outputs;
- the test in Tamil and Malayalam (only Hindi ↔ English so far);
- a native-speaker review of the rule files (Hindi, Tamil and English health words have had
  a first check; the other eight languages have not);
- photos and request cards from the elder's own screen.
