"""Multilingual language detection and localization helpers (28 languages)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from pcp.core.types import LanguageInfo


@dataclass(frozen=True)
class SupportedLanguage:
    code: str
    name: str
    native_name: str
    script: str
    tts_voice: str


SUPPORTED_LANGUAGES: dict[str, SupportedLanguage] = {
    "en": SupportedLanguage("en", "English", "English", "Latin", "en-IN-NeerjaNeural"),
    "hi": SupportedLanguage("hi", "Hindi", "हिन्दी", "Devanagari", "hi-IN-SwaraNeural"),
    "hinglish": SupportedLanguage("hinglish", "Hinglish", "Hinglish", "Latin", "hi-IN-SwaraNeural"),
    "mr": SupportedLanguage("mr", "Marathi", "मराठी", "Devanagari", "mr-IN-AarohiNeural"),
    "bn": SupportedLanguage("bn", "Bengali", "বাংলা", "Bengali", "bn-IN-TanishaaNeural"),
    "ta": SupportedLanguage("ta", "Tamil", "தமிழ்", "Tamil", "ta-IN-PallaviNeural"),
    "te": SupportedLanguage("te", "Telugu", "తెలుగు", "Telugu", "te-IN-ShrutiNeural"),
    "gu": SupportedLanguage("gu", "Gujarati", "ગુજરાતી", "Gujarati", "gu-IN-DhwaniNeural"),
    "kn": SupportedLanguage("kn", "Kannada", "ಕನ್ನಡ", "Kannada", "kn-IN-SapnaNeural"),
    "ml": SupportedLanguage("ml", "Malayalam", "മലയാളം", "Malayalam", "ml-IN-SobhanaNeural"),
    "pa": SupportedLanguage("pa", "Punjabi", "ਪੰਜਾਬੀ", "Gurmukhi", "pa-IN-OjasNeural"),
    "ur": SupportedLanguage("ur", "Urdu", "اردو", "Arabic", "ur-PK-UzmaNeural"),
    "es": SupportedLanguage("es", "Spanish", "Español", "Latin", "es-ES-ElviraNeural"),
    "fr": SupportedLanguage("fr", "French", "Français", "Latin", "fr-FR-DeniseNeural"),
    "de": SupportedLanguage("de", "German", "Deutsch", "Latin", "de-DE-KatjaNeural"),
    "pt": SupportedLanguage("pt", "Portuguese", "Português", "Latin", "pt-BR-FranciscaNeural"),
    "it": SupportedLanguage("it", "Italian", "Italiano", "Latin", "it-IT-ElsaNeural"),
    "nl": SupportedLanguage("nl", "Dutch", "Nederlands", "Latin", "nl-NL-ColetteNeural"),
    "ru": SupportedLanguage("ru", "Russian", "Русский", "Cyrillic", "ru-RU-SvetlanaNeural"),
    "ja": SupportedLanguage("ja", "Japanese", "日本語", "Japanese", "ja-JP-NanamiNeural"),
    "ko": SupportedLanguage("ko", "Korean", "한국어", "Hangul", "ko-KR-SunHiNeural"),
    "zh": SupportedLanguage("zh", "Chinese", "中文", "Han", "zh-CN-XiaoxiaoNeural"),
    "ar": SupportedLanguage("ar", "Arabic", "العربية", "Arabic", "ar-SA-ZariyahNeural"),
    "tr": SupportedLanguage("tr", "Turkish", "Türkçe", "Latin", "tr-TR-EmelNeural"),
    "id": SupportedLanguage("id", "Indonesian", "Bahasa Indonesia", "Latin", "id-ID-GadisNeural"),
    "vi": SupportedLanguage("vi", "Vietnamese", "Tiếng Việt", "Latin", "vi-VN-HoaiMyNeural"),
    "th": SupportedLanguage("th", "Thai", "ไทย", "Thai", "th-TH-PremwadeeNeural"),
    "pl": SupportedLanguage("pl", "Polish", "Polski", "Latin", "pl-PL-ZofiaNeural"),
}

_HINGLISH_MARKERS = {
    "kya", "hai", "hain", "kaise", "kaisa", "kaisi", "nahi", "nahin", "haan", "hanji",
    "mujhe", "mera", "meri", "mere", "bhai", "yaar", "karo", "karna", "karke", "batao",
    "bata", "samjhao", "samjho", "acha", "accha", "theek", "thik", "kyu", "kyun",
    "kyunki", "aaj", "abhi", "yeh", "woh", "hum", "aap", "tum", "sab", "bahut",
    "thoda", "chahiye", "sakte", "sakta", "sakti", "kuch", "koi", "matlab", "kaam",
    "waqt", "yaad", "rakhna", "padega", "likho", "dekho", "sunno", "suno", "mein",
    "hoon", "hun", "tha", "thi", "the", "hoga", "hogi", "hogaya", "kar", "raha",
    "rahi", "rahe", "wali", "wala", "wale", "se", "ko", "ke", "ka", "ki", "aur",
}

_STRONG_HINGLISH = {
    "kya", "hai", "kaise", "nahi", "nahin", "mujhe", "batao", "samjhao", "theek",
    "kyun", "kyu", "chahiye", "yaad", "rakhna", "hoon", "karo", "karna", "accha",
}

_MARATHI_WORDS = {"आहे", "नाही", "तुम्ही", "काय", "माझे", "कसे", "मराठी", "होते"}
_URDU_CHARS = set("ےٹڈڑںہپچژگ")

_LATIN_LANGUAGE_STOPWORDS: dict[str, set[str]] = {
    "es": {"qué", "cómo", "hola", "gracias", "por", "para", "está", "estoy", "buenos", "días", "español", "quiero", "puedes"},
    "fr": {"bonjour", "merci", "comment", "pourquoi", "avec", "dans", "est-ce", "français", "je", "suis", "pouvez", "vous"},
    "de": {"hallo", "danke", "wie", "warum", "bitte", "ich", "bin", "kannst", "deutsch", "nicht", "und", "das", "ist"},
    "pt": {"olá", "obrigado", "obrigada", "como", "você", "português", "não", "para", "bom", "dia", "quero", "pode"},
    "it": {"ciao", "grazie", "come", "perché", "italiano", "sono", "buongiorno", "puoi", "questo", "questa"},
    "nl": {"hallo", "bedankt", "hoe", "waarom", "nederlands", "ik", "ben", "kunt", "alsjeblieft", "goedemorgen"},
    "tr": {"merhaba", "teşekkürler", "nasıl", "neden", "türkçe", "evet", "hayır", "lütfen", "nedir", "yapabilir"},
    "id": {"halo", "terima", "kasih", "bagaimana", "apa", "mengapa", "tolong", "indonesia", "bisa", "saya"},
    "vi": {"xin", "chào", "cảm", "ơn", "làm", "thế", "nào", "tiếng", "việt", "tôi", "bạn"},
    "pl": {"cześć", "dziękuję", "jak", "dlaczego", "polski", "proszę", "możesz", "jestem"},
}

_EXPLICIT_LANG_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(in|to|mein)\s+hinglish\b", re.I), "hinglish"),
    (re.compile(r"\b(in|to|mein)\s+(hindi|हिन्दी|हिंदी)\b", re.I), "hi"),
    (re.compile(r"\b(in|to|mein)\s+english\b", re.I), "en"),
    (re.compile(r"\b(in|to)\s+spanish|español\b", re.I), "es"),
    (re.compile(r"\b(in|to)\s+french|français\b", re.I), "fr"),
    (re.compile(r"\b(in|to)\s+german|deutsch\b", re.I), "de"),
    (re.compile(r"\b(in|to)\s+marathi|मराठी\b", re.I), "mr"),
    (re.compile(r"\b(in|to)\s+bengali|bangla|বাংলা\b", re.I), "bn"),
    (re.compile(r"\b(in|to)\s+tamil|தமிழ்\b", re.I), "ta"),
    (re.compile(r"\b(in|to)\s+telugu|తెలుగు\b", re.I), "te"),
    (re.compile(r"\b(in|to)\s+gujarati|ગુજરાતી\b", re.I), "gu"),
    (re.compile(r"\b(in|to)\s+japanese|日本語\b", re.I), "ja"),
    (re.compile(r"\b(in|to)\s+korean|한국어\b", re.I), "ko"),
    (re.compile(r"\b(in|to)\s+chinese|mandarin|中文\b", re.I), "zh"),
    (re.compile(r"\b(in|to)\s+arabic|العربية\b", re.I), "ar"),
]


def get_language_info(code: str, confidence: float = 1.0) -> LanguageInfo:
    """Build a LanguageInfo from a supported language code."""
    spec = SUPPORTED_LANGUAGES.get(code.lower(), SUPPORTED_LANGUAGES["en"])
    return LanguageInfo(
        code=spec.code,
        name=spec.name,
        native_name=spec.native_name,
        script=spec.script,
        tts_voice=spec.tts_voice,
        confidence=confidence,
    )


def list_supported_languages() -> list[SupportedLanguage]:
    """Return all supported languages ordered with Hindi, Hinglish, English first."""
    priority = ["hi", "hinglish", "en"]
    ordered = [SUPPORTED_LANGUAGES[c] for c in priority]
    ordered.extend(v for k, v in SUPPORTED_LANGUAGES.items() if k not in priority)
    return ordered


def detect_requested_output_language(text: str) -> str | None:
    """Check if the user explicitly asked for a specific reply language."""
    for pattern, code in _EXPLICIT_LANG_PATTERNS:
        if pattern.search(text):
            return code
    return None


def detect_language(text: str, preferred_language: str | None = None) -> LanguageInfo:
    """Detect input/target language with first-class Hindi, Hinglish, English + 25 more."""
    if not text or not text.strip():
        return get_language_info(preferred_language or "en", confidence=0.5)

    explicit = detect_requested_output_language(text)
    if explicit:
        return get_language_info(explicit, confidence=0.98)

    # Script-based detection
    if re.search(r"[\u0900-\u097F]", text):
        if any(w in text for w in _MARATHI_WORDS):
            return get_language_info("mr", confidence=0.92)
        return get_language_info("hi", confidence=0.96)
    if re.search(r"[\u0980-\u09FF]", text):
        return get_language_info("bn", confidence=0.96)
    if re.search(r"[\u0B80-\u0BFF]", text):
        return get_language_info("ta", confidence=0.96)
    if re.search(r"[\u0C00-\u0C7F]", text):
        return get_language_info("te", confidence=0.96)
    if re.search(r"[\u0A80-\u0AFF]", text):
        return get_language_info("gu", confidence=0.96)
    if re.search(r"[\u0C80-\u0CFF]", text):
        return get_language_info("kn", confidence=0.96)
    if re.search(r"[\u0D00-\u0D7F]", text):
        return get_language_info("ml", confidence=0.96)
    if re.search(r"[\u0A00-\u0A7F]", text):
        return get_language_info("pa", confidence=0.96)
    if re.search(r"[\u0600-\u06FF]", text):
        if any(ch in _URDU_CHARS for ch in text):
            return get_language_info("ur", confidence=0.92)
        return get_language_info("ar", confidence=0.93)
    if re.search(r"[\uAC00-\uD7AF]", text):
        return get_language_info("ko", confidence=0.97)
    if re.search(r"[\u3040-\u30FF]", text):
        return get_language_info("ja", confidence=0.97)
    if re.search(r"[\u4E00-\u9FFF]", text):
        return get_language_info("zh", confidence=0.94)
    if re.search(r"[\u0400-\u04FF]", text):
        return get_language_info("ru", confidence=0.95)
    if re.search(r"[\u0E00-\u0E7F]", text):
        return get_language_info("th", confidence=0.96)

    # Latin-script language detection
    tokens = re.findall(r"[a-zA-ZÀ-ÿ'-]+", text.lower())
    token_set = set(tokens)

    # Hinglish check first (priority language)
    hinglish_hits = [t for t in tokens if t in _HINGLISH_MARKERS]
    strong_hits = [t for t in tokens if t in _STRONG_HINGLISH]
    if len(strong_hits) >= 2 or len(hinglish_hits) >= 3 or (
        len(strong_hits) == 1 and len(hinglish_hits) >= 2
    ):
        return get_language_info("hinglish", confidence=0.91)

    # Check other Latin languages
    best_lang = None
    best_hits = 0
    for code, stopwords in _LATIN_LANGUAGE_STOPWORDS.items():
        hits = len(token_set & stopwords)
        if hits > best_hits:
            best_hits = hits
            best_lang = code
    if best_lang and best_hits >= 2:
        return get_language_info(best_lang, confidence=0.86)

    # Fallback: respect explicit session preference if input is ultra-short (e.g. "yes", "ok")
    if preferred_language and len(tokens) <= 2:
        return get_language_info(preferred_language, confidence=0.75)

    return get_language_info("en", confidence=0.92)


def localized_uncertainty_prefix(lang_code: str) -> str:
    """Return an honest uncertainty banner in the target language."""
    if lang_code == "hi":
        return "मैं पूरी तरह सुनिश्चित नहीं हूँ (I'm not sure) — उपलब्ध जानकारी के आधार पर:"
    if lang_code == "hinglish":
        return "Main 100% sure nahi hoon (I'm not sure) — abhi tak ki verified info ke hisaab se:"
    return "I'm not sure about all details here — based on currently available information:"
