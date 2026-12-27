"""One client for the Sarvam REST APIs used here: Saaras (speech to text),
Mayura (translation), Bulbul (text to speech), Sarvam 105B (chat) and
Sarvam Prism (decisions).

Every call goes through the same path:
  mock mode -> canned answer, no network, no cost
  cache hit -> stored answer and its original latency, no cost
  otherwise -> cap check, timed request, cost written to the ledger, cached
"""

import base64
import io
import json
import time
import wave
import re
import zipfile
from dataclasses import dataclass
from typing import Callable

import httpx

from rishta import cost
from rishta.cache import Cache, make_key
from rishta.config import Settings

BASE_URL = "https://api.sarvam.ai"


class SarvamError(RuntimeError):
    def __init__(self, product: str, status: int, body: str):
        super().__init__(f"{product}: HTTP {status}: {body[:300]}")
        self.status = status


@dataclass
class Result:
    data: dict
    latency_ms: float
    inr: float
    cached: bool = False
    mock: bool = False


def chat_text(r: Result) -> str:
    """The reply text of a chat Result, or a clear error if there is none."""
    choice = r.data["choices"][0]
    content = (choice.get("message") or {}).get("content")
    if not content:
        raise SarvamError(
            "chat", 200,
            f"empty reply (finish_reason={choice.get('finish_reason')}); "
            "thinking may have used up max_tokens",
        )
    return content.strip()


def wav_duration(audio: bytes) -> float | None:
    try:
        with wave.open(io.BytesIO(audio)) as w:
            return w.getnframes() / w.getframerate()
    except (wave.Error, EOFError):
        return None


def silent_wav(seconds: float = 0.3, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(seconds * rate))
    return buf.getvalue()


def pdf_pages(data: bytes) -> int:
    """Pages in a PDF (0 if it isn't one). A rough count from the page objects, enough to
    keep a long document from being read and translated by mistake."""
    if not data.startswith(b"%PDF"):
        return 0
    return max(1, len(re.findall(rb"/Type\s*/Page(?![s\w])", data)))


RETRY_STATUS = {429, 502, 503, 504}
RETRY_WAITS = (0.8, 1.6, 3.2)       # seconds between retries


