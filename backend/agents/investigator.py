"""
Semantic Investigator: Parses raw issue text into structured reproduction data.
Uses Ollama for analysis.
"""

import ast
import asyncio
import json
import re

import ollama

try:
    from ..models import InvestigatorOutput
    from ..prompts import INVESTIGATOR_SYSTEM, INVESTIGATOR_USER
except ImportError:
    from models import InvestigatorOutput
    from prompts import INVESTIGATOR_SYSTEM, INVESTIGATOR_USER


class SemanticInvestigator:

    def __init__(self):
        self.client = ollama.Client(host="http://localhost:11434")
        self.model = "mistral"

    async def analyze(self, issue_text: str) -> InvestigatorOutput:
        # Pre-LLM: if the issue text IS raw code, detect it directly
        direct = self._try_direct_parse(issue_text)
        if direct:
            return direct

        prompt = f"{INVESTIGATOR_SYSTEM}\n\n{INVESTIGATOR_USER.format(issue_text=issue_text)}"
        loop = asyncio.get_running_loop()
        response = await loop.run_in_executor(
            None,
            lambda: self.client.generate(model=self.model, prompt=prompt, stream=False),
        )

        raw = self._clean_json(response.get("response", ""))
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = {}

        steps = self._sanitize_steps(data.get("reproduction_steps") or [])
        # If LLM gave no steps, fall back to treating the issue text as the code
        if not steps:
            steps = self._extract_code_blocks(issue_text)

        return InvestigatorOutput(
            language=data.get("language") or "python",
            dependencies=data.get("dependencies") or [],
            reproduction_steps=steps,
            expected_behavior=data.get("expected_behavior") or "",
            error_signatures=data.get("error_signatures") or [],
            risk_assessment=data.get("risk_assessment"),
        )

    def _try_direct_parse(self, text: str) -> InvestigatorOutput | None:
        """
        If the input looks like raw Python code (not a prose issue description),
        parse it directly with ast to find syntax errors without calling the LLM.
        """
        stripped = text.strip()
        # Heuristic: looks like code if it has no markdown headers, no "Title:",
        # and contains Python keywords at the start of lines
        has_prose = any(
            stripped.lower().startswith(p)
            for p in ("title:", "**title", "description:", "bug:", "#")
        )
        code_lines = [
            l for l in stripped.splitlines()
            if re.match(r"^\s*(def |class |import |from |for |while |if |print\(|[a-z_]+ ?=)", l)
        ]
        if has_prose or len(code_lines) < 2:
            return None

        # Try to compile and catch SyntaxError
        error_signatures = []
        try:
            ast.parse(stripped)
        except SyntaxError as e:
            error_signatures = [f"SyntaxError: {e.msg} (line {e.lineno})"]

        return InvestigatorOutput(
            language="python",
            dependencies=[],
            reproduction_steps=[stripped],
            expected_behavior="Code runs without errors",
            error_signatures=error_signatures,
            risk_assessment="high" if error_signatures else "medium",
        )

    def _extract_code_blocks(self, text: str) -> list[str]:
        """Pull fenced code blocks out of prose, or return the whole text as one step."""
        blocks = re.findall(r"```(?:python|py)?\s*([\s\S]*?)```", text)
        if blocks:
            return [b.strip() for b in blocks if b.strip()]
        # No fences — return the whole text trimmed
        return [text.strip()]

    def _sanitize_steps(self, steps: list) -> list:
        """Remove shell noise lines that break sandbox execution."""
        noise = re.compile(
            r"^\s*("
            r"2>&1|echo\s|%errorlevel%|\$\?|set -|export \w+=|@echo"
            r")\s*$",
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
            cleaned.append(step.strip())
        return cleaned or steps

    def _clean_json(self, text: str) -> str:
        """Extract and sanitize JSON from raw LLM output."""
        import html
        text = html.unescape(text)
        text = text.strip()
        fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
        if fence:
            text = fence.group(1).strip()
        elif text.startswith("```"):
            text = re.sub(r"^```(?:json)?", "", text).rstrip("`").strip()
        obj_match = re.search(r"\{[\s\S]*\}", text)
        if obj_match:
            text = obj_match.group(0)
        text = re.sub(r'\\(?!["\\\/bfnrtu])', r'\\\\', text)
        return text
