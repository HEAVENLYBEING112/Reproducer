"""
Verdict Guard: Evaluates whether the bug was reproduced and assigns severity.
Uses fast deterministic evaluation for clear sandbox crashes, calling the LLM only when ambiguous.
"""

import json
import re
from typing import Optional

try:
    from ..llm_client import LLMClient, clean_json
    from ..models import CrashLocation, InvestigatorOutput, SandboxResult, VerdictOutput
    from ..prompts import VERDICT_SYSTEM, VERDICT_USER
except ImportError:
    from llm_client import LLMClient, clean_json
    from models import CrashLocation, InvestigatorOutput, SandboxResult, VerdictOutput
    from prompts import VERDICT_SYSTEM, VERDICT_USER


_CRITICAL_PATTERNS = re.compile(
    r"(Segmentation fault|AddressSanitizer|SIGSEGV|SIGABRT|stack overflow|buffer overflow|heap-use-after-free|OutOfMemoryError|SecurityError)",
    re.IGNORECASE,
)
_HIGH_PATTERNS = re.compile(
    r"(SyntaxError|NameError|TypeError|AttributeError|ZeroDivisionError|NullPointerException|IndexOutOfBoundsException|"
    r"ReferenceError|CompilationError|Fatal error|panic:|thread '.*' panicked|Unhandled exception|error\[E\d+\])",
    re.IGNORECASE,
)


class VerdictGuard:

    def __init__(self, llm_client: Optional[LLMClient] = None):
        self.llm = llm_client or LLMClient()

    async def evaluate(
        self,
        investigation: InvestigatorOutput,
        sandbox_result: SandboxResult,
        crash: CrashLocation,
    ) -> VerdictOutput:
        deterministic = self._evaluate_deterministic(investigation, sandbox_result, crash)
        if deterministic is not None:
            return deterministic

        crash_summary = (
            f"{crash.file_path}:{crash.line_number} in `{crash.function_name}`"
            if crash.line_number > 0
            else "location unknown"
        )
        user_msg = VERDICT_USER.format(
            expected_behavior=investigation.expected_behavior,
            error_signatures=", ".join(investigation.error_signatures) or "none",
            exit_code=sandbox_result.exit_code,
            stderr_tail=(sandbox_result.stderr or sandbox_result.stdout)[-800:],
            crash_summary=crash_summary,
        )
        try:
            raw_resp = await self.llm.generate(
                prompt=user_msg,
                system=VERDICT_SYSTEM,
                max_tokens=300,
            )
            data = json.loads(clean_json(raw_resp))
            return VerdictOutput(
                reproduced=bool(data.get("reproduced", sandbox_result.exit_code != 0)),
                severity=data.get("severity", "medium"),
                confidence=float(data.get("confidence", 0.75)),
                reasoning=data.get("reasoning", ""),
                suggested_labels=data.get("suggested_labels", ["bug"]),
            )
        except Exception:
            return VerdictOutput(
                reproduced=sandbox_result.exit_code != 0,
                severity="medium" if sandbox_result.exit_code != 0 else "low",
                confidence=0.6 if sandbox_result.exit_code != 0 else 0.4,
                reasoning="Evaluated from sandbox exit status.",
                suggested_labels=["bug"],
            )

    def _evaluate_deterministic(
        self,
        investigation: InvestigatorOutput,
        sandbox_result: SandboxResult,
        crash: CrashLocation,
    ) -> Optional[VerdictOutput]:
        """Resolve unambiguous reproduced crashes or clean exits with 0 LLM tokens."""
        combined = f"{sandbox_result.stderr}\n{sandbox_result.stdout}".strip()
        lang_label = investigation.language

        if sandbox_result.exit_code == 0 and not _HIGH_PATTERNS.search(combined):
            return VerdictOutput(
                reproduced=False,
                severity="low",
                confidence=0.8,
                reasoning="Sandbox exited with status 0 and no runtime/compiler error output.",
                suggested_labels=["needs-repro", lang_label],
            )

        if sandbox_result.exit_code != 0 and (crash.file_path != "unknown" or _HIGH_PATTERNS.search(combined) or _CRITICAL_PATTERNS.search(combined)):
            if _CRITICAL_PATTERNS.search(combined):
                severity = "critical"
                conf = 0.95
            elif _HIGH_PATTERNS.search(combined):
                severity = "high"
                conf = 0.92 if crash.line_number > 0 else 0.85
            else:
                severity = "medium"
                conf = 0.80

            sig_match = any(
                sig.split(":")[0].lower() in combined.lower()
                for sig in investigation.error_signatures
                if sig
            )
            if sig_match:
                conf = min(0.98, conf + 0.04)

            loc = f"{crash.file_path}:{crash.line_number}" if crash.line_number > 0 else crash.file_path
            return VerdictOutput(
                reproduced=True,
                severity=severity,
                confidence=conf,
                reasoning=f"Reproduced non-zero exit ({sandbox_result.exit_code}) in {lang_label} at {loc}.",
                suggested_labels=["bug", "reproduced", lang_label],
            )

        return None
