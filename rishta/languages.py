"""Languages that all three speech products (Saaras, Mayura, Bulbul) support."""

LANGUAGES: dict[str, str] = {
    "hi-IN": "हिन्दी · Hindi",
    "bn-IN": "বাংলা · Bengali",
    "ta-IN": "தமிழ் · Tamil",
    "te-IN": "తెలుగు · Telugu",
    "kn-IN": "ಕನ್ನಡ · Kannada",
    "ml-IN": "മലയാളം · Malayalam",
    "mr-IN": "मराठी · Marathi",
    "gu-IN": "ગુજરાતી · Gujarati",
    "pa-IN": "ਪੰਜਾਬੀ · Punjabi",
    "od-IN": "ଓଡ଼ିଆ · Odia",
    "en-IN": "English",
}

GENDERS = ("Female", "Male")


def check_language(code: str) -> str:
    if code not in LANGUAGES:
        raise ValueError(f"unsupported language: {code}")
    return code
