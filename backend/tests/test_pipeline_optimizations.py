"""Tests for LLM call reduction, deterministic fast-paths, and multi-language GitHub matching."""

import asyncio
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from agents.analyzer import CrashAnalyzer
from agents.github_agent import extract_file_paths_from_text, find_relevant_files
from agents.investigator import SemanticInvestigator
from agents.patch import PatchArchitect
from agents.test_gen import TestGenerator
from agents.verdict import VerdictGuard
from llm_client import LLMClient
from models import CrashLocation, InvestigatorOutput, PatchOutput, SandboxResult


class FakeLLM(LLMClient):
    """Test double that records calls and returns scripted responses."""

    def __init__(self, responses=None):
        super().__init__(provider="ollama", model="fake")
        self._responses = list(responses or [])

    async def generate(self, prompt: str, system: str = "", max_tokens: int = 1200, temperature: float = 0.1) -> str:
        self.calls += 1
        self.prompt_chars += len(system) + len(prompt)
        resp = self._responses.pop(0) if self._responses else "{}"
        self.response_chars += len(resp)
        return resp


def test_investigator_direct_parse_zero_llm_calls_multilang():
    llm = FakeLLM()
    inv = SemanticInvestigator(llm_client=llm)

    cpp_code = "#include <iostream>\nint main() {\n    int* p = nullptr;\n    return *p;\n}"
    out_cpp = asyncio.run(inv.analyze(cpp_code))
    assert out_cpp.language == "cpp"
    assert llm.calls == 0

    rust_code = "fn main() {\n    let mut v = vec![1];\n    println!(\"{}\", v[5]);\n}"
    out_rust = asyncio.run(inv.analyze(rust_code))
    assert out_rust.language == "rust"
    assert llm.calls == 0

    go_code = "package main\nimport \"fmt\"\nfunc main() {\n    fmt.Println(1)\n}"
    out_go = asyncio.run(inv.analyze(go_code))
    assert out_go.language == "go"
    assert llm.calls == 0


def test_investigator_structured_issue_zero_llm_calls():
    llm = FakeLLM()
    inv = SemanticInvestigator(llm_client=llm)
    issue = (
        "**Title:** Panic on out-of-bounds slice\n"
        "```rust\nfn main() { let v = vec![1]; println!(\"{}\", v[3]); }\n```\n"
        "error[E0001]: index out of bounds\n"
    )
    out = asyncio.run(inv.analyze(issue))
    assert out.language == "rust"
    assert len(out.reproduction_steps) == 1
    assert llm.calls == 0


def test_analyzer_and_verdict_zero_llm_calls():
    llm = FakeLLM()
    analyzer = CrashAnalyzer(llm_client=llm)
    verdict_guard = VerdictGuard(llm_client=llm)

    stderr = (
        "panic: runtime error: index out of range [3] with length 1\n\n"
        "goroutine 1 [running]:\n"
        "main.lookup(...)\n"
        "\tcmd/server/main.go:27 +0x18\n"
    )
    crash = asyncio.run(analyzer.analyze("", stderr, "go"))
    assert crash.file_path == "cmd/server/main.go"
    assert crash.line_number == 27
    assert crash.function_name == "lookup"

    sb = SandboxResult(reproduced=True, stdout="", stderr=stderr, exit_code=2, execution_time_ms=120)
    inv = InvestigatorOutput(language="go", error_signatures=["panic: runtime error"])
    verdict = asyncio.run(verdict_guard.evaluate(inv, sb, crash))
    assert verdict.reproduced is True
    assert verdict.severity == "high"
    assert llm.calls == 0


def test_patch_architect_targets_only_crash_file_and_applies_search_replace():
    long_lines = [f"// line {i}" for i in range(1, 140)]
    long_lines[69] = "    int x = a / b;"
    buggy_cpp = "\n".join(long_lines)

    search_replace_json = json.dumps({
        "edits": [
            {"search": "    int x = a / b;", "replace": "    if (b == 0) return 0;\n    int x = a / b;"}
        ],
        "explanation": "Guard against division by zero.",
    })
    llm = FakeLLM([search_replace_json])
    patcher = PatchArchitect(llm_client=llm)

    inv = InvestigatorOutput(language="cpp", error_signatures=["RuntimeError: division by zero"])
    inv._repo_files = {  # type: ignore[attr-defined]
        "src/other.cpp": "int helper() { return 1; }",
        "src/math.cpp": buggy_cpp,
        "src/unused.cpp": "int unused() { return 2; }",
    }
    crash = CrashLocation(file_path="src/math.cpp", line_number=70, function_name="calc", stack_trace="src/math.cpp:70:")
    patch = asyncio.run(patcher.generate(crash, inv))

    assert llm.calls == 1
    assert patch.files_modified == ["src/math.cpp"]
    assert "if (b == 0) return 0;" in patch.fixed_code
    assert "--- a/src/math.cpp" in patch.git_diff


def test_patch_architect_python_syntax_error_zero_llm_calls():
    llm = FakeLLM()
    patcher = PatchArchitect(llm_client=llm)
    inv = InvestigatorOutput(language="python", error_signatures=["SyntaxError: '(' was never closed"])
    crash = CrashLocation(file_path="calc.py", line_number=1, function_name="<module>", stack_trace="SyntaxError")
    inv.reproduction_steps = ["print('hello'"]

    patch = asyncio.run(patcher.generate(crash, inv))
    assert llm.calls == 0
    assert patch.fixed_code == "print('hello')"


def test_test_generator_multilang_fallback():
    llm = FakeLLM([""])
    tg = TestGenerator(llm_client=llm)
    crash = CrashLocation(file_path="lib/app.dart", line_number=5, function_name="calc", stack_trace="RangeError: bad")
    patch = PatchOutput(original_code="void calc() {}", fixed_code="void calc() { return; }", git_diff="-a\n+b")
    out = asyncio.run(tg.generate(crash, patch, "dart"))
    assert out.framework == "dart test"
    assert "package:test/test.dart" in out.test_code


def test_github_agent_multilang_file_matching():
    issue = "Crash in Sources/Engine/Parser.swift and lib/utils.dart when parsing"
    paths = extract_file_paths_from_text(issue)
    assert "Sources/Engine/Parser.swift" in paths
    assert "lib/utils.dart" in paths

    tree = ["README.md", "Sources/Engine/Parser.swift", "Tests/ParserTests.swift", "Sources/Other.swift"]
    relevant = find_relevant_files(tree, issue, "swift")
    assert relevant[0] == "Sources/Engine/Parser.swift"
