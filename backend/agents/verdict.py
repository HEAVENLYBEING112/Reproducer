"""
Verdict Guard: Evaluates whether the bug was reproduced and assigns severity.
"""

import asyncio
import json
import re

import ollama

try:
    from ..models import VerdictOutput, InvestigatorOutput, SandboxResult, CrashLocation
    from ..prompts import VERDICT_SYSTEM, VERDICT_USER
except ImportError:
    from models import VerdictOutput, InvestigatorOutput, SandboxResult, CrashLocation
    from prompts import VERDICT_SYSTEM, VERDICT_USER


class VerdictGuard:
    def __init__(self):
        self.client = ollama.Client(host="http://localhost:11434")
        self.model = "mistral"

    async def evaluate(
        self,
        investigation: InvestigatorOutput,
        sandbox_result: SandboxResult,
        crash: CrashLocation,
    ) -> VerdictOutput:
        crash_summary = (
            f"{crash.file_path}:{crash.line_number} in `{crash.function_name}`"
            if crash.line_number > 0
            else "location unknown"
        )
        user_msg = VERDICT_USER.format(
            investigation_json=investigation.model_dump_json(indent=2),
            exit_code=sandbox_result.exit_code,
            stderr_tail=sandbox_result.stderr[-1000:],
            crash_summary=crash_summary,
        )
        prompt = f"{VERDICT_SYSTEM}\n\n{user_msg}"
        loop = asyncio.get_running_loop()
        response = await loop.run_in_executor(
            None,
            lambda: self.client.generate(model=self.model, prompt=prompt, stream=False),
        )
        raw = self._clean_json(response["response"])
        data = json.loads(raw)

        return VerdictOutput(
            reproduced=data.get("reproduced", sandbox_result.exit_code != 0),
            severity=data.get("severity", "medium"),
            confidence=float(data.get("confidence", 0.85)),
            reasoning=data.get("reasoning", ""),
            suggested_labels=data.get("suggested_labels", ["bug"]),
        )

    def _clean_json(self, text: str) -> str:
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
        text = re.sub(r'\\(?!["\\\//bfnrtu])', r'\\\\', text)
        return text
