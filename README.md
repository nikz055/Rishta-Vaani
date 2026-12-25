# Rishta Vaani

**One family chat. Everyone in their own language.**

Many grandparents speak an Indian language at home; many grandchildren, especially those
growing up abroad, are more at ease in English, and cousins may read a third language.
In a Rishta Vaani family chat, anyone talks or types in any language (no language picker:
it is detected), and everyone receives each message in their own language, as text and as
a voice. The sender's real voice can always be played too.

- **Elders get a simple screen:** new messages play aloud by themselves, words are large,
  and one big button records a reply that sends itself when they stop talking. No typing.
- **One translation per language, not per person,** and each person's spoken version is
  made only when someone plays it.
- **Live call** (`/call`) and **one-screen mode** (`/one-screen`) use the same engine.

Open http://localhost:8000 to set up a family: names, how the grandchildren address each
person (Nani, Dadaji, Mummy), pet names, and the language each person reads and hears in.
Each person gets their own link.

It works with 11 languages: Hindi, Bengali, Tamil, Telugu, Kannada, Malayalam, Marathi,
Gujarati, Punjabi, Odia and English. Each side picks its own.

## How it works

```
tap to speak ─► 16 kHz WAV in the browser, sent over the call's WebSocket
             ─► Saaras v4      speech to text, in the speaker's language
             ─► Mayura         into Indian languages: classic spoken style (few English words), speaker's gender
                Sarvam Translate into English: plain English
             ─► Bulbul v4      speech in the listener's language (a little slower for elders)
             ─► played back, with both captions, time per step and cost per turn
```

- **Turn by turn.** While a translation is being made or played, both microphones pause, so
  the translated voice is never picked up and translated again.
- **Every step is timed and costed.** Each turn shows how long speech-to-text, translation
  and speech took, and what it cost in rupees.
- **Spending is capped.** Every paid call is checked against a daily cap and a per-run cap,
  logged, and cached so a repeated request costs nothing. Each visitor is also limited to a
  number of turns per few minutes.
- **Private by default.** The turn log keeps timings and costs only, never what was said.
  Audio is not stored.

Sarvam products used: Saaras (speech to text), Mayura (translation into Indian languages),
Sarvam Translate (translation into English), Bulbul (text to speech), and Sarvam 105B and
Sarvam Prism in the API tests under `spikes/`.

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env              # then put your Sarvam API key in .env
python -m uvicorn server.main:app --port 8000
```

Open http://localhost:8000 and choose each person's language and voice: Hindi, Bengali,
Tamil, Telugu, Kannada, Malayalam, Marathi, Gujarati, Punjabi, Odia or English. You get two
links, one for the elder and one for the grandchild. Each opens on its own device.

- **Elder's screen:** one big button, large words in the elder's language, a sound when the
  other person joins, and a reconnect button that is always there. No settings.
- **Grandchild's screen:** what was said and its translation, with the time each stage took
  and its cost in rupees.
- **One turn at a time:** tap, speak, tap again. While a turn is being translated or played,
  both microphones wait. If both people finish at once, the second turn goes next.
- **Dropped connection:** the page reconnects to the same call by itself and says so.

Calls live in the server's memory, so a restart ends them. Phones only allow the microphone
on an https address (or localhost), so put the server behind https to use two phones.

**One-screen mode** (http://localhost:8000/one-screen) puts both people on one page, for
trying it alone.

Set `MOCK=1` in `.env` to run everything with canned responses and no API calls.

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
| `rishta/rules/` | Rule files and checks for respect, kinship words, and numbers or negation that must not change |
| `server/` | FastAPI app: call rooms over WebSockets, the one-screen turn endpoint, per-visitor limits |
| `web/` | Start page, the two call screens, one-screen mode, shared theme |
| `spikes/` | Small scripts that try each API and compare approaches |
| `tests/` | Offline tests |

## Status

Work in progress. The respect and kinship checks are written but not yet used in calls, and
none of the rule files has been reviewed by a native speaker yet.
