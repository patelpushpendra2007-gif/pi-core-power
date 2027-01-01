"""Hybrid deterministic + LLM Intent Router for PCP 6.1."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from pcp.core.types import Attachment, RouteDecision, RouteIntent

if TYPE_CHECKING:
    from pcp.brain.manager import BrainManager


_CODE_PATTERNS = re.compile(
    r"(```|\b(python|javascript|typescript|java|c\+\+|rust|sql|bash|html|css|fastapi|react|"
    r"function|class|def |import |debug|refactor|bug|stack trace|traceback|algorithm|unit test|"
    r"pytest|script|regex|api endpoint|docker|kubernetes)\b)",
    re.I,
)

_MATH_PATTERNS = re.compile(
    r"(\b(calculate|compute|solve|equation|derivative|integral|matrix|determinant|factorial|"
    r"probability|standard deviation|mean|median|percentage|compound interest|convert\s+\d+|"
    r"sqrt|sin|cos|tan|log|algebra|calculus|simplify|factorize|hisab|kitna hoga)\b|"
    r"\d+\s*[\+\-\*/\^=]\s*\d+)",
    re.I,
)

_RESEARCH_PATTERNS = re.compile(
    r"(\b(latest|recent|current|today|news|is it true|fact check|source|cite|who won|"
    r"price of|weather|forecast|stock|exchange rate|research|"
    r"verify|sources|history of|release date|gdp|inflation|"
    r"aaj ka mausam|khabar|samachar)\b)",
    re.I,
)

_IMAGE_GEN_PATTERNS = re.compile(
    r"\b(generate|create|draw|paint|illustrate|design|make|banao)\b.{0,30}\b(image|picture|photo|logo|poster|illustration|artwork|diagram|avatar)\b",
    re.I,
)

_IMAGE_UNDERSTAND_PATTERNS = re.compile(
    r"\b(image|picture|photo|screenshot|ocr|what is in this|describe this image|analyze image|is photo me)\b",
    re.I,
)

_UPLOADED_FILE_REFERENCE_PATTERNS = re.compile(
    r"\b(?:uploaded|attached|provided)\s+(?:file|document|pdf|docx|spreadsheet|csv)\b",
    re.I,
)

_FILE_OUTPUT_PATTERNS = re.compile(
    r"\b(?:create|write|generate|export|save|convert)\b.{0,50}\b"
    r"(?:file|pdf|docx|word doc|xlsx|excel|spreadsheet|csv|report)\b",
    re.I,
)

_AUTOMATION_PATTERNS = re.compile(
    r"\b(automate|automation|workflow|pipeline|batch|schedule|multi[- ]step|scrape and save|"
    r"end[- ]to[- ]end|build a complete|architect and build|multi[- ]agent|team mode|/team)\b",
    re.I,
)

_TOOL_SPECIFIC_FACTUAL = re.compile(
    r"\b(weather|forecast|mausam|news|khabar|headlines|exchange rate|currency|usd|inr|eur|map|coordinates|latitude|longitude|distance)\b",
    re.I,
)

_URL_PATTERN = re.compile(r"https?://[^\s<>'\"()]+", re.I)

_BROWSER_PATTERNS = re.compile(
    r"(https?://[^\s<>'\"()]+|"
    r"\b(browser|webpage|live site|console error|network error|failed request|screenshot|"
    r"open (?:this |the )?(?:url|link|site|website|page)|"
    r"visit (?:this |the )?(?:url|link|site|website|page)|"
    r"inspect (?:this |the )?(?:url|link|site|website|page)|"
    r"check (?:this |the )?(?:url|link|site|website|page)|"
    r"browser me(?:in)?|website pr|site par|page pe|kya chal raha|click on|fill form|"
    r"localhost:\d+)\b)",
    re.I,
)

_CREATIVE_WRITING_PATTERNS = re.compile(
    r"\b(brainstorm(?:ing)?|write|writing|draft|compose|creative|story|poem|essay|"
    r"marketing copy|tagline|slogan|fiction|kahani|kavita|likho|likhna)\b|"
    r"(?:कहानी|कविता|लेख|लिखो|लिखें)",
    re.I,
)


def temperature_for_query(text: str, intent: RouteIntent | None = None) -> float:
    """Choose a conservative temperature for reasoning and a warmer one for creative writing."""
    if intent in {RouteIntent.CODE, RouteIntent.MATH, RouteIntent.RESEARCH}:
        return 0.3
    if (
        _CODE_PATTERNS.search(text)
        or _MATH_PATTERNS.search(text)
        or _RESEARCH_PATTERNS.search(text)
    ):
        return 0.3
    if _CREATIVE_WRITING_PATTERNS.search(text):
        return 0.65
    return 0.3


_EMERGENCY_PATTERNS = re.compile(
    r"\b(need an ambulance|urgent medical help|"
    r"not breathing|can't breathe|cannot breathe|"
    r"difficulty breathing|choking|severe bleeding|bleeding heavily|unconscious|overdose|poisoned|"
    r"poisoning|severe chest pain|suspected heart attack|possible stroke|gas leak|"
    r"fire in (?:my|the)|building on fire|car crash|"
    r"just had an accident|collapsed|having a seizure|seizure right now|"
    r"self[- ]harm right now|in immediate danger|immediate danger|"
    r"unsafe right now|someone is threatening me|"
    r"someone is (?:hurt|unconscious|not breathing)|having a (?:heart attack|stroke)|"
    r"(?:i(?:'m| am)|my friend is|someone is)\s+(?:having|in)\s+a medical emergency|"
    r"i (?:have|am having) a medical emergency|"
    r"trouble breathing|"
    r"saans nahi aa rahi|behosh|bahut khoon beh|zeher kha|heart attack ho raha|"
    r"stroke ho raha|aag lag gayi|gas leak|"
    r"सांस नहीं आ रही|बेहोश|बहुत खून बह|जहर खा|दिल का दौरा|आग लग गई|गैस लीक)\b",
    re.I,
)
_EMERGENCY_EDUCATIONAL_CONTEXT = re.compile(
    r"\b(what is|symptoms of|explain|research|definition|history|causes of|essay|"
    r"awareness|training|policy|article about|startup|pitch deck|business plan|"
    r"architecture|app idea|product concept|market research|"
    r"case study|benchmark|analysis|analytical|simulation|fictional|hypothetical|"
    r"preparedness|incident response plan|safety protocol|presentation)\b",
    re.I,
)
_IMMEDIATE_PERSONAL_CRISIS = re.compile(
    r"\b(?:i(?:'m| am) (?:not breathing|having trouble breathing|in immediate danger|"
    r"about to (?:hurt|kill) myself)|i (?:can't|cannot) breathe(?: right now)?|"
    r"my friend is (?:unconscious|not breathing|having a seizure|having a heart attack|having a stroke)|"
    r"someone is (?:unconscious|not breathing|bleeding heavily)|"
    r"my (?:friend|child|partner|parent|family member) is (?:unconscious|not breathing|"
    r"having a seizure|having a heart attack|having a stroke)|"
    r"(?:i|my friend|someone) (?:just attempted suicide|is overdosing|is having a seizure|"
    r"is having a heart attack|is having a stroke)(?: right now| currently)?)\b",
    re.I,
)
_ACTIVE_OPERATIONAL_INCIDENT = re.compile(
    r"\b(?:production down|production outage|server down|service outage|security incident)\b"
    r".{0,30}\b(?:right now|currently|ongoing|active|just began)\b",
    re.I,
)
_CRITICAL_PATTERNS = re.compile(
    r"\b(urgent|urgently|asap|immediately|right now|time[- ]critical|time[- ]sensitive|"
    r"critical issue|critical incident|crisis|in danger|production down|production outage|"
    r"service outage|server down|security incident|incident response|deadline in|"
    r"urgent troubleshooting|jaldi|turant|abhi madad)\b",
    re.I,
)


class IntentRouter:
    """Classifies user requests into PCP modules and execution flags."""

    def __init__(self, brain: BrainManager | None = None) -> None:
        self.brain = brain

    async def route(
        self,
        text: str,
        attachments: list[Attachment] | None = None,
        force_multi_agent: bool = False,
        force_verify: bool | None = None,
        mode: str = "balanced",
    ) -> RouteDecision:
        """Classify request using fast rule scoring + optional LLM refinement."""
        attachments = attachments or []
        decision = self._heuristic_route(text, attachments, force_multi_agent, force_verify, mode)

        # Optionally refine borderline chat/research classification with LLM if available
        if (
            self.brain is not None
            and self.brain.has_configured_provider()
            and decision.confidence < 0.72
            and len(text.split()) >= 5
            and not decision.is_critical
            and decision.primary_intent != RouteIntent.CHAT
        ):
            try:
                refined = await self._llm_refine(text, decision)
                if refined is not None:
                    return refined
            except Exception:
                pass

        return decision

    def _heuristic_route(
        self,
        text: str,
        attachments: list[Attachment],
        force_multi_agent: bool,
        force_verify: bool | None,
        mode: str = "balanced",
    ) -> RouteDecision:
        scores: dict[RouteIntent, float] = {intent: 0.0 for intent in RouteIntent}
        recommended_tools: list[str] = []

        has_image_att = any(a.kind == "image" for a in attachments)
        has_file_att = any(a.kind == "file" for a in attachments)
        has_uploaded_file_reference = bool(_UPLOADED_FILE_REFERENCE_PATTERNS.search(text))

        if has_image_att:
            scores[RouteIntent.IMAGE] += 3.0
            recommended_tools.append("image_understand")
        if has_file_att:
            scores[RouteIntent.FILE] += 3.0
            recommended_tools.append("file_reader")

        if _IMAGE_GEN_PATTERNS.search(text):
            scores[RouteIntent.IMAGE] += 3.2
            recommended_tools.append("image_generate")
        elif has_image_att and _IMAGE_UNDERSTAND_PATTERNS.search(text):
            scores[RouteIntent.IMAGE] += 2.2
            if "image_understand" not in recommended_tools:
                recommended_tools.append("image_understand")

        if has_uploaded_file_reference:
            scores[RouteIntent.FILE] += 2.6
            if has_file_att and re.search(r"\b(read|summarize|extract|analyze)\b", text, re.I):
                recommended_tools.append("file_reader")

        if _FILE_OUTPUT_PATTERNS.search(text):
            scores[RouteIntent.FILE] += 2.6
            recommended_tools.append("file_writer")

        if _MATH_PATTERNS.search(text):
            scores[RouteIntent.MATH] += 2.7
            recommended_tools.append("math_solver")

        if _CODE_PATTERNS.search(text):
            scores[RouteIntent.CODE] += 2.5
            recommended_tools.append("python_sandbox")

        if _RESEARCH_PATTERNS.search(text):
            scores[RouteIntent.RESEARCH] += 2.4
            recommended_tools.extend(["web_search", "web_read"])

        if _BROWSER_PATTERNS.search(text):
            scores[RouteIntent.RESEARCH] += 2.6
            recommended_tools.extend(["browser_open", "web_read"])

        if _TOOL_SPECIFIC_FACTUAL.search(text):
            scores[RouteIntent.RESEARCH] += 1.6
            recommended_tools.append("api_connector")

        if _AUTOMATION_PATTERNS.search(text):
            scores[RouteIntent.AUTOMATION] += 3.0

        # Pure greetings / conversational smalltalk -> CHAT
        if re.match(
            r"^\s*(?:(?:hi|hello|hey|namaste|namaskar|hola|bonjour)[!,. ]*)*"
            r"(?:how are you(?: today)?|what'?s up|kya haal(?: hai)?|kaise ho|good morning|good afternoon|good evening|thanks|thank you|shukriya|dhanyawad|hi|hello|hey|namaste|namaskar)\b[!?. ]*$",
            text.strip(),
            re.I,
        ):
            scores[RouteIntent.CHAT] += 5.0

        # Select primary and secondary intents
        ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        top_intent, top_score = ranked[0]
        if top_score < 0.8:
            top_intent = RouteIntent.CHAT
            confidence = 0.78
        else:
            confidence = min(0.97, 0.60 + top_score * 0.1)

        secondary = [intent for intent, sc in ranked[1:] if sc >= 1.5 and intent != top_intent]
        is_emergency = self.is_emergency_query(text)
        is_critical = mode == "critical" or self.is_critical_query(text)

        needs_multi_agent = force_multi_agent or (
            top_intent == RouteIntent.AUTOMATION
            or (len(secondary) >= 1 and top_score >= 2.5 and len(text.split()) >= 12)
        )
        if is_critical:
            needs_multi_agent = False

        # Accuracy-first principle: verify factual/research/multi-agent claims
        if is_critical:
            needs_verification = False
        elif mode == "deep":
            needs_verification = True
        elif force_verify is not None:
            needs_verification = force_verify
        else:
            needs_verification = top_intent in {RouteIntent.RESEARCH, RouteIntent.AUTOMATION}

        if is_critical:
            recommended_tools = [name for name in recommended_tools if name == "math_solver"]

        # Deduplicate tools preserving order
        dedup_tools = list(dict.fromkeys(recommended_tools))

        return RouteDecision(
            primary_intent=top_intent,
            secondary_intents=secondary,
            confidence=round(confidence, 2),
            needs_verification=needs_verification,
            needs_multi_agent=needs_multi_agent,
            is_critical=is_critical,
            is_emergency=is_emergency,
            recommended_tools=dedup_tools,
            reasoning=f"Heuristic score top={top_intent.value} ({top_score:.1f}), secondary={[s.value for s in secondary]}",
        )

    @staticmethod
    def is_emergency_query(text: str) -> bool:
        if not _EMERGENCY_PATTERNS.search(text):
            return False
        if _EMERGENCY_EDUCATIONAL_CONTEXT.search(text):
            return bool(_IMMEDIATE_PERSONAL_CRISIS.search(text))
        return True

    @staticmethod
    def is_critical_query(text: str) -> bool:
        if IntentRouter.is_emergency_query(text):
            return True
        if not _CRITICAL_PATTERNS.search(text):
            return False
        return not (
            _EMERGENCY_EDUCATIONAL_CONTEXT.search(text)
            and not _ACTIVE_OPERATIONAL_INCIDENT.search(text)
        )

    async def _llm_refine(self, text: str, baseline: RouteDecision) -> RouteDecision | None:
        provider = self.brain.get_provider_for_role("router")
        schema = (
            '{"primary_intent": "chat|code|math|research|image|file|automation", '
            '"needs_verification": true|false, "needs_multi_agent": true|false, '
            '"confidence": 0.0-1.0, "reasoning": "short reason"}'
        )
        data = await provider.generate_json(
            messages=[{"role": "user", "content": text}],
            system_prompt="Classify the user request intent accurately for routing.",
            schema_hint=schema,
        )
        intent_str = str(data.get("primary_intent", baseline.primary_intent.value)).lower()
        try:
            primary = RouteIntent(intent_str)
        except ValueError:
            primary = baseline.primary_intent

        return RouteDecision(
            primary_intent=primary,
            secondary_intents=baseline.secondary_intents,
            confidence=float(data.get("confidence", baseline.confidence)),
            needs_verification=bool(data.get("needs_verification", baseline.needs_verification)),
            needs_multi_agent=bool(data.get("needs_multi_agent", baseline.needs_multi_agent)),
            recommended_tools=baseline.recommended_tools,
            reasoning=str(data.get("reasoning", baseline.reasoning)),
        )
