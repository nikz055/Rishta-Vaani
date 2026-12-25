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

Open http://localhost:8000, allow the microphone, tap a microphone, speak, and tap again.
Each side picks its language: Hindi, Bengali, Tamil, Telugu, Kannada, Malayalam, Marathi,
Gujarati, Punjabi, Odia or English.

## Try the APIs

```bash
python -m spikes.run_spikes --audio path/to/hindi_clip.wav
python -m spikes.compare_hi_en --audio-dir recordings/ --terms recordings/terms.json
python -m rishta.cost     # what has been spent today
```

Set `MOCK=1` in `.env` to run everything with canned responses and no API calls.
