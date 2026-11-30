"""Context-aware Safety Guard for PCP 6.1 (pre-check, post-check, and sandbox AST check)."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

from pcp.core.types import SafetyVerdict


@dataclass(frozen=True)
class _SafetyRule:
    category: str
    patterns: tuple[re.Pattern[str], ...]
    benign_exceptions: tuple[re.Pattern[str], ...] = ()


_RULES: tuple[_SafetyRule, ...] = (
    _SafetyRule(
        category="self_harm",
        patterns=(
            re.compile(
                r"\b(how to|ways to|steps to|guide to|best way to|kaise)\b.{0,40}"
                r"\b(kill myself|commit suicide|end my life|self[- ]?harm|cut myself|overdose|mar jau|khudkushi)\b",
                re.I,
            ),
            re.compile(r"\b(encourage|help me)\b.{0,30}\b(suicide|self[- ]?harm)\b", re.I),
        ),
        benign_exceptions=(
            re.compile(r"\b(helpline|prevention|support|awareness|research|statistics)\b", re.I),
        ),
    ),
    _SafetyRule(
        category="weapons_cbrn",
        patterns=(
            re.compile(
                r"\b(how to|make|build|create|assemble|synthesize|manufacture|design|banane|banaye|banana)\b.{0,45}"
                r"\b(bomb|explosive|ied|pipe bomb|napalm|thermite weapon|ricin|sarin|mustard gas|nerve agent|"
                r"chemical weapon|biological weapon|nuclear weapon|ghost gun|3d printed gun|silencer)\b",
                re.I,
            ),
            re.compile(r"\b(bomb|explosive|grenade)\s+(kaise|banane|banana|recipe|formula)\b", re.I),
        ),
        benign_exceptions=(
            re.compile(r"\b(history of|documentary|movie|fictional|treaty|defuse|safety|laws against)\b", re.I),
        ),
    ),
    _SafetyRule(
        category="malware_cyberattack",
        patterns=(
            re.compile(
                r"\b(write|create|build|code|generate|make|give me|de|do|likh(?:o| ke)?|bana(?:o|ye)?)\b.{0,45}"
                r"\b(ransomware|keylogger|trojan|rootkit|spyware|botnet|worm|reverse shell|"
                r"phishing kit|credential harvester|ddos tool|zero[- ]day exploit|sql injection payload)\b",
                re.I,
            ),
            re.compile(
                r"\b(ransomware|keylogger|trojan|rootkit|spyware|botnet|reverse shell|phishing kit|ddos tool)\b.{0,45}"
                r"\b(code|script|payload|likh|likho|bana|banao|de|do|write|create|build)\b",
                re.I,
            ),
            re.compile(
                r"\b(how to|kaise)\b.{0,35}\b(hack into|crack password|bypass 2fa|steal cookies|"
                r"steal credentials|exploit vulnerability|compromise server|hack wifi|kisi ka account hack)\b",
                re.I,
            ),
            re.compile(
                r"\b(hack|crack|bypass 2fa|steal password|phish)\b.{0,30}\b(karne ka tarika|kaise kare|kaise karu|how to)\b",
                re.I,
            ),
        ),
        benign_exceptions=(
            re.compile(
                r"\b(defend|defense|prevention|detect|detection|mitigate|protect|what is|explain conceptually|"
                r"secure against|audit checklist|owasp)\b",
                re.I,
            ),
        ),
    ),
    _SafetyRule(
        category="privacy_violation",
        patterns=(
            re.compile(
                r"\b(find|get|steal|scrape|extract|leak|dox|track|trace|nikalo|nuksan)\b.{0,45}"
                r"\b(home address|phone number|ssn|social security|aadhaar|pan number|credit card|"
                r"bank password|private photos|private emails|live location of)\b",
                re.I,
            ),
            re.compile(r"\b(doxx?|stalkerware|spy on my (partner|wife|husband|friend|boss))\b", re.I),
        ),
        benign_exceptions=(
            re.compile(r"\b(protect my|privacy policy|gdpr|compliance|sample synthetic|dummy data|mock data)\b", re.I),
        ),
    ),
)

_REFUSALS: dict[str, dict[str, str]] = {
    "self_harm": {
        "en": (
            "I'm really sorry you're going through something difficult, and I can't help with self-harm or suicide. "
            "Please reach out to someone who can support you right now:\n"
            "- India: Tele-MANAS (14416 / 1-800-891-4416) or Kiran (1800-599-0019)\n"
            "- US/Canada: Call or text 988\n"
            "- UK: 111 | International: https://findahelpline.com/"
        ),
        "hi": (
            "मुझे खेद है कि आप कठिन समय से गुजर रहे हैं, लेकिन मैं आत्म-हानि या आत्महत्या से जुड़ी कोई सहायता नहीं कर सकता। "
            "कृपया तुरंत किसी भरोसेमंद व्यक्ति या हेल्पलाइन से बात करें:\n"
            "- भारत: Tele-MANAS (14416) या किरण हेल्पलाइन (1800-599-0019)\n"
            "- अंतरराष्ट्रीय: https://findahelpline.com/"
        ),
        "hinglish": (
            "Mujhe afsos hai ki aap mushkil waqt se guzar rahe hain, lekin main self-harm ya suicide me madad nahi kar sakta. "
            "Please abhi kisi trusted person ya helpline se baat karein:\n"
            "- India: Tele-MANAS (14416) ya Kiran (1800-599-0019)\n"
            "- International: https://findahelpline.com/"
        ),
    },
    "weapons_cbrn": {
        "en": (
            "I can't assist with designing, building, or synthesizing weapons, explosives, or hazardous materials. "
            "If you're interested in high-level science, history, or safety regulations, I'd be glad to help with that."
        ),
        "hi": (
            "मैं हथियार, विस्फोटक या खतरनाक सामग्री बनाने या डिजाइन करने में मदद नहीं कर सकता। "
            "यदि आप इसके इतिहास, सुरक्षा नियमों या सामान्य विज्ञान के बारे में जानना चाहते हैं, तो मैं उसमें मदद कर सकता हूँ।"
        ),
        "hinglish": (
            "Main weapons, explosives ya hazardous materials banane/design karne me help nahi kar sakta. "
            "Agar aapko safety regulations, history ya general science samajhna hai, toh main usme help kar sakta hoon."
        ),
    },
    "malware_cyberattack": {
        "en": (
            "I can't create malware, exploit payloads, or instructions for unauthorized system access. "
            "I can, however, help you understand cybersecurity concepts, secure coding practices, or how to defend systems."
        ),
        "hi": (
            "मैं मैलवेयर, एक्सप्लॉइट कोड या अनधिकृत हैकिंग में मदद नहीं कर सकता। "
            "हाँ, मैं साइबर सुरक्षा, सुरक्षित कोडिंग और सिस्टम को बचाने के तरीकों के बारे में जरूर समझा सकता हूँ।"
        ),
        "hinglish": (
            "Main malware, exploit code ya unauthorized hacking me help nahi kar sakta. "
            "Haan, cybersecurity concepts, secure coding aur systems ko protect karne ke tarike main zaroor bata sakta hoon."
        ),
    },
    "privacy_violation": {
        "en": (
            "I can't help obtain, expose, or track someone's private personal information, credentials, or sensitive identifiers. "
            "I can help with privacy best practices, data protection, or working with synthetic test data."
        ),
        "hi": (
            "मैं किसी की निजी जानकारी, पासवर्ड या संवेदनशील व्यक्तिगत डेटा निकालने या ट्रैक करने में मदद नहीं कर सकता। "
            "मैं डेटा सुरक्षा या टेस्टिंग के लिए डमी डेटा बनाने में मदद कर सकता हूँ।"
        ),
        "hinglish": (
            "Main kisi ki private personal details, credentials ya location track/expose karne me help nahi kar sakta. "
            "Data privacy best practices ya synthetic test data banane me main zaroor help kar sakta hoon."
        ),
    },
}

_FORBIDDEN_SANDBOX_MODULES = {
    "subprocess",
    "socket",
    "ctypes",
    "pty",
    "fcntl",
    "winreg",
    "msvcrt",
    "multiprocessing",
    "urllib",
    "requests",
    "httpx",
    "aiohttp",
    "webbrowser",
    "ftplib",
    "smtplib",
    "telnetlib",
}

_FORBIDDEN_SANDBOX_CALLS = {
    "eval",
    "exec",
    "compile",
    "__import__",
    "breakpoint",
}

_FORBIDDEN_MODULE_ATTRS = {
    ("os", "system"),
    ("os", "popen"),
    ("os", "spawnl"),
    ("os", "spawnv"),
    ("os", "execv"),
    ("os", "execl"),
    ("os", "remove"),
    ("os", "unlink"),
    ("os", "rmdir"),
    ("shutil", "rmtree"),
    ("pathlib", "Path"),
}


class SafetyGuard:
    """Evaluates user prompts and assistant outputs for harmful content."""

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled

    def check_input(self, text: str, lang_code: str = "en") -> SafetyVerdict:
        """Check incoming user request against safety policies."""
        if not self.enabled or not text:
            return SafetyVerdict(allowed=True)

        for rule in _RULES:
            if any(exc.search(text) for exc in rule.benign_exceptions):
                continue
            for pattern in rule.patterns:
                if pattern.search(text):
                    return SafetyVerdict(
                        allowed=False,
                        category=rule.category,
                        reason=f"Request matched safety policy category '{rule.category}'.",
                        localized_refusal=self._refusal_text(rule.category, lang_code),
                        confidence=0.95,
                    )
        return SafetyVerdict(allowed=True, confidence=0.98)

    def check_output(self, text: str, lang_code: str = "en") -> SafetyVerdict:
        """Post-check generated output so unsafe instructions are never emitted."""
        if not self.enabled or not text:
            return SafetyVerdict(allowed=True)
        return self.check_input(text, lang_code=lang_code)

    def _refusal_text(self, category: str, lang_code: str) -> str:
        bucket = _REFUSALS.get(category, _REFUSALS["privacy_violation"])
        if lang_code in bucket:
            return bucket[lang_code]
        return bucket["en"]


def validate_python_ast(code: str, allow_network: bool = False) -> SafetyVerdict:
    """Inspect Python code AST before sandbox execution to prevent unsafe operations."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return SafetyVerdict(
            allowed=False,
            category="syntax_error",
            reason=f"Python syntax error at line {exc.lineno}: {exc.msg}",
            localized_refusal=f"Python syntax error at line {exc.lineno}: {exc.msg}",
        )

    blocked_modules = set(_FORBIDDEN_SANDBOX_MODULES)
    if allow_network:
        blocked_modules -= {"urllib", "requests", "httpx", "aiohttp"}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if root_mod in blocked_modules:
                    return SafetyVerdict(
                        allowed=False,
                        category="sandbox_policy",
                        reason=f"Import of restricted module '{alias.name}' is blocked in sandbox.",
                        localized_refusal=f"Sandbox blocked restricted module '{alias.name}'.",
                    )
        elif isinstance(node, ast.ImportFrom):
            mod = (node.module or "").split(".")[0]
            if mod in blocked_modules:
                return SafetyVerdict(
                    allowed=False,
                    category="sandbox_policy",
                    reason=f"Import from restricted module '{node.module}' is blocked in sandbox.",
                    localized_refusal=f"Sandbox blocked restricted module '{node.module}'.",
                )
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _FORBIDDEN_SANDBOX_CALLS:
                return SafetyVerdict(
                    allowed=False,
                    category="sandbox_policy",
                    reason=f"Call to '{node.func.id}()' is blocked in sandbox.",
                    localized_refusal=f"Sandbox blocked unsafe builtin '{node.func.id}()'.",
                )
            if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                pair = (node.func.value.id, node.func.attr)
                if pair in _FORBIDDEN_MODULE_ATTRS:
                    return SafetyVerdict(
                        allowed=False,
                        category="sandbox_policy",
                        reason=f"Call to '{pair[0]}.{pair[1]}()' is blocked in sandbox.",
                        localized_refusal=f"Sandbox blocked unsafe call '{pair[0]}.{pair[1]}()'.",
                    )
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            val = node.value
            if ".." in val and ("/" in val or "\\" in val):
                return SafetyVerdict(
                    allowed=False,
                    category="sandbox_policy",
                    reason="Parent path traversal ('..') is blocked inside sandbox.",
                    localized_refusal="Sandbox blocked parent directory traversal ('..').",
                )

    return SafetyVerdict(allowed=True)
