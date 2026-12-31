"""
Crash Analyzer: Parses stdout/stderr to extract fault location.
Uses fast deterministic multi-language parsers first, calling the LLM only if unresolved.
"""

import json
import re
from typing import Optional

try:
    from ..llm_client import LLMClient, clean_json
    from ..models import CrashLocation
    from ..prompts import CRASH_ANALYZER_SYSTEM, CRASH_ANALYZER_USER
    from .languages import REGISTRY
except ImportError:
    from llm_client import LLMClient, clean_json
    from models import CrashLocation
    from prompts import CRASH_ANALYZER_SYSTEM, CRASH_ANALYZER_USER
    from agents.languages import REGISTRY


class CrashAnalyzer:

    def __init__(self, llm_client: Optional[LLMClient] = None):
        self.llm = llm_client or LLMClient()

    async def analyze(self, stdout: str, stderr: str, language: str) -> CrashLocation:
        plugin = REGISTRY.get(language)
        combined_trace = stderr.strip() or stdout.strip()

        # Deterministic fast-path across all supported languages (0 LLM tokens)
        parsed = plugin.parse_crash(stdout, stderr)
        if parsed and parsed.is_resolved:
            snippet = parsed.failing_snippet or self._extract_snippet_from_trace(combined_trace)
            return CrashLocation(
                file_path=parsed.file_path,
                line_number=parsed.line_number,
                function_name=parsed.function_name,
                stack_trace=combined_trace,
                failing_snippet=snippet,
            )

        if not combined_trace:
            return CrashLocation(stack_trace="")

        # Fallback to LLM only when deterministic trace parsing finds nothing
        user_msg = CRASH_ANALYZER_USER.format(
            language=plugin.canonical,
            stdout=stdout[-1500:] if stdout else "(empty)",
            stderr=stderr[-2000:] if stderr else "(empty)",
        )
        try:
            raw_resp = await self.llm.generate(
                prompt=user_msg,
                system=CRASH_ANALYZER_SYSTEM,
                max_tokens=450,
            )
            data = json.loads(clean_json(raw_resp))
            file_path = data.get("file_path") or "unknown"
            if file_path in ("relative/path/to/file.py", "path/to/file.py", "file.py"):
                file_path = "<string>"
            function_name = data.get("function_name") or "<module>"
            if function_name in ("the_failing_function", "unknown_function", "function_name"):
                function_name = "<module>"
            snippet = re.sub(r"^\[(.*)\]$", r"\1", (data.get("failing_snippet") or "").strip())
            return CrashLocation(
                file_path=file_path,
                line_number=int(data.get("line_number") or -1),
                function_name=function_name,
                stack_trace=combined_trace,
                failing_snippet=snippet,
            )
        except Exception:
            return self._parse_stderr_fallback(stderr or stdout)

    def _extract_snippet_from_trace(self, trace: str) -> str:
        """Pull highlighted source line from compiler/traceback output if present."""
        for line in trace.splitlines():
            if re.match(r"^\s*\d+\s*\|\s*.+", line):
                return line.strip()
        return ""

    def _parse_stderr_fallback(self, stderr: str) -> CrashLocation:
        """Generic line/file regex fallback when no language parser matched."""
        file_match = re.search(r'File "([^"]+)", line (\d+)', stderr)
        if file_match:
            fn_match = re.search(r", in (\S+)", stderr)
            return CrashLocation(
                file_path=file_match.group(1),
                line_number=int(file_match.group(2)),
                function_name=fn_match.group(1) if fn_match else "<module>",
                stack_trace=stderr,
                failing_snippet="",
            )
        generic = re.search(r"([^\s:]+\.[a-zA-Z0-9]+):(\d+)", stderr)
        if generic:
            return CrashLocation(
                file_path=generic.group(1),
                line_number=int(generic.group(2)),
                function_name="<unknown>",
                stack_trace=stderr,
                failing_snippet="",
            )
        return CrashLocation(
            file_path="unknown",
            line_number=-1,
            function_name="<module>",
            stack_trace=stderr,
            failing_snippet="",
        )
