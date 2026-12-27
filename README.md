# Rishta Vaani

[![Rishta Vaani landing page](docs/landing.png)](https://rishta-vaani.onrender.com)

**Stop translating for your family. Let them talk.**

**Watch the 2-minute demo:**

[![Watch the Rishta Vaani demo](docs/demo-poster.jpg)](https://youtu.be/j7TcyL2UI4Q)

(Or [download the video](docs/demo.mp4).)

**What's new since (53 s):** [Pandit ji, festivals and fasts, your own voice, the weekly family letter](https://youtu.be/Qf-KoEl_DTA)

**Try it:** https://rishta-vaani.onrender.com and press **Try a sample family**: Ananya, Nani,
Karthik and Mama are ready, so you can open two of them side by side and talk. (Free server:
the first visit after a quiet spell takes about a minute to wake up.)

## The problem

About 18 million people born in India live in another country (UN DESA, 2020). Their children
grow up in English, while Nani and Nana still speak Hindi, Tamil or Malayalam, so on every
call a parent sits in the middle and translates. Ordinary translation doesn't fix this: it
turns "नानी" into "Grandma", talks to an elder with तुम, and can turn "don't forget your
medicine" into "don't take it".

## What it does

One chat for the whole family. Everyone talks or types in their own language (it is detected,
there is no picker) and gets every message in theirs, as text and voice.

| | |
|---|---|
| **Keeps the relationship** | "Nani" stays Nani, a pet name replaces "son" when Nani writes बेटा to a granddaughter, elders get आप. Each change has a note saying what was kept and why. |
| **Checks the meaning** | Medicines, numbers and "don't" are checked in every translation, then Sarvam Prism gives a second opinion. If something is still lost, the message says so. |
| **Made for Nani** | New messages play aloud, words are large, and one big button records a reply. No typing, no app, no account. |
| **This week** | A short letter for each person, in their language, about what the rest of the family shared this week. |
| **Your own voice** | Record 12 seconds once (with a consent tick) and your messages are read to Nani in your voice, in Hindi. Turn it off any time. |
| **English letters** | Hindi under every message also comes in English letters ("Beta, khana khaya?"), for grandkids who understand Hindi but can't read the script. |
| **Before you call** | Her week in your language, plus a first line to say to her in hers, in English letters with audio. |
| **Pandit ji's calendar** | Festivals, fasting days and family birthdays, told to each person in their language ("Nani may be fasting today"), with a wish to say to her in English letters. Ask Pandit ji "दिवाली कब है?" by voice: answers come only from the calendar, and horoscopes are politely declined. Dates from Drik Panchang (New Delhi). |
| **A question a day** | One warm question about her life. She answers by voice and everyone hears it in their language. |
| **Requests don't get lost** | "Tell Mama to bring my BP medicine" becomes a card for Mama. He taps *I'll do it* and Nani hears the promise in Hindi. |
| **Stories, photos, news** | Voice messages up to 3 minutes, photos of letters and invitations read aloud, and the family's day retold to Nani. |
| **One link** | Share it on WhatsApp or as a QR code. Each person taps who they are and their language. |

11 languages: Hindi, Bengali, Tamil, Telugu, Kannada, Malayalam, Marathi, Gujarati, Punjabi,
Odia and English.

## How it works

```
talk or type ─► Saaras v4 / language ID     what was said, and in which language
             ─► Sarvam 105B                 once per language in the family (Sarvam Translate, then Mayura, if it loses something)
             ─► relationship layer          family words, respect, pet names
             ─► meaning check + Prism        nothing important lost?
             ─► Bulbul v3                    a voice version for each person
             ─► every phone, over WebSockets
```

| Sarvam product | Its job here |
|---|---|
| Saaras | Speech to text and spoken-language detection |
| Mayura / Sarvam Translate | Second and third translation when 105B loses something, English letters for Indian scripts, language ID of typed text |
| Bulbul | Every voice version |
| Sarvam 105B | The first translation in every direction, rewrites that keep family words, request cards, Before-you-call |
| Prism | Second check that the meaning came through |
| Dictate | Voice messages over 30 seconds |
| Document AI | Photos of letters and invitations |
| Token Factory | The elder's daily family news |
| Cowork (Managed Agents) | A Sarvam-hosted agent writes each person a weekly "this week in your family" letter in their language, retelling only what was said |
| Content Studio (voice cloning) | Your messages read to the family in your own voice, after you tick a consent box |
| Voice Agents | A helper Nani can talk to from her screen: it reads her the family's news, answers questions about the app, and sends her spoken reply to the chat |

Each message records the time and cost of every step (about ₹0.10 for a short message), and
paid calls are capped per day and cached. Chats, real voices and photos are saved in a small
Postgres database (the last 300 messages per family), so the family can scroll back and replay
the real voice, and a restart or deploy loses nothing. Spoken translations are not stored. They
are made again when played. Sample families are removed after 3 days unused. The cost log keeps
timings only, never what was said.

## Does it help?

60 Hindi ↔ English grandparent and grandchild lines, scored by per-line word rules (so the
system doesn't grade itself). **Plain** is one Mayura call, **Rishta Vaani** is the full pipeline.

| Came through | Plain | Rishta Vaani |
|---|---|---|
| Family words (Nani, Dadaji, pet names. Each family sets its own, like Paati or Muthassi) | 14 / 38 | **37 / 38** |
| Respect to elders | 26 / 32 | **32 / 32** |
| Meaning (numbers, "don't", medicine) | 29 / 38 | **38 / 38** |
| **Every check on the line** | 27 / 60 | **59 / 60** |

> "बेटा, दवाई मत भूलना, रोज़ सुबह 8 बजे एक गोली लेनी है।"
> Plain: *"Beta, apni khud ko rokne ja rahe hain, isliye dawai ka sehla nahi lena chahiye."*
> Rishta Vaani: *"Annu, don't forget your medicine. Take one tablet every morning at 8 AM."*

**Limits.** The lines were written for the test, not recorded from real grandparents. No
human ratings. Hindi and English only (the 10-language test below covers the rest). It is not
blind: each run exposed bugs that were fixed before the next (33, 47, 52, 55, then 59 of 60),
among them "Mausi" spelt माउसी, a तुम-style command to Dadaji ("आशीर्वाद दो"), "tell him" when
the last messages were about Mummy, "don't take the tablet on an empty stomach" coming out as
"don't eat your lunch break", लड्डू becoming "sweets", a pet name left in Hindi letters inside
English, and "Sharma aunty's daughter-in-law had a baby" losing the daughter-in-law. The scorer
itself was also fixed, for both systems alike: "नानी।" now counts as नानी, and हफ्ते as हफ़्ते.
1 line still fails: "tell him to drink ginger tea", about the grandchild's father, came out as
"Tell Papa", which the test counts as wrong.

Run it: `python -m eval.before_after --lines <lines.jsonl> --max-inr 20`

### Which model translates first

The same family messages went through three Sarvam models in every direction: 30
grandchild lines from English into each of the 10 languages, and 20 grandparent lines from
each language into English and into Tamil (2,034 translations). Each one was graded by two
different AI models, Sarvam 105B and GLM on Token Factory, for meaning, respect and family
words. Share of translations that kept the full meaning, by GLM:

| Direction | Sarvam 105B | Mayura | Sarvam Translate |
|---|---|---|---|
| English → Indian language | **95%** | 82% | 90% |
| Indian language → English | **94%** | 66% | 59% |
| Between Indian languages | **84%** | 57% | 58% |

The 105B grader put the models in the same order. 105B was also faster (about 0.3 to 0.7 s
against 0.9 s) and much cheaper per message, so it now translates first, and Sarvam Translate
and Mayura are the retries. Limits: the grandparent lines were written by a model from
English seeds, not spoken by real grandparents. AI graders make mistakes (they called
"Mama", a maternal uncle, a mistake for "mother"), and the two agreed on 75% of
translations.

Spoken messages: Bulbul read 5 grandparent lines in each language and the app took them in
as voice messages. Speech recognition got the language right in 49 of 50 and misread under
8% of characters in 9 of the 10 languages (Marathi lines mixed with English were harder).

## Run it yourself

```bash
pip install -r requirements.txt
cp .env.example .env                       # add your Sarvam API key
python -m uvicorn server.main:app --port 8000
python -m pytest                           # 192 offline tests: no key, no network, no cost
```

`MOCK=1` runs everything with canned answers, so the screens work without a key or any spending.

## Layout

| Path | What it is |
|---|---|
| `rishta/` | The pipeline, with no web code: Sarvam client (caps, cache, cost log), message, relationship layer, meaning check, Prism check, and each feature (`prep`, `bulletin`, `daily_question`, `requests`) |
| `rishta/rules/` | Rule files for respect, family words, and what must never change |
| `server/` | FastAPI: family chats, joining, QR codes, WebSockets, per-visitor limits |
| `web/` | Landing page, family chat, elder screen, live call |
| `eval/` | The before-and-after test |
| `tests/` | Offline tests |

## Status

Live and usable. Next: recordings of real grandparents and human ratings, a native-speaker
review of the rule files for each language, and photos and request cards from the elder's own
screen.
