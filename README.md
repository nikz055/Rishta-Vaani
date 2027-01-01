# Rishta Vaani

**Stop translating for your family. Let them talk.**

A family chat where everyone talks in their own language. Nani speaks Hindi, her
granddaughter speaks English, a cousin reads Tamil, and each of them gets every message in
their own language, as text and voice. Nani stays Nani, elders are spoken to with respect,
and nothing important is lost on the way.

[![Rishta Vaani landing page](docs/landing.png)](https://rishta-vaani.onrender.com)

**Try it:** https://rishta-vaani.onrender.com and press **Try it now**. A sample family
(Ananya, Nani, Karthik and Mama) is ready, so open two of them side by side and talk. No app,
no account. The free server takes about a minute to wake up after a quiet spell.

**Watch it (2 minutes):**

[![Watch the Rishta Vaani demo](docs/demo-poster.jpg)](https://youtu.be/j95O50HHb0g)

Or [download the video](docs/demo.mp4).

---

## The problem

About 18 million people born in India live in another country (UN DESA, 2020). Their
children grow up in English, while Nani and Nana still speak Hindi, Tamil or Malayalam. So
on every call, a parent sits in the middle and translates.

Ordinary translation doesn't fix this. It turns "नानी" into "Grandma", speaks to an elder
with तुम, and can turn "don't forget your medicine" into "don't take it". What it misses is
the family: who is speaking, who is listening, and what they call each other.

## What it does

One chat for the whole family. Everyone talks or types in their own language. The language
is detected, so there is nothing to pick.

### The three things it gets right

| | |
|---|---|
| **The relationship** | "Nani" stays Nani, and each family sets its own words (Paati, Muthassi, pet names). Elders are spoken to with आप. When Nani writes बेटा to a granddaughter, it becomes her pet name. Respect follows the person a message is said to, so a message to Nani stays respectful in every copy, even the one her grandson reads in Tamil. A short note says what was kept and why. |
| **The meaning** | Numbers, "don't", medicine names and people's names are checked in every translation, and Sarvam Prism gives a second opinion. If something still looks lost, the message says so instead of pretending. |
| **Nani's screen** | New messages play aloud, the words are large, and one big button records a reply. No typing. A voice helper on her screen reads her the family's news and answers questions about the app. |

### And the reasons to keep talking

- **Before you call Nani:** her week in your language, and a first line to say to her in hers, in English letters with audio.
- **A question a day:** one warm question about her life. She answers by voice and everyone hears it in their language.
- **Pandit ji's calendar:** festivals, fasting days and birthdays, told to each person in their language ("Nani may be fasting today"). Dates from Drik Panchang. Horoscopes are politely declined.
- **Requests:** "Tell Mama to bring my BP medicine" becomes a card for Mama. He taps *I'll do it* and Nani hears the promise in Hindi.
- **Stories, photos and news:** voice messages up to 3 minutes, photos of letters and invitations read aloud, and the family's day retold to Nani.
- **This week:** a short letter for each person, in their language, about what the rest of the family shared.
- **Your own voice:** record 12 seconds once, tick consent, and your messages reach Nani in your voice. Your real voice always plays first.
- **English letters:** Hindi also comes in English letters ("Beta, khana khaya?") for grandkids who understand it but can't read the script.
- **One link:** share it on WhatsApp or as a QR code. Each person taps who they are.

11 languages: Hindi, Bengali, Tamil, Telugu, Kannada, Malayalam, Marathi, Gujarati, Punjabi,
Odia and English.

## Does it work?

We gave 60 Hindi and English grandparent and grandchild lines to an ordinary translator
(one Mayura call) and to Rishta Vaani. Each line was scored by fixed word rules, so the
system doesn't grade itself.

| Came through | Ordinary translator | Rishta Vaani |
|---|---|---|
| Family words (Nani, Dadaji, pet names) | 14 / 38 | **37 / 38** |
| Respect to elders | 26 / 32 | **32 / 32** |
| Meaning (numbers, "don't", medicine) | 29 / 38 | **38 / 38** |
| **Fully right (every check on the line)** | **27 / 60** | **59 / 60** |

> "बेटा, दवाई मत भूलना, रोज़ सुबह 8 बजे एक गोली लेनी है।"
> Ordinary: *"Beta, apni khud ko rokne ja rahe hain, isliye dawai ka sehla nahi lena chahiye."*
> Rishta Vaani: *"Annu, don't forget your medicine. Take one tablet every morning at 8 AM."*

**What this does and doesn't show.** The lines were written for the test, not recorded from
real grandparents, and there are no human ratings yet. It covers Hindi and English only. It
is not blind: each run exposed bugs that were fixed before the next (33, 47, 52, 55, then 59
of 60), such as "Mausi" spelt माउसी, "don't take the tablet on an empty stomach" coming out as
"don't eat your lunch break", and लड्डू becoming "sweets". The one line that still fails:
"tell him to drink ginger tea", about the grandchild's father, came out as "Tell Papa", which
the test counts as wrong.

Run it: `python -m eval.before_after --lines <lines.jsonl> --max-inr 20`

### Which model translates first

Three Sarvam models translated the same family messages in every direction (2,034
translations across the 10 Indian languages). Two different AI models, Sarvam 105B and GLM on
Token Factory, graded each one for meaning, respect and family words. Share that kept the full
meaning, by GLM:

| Direction | Sarvam 105B | Mayura | Sarvam Translate |
|---|---|---|---|
| English → Indian language | **95%** | 82% | 90% |
| Indian language → English | **94%** | 66% | 59% |
| Between Indian languages | **84%** | 57% | 58% |

The 105B grader ranked them the same way, and 105B was also faster and cheaper, so it
translates first and the other two are retries. The graders agreed on 75% of translations, and
they make mistakes (they once called "Mama", a maternal uncle, a mistake for "mother").

For spoken messages, speech recognition got the language right in 49 of 50 Bulbul-read lines
and misread under 8% of characters in 9 of the 10 languages.

## How it works

```
talk or type ─► Saaras v4 / language ID     what was said, and in which language
             ─► Sarvam 105B                 once per language in the family (Sarvam Translate, then Mayura, if it loses something)
             ─► relationship layer          family words, respect, pet names
             ─► meaning check + Prism        nothing important lost?
             ─► Bulbul v3                    a voice version for each person
             ─► every phone, over WebSockets
```

Built on 11 Sarvam products, each with a job:

| Sarvam product | Its job here |
|---|---|
| Saaras | Speech to text and spoken-language detection |
| Sarvam 105B | The first translation in every direction, rewrites that keep family words, request cards, Before you call |
| Mayura / Sarvam Translate | Retries when 105B loses something, English letters for Indian scripts, language ID of typed text |
| Bulbul | Every voice version |
| Prism | A second check that the meaning came through |
| Dictate | Voice messages over 30 seconds |
| Document AI | Photos of letters and invitations |
| Token Factory | Nani's daily family news |
| Voice Agents | The helper Nani can talk to from her screen |
| Content Studio | Your messages in your own voice, after you tick consent |
| Cowork | An agent that writes each person's weekly letter, retelling only what was said |

**Cost and privacy.** A short message costs about ₹0.10, every paid call is capped per day
and cached, and each message records the time and cost of every step. Chats, real voices and
photos are kept in a small Postgres database (the last 300 messages per family) so the family
can scroll back after a restart. Spoken translations are not stored. They are made again when
played. Sample families are removed after 3 days unused, and the cost log never keeps what was
said.

## Run it yourself

```bash
pip install -r requirements.txt
cp .env.example .env                       # add your Sarvam API key
python -m uvicorn server.main:app --port 8000
MOCK=1 python -m pytest                    # 309 offline tests: no key, no network, no cost
```

`MOCK=1` runs everything with canned answers, so the screens work without a key or any
spending.

| Path | What it is |
|---|---|
| `rishta/` | The pipeline, with no web code: Sarvam client (caps, cache, cost log), messages, relationship layer, meaning check, and each feature |
| `rishta/rules/` | Rule files for respect, family words, and what must never change |
| `server/` | FastAPI: family chats, joining, QR codes, WebSockets, per-visitor limits |
| `web/` | Landing page, family chat, Nani's screen, live call |
| `eval/` | The before-and-after test |
| `tests/` | Offline tests |

## Status and next steps

Live and usable. Next: recordings of real grandparents and human ratings, and a
native-speaker review of the rule files for each language.

Avatar images: [Fluent Emoji](https://github.com/microsoft/fluentui-emoji) by Microsoft (MIT,
see `web/avatars/CREDITS.md`). Festival dates: Drik Panchang (New Delhi).
