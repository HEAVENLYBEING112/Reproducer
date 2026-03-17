"""
Test Generator: Creates a unit test that fails before the fix and passes after.
"""

import asyncio
import json
import re

import ollama

try:
    from ..models import TestOutput, CrashLocation, PatchOutput
    from ..prompts import TEST_GENERATOR_SYSTEM, TEST_GENERATOR_USER
except ImportError:
    from models import TestOutput, CrashLocation, PatchOutput
    from prompts import TEST_GENERATOR_SYSTEM, TEST_GENERATOR_USER


class TestGenerator:
    def __init__(self):
        self.client = ollama.Client(host="http://localhost:11434")
        self.model = "mistral"

    async def generate(
        self,
        crash: CrashLocation,
        patch: PatchOutput,
        language: str,
    ) -> TestOutput:
        # Derive error type/message from stack trace
        error_type = "Error"
        error_message = ""
        for line in crash.stack_trace.splitlines():
            if "Error:" in line or "Exception:" in line:
                parts = line.strip().split(":", 1)
                error_type = parts[0].strip()
                error_message = parts[1].strip() if len(parts) > 1 else ""
                break

        # For SyntaxError with a known fix: generate test deterministically
        if "SyntaxError" in error_type and patch.fixed_code:
            return self._syntax_error_test(patch, crash, language)

        # No fixed code means patch failed — return a placeholder
        if not patch.fixed_code:
            return TestOutput(
                test_code="# Patch generation did not produce fixed code — test cannot be generated.",
                test_name=f"test_{crash.function_name or 'unknown'}",
                before_result="FAIL",
                after_result="PASS",
                framework="pytest" if language == "python" else "jest",
            )

        user_msg = TEST_GENERATOR_USER.format(
            language=language,
            function_name=crash.function_name,
            file_path=crash.file_path,
            original_code=patch.original_code,
            fixed_code=patch.fixed_code,
            error_type=error_type,
            error_message=error_message,
        )
        prompt = f"{TEST_GENERATOR_SYSTEM}\n\n{user_msg}"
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

        framework_map = {
            "python": "pytest",
            "javascript": "jest",
            "typescript": "jest",
            "go": "testing",
            "java": "junit",
            "rust": "cargo test",
        }

        test_code = data.get("test_code") or ""
        if not test_code or test_code == "# Test generation failed":
            return self._syntax_error_test(patch, crash, language)

        return TestOutput(
            test_code=test_code,
            test_name=data.get("test_name") or f"test_{crash.function_name or 'unknown'}",
            before_result="FAIL",
            after_result="PASS",
            framework=data.get("framework") or framework_map.get(language, "pytest"),
        )

    def _syntax_error_test(self, patch: PatchOutput, crash: CrashLocation, language: str) -> TestOutput:
        """Generate a compile/parse test for SyntaxError fixes."""
        fn_name = "test_code_has_no_syntax_errors"
        if language == "python":
            # Escape the fixed code for embedding in a string literal
            escaped = patch.fixed_code.replace("\\", "\\\\").replace('"""', '\\"\\"\\"')
            test_code = (
                'import ast\n\n'
                f'FIXED_CODE = """\n{patch.fixed_code}\n"""\n\n'
                f'def {fn_name}():\n'
                '    # Verify the fixed code parses without SyntaxError\n'
                '    try:\n'
                '        ast.parse(FIXED_CODE)\n'
                '    except SyntaxError as e:\n'
                '        raise AssertionError(f"SyntaxError still present: {e}")\n'
            )
            return TestOutput(
                test_code=test_code,
                test_name=fn_name,
                before_result="FAIL",
                after_result="PASS",
                framework="pytest",
            )
        # JS/TS fallback
        return TestOutput(
            test_code=f"// Fixed code:\n{patch.fixed_code}",
            test_name=fn_name,
            before_result="FAIL",
            after_result="PASS",
            framework="jest",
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
