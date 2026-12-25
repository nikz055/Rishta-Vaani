"""A second opinion on meaning, from Sarvam Prism.

The word rules in rishta.meaning come first: they catch a lost medicine, "don't", number
or name exactly. Prism then answers one yes/no question with a probability: does this
translation say the same thing as what was said? It sees things the word lists don't
("throat" turned into "stomach"). When the rules found nothing but Prism's "yes" is low,
the listener is told to check the original. Prism never changes a translation.
"""

from __future__ import annotations

from rishta.languages import LANGUAGES
from rishta.sarvam import SarvamClient, SarvamError

# Below this probability of "same meaning", the message gets a note. On the 60 test
# lines nearly every translation scored under 0.3 had really lost something the word
# rules missed ("throat" became "stomach", a blessing dropped); higher scores were mixed.
THRESHOLD = 0.3

QUESTION = {
    "same": {
        "type": "noul",
        "instructions": (
            "Does the translation say the same thing as the original message? Answer yes if a "
            "family member reading only the translation would understand the same thing: the "
            "same people, family words, numbers, days, times, medicines, body parts and every "
            "'not' or 'don't'. Different wording, a warmer or more respectful tone, or a pet "
            "name in place of 'son'/'beta' is fine. Answer no if anything important was lost, "
            "added or changed."
        ),
    }
}


def same_meaning(client: SarvamClient, source: str, source_lang: str,
                 translation: str, target_lang: str) -> tuple[float | None, float]:
    """(probability the meaning is the same, cost). None if Prism could not answer."""
    state = (f"Original ({LANGUAGES.get(source_lang, source_lang)}): {source}\n"
             f"Translation ({LANGUAGES.get(target_lang, target_lang)}): {translation}")
    try:
        r = client.decide(state, QUESTION)
    except SarvamError:
        return None, 0.0
    try:
        return float(r.data["answers"]["same"]["noul"]), r.inr
    except (KeyError, TypeError, ValueError):
        return None, r.inr
