"""
Patch Architect: Generates minimal fixes + unified git diffs.
Optimizations:
  - Patches only the matched crash file instead of every fetched repo file.
  - Short-circuits deterministic Python SyntaxErrors without calling an LLM.
  - Uses compact line-window SEARCH/REPLACE edits for larger files to cut token spend.
"""

import ast
import difflib
import json
import re
from typing import Optional

try:
    from ..llm_client import LLMClient, clean_json, extract_code_block
    from ..models import CrashLocation, InvestigatorOutput, PatchOutput
    from ..prompts import (
        PATCH_SEARCH_REPLACE_SYSTEM,
        PATCH_SEARCH_REPLACE_USER,
        PATCH_SYSTEM,
        PATCH_USER,
    )
    from .languages import REGISTRY
except ImportError:
    from llm_client import LLMClient, clean_json, extract_code_block
    from models import CrashLocation, InvestigatorOutput, PatchOutput
    from prompts import (
        PATCH_SEARCH_REPLACE_SYSTEM,
        PATCH_SEARCH_REPLACE_USER,
        PATCH_SYSTEM,
        PATCH_USER,
    )
    from agents.languages import REGISTRY

WINDOW_RADIUS = 50
WINDOW_THRESHOLD_LINES = 120


class PatchArchitect:

    def __init__(self, llm_client: Optional[LLMClient] = None):
        self.llm = llm_client or LLMClient()

    async def generate(
        self,
        crash: CrashLocation,
        investigation: InvestigatorOutput,
    ) -> PatchOutput:
        repo_files: dict[str, str] = getattr(investigation, "_repo_files", {})

        error_type = (
            investigation.error_signatures[0].split(":")[0].strip()
            if investigation.error_signatures
            else "Error"
        )
        error_message = (
            ":".join(investigation.error_signatures[0].split(":")[1:]).strip()
            if investigation.error_signatures
            else ""
        )

        if repo_files:
            target_key = self._match_crash_file(crash.file_path, repo_files)
            raw_code = repo_files[target_key]
            code = self._strip_file_header(raw_code)
            result = await self._patch_single(
                file_path=target_key,
                code=code,
                crash=crash,
                investigation=investigation,
                error_type=error_type,
                error_message=error_message,
            )
            if result.fixed_code:
                result._per_file_patches = {target_key: result.fixed_code}  # type: ignore[attr-defined]
            return result

        raw_code = "\n".join(investigation.reproduction_steps)
        code_to_fix = self._strip_file_header(raw_code)
        return await self._patch_single(
            file_path=crash.file_path,
            code=code_to_fix,
            crash=crash,
            investigation=investigation,
            error_type=error_type,
            error_message=error_message,
        )

    def _strip_file_header(self, raw_code: str) -> str:
        clean_lines = [l for l in raw_code.splitlines() if not l.startswith("# FILE:")]
        return "\n".join(clean_lines).strip()

    async def _patch_single(
        self,
        file_path: str,
        code: str,
        crash: CrashLocation,
        investigation: InvestigatorOutput,
        error_type: str,
        error_message: str,
    ) -> PatchOutput:
        lang = REGISTRY.normalize(investigation.language)
        working_code = code

        # Deterministic Python SyntaxError fix — skip LLM if AST now parses cleanly
        if lang == "python" and ("SyntaxError" in error_type or "SyntaxError" in crash.stack_trace):
            syntax_result = self._fix_syntax_error(code, crash, error_message)
            if syntax_result.fixed_code and syntax_result.fixed_code != code:
                try:
                    ast.parse(syntax_result.fixed_code)
                    syntax_result.files_modified = [file_path]
                    return syntax_result
                except SyntaxError:
                    working_code = syntax_result.fixed_code

        failing_snippet = re.sub(r"^\[(.*)\]$", r"\1", (crash.failing_snippet or "").strip())
        if not failing_snippet or failing_snippet == "unknown":
            failing_snippet = self._extract_window(working_code, crash.line_number)[0]

        lines = working_code.splitlines()
        if len(lines) > WINDOW_THRESHOLD_LINES and crash.line_number > 0:
            result = await self._llm_search_replace_patch(
                file_path=file_path,
                code=working_code,
                crash=crash,
                language=lang,
                error_type=error_type,
                error_message=error_message,
            )
            if result.fixed_code:
                result.files_modified = [file_path]
                return result

        result = await self._llm_full_patch(
            file_path=file_path,
            code=working_code,
            failing_snippet=failing_snippet,
            crash=crash,
            language=lang,
            error_type=error_type,
            error_message=error_message,
        )

        if not result.fixed_code and working_code != code:
            result.fixed_code = working_code
            result.git_diff = self._make_diff(code, working_code, file_path)
            result.original_code = code

        result.files_modified = [file_path]
        return result

    def _extract_window(self, code: str, line_number: int) -> tuple[str, int, int]:
        lines = code.splitlines()
        if not lines:
            return "", 1, 1
        if line_number <= 0:
            end = min(len(lines), WINDOW_RADIUS * 2)
            return "\n".join(lines[:end]), 1, end
        start = max(1, line_number - WINDOW_RADIUS)
        end = min(len(lines), line_number + WINDOW_RADIUS)
        return "\n".join(lines[start - 1 : end]), start, end

    def _match_crash_file(self, crash_path: str, repo_files: dict[str, str]) -> str:
        """Return the repo_files key that best matches the crash file path."""
        if crash_path in repo_files:
            return crash_path
        crash_norm = crash_path.replace("\\", "/")
        crash_name = crash_norm.split("/")[-1]
        for key in repo_files:
            if key.replace("\\", "/").split("/")[-1] == crash_name:
                return key
        for key in repo_files:
            if key.endswith(crash_name):
                return key
        return next(iter(repo_files))

    # ── Deterministic Python SyntaxError fixers ───────────────────────────────

    def _fix_syntax_error(
        self, code: str, crash: CrashLocation, error_message: str
    ) -> PatchOutput:
        original = code
        fixed = code
        explanation = ""

        try:
            ast.parse(code)
            return PatchOutput(
                original_code=original,
                fixed_code=original,
                git_diff="",
                explanation="No syntax error detected in the provided code.",
                files_modified=[crash.file_path],
            )
        except SyntaxError as e:
            line_no = e.lineno or 0
            lines = code.splitlines()
            msg = (e.msg or "").lower()

            if "was never closed" in msg and "(" in (e.msg or ""):
                fixed, explanation = self._fix_unclosed_paren(lines, line_no)
            elif "was never closed" in msg and "]" in (e.msg or ""):
                fixed, explanation = self._fix_unclosed_bracket(lines, line_no, e.msg)
            elif "was never closed" in msg and "{" in (e.msg or ""):
                fixed, explanation = self._fix_unclosed_bracket(lines, line_no, e.msg)
            elif "eol while scanning" in msg or "unterminated string" in msg:
                fixed, explanation = self._fix_unterminated_string(lines, line_no)
            elif "invalid syntax" in msg:
                fixed, explanation = self._fix_invalid_syntax(lines, line_no)
            else:
                explanation = f"SyntaxError on line {line_no}: {e.msg}."

        if fixed == original:
            return PatchOutput(
                original_code=original,
                fixed_code=fixed,
                git_diff="",
                explanation=explanation or f"SyntaxError: {error_message}",
                files_modified=[crash.file_path],
            )

        return PatchOutput(
            original_code=original,
            fixed_code=fixed,
            git_diff=self._make_diff(original, fixed, crash.file_path),
            explanation=explanation,
            files_modified=[crash.file_path],
        )

    def _fix_unclosed_paren(self, lines: list[str], error_line: int) -> tuple[str, str]:
        fixed_lines = lines[:]
        for i in range(min(error_line - 1, len(lines) - 1), -1, -1):
            line = lines[i]
            missing = line.count("(") - line.count(")")
            if missing > 0:
                fixed_lines[i] = line.rstrip() + (")" * missing)
                return "\n".join(fixed_lines), f"Added {missing} missing ')' on line {i + 1}."
        idx = max(0, error_line - 1)
        fixed_lines[idx] = lines[idx].rstrip() + ")"
        return "\n".join(fixed_lines), f"Added missing ')' on line {error_line}."

    def _fix_unclosed_bracket(self, lines: list[str], error_line: int, msg: str) -> tuple[str, str]:
        char = "]" if "]" in (msg or "") else "}"
        fixed_lines = lines[:]
        idx = max(0, error_line - 1)
        fixed_lines[idx] = lines[idx].rstrip() + char
        return "\n".join(fixed_lines), f"Added missing '{char}' on line {error_line}."

    def _fix_invalid_syntax(self, lines: list[str], error_line: int) -> tuple[str, str]:
        fixed_lines = lines[:]
        idx = max(0, error_line - 1)
        line = lines[idx].rstrip()
        keywords = ("if ", "elif ", "else", "for ", "while ", "def ", "class ", "try", "except", "finally", "with ")
        if any(line.lstrip().startswith(kw) for kw in keywords) and not line.endswith(":"):
            fixed_lines[idx] = line + ":"
            return "\n".join(fixed_lines), f"Added missing ':' at end of line {error_line}."
        return "\n".join(fixed_lines), f"Invalid syntax on line {error_line}."

    def _fix_unterminated_string(self, lines: list[str], error_line: int) -> tuple[str, str]:
        fixed_lines = lines[:]
        idx = max(0, error_line - 1)
        line = lines[idx]
        for q in ('"', "'"):
            if line.count(q) % 2 != 0:
                fixed_lines[idx] = line.rstrip() + q
                return "\n".join(fixed_lines), f"Added missing closing {q} on line {error_line}."
        return "\n".join(fixed_lines), f"Unterminated string on line {error_line}."

    def _make_diff(self, original: str, fixed: str, file_path: str) -> str:
        diff = difflib.unified_diff(
            original.splitlines(),
            fixed.splitlines(),
            fromfile=f"a/{file_path}",
            tofile=f"b/{file_path}",
            lineterm="",
        )
        return "\n".join(diff)

    def _apply_search_replace(self, original: str, edits: list[dict]) -> Optional[str]:
        updated = original
        applied = 0
        for edit in edits:
            search = edit.get("search", "")
            replace = edit.get("replace", "")
            if search and search in updated:
                updated = updated.replace(search, replace, 1)
                applied += 1
        return updated if applied > 0 and updated != original else None

    # ── LLM patches ───────────────────────────────────────────────────────────

    async def _llm_search_replace_patch(
        self,
        file_path: str,
        code: str,
        crash: CrashLocation,
        language: str,
        error_type: str,
        error_message: str,
    ) -> PatchOutput:
        window, start, end = self._extract_window(code, crash.line_number)
        user_msg = PATCH_SEARCH_REPLACE_USER.format(
            language=language,
            file_path=file_path,
            line_number=crash.line_number,
            function_name=crash.function_name,
            error_type=error_type,
            error_message=error_message,
            stack_trace=crash.stack_trace[-800:],
            window_start=start,
            window_end=end,
            code_window=window,
        )
        try:
            raw_resp = await self.llm.generate(
                prompt=user_msg,
                system=PATCH_SEARCH_REPLACE_SYSTEM,
                max_tokens=700,
            )
            data = json.loads(clean_json(raw_resp))
            edits = data.get("edits") or []
            fixed_code = self._apply_search_replace(code, edits)
            if fixed_code:
                return PatchOutput(
                    original_code=code,
                    fixed_code=fixed_code,
                    git_diff=self._make_diff(code, fixed_code, file_path),
                    explanation=data.get("explanation") or "Applied minimal search/replace fix.",
                    files_modified=[file_path],
                )
        except Exception:
            pass
        return PatchOutput(original_code=code, files_modified=[file_path])

    async def _llm_full_patch(
        self,
        file_path: str,
        code: str,
        failing_snippet: str,
        crash: CrashLocation,
        language: str,
        error_type: str,
        error_message: str,
    ) -> PatchOutput:
        user_msg = PATCH_USER.format(
            language=language,
            file_path=file_path,
            line_number=crash.line_number,
            function_name=crash.function_name,
            failing_snippet=failing_snippet,
            error_type=error_type,
            error_message=error_message,
            stack_trace=crash.stack_trace[-800:],
        )
        prompt = f"{user_msg}\n\nFILE CONTENT ({file_path}):\n```\n{code[:6000]}\n```"

        raw_response = ""
        data = None
        for _ in range(2):
            raw_response = await self.llm.generate(
                prompt=prompt,
                system=PATCH_SYSTEM,
                max_tokens=1400,
            )
            try:
                data = json.loads(clean_json(raw_response))
                break
            except json.JSONDecodeError:
                continue

        if not data:
            fixed = extract_code_block(raw_response, language)
            return PatchOutput(
                original_code=code,
                fixed_code=fixed,
                git_diff=self._make_diff(code, fixed, file_path) if fixed else "",
                explanation=(
                    "Extracted code block from non-JSON LLM output."
                    if fixed
                    else f"Patch generation failed. Raw: {raw_response[:200]}"
                ),
                files_modified=[file_path],
            )

        fixed_code = data.get("fixed_code") or ""
        git_diff = data.get("git_diff") or (
            self._make_diff(code, fixed_code, file_path) if fixed_code else ""
        )
        return PatchOutput(
            original_code=code,
            fixed_code=fixed_code,
            git_diff=git_diff,
            explanation=data.get("explanation") or "",
            files_modified=data.get("files_modified") or [file_path],
        )
