# Rishta Vaani

[![Rishta Vaani landing page](docs/landing.png)](https://rishta-vaani.onrender.com)

**Oceans apart. Languages apart. Still talking like family.**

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
- **Elders get a simple screen:** new messages play aloud by themselves, words are large,
  and one big button records a reply that sends itself when they stop talking. No typing,
  no app, no account.
- **One link for the family.** The first person types their name, taps who they are
  (Nani, Mum, Grandson...) and picks a language. Everyone else opens the same link, on
  WhatsApp if they like, and does the same for themselves. Each phone remembers its person.
- **Light by default, dark on request** (the sun/moon button, or `?theme=dark` in a link).
- **Live call** (`/call`) and **one-screen mode** (`/one-screen`) use the same engine.

It works with 11 languages: Hindi, Bengali, Tamil, Telugu, Kannada, Malayalam, Marathi,
Gujarati, Punjabi, Odia and English.

## How it works

```
talk or type ─► Saaras v4 / text language ID   what was said, and in which language
             ─► for each language in the family, once:
                  Mayura (classic spoken style)  into Indian languages, speaker's gender
                  Sarvam Translate              into English, and between Indian languages
             ─► meaning check                   medicine, "don't", numbers still there? if not, retry
             ─► relationship layer              family words, respect, pet names; Sarvam 105B rewrite only when a check fails
             ─► Bulbul v3                        each person's voice version, made when they press play
             ─► pushed to every phone over WebSockets, with the "kept, and why" notes
```

- **Every step is timed and costed.** Each turn shows how long speech-to-text, translation
  and speech took, and what it cost in rupees.
- **Spending is capped.** Every paid call is checked against a daily cap and a per-run cap,
  logged, and cached so a repeated request costs nothing. Each visitor is also limited to a
  number of turns per few minutes.
- **Private by default.** The turn log keeps timings and costs only, never what was said.
  Audio is not stored.

Sarvam products used: Saaras (speech to text, and spoken-language detection), Dictate
(voice messages over 30 seconds), Document AI (photos of letters and invitations), Token Factory (GLM-5.3 Flash for the
elder's daily news), Mayura / Sarvam Translate (translation, transliteration for
the English-letters line, and language identification of typed messages), Sarvam 105B
(rewrites that keep family words and respect, and the Before-you-call summary), Bulbul
(text to speech), and Sarvam Prism in the API tests under `spikes/`.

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
python -m pytest                  # offline: no key, no network, no cost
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
| `rishta/rules/` | Rule files and checks for respect, kinship words, and numbers or negation that must not change |
| `server/` | FastAPI app: family chats and joining, call rooms over WebSockets, the one-screen endpoint, per-visitor limits |
| `web/` | Landing page, family chat and elder screen, call screens, one-screen mode, shared theme |
| `spikes/` | Small scripts that try each API and compare approaches |
| `tests/` | Offline tests |

## Status

Work in progress. Live and usable. Not yet done: a native-speaker review of the rule files
(Hindi, Tamil and English health words have had a first check; the other eight languages
have not), and a measured before-and-after evaluation.
