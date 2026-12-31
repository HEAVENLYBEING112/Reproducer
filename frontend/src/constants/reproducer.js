export const LANGUAGE_OPTIONS = [
  { value: "", label: "Auto-detect" },
  { value: "python", label: "Python" },
  { value: "javascript", label: "JavaScript" },
  { value: "typescript", label: "TypeScript" },
  { value: "java", label: "Java" },
  { value: "cpp", label: "C++" },
  { value: "rust", label: "Rust" },
  { value: "go", label: "Go" },
  { value: "dart", label: "Dart" },
  { value: "swift", label: "Swift" },
  { value: "ruby", label: "Ruby" },
  { value: "php", label: "PHP" },
];

export const LANGUAGE_IMAGES = {
  python: "python:3.11-slim",
  javascript: "node:20-slim",
  typescript: "node:20-slim",
  java: "eclipse-temurin:21-alpine",
  cpp: "gcc:14-bookworm",
  rust: "rust:1.77-slim",
  go: "golang:1.22-alpine",
  dart: "dart:stable",
  swift: "swift:5.10-slim",
  ruby: "ruby:3.3-slim",
  php: "php:8.3-cli",
};

export const AGENT_META = {
  safety_proxy:    { label: "Safety Proxy",    color: "#a78bfa", icon: "🛡" },
  investigator:    { label: "Investigator",    color: "#38bdf8", icon: "🔍" },
  github:          { label: "GitHub",          color: "#f0f6ff", icon: "🐙" },
  sandbox_pilot:   { label: "Sandbox Pilot",   color: "#fb923c", icon: "⬡" },
  crash_analyzer:  { label: "Crash Analyzer",  color: "#f472b6", icon: "💥" },
  verdict_guard:   { label: "Verdict Guard",   color: "#facc15", icon: "⚖" },
  patch_architect: { label: "Patch Architect", color: "#34d399", icon: "🔧" },
  test_generator:  { label: "Test Generator",  color: "#60a5fa", icon: "✅" },
  orchestrator:    { label: "Orchestrator",    color: "#94a3b8", icon: "◎" },
};

export const SEVERITY_STYLE = {
  critical: { bg: "#7f1d1d", border: "#ef4444", text: "#fca5a5", label: "CRITICAL" },
  high:     { bg: "#78350f", border: "#f97316", text: "#fdba74", label: "HIGH" },
  medium:   { bg: "#713f12", border: "#eab308", text: "#fde047", label: "MEDIUM" },
  low:      { bg: "#052e16", border: "#22c55e", text: "#86efac", label: "LOW" },
};

export const PIPELINE_STEPS = [
  { id: "investigator",    label: "Investigate" },
  { id: "sandbox_pilot",   label: "Sandbox" },
  { id: "crash_analyzer",  label: "Analyze" },
  { id: "verdict_guard",   label: "Verdict" },
  { id: "patch_architect", label: "Patch" },
  { id: "test_generator",  label: "Test" },
];

export const TABS = [
  { id: "terminal", label: "Terminal" },
  { id: "sandbox",  label: "🐳 Sandbox" },
  { id: "verdict",  label: "Verdict" },
  { id: "code",     label: "Code" },
  { id: "patch",    label: "Patch" },
  { id: "tests",    label: "Tests" },
];

export const DEMO_ISSUE = `**Title:** \`divide()\` returns \`None\` instead of raising \`ZeroDivisionError\`

**Environment:** Python 3.11 · mathutils 1.2.3

**Description:**
When calling \`divide(10, 0)\`, the function silently returns \`None\` causing
confusing downstream \`TypeError\` instead of the expected \`ZeroDivisionError\`.

**Steps to reproduce:**
\`\`\`python
from mathutils import divide
result = divide(10, 0)
print(result + 5)   # TypeError: unsupported operand type(s) for +: 'NoneType' and 'int'
\`\`\`

**Stack trace:**
\`\`\`
File "test_divide.py", line 4, in <module>
    print(result + 5)
TypeError: unsupported operand type(s) for +: 'NoneType' and 'int'
\`\`\``;

