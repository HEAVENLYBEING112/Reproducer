"""
Crash Analyzer: Parses stdout/stderr to extract fault location.
"""

import asyncio
import json
import re

import ollama

try:
    from ..models import CrashLocation
    from ..prompts import CRASH_ANALYZER_SYSTEM, CRASH_ANALYZER_USER
except ImportError:
    from models import CrashLocation
    from prompts import CRASH_ANALYZER_SYSTEM, CRASH_ANALYZER_USER


class CrashAnalyzer:
    def __init__(self):
        self.client = ollama.Client(host="http://localhost:11434")
        self.model = "mistral"

    async def analyze(self, stdout: str, stderr: str, language: str) -> CrashLocation:
        user_msg = CRASH_ANALYZER_USER.format(
            language=language,
            stdout=stdout[-3000:] if stdout else "(empty)",
            stderr=stderr[-3000:] if stderr else "(empty)",
        )
        prompt = f"{CRASH_ANALYZER_SYSTEM}\n\n{user_msg}"
        loop = asyncio.get_running_loop()
        try:
            response = await loop.run_in_executor(
                None,
                lambda: self.client.generate(model=self.model, prompt=prompt, stream=False),
            )
            raw = self._clean_json(response["response"])
            data = json.loads(raw)
            # Reject placeholder values the LLM copies from the prompt example
            file_path = data.get("file_path") or "unknown"
            if file_path in ("relative/path/to/file.py", "path/to/file.py", "file.py"):
                file_path = "<string>"
            function_name = data.get("function_name") or "<module>"
            if function_name in ("the_failing_function", "unknown_function", "function_name"):
                function_name = "<module>"
            # Strip hallucinated bracket wrappers e.g. [def foo():]
            snippet = data.get("failing_snippet") or ""
            snippet = re.sub(r"^\[(.*)\]$", r"\1", snippet.strip())
            return CrashLocation(
                file_path=file_path,
                line_number=data.get("line_number") or -1,
                function_name=function_name,
                stack_trace=data.get("stack_trace") or stderr,
                failing_snippet=snippet,
            )
        except Exception:
            # Best-effort: parse SyntaxError directly from stderr without LLM
            return self._parse_stderr_fallback(stderr)

    def _parse_stderr_fallback(self, stderr: str) -> CrashLocation:
        """Extract crash location from stderr without LLM for common Python errors."""
        file_path = "<string>"
        line_number = -1
        function_name = "<module>"
        error_sig = stderr.strip().splitlines()[-1] if stderr.strip() else ""

        # File "repro.py", line 8
        file_match = re.search(r'File "([^"]+)", line (\d+)', stderr)
        if file_match:
            file_path = file_match.group(1)
            line_number = int(file_match.group(2))

        # in function_name
        fn_match = re.search(r", in (\S+)", stderr)
        if fn_match:
            function_name = fn_match.group(1)

        return CrashLocation(
            file_path=file_path,
            line_number=line_number,
            function_name=function_name,
            stack_trace=stderr,
            failing_snippet="",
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
