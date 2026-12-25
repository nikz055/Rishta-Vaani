# Rishta Vaani

Work in progress.

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env      # then put your key in .env
python -m pytest          # runs offline in mock mode, costs nothing
```

## Run the app

```bash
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

## Try the APIs

```bash
python -m spikes.run_spikes --audio path/to/hindi_clip.wav
python -m spikes.compare_hi_en --audio-dir recordings/ --terms recordings/terms.json
python -m rishta.cost     # what has been spent today
```

Set `MOCK=1` in `.env` to run everything with canned responses and no API calls.
