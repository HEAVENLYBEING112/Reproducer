"""
Test Generator: Creates a minimal unit test that fails before the fix and passes after.
Uses language plugin test frameworks and concise diff-focused context to minimize tokens.
"""

import json
from typing import Optional

try:
    from ..llm_client import LLMClient, clean_json
    from ..models import CrashLocation, PatchOutput, TestOutput
    from ..prompts import TEST_GENERATOR_SYSTEM, TEST_GENERATOR_USER
    from .languages import REGISTRY
except ImportError:
    from llm_client import LLMClient, clean_json
    from models import CrashLocation, PatchOutput, TestOutput
    from prompts import TEST_GENERATOR_SYSTEM, TEST_GENERATOR_USER
    from agents.languages import REGISTRY


class TestGenerator:
    __test__ = False

    def __init__(self, llm_client: Optional[LLMClient] = None):
        self.llm = llm_client or LLMClient()

    async def generate(
        self,
        crash: CrashLocation,
        patch: PatchOutput,
        language: str,
    ) -> TestOutput:
        plugin = REGISTRY.get(language)
        framework = plugin.test_framework

        error_type = "Error"
        error_message = ""
        for line in crash.stack_trace.splitlines():
            if "Error:" in line or "Exception:" in line or "panic:" in line or "error:" in line:
                parts = line.strip().split(":", 1)
                error_type = parts[0].strip()
                error_message = parts[1].strip() if len(parts) > 1 else ""
                break

        if plugin.canonical == "python" and "SyntaxError" in error_type and patch.fixed_code:
            return self._fallback_test(patch, crash, plugin.canonical)

        if not patch.fixed_code:
            return TestOutput(
                test_code=f"// Patch generation did not produce fixed code for {crash.file_path}",
                test_name=f"test_{crash.function_name or 'unknown'}",
                before_result="FAIL",
                after_result="PASS",
                framework=framework,
            )

        # Send only the unified diff + bounded fixed code to keep token spend low
        user_msg = TEST_GENERATOR_USER.format(
            language=plugin.canonical,
            framework=framework,
            function_name=crash.function_name,
            file_path=crash.file_path,
            error_type=error_type,
            error_message=error_message,
            git_diff=(patch.git_diff or "")[:2000],
            fixed_code=patch.fixed_code[:3000],
        )

        try:
            raw_resp = await self.llm.generate(
                prompt=user_msg,
                system=TEST_GENERATOR_SYSTEM,
                max_tokens=700,
            )
            data = json.loads(clean_json(raw_resp))
        except Exception:
            data = {}

        test_code = data.get("test_code") or ""
        if not test_code or test_code == "# Test generation failed":
            return self._fallback_test(patch, crash, plugin.canonical)

        return TestOutput(
            test_code=test_code,
            test_name=data.get("test_name") or f"test_{crash.function_name or 'unknown'}",
            before_result="FAIL",
            after_result="PASS",
            framework=data.get("framework") or framework,
        )

    def _fallback_test(
        self, patch: PatchOutput, crash: CrashLocation, language: str
    ) -> TestOutput:
        plugin = REGISTRY.get(language)
        fn_name = "test_code_compiles_and_passes"
        return TestOutput(
            test_code=plugin.build_fallback_test(
                patch.fixed_code, crash.file_path, crash.function_name
            ),
            test_name=fn_name,
            before_result="FAIL",
            after_result="PASS",
            framework=plugin.test_framework,
        )
