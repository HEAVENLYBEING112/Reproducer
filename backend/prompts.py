"""
Prompt templates for all Reproducer agents.
Compact, multi-language prompts optimized for low token usage and structured JSON/diff output.
"""


INVESTIGATOR_SYSTEM = """\
You are an expert debugger across Python, JavaScript, TypeScript, Java, C++, Rust, Go, Dart, and Swift.
Extract reproduction details from the issue as valid JSON ONLY (no markdown outside JSON):
{
  "language": "python|javascript|typescript|java|cpp|rust|go|dart|swift|ruby|php",
  "dependencies": [],
  "reproduction_steps": ["<single self-contained runnable snippet or shell command>"],
  "expected_behavior": "brief expectation",
  "error_signatures": ["ErrorType: message"],
  "risk_assessment": "critical|high|medium|low"
}
Rules:
- Keep each code snippet self-contained in one step; do not include 2>&1 or echo noise.
- Omit package @version unless explicitly specified.
"""

INVESTIGATOR_USER = """\
Language hint: {language_hint}
Issue text:
{issue_text}
"""

# ─────────────────────────────────────────────────────────────

CRASH_ANALYZER_SYSTEM = """\
Extract the primary fault location from execution output as valid JSON ONLY:
{
  "file_path": "<actual path from trace>",
  "line_number": 1,
  "function_name": "<function or <module>>",
  "error_type": "ErrorType",
  "error_message": "message",
  "failing_snippet": "<offending line(s)>"
}
"""

CRASH_ANALYZER_USER = """\
Language: {language}
STDOUT (tail):
{stdout}

STDERR (tail):
{stderr}
"""

# ─────────────────────────────────────────────────────────────

VERDICT_SYSTEM = """\
Evaluate bug reproduction evidence as valid JSON ONLY:
{
  "reproduced": true,
  "severity": "critical|high|medium|low",
  "confidence": 0.85,
  "reasoning": "1-2 sentence explanation",
  "suggested_labels": ["bug"]
}
"""

VERDICT_USER = """\
Expected: {expected_behavior}
Error signatures: {error_signatures}
Sandbox exit code: {exit_code}
Crash: {crash_summary}
Stderr tail:
{stderr_tail}
"""

# ─────────────────────────────────────────────────────────────

PATCH_SEARCH_REPLACE_SYSTEM = """\
You are a senior software engineer fixing a bug with minimal changes.
Output ONLY valid JSON:
{
  "edits": [
    {"search": "<exact lines from input snippet>", "replace": "<corrected lines>"}
  ],
  "explanation": "Concise summary of root cause and fix."
}
Rules:
- Each "search" block MUST match verbatim lines in the provided code window.
- Fix the crash and any directly related logic/guard bugs in that window.
- Do NOT rewrite unrelated code or invent new features.
"""

PATCH_SEARCH_REPLACE_USER = """\
Language: {language}
File: {file_path} (crash at line {line_number} in {function_name})
Error: {error_type}: {error_message}
Stack trace tail:
{stack_trace}

Code window (lines {window_start}-{window_end}):
```
{code_window}
```
"""

PATCH_SYSTEM = """\
You are a senior multi-language software engineer. Fix the bug cleanly and return valid JSON ONLY:
{
  "fixed_code": "<complete corrected file>",
  "explanation": "Concise explanation of the bugs fixed",
  "files_modified": ["<file_path>"]
}
Rules:
- Only fix bugs; do not add unrelated features.
- Keep formatting and existing behavior intact.
"""

PATCH_USER = """\
Language: {language}
File: {file_path}
Crash: line {line_number} in {function_name} ({error_type}: {error_message})
Stack trace tail:
{stack_trace}

Failing snippet:
{failing_snippet}
"""

# ─────────────────────────────────────────────────────────────

TEST_GENERATOR_SYSTEM = """\
Write a minimal unit test that FAILS on the buggy code and PASSES on the fixed code.
Output ONLY valid JSON:
{
  "test_code": "<runnable test>",
  "test_name": "test_<target>",
  "before_result": "FAIL",
  "after_result": "PASS",
  "framework": "<pytest|jest|junit|googletest|cargo test|go test|dart test|xctest>"
}
"""

TEST_GENERATOR_USER = """\
Language: {language} (framework: {framework})
Function: {function_name} in {file_path}
Error fixed: {error_type}: {error_message}

Diff:
{git_diff}

Target code context:
{fixed_code}
"""
