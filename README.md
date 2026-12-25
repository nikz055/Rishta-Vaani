# Rishta Vaani

**Talk to family in their language, and hear them in yours.**

Many grandparents speak an Indian language at home; many grandchildren, especially those
growing up abroad, are more at ease in English. Rishta Vaani sits between them: one person
speaks, and the other hears it in their own language a couple of seconds later, with captions.

It works with 11 languages: Hindi, Bengali, Tamil, Telugu, Kannada, Malayalam, Marathi,
Gujarati, Punjabi, Odia and English. Each side picks its own.

## How it works

```
tap to speak ─► 16 kHz WAV in the browser
             ─► Saaras v4      speech to text, in the speaker's language
             ─► Mayura         translation, everyday spoken style, speaker's gender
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

Sarvam products used: Saaras (speech to text), Mayura (translation), Bulbul (text to
speech), and Sarvam 105B and Sarvam Prism in the API tests under `spikes/`.

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env              # then put your Sarvam API key in .env
python -m uvicorn server.main:app --port 8000
```

Open http://localhost:8000 in Chrome or Edge, allow the microphone, tap a microphone,
speak, and tap again to send.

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
| `server/` | FastAPI app: serves the page and the turn endpoint, per-visitor limits |
| `web/` | The page: recording, WAV encoding, playback, captions |
| `spikes/` | Small scripts that try each API and compare approaches |
| `tests/` | Offline tests |

## Status

Work in progress: a live call between two phones is next.