export const DEMO_LOGS = [
  { id:1,  ts:"00:00.1", agent:"safety_proxy",   level:"info",    msg:"Scanning issue text for injection patterns…" },
  { id:2,  ts:"00:00.3", agent:"safety_proxy",   level:"success", msg:"Safety check passed — 0 threats detected." },
  { id:3,  ts:"00:00.4", agent:"investigator",   level:"info",    msg:"Parsing issue structure…" },
  { id:4,  ts:"00:01.2", agent:"investigator",   level:"info",    msg:"Language detected: Python 3.11" },
  { id:5,  ts:"00:01.4", agent:"investigator",   level:"success", msg:"2 reproduction steps extracted. 1 error signature found." },
  { id:6,  ts:"00:01.5", agent:"sandbox_pilot",  level:"info",    msg:"Pulling image python:3.11-slim…" },
  { id:7,  ts:"00:02.1", agent:"sandbox_pilot",  level:"info",    msg:"Container started — memory: 256MB, network: disabled" },
  { id:8,  ts:"00:02.3", agent:"sandbox_pilot",  level:"info",    msg:"Installing dependencies: mathutils==1.2.3" },
  { id:9,  ts:"00:03.0", agent:"sandbox_pilot",  level:"info",    msg:"Executing reproduction steps…" },
  { id:10, ts:"00:04.1", agent:"sandbox_pilot",  level:"success", msg:"Exit code 1 — crash confirmed in sandbox ✓" },
  { id:11, ts:"00:04.2", agent:"crash_analyzer", level:"info",    msg:"Parsing stack trace…" },
  { id:12, ts:"00:04.4", agent:"crash_analyzer", level:"success", msg:"Fault: mathutils/core.py:14 in divide() — TypeError" },
  { id:13, ts:"00:04.5", agent:"verdict_guard",  level:"info",    msg:"Evaluating reproduction confidence…" },
  { id:14, ts:"00:04.6", agent:"verdict_guard",  level:"success", msg:"REPRODUCED ✓ — Severity: HIGH — Confidence: 94%" },
  { id:15, ts:"00:04.7", agent:"patch_architect",level:"info",    msg:"Generating minimal fix for divide()…" },
  { id:16, ts:"00:05.8", agent:"patch_architect",level:"success", msg:"Patch ready — 2 lines changed in mathutils/core.py" },
  { id:17, ts:"00:05.9", agent:"test_generator", level:"info",    msg:"Writing failing→passing unit test…" },
  { id:18, ts:"00:06.5", agent:"test_generator", level:"success", msg:"test_divide_zero_raises_error: FAIL→PASS ✓" },
  { id:19, ts:"00:06.6", agent:"orchestrator",   level:"success", msg:"Pipeline complete — evidence bundle ready." },
];

export const DEMO_RESULT = {
  investigation: {
    language: "python",
    dependencies: ["mathutils==1.2.3"],
    reproduction_steps: [
      "pip install mathutils==1.2.3",
      "python -c \"from mathutils import divide; result = divide(10, 0); print(result + 5)\"",
    ],
    expected_behavior: "Raise ZeroDivisionError when denominator is 0",
    error_signatures: ["TypeError: unsupported operand type(s) for +: 'NoneType' and 'int'"],
  },
  sandbox_result: {
    reproduced: true,
    exit_code: 1,
    execution_time_ms: 2314,
    retry_count: 0,
    stderr: `Traceback (most recent call last):
  File "<string>", line 1, in <module>
TypeError: unsupported operand type(s) for +: 'NoneType' and 'int'`,
    stdout: "",
  },
  crash_location: {
    file_path: "mathutils/core.py",
    line_number: 14,
    function_name: "divide",
    stack_trace: `File "<string>", line 1, in <module>
  result = divide(10, 0)
File "mathutils/core.py", line 14, in divide
  return a / b
TypeError: unsupported operand type(s) for +: 'NoneType' and 'int'`,
    failing_snippet: `def divide(a, b):
    if b == 0:
        return None   # ← BUG: should raise or be documented
    return a / b`,
  },
  verdict: {
    reproduced: true,
    severity: "high",
    confidence: 0.94,
    reasoning: "The TypeError is directly triggered by the None return from divide(). The root cause is the silent None return on zero denominator — callers have no way to distinguish a valid None from an error.",
    suggested_labels: ["bug", "silent-failure", "needs-docs"],
  },
  patch: {
    original_code: `def divide(a, b):
    if b == 0:
        return None
    return a / b`,
    fixed_code: `def divide(a, b):
    if b == 0:
        raise ZeroDivisionError("divide() called with denominator 0")
    return a / b`,
    git_diff: `--- a/mathutils/core.py
+++ b/mathutils/core.py
@@ -11,7 +11,7 @@ def divide(a, b):
     \"\"\"Divide a by b.\"\"\"
     if b == 0:
-        return None
+        raise ZeroDivisionError("divide() called with denominator 0")
     return a / b`,
    explanation: "The function silently returned None on zero denominator, causing opaque TypeErrors downstream. Raising ZeroDivisionError explicitly restores the contract.",
    files_modified: ["mathutils/core.py"],
  },
  test_output: {
    test_name: "test_divide_zero_raises_error",
    before_result: "FAIL",
    after_result: "PASS",
    framework: "pytest",
    test_code: `import pytest
from mathutils.core import divide

class TestDivide:
    def test_divide_zero_raises_error(self):
        with pytest.raises(ZeroDivisionError, match="denominator 0"):
            divide(10, 0)

    def test_divide_normal_returns_float(self):
        assert divide(10, 2) == 5.0`,
  },
};