class SarvamClient:
    def __init__(self, settings: Settings | None = None, http: httpx.Client | None = None):
        self.s = settings or Settings.from_env()
        self.http = http or httpx.Client(base_url=BASE_URL, timeout=60)
        self.cache = Cache(self.s.cache_dir, enabled=self.s.use_cache)
        self.ledger = cost.Ledger(
            self.s.log_dir / "cost.jsonl", self.s.daily_cap_inr, self.s.run_cap_inr
        )

    # ---- shared call path -------------------------------------------------

    def _headers(self) -> dict:
        return {"api-subscription-key": self.s.api_key}

    def _call(
        self,
        product: str,
        params: dict,
        payload: bytes | None,
        estimate: float,
        send: Callable[[], httpx.Response],
        actual_cost: Callable[[dict], float],
        mock_data: dict,
    ) -> Result:
        if self.s.mock:
            return Result(mock_data, latency_ms=0.0, inr=0.0, mock=True)

        key = make_key(product, params, payload)
        hit = self.cache.get(key)
        if hit is not None:
            return Result(hit["data"], hit["latency_ms"], inr=0.0, cached=True)

        if not self.s.api_key:
            raise RuntimeError("SARVAM_API_KEY is not set. Put it in .env or set MOCK=1.")
        self.ledger.check(estimate, product)

        t0 = time.perf_counter()

        def send_once():
            """One try; a dropped connection or timeout counts as "try again", like a 503."""
            try:
                return send()
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.WriteTimeout,
                    httpx.ConnectTimeout, httpx.RemoteProtocolError) as e:
                return e

        resp = send_once()
        # Busy, briefly down, or the network dropped: wait and try again a few times, rather
        # than failing a family's message on the first hiccup.
        for wait in RETRY_WAITS:
            if not isinstance(resp, Exception) and resp.status_code not in RETRY_STATUS:
                break
            after = "" if isinstance(resp, Exception) else resp.headers.get("retry-after", "")
            time.sleep(min(float(after), 8.0) if after.replace(".", "", 1).isdigit() else wait)
            resp = send_once()
        if isinstance(resp, Exception):
            raise resp
        latency_ms = (time.perf_counter() - t0) * 1000
        if resp.status_code >= 400:
            raise SarvamError(product, resp.status_code, resp.text)

        data = resp.json()
        inr = actual_cost(data)
        self.ledger.record(product, inr, {"latency_ms": round(latency_ms, 1), "key": key[:12]})
        self.cache.put(key, {"data": data, "latency_ms": latency_ms, "inr": inr})
        return Result(data, latency_ms, inr)

    # ---- Saaras: speech to text ------------------------------------------

    def stt(
        self,
        audio: bytes,
        filename: str = "clip.wav",
        mode: str = "transcribe",
        language_code: str = "hi-IN",
        keyterms: list[str] | None = None,
        model: str = "saaras:v4",
    ) -> Result:
        """mode: transcribe | translate (Indic speech -> English) | verbatim | translit | codemix."""
        form = {"model": model, "mode": mode, "language_code": language_code}
        if keyterms:
            form["keyterms"] = json.dumps(keyterms[:50], ensure_ascii=False)
        seconds = wav_duration(audio)  # None for non-WAV: cost is then the 30 s upper bound
        mock_text = "Did you eat, dear?" if mode == "translate" else "बेटा, खाना खाया?"
        return self._call(
            "stt",
            form,
            audio,
            estimate=cost.stt_cost(seconds),
            send=lambda: self.http.post(
                "/speech-to-text",
                headers=self._headers(),
                data=form,
                files={"file": (filename, audio)},
            ),
            actual_cost=lambda _d: cost.stt_cost(seconds),
            mock_data={"request_id": "mock", "transcript": mock_text, "language_code": language_code},
        )

    # ---- Dictate: long recordings (over 30 s) as a job ----------------------

    def dictate_long(self, audio: bytes, language_code: str = "auto", filename: str = "story.wav",
                     timeout_s: float = 150, poll_s: float = 4) -> Result:
        """Finished text of a recording up to an hour long: create a job, wait, read, delete.
        Returns the job's result: {"text", "transcript", "language_code", ...}."""
        form = {"language_code": language_code, "mode": "transcribe"}
        seconds = wav_duration(audio)

        def run() -> httpx.Response:
            h = self._headers()
            made = self.http.post("/v2/dictate/jobs", headers=h, data=form,
                                  files={"file": (filename, audio)}, timeout=120)
            if made.status_code >= 400:
                return made
            job_id = made.json()["job_id"]
            end = time.monotonic() + timeout_s
            job = {}
            while time.monotonic() < end:
                time.sleep(poll_s)
                got = self.http.get(f"/v2/dictate/jobs/{job_id}", headers=h)
                if got.status_code >= 400:
                    return got
                job = got.json()
                if job.get("job_state") in ("Completed", "Failed"):
                    break
            state = job.get("job_state")
            if state in ("Completed", "Failed"):
                self.http.delete(f"/v2/dictate/jobs/{job_id}", headers=h)
            if state == "Completed":
                return httpx.Response(200, json=job.get("result") or {})
            if state == "Failed":
                return httpx.Response(502, text=json.dumps(job.get("error") or {}))
            return httpx.Response(504, text="dictate job did not finish in time")

        return self._call(
            "dictate",
            form,
            audio,
            estimate=cost.dictate_cost(seconds),
            send=run,
            actual_cost=lambda _d: cost.dictate_cost(seconds),
            mock_data={"text": "बेटा, आज मैं तुम्हें अपनी शादी की कहानी सुनाती हूँ। हम गाँव में रहते थे।",
                       "transcript": "", "language_code": "hi-IN"},
        )

    # ---- Document AI: read a photo or a short PDF (letter, invitation, note) ----

    def read_photo(self, image: bytes, language: str = "hi-IN", filename: str = "photo.jpg",
                   content_type: str = "mixed", timeout_s: float = 120, poll_s: float = 3) -> Result:
        """Text of a photographed page, as Markdown: submit a parse job, wait, download, read."""
        form = {"language": language, "output_format": "md", "content_type": content_type}
        pages = pdf_pages(image)
        if pages:
            filename, mime = "document.pdf", "application/pdf"
        else:
            mime, pages = "image/jpeg", 1

        def run() -> httpx.Response:
            h = self._headers()
            made = self.http.post("/doc-ai/v1/job/parse", headers=h, data=form,
                                  files={"file": (filename, image, mime)}, timeout=90)
            if made.status_code >= 400:
                return made
            job_id = made.json()["job_id"]
            end = time.monotonic() + timeout_s
            status = ""
            while time.monotonic() < end:
                time.sleep(poll_s)
                st = self.http.get(f"/doc-ai/v1/job/{job_id}/status", headers=h)
                if st.status_code >= 400:
                    return st
                status = st.json().get("status", "")
                if status in ("completed", "partially_completed", "failed", "rejected"):
                    break
            if status not in ("completed", "partially_completed"):
                return httpx.Response(502 if status else 504, text=f"document job ended: {status or 'timeout'}")
            dl = self.http.get(f"/doc-ai/v1/job/{job_id}/download-url", headers=h)
            if dl.status_code >= 400:
                return dl
            z = httpx.get(dl.json()["url"], timeout=60)     # a signed link: no key sent
            if z.status_code >= 400:
                return z
            with zipfile.ZipFile(io.BytesIO(z.content)) as arc:
                md = "\n\n".join(arc.read(n).decode("utf-8", "replace")
                                  for n in sorted(arc.namelist()) if n.endswith(".md"))
            return httpx.Response(200, json={"markdown": md, "status": status})

        return self._call(
            "document",
            form,
            image,
            estimate=cost.doc_cost(pages),
            send=run,
            actual_cost=lambda _d: cost.doc_cost(pages),
            mock_data={"markdown": "# शुभ विवाह\n\nप्रिय अन्नू,\nरविवार 3 जनवरी को शाम 7 बजे मीना की शादी है। ज़रूर आना।",
                       "status": "completed"},
        )

    # ---- Mayura: translation ---------------------------------------------

    def translate(
        self,
        text: str,
        source: str,
        target: str,
        mode: str = "modern-colloquial",
        speaker_gender: str | None = None,
        model: str = "mayura:v1",
    ) -> Result:
        body = {
            "input": text,
            "source_language_code": source,
            "target_language_code": target,
            "mode": mode,
            "model": model,
        }
        if speaker_gender:
            body["speaker_gender"] = speaker_gender
        mock_text = "नानी, आपने खाना खा लिया?" if target.startswith("hi") else "Did you eat, dear?"
        return self._call(
            "translate",
            body,
            None,
            estimate=cost.translate_cost(text),
            send=lambda: self.http.post("/translate", headers=self._headers(), json=body),
            actual_cost=lambda _d: cost.translate_cost(text),
            mock_data={"request_id": "mock", "translated_text": mock_text},
        )

    # ---- Transliteration: same script-to-Roman letters, no translation ----

    def transliterate(self, text: str, source: str, target: str = "en-IN") -> Result:
        """Write `text` in another script without translating it, e.g. Hindi in English letters."""
        body = {"input": text[:1000], "source_language_code": source,
                "target_language_code": target, "spoken_form": False}
        return self._call(
            "transliterate",
            body,
            None,
            estimate=cost.translate_cost(body["input"]),
            send=lambda: self.http.post("/transliterate", headers=self._headers(), json=body),
            actual_cost=lambda _d: cost.translate_cost(body["input"]),
            mock_data={"request_id": "mock", "transliterated_text": "Nani, aap kaisi hain?"},
        )

    # ---- Text language identification ---------------------------------

    def text_lid(self, text: str) -> Result:
        """Language and script of typed text, e.g. {"language_code": "hi-IN", "script_code": "Latn"}."""
        body = {"input": text[:1000]}
        mock_lang = "en-IN" if text.isascii() else "hi-IN"
        return self._call(
            "text_lid",
            body,
            None,
            estimate=cost.lid_cost(body["input"]),
            send=lambda: self.http.post("/text-lid", headers=self._headers(), json=body),
            actual_cost=lambda _d: cost.lid_cost(body["input"]),
            mock_data={"request_id": "mock", "language_code": mock_lang, "script_code": None},
        )

    # ---- Bulbul: text to speech ------------------------------------------

    # ---- Content Studio: instant voice cloning ----------------------------

    def create_voice(self, audio: bytes, name: str, language: str) -> Result:
        """Save a cloned voice from a 10 to 15 second clip, recorded with consent."""
        params = {"name": name[:60], "language": language, "remove_background_noise": "true",
                  "style": "conversational"}
        return self._call(
            "create_voice",
            params,
            audio,
            estimate=0.0,
            send=lambda: self.http.post("/voices/create", headers=self._headers(), data=params,
                                        files={"file": ("voice.wav", audio, "audio/wav")}),
            actual_cost=lambda _d: 0.0,
            mock_data={"status": "success", "data": {"voice_id": "svc-mock", "status": "saved"}},
        )

    def speak_as(self, text: str, voice_id: str, language_code: str, pace: float = 1.0) -> Result:
        """Speak text in a saved cloned voice, in any of the 12 languages."""
        params = {"text": text[:1000], "voice_id": voice_id, "language_code": language_code,
                  "pace": str(pace), "output_audio_codec": "wav"}
        return self._call(
            "speak_as",
            params,
            None,
            estimate=cost.tts_cost(params["text"], "bulbul:v3"),
            # multipart form fields with no file (the endpoint takes multipart only)
            send=lambda: self.http.post("/voices/clone", headers=self._headers(),
                                        files={k: (None, v) for k, v in params.items()}),
            actual_cost=lambda _d: cost.tts_cost(params["text"], "bulbul:v3"),
            mock_data={"request_id": "mock", "audio": base64.b64encode(silent_wav()).decode()},
        )

    def tts(
        self,
        text: str,
        language_code: str,
        model: str = "bulbul:v4-flash",
        speaker: str | None = None,
        pace: float = 1.0,
        loudness: float | None = None,
        sample_rate: int = 22050,
    ) -> Result:
        body = {
            "text": text,
            "language_code": language_code,
            "model": model,
            "pace": pace,
            "speech_sample_rate": sample_rate,
        }
        if speaker:
            body["speaker"] = speaker
        if loudness is not None:
            body["loudness"] = loudness
        return self._call(
            "tts",
            body,
            None,
            estimate=cost.tts_cost(text, model),
            send=lambda: self.http.post("/text-to-speech", headers=self._headers(), json=body),
            actual_cost=lambda _d: cost.tts_cost(text, model),
            mock_data={
                "request_id": "mock",
                "audios": [base64.b64encode(silent_wav()).decode()],
            },
        )

    # ---- Sarvam 105B: chat -----------------------------------------------

    def chat(
        self,
        messages: list[dict],
        model: str = "sarvam-105b-conversations",
        max_tokens: int = 400,
        temperature: float = 0.2,
        reasoning_effort: str | None = None,
    ) -> Result:
        """Default model never thinks, so short replies are fast and never empty.
        With "sarvam-105b" thinking is on by default and can use up max_tokens,
        leaving content empty (finish_reason "length"). Read replies with chat_text()."""
        body = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if reasoning_effort:
            body["reasoning_effort"] = reasoning_effort
        prompt_chars = "".join(str(m.get("content", "")) for m in messages)
        estimate = cost.token_cost(model, cost.estimate_tokens(prompt_chars), max_tokens)

        def actual(d: dict) -> float:
            u = d.get("usage") or {}
            return cost.token_cost(model, u.get("prompt_tokens", 0), u.get("completion_tokens", 0))

        return self._call(
            "chat",
            body,
            None,
            estimate=estimate,
            send=lambda: self.http.post("/v2/chat/completions", headers=self._headers(), json=body),
            actual_cost=actual,
            mock_data={
                "choices": [{"message": {"role": "assistant", "content": "नानी, आपने खाना खा लिया?"}}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0},
            },
        )

    # ---- Sarvam Prism: decisions -----------------------------------------

    def decide(self, state, questions: dict, model: str = "sarvam-prism") -> Result:
        """questions: {id: {"type": "noul"|"choice"|"score", "instructions": ..., "criteria": ...}}.
        A "noul" answer is {"type": "noul", "noul": <probability of yes>}."""
        body = {"model": model, "state": state, "questions": questions}
        text = json.dumps(body, ensure_ascii=False)
        headers = {**self._headers(), "Authorization": f"Bearer {self.s.api_key}"}
        mock_answers = {
            qid: {"type": "noul", "noul": 0.9} if q.get("type") == "noul"
            else {"type": q.get("type"), "confidence": 0.5, "probabilities": {}}
            for qid, q in questions.items()
        }
        return self._call(
            "decide",
            body,
            None,
            estimate=cost.token_cost(model, cost.estimate_tokens(text), 0),
            send=lambda: self.http.post("/v2/systemone", headers=headers, json=body),
            actual_cost=lambda d: cost.token_cost(
                model, (d.get("usage") or {}).get("input_tokens", 0), 0
            ),
            mock_data={"model": model, "answers": mock_answers, "usage": {"input_tokens": 0}},
        )
