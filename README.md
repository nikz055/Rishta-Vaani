# Rishta Vaani

Work in progress.

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env      # then put your key in .env
python -m pytest          # runs offline in mock mode, costs nothing
```

## Try the APIs

```bash
python -m spikes.run_spikes --audio path/to/hindi_clip.wav
python -m spikes.compare_hi_en --audio-dir recordings/ --terms recordings/terms.json
python -m rishta.cost     # what has been spent today
```

Set `MOCK=1` in `.env` to run everything with canned responses and no API calls.
