"""
Semantic Investigator: Parses raw issue text into structured reproduction data.
Supports fast deterministic raw-code & fenced-block detection across all registered languages
before falling back to the configured LLM.
"""

import json
import re
from typing import Optional

try:
    from ..llm_client import LLMClient, clean_json
    from ..models import InvestigatorOutput
    from ..prompts import INVESTIGATOR_SYSTEM, INVESTIGATOR_USER
    from .languages import REGISTRY
except ImportError:
    from llm_client import LLMClient, clean_json
    from models import InvestigatorOutput
    from prompts import INVESTIGATOR_SYSTEM, INVESTIGATOR_USER
    from agents.languages import REGISTRY


class SemanticInvestigator:

    def __init__(self, llm_client: Optional[LLMClient] = None):
        self.llm = llm_client or LLMClient()

    async def analyze(
        self, issue_text: str, language_hint: Optional[str] = None
    ) -> InvestigatorOutput:
        hint_norm = REGISTRY.normalize(language_hint) if REGISTRY.has(language_hint) else None

        # Pre-LLM 1: Raw code snippet in any supported language
        direct = self._try_direct_parse(issue_text, hint_norm)
        if direct:
            return direct

        # Pre-LLM 2: Issue already has a clear fenced code block + error signature
        fast = self._try_structured_issue_parse(issue_text, hint_norm)
        if fast:
            return fast

        user_prompt = INVESTIGATOR_USER.format(
            language_hint=hint_norm or "auto",
            issue_text=issue_text[:6000],
        )
        raw_resp = await self.llm.generate(
            prompt=user_prompt,
            system=INVESTIGATOR_SYSTEM,
            max_tokens=800,
        )

        raw = clean_json(raw_resp)
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = {}

        detected_lang = (
            hint_norm
            or (REGISTRY.normalize(data.get("language")) if data.get("language") else None)
            or REGISTRY.detect_from_text(issue_text)
            or "python"
        )

        steps = self._sanitize_steps(data.get("reproduction_steps") or [])
        if not steps:
            steps = REGISTRY.extract_code_blocks(issue_text, detected_lang)

        return InvestigatorOutput(
            language=detected_lang,
            dependencies=data.get("dependencies") or [],
            reproduction_steps=steps,
            expected_behavior=data.get("expected_behavior") or "",
            error_signatures=data.get("error_signatures") or self._extract_error_signatures(issue_text),
            risk_assessment=data.get("risk_assessment") or "medium",
        )

    def _try_direct_parse(
        self, text: str, language_hint: Optional[str] = None
    ) -> Optional[InvestigatorOutput]:
        """Detect raw source code in any supported language without calling the LLM."""
        stripped = text.strip()
        if not stripped:
            return None

        if language_hint:
            plugin = REGISTRY.get(language_hint)
            detected = plugin.detect_raw_code(stripped)
            if detected:
                sigs, risk = detected
                return InvestigatorOutput(
                    language=plugin.canonical,
                    dependencies=[],
                    reproduction_steps=[stripped],
                    expected_behavior="Code compiles and runs without errors",
                    error_signatures=sigs,
                    risk_assessment=risk,
                )

        # Check all registered plugins (Python first, then compiled/typed languages)
        for plugin in REGISTRY.all_plugins():
            detected = plugin.detect_raw_code(stripped)
            if detected:
                sigs, risk = detected
                return InvestigatorOutput(
                    language=plugin.canonical,
                    dependencies=[],
                    reproduction_steps=[stripped],
                    expected_behavior="Code compiles and runs without errors",
                    error_signatures=sigs,
                    risk_assessment=risk,
                )
        return None

    def _try_structured_issue_parse(
        self, text: str, language_hint: Optional[str] = None
    ) -> Optional[InvestigatorOutput]:
        """Fast-path for issues containing an explicit fenced code block and error/crash text."""
        detected_lang = language_hint or REGISTRY.detect_from_text(text)
        if not detected_lang:
            return None

        plugin = REGISTRY.get(detected_lang)
        # Only pull blocks tagged for this language or untagged reproduction blocks (skip traceback fences)
        blocks = []
        for tag, body in re.findall(r"```([a-zA-Z0-9_+-]*)\s*([\s\S]*?)```", text):
            tag_l = tag.strip().lower()
            body_s = body.strip()
            if not body_s:
                continue
            if tag_l in ("traceback", "stderr", "console", "output", "log"):
                continue
            if tag_l and not plugin.matches_name(tag_l) and tag_l not in plugin.fence_tags:
                continue
            blocks.append(body_s)

        if not blocks:
            return None

        sigs = self._extract_error_signatures(text)
        if not sigs:
            return None

        return InvestigatorOutput(
            language=plugin.canonical,
            dependencies=[],
            reproduction_steps=blocks,
            expected_behavior="Code compiles and executes without error",
            error_signatures=sigs,
            risk_assessment="high",
        )

    def _extract_error_signatures(self, text: str) -> list[str]:
        sigs: list[str] = []
        for line in text.splitlines():
            s = line.strip()
            if re.match(
                r"^([A-Z]\w*(?:Error|Exception)|panic|Fatal error|error\[E\d+\]|CompilationError):\s*.+",
                s,
            ):
                sigs.append(s)
        return sigs[:5]

    def _sanitize_steps(self, steps: list) -> list[str]:
        """Remove shell noise lines that break sandbox execution."""
        noise = re.compile(
            r"^\s*(2>&1|echo\s|%errorlevel%|\$\?|set -|export \w+=|@echo)\s*$",
            re.IGNORECASE,
        )
        cleaned = []
        for step in steps:
            if not isinstance(step, str):
                continue
            if noise.match(step):
                continue
            step = re.sub(r"\s+2>&1\s*$", "", step)
            step = re.sub(r"\s*&&\s*echo Exit code:.*$", "", step, flags=re.IGNORECASE)
            if step.strip():
                cleaned.append(step.strip())
        return cleaned
