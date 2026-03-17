"""
Patch Architect: Generates a minimal correct fix + git diff for the reproduced bug.
"""

import ast
import asyncio
import html
import json
import re

import ollama

try:
    from ..models import PatchOutput, CrashLocation, InvestigatorOutput
    from ..prompts import PATCH_SYSTEM, PATCH_USER
except ImportError:
    from models import PatchOutput, CrashLocation, InvestigatorOutput
    from prompts import PATCH_SYSTEM, PATCH_USER


class PatchArchitect:
    def __init__(self):
        self.client = ollama.Client(host="http://localhost:11434")
        self.model = "mistral"

    async def generate(
        self,
        crash: CrashLocation,
        investigation: InvestigatorOutput,
    ) -> PatchOutput:
        repo_files: dict = getattr(investigation, "_repo_files", {})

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
            # Patch every fetched file and merge results
            return await self._patch_all_files(
                repo_files, crash, investigation, error_type, error_message
            )
        else:
            # No repo files — use reproduction steps
            raw_code = "\n".join(investigation.reproduction_steps)
            clean_lines = [l for l in raw_code.splitlines() if not l.startswith("# FILE:")]
            code_to_fix = "\n".join(clean_lines).strip()
            return await self._patch_single(
                file_path=crash.file_path,
                code=code_to_fix,
                crash=crash,
                investigation=investigation,
                error_type=error_type,
                error_message=error_message,
            )

    async def _patch_all_files(
        self,
        repo_files: dict,
        crash: CrashLocation,
        investigation: InvestigatorOutput,
        error_type: str,
        error_message: str,
    ) -> PatchOutput:
        """
        Patch EVERY fetched repo file independently and collect all results.
        Stores per-file fixed content in _per_file_patches for the orchestrator
        to use when pushing — avoids lossy merge/split round-trip.
        """
        all_original: list[str] = []
        all_fixed: list[str] = []
        all_diffs: list[str] = []
        all_files: list[str] = []
        per_file_patches: dict[str, str] = {}   # path -> fixed content
        explanation = ""

        for file_path, raw_code in repo_files.items():
            clean_lines = [l for l in raw_code.splitlines() if not l.startswith("# FILE:")]
            code = "\n".join(clean_lines).strip()

            result = await self._patch_single(
                file_path=file_path,
                code=code,
                crash=crash,
                investigation=investigation,
                error_type=error_type,
                error_message=error_message,
            )

            # Always record the file — even if unchanged, it must be pushed
            fixed = result.fixed_code if result.fixed_code else code
            per_file_patches[file_path] = fixed
            all_files.append(file_path)
            all_original.append(f"# --- {file_path} ---\n{result.original_code or code}")
            all_fixed.append(f"# --- {file_path} ---\n{fixed}")
            if result.git_diff:
                all_diffs.append(result.git_diff)
            if not explanation and result.explanation:
                explanation = result.explanation

        output = PatchOutput(
            original_code="\n\n".join(all_original),
            fixed_code="\n\n".join(all_fixed),
            git_diff="\n\n".join(all_diffs),
            explanation=explanation or "Patches applied to all fetched files.",
            files_modified=all_files,
        )
        # Attach per-file map directly so orchestrator doesn't need to re-split
        output._per_file_patches = per_file_patches  # type: ignore[attr-defined]
        return output

    async def _patch_single(
        self,
        file_path: str,
        code: str,
        crash: CrashLocation,
        investigation: InvestigatorOutput,
        error_type: str,
        error_message: str,
    ) -> PatchOutput:
        """Patch a single file — fix SyntaxError first, then run full LLM analysis."""
        working_code = code

        # Step 1: Fix any SyntaxError deterministically first so LLM can parse the file
        if "SyntaxError" in error_type or "SyntaxError" in crash.stack_trace:
            syntax_result = self._fix_syntax_error(code, crash, error_message)
            working_code = syntax_result.fixed_code if syntax_result.fixed_code else code

        # Step 2: Always run LLM for full bug analysis (logic, runtime, edge cases)
        failing_snippet = re.sub(r"^\[(.*)]\$", r"\1", (crash.failing_snippet or "").strip())
        if not failing_snippet or failing_snippet in ("unknown", ""):
            failing_snippet = working_code

        result = await self._llm_patch(
            file_path=file_path,
            code=working_code,
            failing_snippet=failing_snippet,
            crash=crash,
            investigation=investigation,
            error_type=error_type,
            error_message=error_message,
        )

        # If LLM returned nothing useful, fall back to the syntax-only fix
        if not result.fixed_code and working_code != code:
            result.fixed_code = working_code
            result.git_diff = self._make_diff(code, working_code, file_path)
            result.original_code = code

        result.files_modified = [file_path]
        return result

    def _match_crash_file(self, crash_path: str, repo_files: dict) -> str:
        """Return the repo_files key that best matches the crash file path."""
        if crash_path in repo_files:
            return crash_path
        crash_name = crash_path.replace("\\", "/").split("/")[-1]
        for key in repo_files:
            if key.replace("\\", "/").split("/")[-1] == crash_name:
                return key
        for key in repo_files:
            if key.endswith(crash_name):
                return key
        return next(iter(repo_files))

    # ── Deterministic SyntaxError fixers ─────────────────────────────────────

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
                explanation = f"SyntaxError on line {line_no}: {e.msg}. Manual fix required."

        if fixed == original:
            return PatchOutput(
                original_code=original,
                fixed_code=fixed,
                git_diff="",
                explanation=explanation or f"SyntaxError: {error_message}",
                files_modified=[crash.file_path],
            )

        diff = self._make_diff(original, fixed, crash.file_path)
        return PatchOutput(
            original_code=original,
            fixed_code=fixed,
            git_diff=diff,
            explanation=explanation,
            files_modified=[crash.file_path],
        )

    def _fix_unclosed_paren(self, lines: list[str], error_line: int) -> tuple[str, str]:
        fixed_lines = lines[:]
        for i in range(min(error_line - 1, len(lines) - 1), -1, -1):
            line = lines[i]
            opens = line.count("(")
            closes = line.count(")")
            if opens > closes:
                missing = opens - closes
                fixed_lines[i] = line.rstrip() + (")" * missing)
                explanation = (
                    f"Line {i + 1} had {missing} unclosed parenthesis. "
                    f"Added the missing closing parenthes{'is' if missing == 1 else 'es'}."
                )
                return "\n".join(fixed_lines), explanation
        idx = max(0, error_line - 1)
        fixed_lines[idx] = lines[idx].rstrip() + ")"
        return "\n".join(fixed_lines), f"Added missing ')' to line {error_line}."

    def _fix_unclosed_bracket(self, lines: list[str], error_line: int, msg: str) -> tuple[str, str]:
        char = "]" if "]" in (msg or "") else "}"
        fixed_lines = lines[:]
        idx = max(0, error_line - 1)
        fixed_lines[idx] = lines[idx].rstrip() + char
        return "\n".join(fixed_lines), f"Added missing '{char}' to line {error_line}."

    def _fix_invalid_syntax(self, lines: list[str], error_line: int) -> tuple[str, str]:
        fixed_lines = lines[:]
        idx = max(0, error_line - 1)
        line = lines[idx].rstrip()
        keywords = ("if ", "elif ", "else", "for ", "while ", "def ", "class ", "try", "except", "finally", "with ")
        if any(line.lstrip().startswith(kw) for kw in keywords) and not line.endswith(":"):
            fixed_lines[idx] = line + ":"
            return "\n".join(fixed_lines), f"Added missing ':' at end of line {error_line}."
        return "\n".join(fixed_lines), f"Invalid syntax on line {error_line}. Manual fix may be required."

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
        orig_lines = original.splitlines()
        fixed_lines = fixed.splitlines()
        diff_lines = [f"--- a/{file_path}", f"+++ b/{file_path}"]
        for i, (o, f) in enumerate(zip(orig_lines, fixed_lines)):
            if o != f:
                diff_lines.append(f"@@ -{i+1},1 +{i+1},1 @@")
                diff_lines.append(f"-{o}")
                diff_lines.append(f"+{f}")
        if len(fixed_lines) > len(orig_lines):
            for line in fixed_lines[len(orig_lines):]:
                diff_lines.append(f"+{line}")
        return "\n".join(diff_lines)

    # ── LLM patch ─────────────────────────────────────────────────────────────

    async def _llm_patch(
        self,
        file_path: str,
        code: str,
        failing_snippet: str,
        crash: CrashLocation,
        investigation: InvestigatorOutput,
        error_type: str,
        error_message: str,
    ) -> PatchOutput:
        # Pass code as a separate section OUTSIDE the JSON prompt to avoid
        # Mistral HTML-encoding quotes inside JSON string values
        user_msg = PATCH_USER.format(
            language=investigation.language,
            file_path=file_path,
            line_number=crash.line_number,
            function_name=crash.function_name,
            failing_snippet=failing_snippet,
            error_type=error_type,
            error_message=error_message,
            stack_trace=crash.stack_trace[-1000:],
        )
        # Append the full code AFTER the JSON instruction so it's context, not embedded
        prompt = (
            f"{PATCH_SYSTEM}\n\n"
            f"{user_msg}\n\n"
            f"FULL FILE CONTENT TO FIX:\n```\n{code}\n```"
        )

        loop = asyncio.get_running_loop()
        raw_response = ""
        data = None

        for _ in range(3):
            response = await loop.run_in_executor(
                None,
                lambda: self.client.generate(model=self.model, prompt=prompt, stream=False),
            )
            raw_response = response.get("response", "")
            raw = self._clean_json(raw_response)
            try:
                data = json.loads(raw)
                break
            except json.JSONDecodeError:
                continue

        if not data:
            # Last resort: try to extract fixed_code from the raw response directly
            fixed = self._extract_code_block(raw_response) or ""
            return PatchOutput(
                original_code=code,
                fixed_code=fixed,
                git_diff=self._make_diff(code, fixed, file_path) if fixed else "",
                explanation=f"LLM returned non-JSON — extracted code block as fix." if fixed else
                            f"Patch generation failed. Raw: {raw_response[:200]}",
                files_modified=[file_path],
            )

        fixed_code = data.get("fixed_code") or ""
        original_code = data.get("original_code") or code
        git_diff = data.get("git_diff") or (
            self._make_diff(original_code, fixed_code, file_path) if fixed_code else ""
        )

        return PatchOutput(
            original_code=original_code,
            fixed_code=fixed_code,
            git_diff=git_diff,
            explanation=data.get("explanation") or "",
            files_modified=data.get("files_modified") or [file_path],
        )

    def _clean_json(self, text: str) -> str:
        # Unescape HTML entities FIRST — Mistral sometimes returns &quot; for "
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
        # Fix unescaped backslashes that break json.loads
        text = re.sub(r'\\(?!["\\/bfnrtu])', r'\\\\', text)
        return text

    def _extract_code_block(self, text: str) -> str:
        """Pull the first fenced code block from a non-JSON LLM response."""
        text = html.unescape(text)
        m = re.search(r"```(?:python|py)?\s*([\s\S]*?)```", text)
        if m:
            return m.group(1).strip()
        return ""
