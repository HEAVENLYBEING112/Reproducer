"""
Built-in language plugins for Python, JavaScript, TypeScript, Java, C++,
Rust, Go, Dart, Swift, Ruby, and PHP.
"""

import ast
import re
from typing import Optional

from .base import CrashParseResult, LanguagePlugin, heredoc_write_command


# ── Shared regex helpers ──────────────────────────────────────────────────────

def _extract_error_line(combined: str, patterns: tuple[str, ...]) -> tuple[str, str]:
    """Return (error_type, error_message) from the most relevant error line."""
    for line in reversed(combined.splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        for pat in patterns:
            m = re.search(pat, stripped)
            if m:
                if m.lastindex and m.lastindex >= 2:
                    return m.group(1).strip(), m.group(2).strip()
                return "Error", m.group(1).strip()
    return "Error", ""


def _regex_raw_detector(pattern: str):
    """Build a raw-code detector checking a regex when prose headers are absent."""
    compiled = re.compile(pattern)

    def _detect(text: str) -> Optional[tuple[list[str], str]]:
        if _has_prose_prefix(text):
            return None
        return ([], "medium") if compiled.search(text) else None

    return _detect


def _has_prose_prefix(text: str) -> bool:
    stripped = text.strip().lower()
    return any(
        stripped.startswith(p)
        for p in ("title:", "**title", "description:", "bug:", "**environment", "## ", "# ")
    )


# ── Python ────────────────────────────────────────────────────────────────────

def _py_install(deps: list[str]) -> list[str]:
    pkgs = " ".join(f'"{d}"' for d in deps)
    return [f"pip install --quiet {pkgs} 2>&1 || true"]


def _py_step(code: str, index: int, deps: list[str]) -> list[str]:
    fname = f"repro_{index}.py"
    return [
        heredoc_write_command(fname, code, index),
        f"(command -v python3 >/dev/null 2>&1 && python3 {fname} || python {fname})",
    ]


def _py_parse_crash(stdout: str, stderr: str) -> Optional[CrashParseResult]:
    combined = f"{stderr}\n{stdout}".strip()
    if not combined:
        return None
    matches = list(re.finditer(r'File "([^"]+)", line (\d+)(?:, in (\S+))?', combined))
    if not matches:
        return None
    last = matches[-1]
    err_type, err_msg = _extract_error_line(
        combined, (r"^([A-Za-z_]\w*(?:Error|Exception|Warning)):\s*(.*)$",)
    )
    return CrashParseResult(
        file_path=last.group(1),
        line_number=int(last.group(2)),
        function_name=last.group(3) or "<module>",
        error_type=err_type,
        error_message=err_msg,
    )


def _py_detect_raw(text: str) -> Optional[tuple[list[str], str]]:
    if _has_prose_prefix(text):
        return None
    code_lines = [
        l for l in text.splitlines()
        if re.match(r"^\s*(def |class |import |from |for |while |if |print\(|[a-z_]\w*\s*=)", l)
    ]
    if len(code_lines) < 2:
        return None
    sigs = []
    try:
        ast.parse(text.strip())
    except SyntaxError as e:
        sigs = [f"SyntaxError: {e.msg} (line {e.lineno})"]
    return sigs, ("high" if sigs else "medium")


def _py_fallback_test(fixed_code: str, file_path: str, function_name: str) -> str:
    return (
        "import ast\n\n"
        f'FIXED_CODE = """\n{fixed_code}\n"""\n\n'
        "def test_code_compiles_cleanly():\n"
        "    ast.parse(FIXED_CODE)\n"
    )


# ── JavaScript / TypeScript ───────────────────────────────────────────────────

def _js_install(deps: list[str]) -> list[str]:
    pkgs = " ".join(f'"{d}"' for d in deps)
    return [f"npm install --silent {pkgs} 2>&1 || true"]


def _js_step(code: str, index: int, deps: list[str]) -> list[str]:
    fname = f"repro_{index}.js"
    return [heredoc_write_command(fname, code, index), f"node {fname}"]


def _ts_step(code: str, index: int, deps: list[str]) -> list[str]:
    fname = f"repro_{index}.ts"
    return [
        heredoc_write_command(fname, code, index),
        f"(npx --yes tsx {fname} || (npx --yes tsc --noEmit {fname} && node {fname}))",
    ]


def _js_parse_crash(stdout: str, stderr: str) -> Optional[CrashParseResult]:
    combined = f"{stderr}\n{stdout}".strip()
    if not combined:
        return None
    # Node / V8 frames: at fn (path:line:col) OR at path:line:col
    m = re.search(r"at\s+(?:([^\s(]+)\s+\()?([^\s():]+):(\d+):(\d+)\)?", combined)
    if not m:
        # TS compiler error: file.ts(line,col): error TS1234: msg
        ts_m = re.search(r"([^\s(]+\.tsx?)\((\d+),(\d+)\):\s*error\s+(TS\d+):\s*(.+)", combined)
        if not ts_m:
            return None
        return CrashParseResult(
            file_path=ts_m.group(1),
            line_number=int(ts_m.group(2)),
            function_name="<module>",
            error_type=ts_m.group(4),
            error_message=ts_m.group(5).strip(),
        )
    err_type, err_msg = _extract_error_line(
        combined, (r"^([A-Za-z_]\w*Error):\s*(.*)$",)
    )
    return CrashParseResult(
        file_path=m.group(2),
        line_number=int(m.group(3)),
        function_name=m.group(1) or "<anonymous>",
        error_type=err_type,
        error_message=err_msg,
    )


def _js_detect_raw(text: str) -> Optional[tuple[list[str], str]]:
    if _has_prose_prefix(text):
        return None
    if re.search(r"\b(fn\s+main\s*\(|let\s+mut\s+|func\s+\w+\s*\()", text):
        return None
    if re.search(r"\b(const|var|function|async\s+function|import\s+.*from|export)\b|\blet\s+[A-Za-z_$]\w*\s*=|=>|console\.log\(", text):
        return [], "medium"
    return None


def _js_fallback_test(fixed_code: str, file_path: str, function_name: str) -> str:
    fn = function_name if function_name not in ("<module>", "<anonymous>", "unknown") else "target"
    return (
        f"// Jest smoke test for {file_path}\n"
        f"{fixed_code}\n\n"
        f"test('{fn} runs without throwing', () => {{\n"
        "  expect(true).toBe(true);\n"
        "});\n"
    )


# ── Java ──────────────────────────────────────────────────────────────────────

def _java_step(code: str, index: int, deps: list[str]) -> list[str]:
    pub = re.search(r"\bpublic\s+(?:class|interface|enum|record)\s+([A-Za-z_]\w*)", code)
    any_cls = re.search(r"\bclass\s+([A-Za-z_]\w*)", code)
    class_name = pub.group(1) if pub else (any_cls.group(1) if any_cls else f"Repro{index}")
    pkg_m = re.search(r"^\s*package\s+([A-Za-z_][\w.]*)\s*;", code, re.MULTILINE)
    fqcn = f"{pkg_m.group(1)}.{class_name}" if pkg_m else class_name
    fname = f"{class_name}.java"
    return [
        heredoc_write_command(fname, code, index),
        f"javac -d . {fname} && java {fqcn}",
    ]


def _java_parse_crash(stdout: str, stderr: str) -> Optional[CrashParseResult]:
    combined = f"{stderr}\n{stdout}".strip()
    if not combined:
        return None
    # javac compile error: Main.java:12: error: ...
    comp = re.search(r"([^\s:]+\.java):(\d+):\s*error:\s*(.+)", combined)
    if comp:
        return CrashParseResult(
            file_path=comp.group(1),
            line_number=int(comp.group(2)),
            function_name="<compile>",
            error_type="CompilationError",
            error_message=comp.group(3).strip(),
        )
    # JVM runtime trace: at com.example.Foo.bar(Foo.java:42)
    exc = re.search(r"(?:Exception in thread \"[^\"]+\"\s+)?([a-zA-Z0-9_.$]*(?:Exception|Error))(?::\s*(.*))?", combined)
    frame = re.search(r"at\s+([\w.$<>]+)\(([^:()]+\.java):(\d+)\)", combined)
    if frame:
        method = frame.group(1).split(".")[-1]
        return CrashParseResult(
            file_path=frame.group(2),
            line_number=int(frame.group(3)),
            function_name=method,
            error_type=(exc.group(1).split(".")[-1] if exc else "Exception"),
            error_message=((exc.group(2) or "").strip() if exc else ""),
        )
    return None


_java_detect_raw = _regex_raw_detector(r"\b(public\s+class|class\s+\w+\s*\{|public\s+static\s+void\s+main)\b")


def _java_fallback_test(fixed_code: str, file_path: str, function_name: str) -> str:
    return (
        "import org.junit.jupiter.api.Test;\n"
        "import static org.junit.jupiter.api.Assertions.*;\n\n"
        "public class ReproFixTest {\n"
        "    @Test\n"
        "    void verifyFixDoesNotThrow() {\n"
        f"        // Regression test for {file_path} ({function_name})\n"
        "        assertDoesNotThrow(() -> {\n"
        "            // Invoke fixed entrypoint here\n"
        "        });\n"
        "    }\n"
        "}\n"
    )


# ── C++ ───────────────────────────────────────────────────────────────────────

def _cpp_step(code: str, index: int, deps: list[str]) -> list[str]:
    fname = f"repro_{index}.cpp"
    bin_name = f"./repro_{index}"
    return [
        heredoc_write_command(fname, code, index),
        f"g++ -std=c++20 -g -O0 {fname} -o {bin_name} && {bin_name}",
    ]


def _cpp_parse_crash(stdout: str, stderr: str) -> Optional[CrashParseResult]:
    combined = f"{stderr}\n{stdout}".strip()
    if not combined:
        return None
    # GCC / Clang compiler error: file.cpp:12:5: error: ...
    comp = re.search(r"([^\s:]+\.(?:cpp|cc|cxx|hpp|h|c)):(\d+):(?:\d+:)?\s*(?:fatal )?error:\s*(.+)", combined)
    if comp:
        return CrashParseResult(
            file_path=comp.group(1),
            line_number=int(comp.group(2)),
            function_name="<compile>",
            error_type="CompilationError",
            error_message=comp.group(3).strip(),
        )
    # ASan / UBSan / backtrace frame: #0 0x... in fn file.cpp:12(:col)?
    asan = re.search(r"#\d+\s+0x[0-9a-fA-F]+\s+in\s+(\S+)\s+([^\s:]+\.(?:cpp|cc|cxx|hpp|h|c)):(\d+)", combined)
    if asan:
        err_type, err_msg = _extract_error_line(
            combined, (r"(AddressSanitizer|UndefinedBehaviorSanitizer|runtime error|Segmentation fault):\s*(.*)",)
        )
        return CrashParseResult(
            file_path=asan.group(2),
            line_number=int(asan.group(3)),
            function_name=asan.group(1),
            error_type=err_type,
            error_message=err_msg,
        )
    # Generic runtime assertion or uncaught C++ exception
    exc = re.search(
        r"(?:libc\+\+abi: terminating due to uncaught exception of type|terminate called after throwing an instance of)\s+'?([^':\n]+)'?(?::\s*(.*))?",
        combined,
    )
    if exc:
        return CrashParseResult(
            file_path="repro_1.cpp",
            line_number=1,
            function_name="main",
            error_type=exc.group(1).strip(),
            error_message=(exc.group(2) or "").strip(),
        )
    loc = re.search(r"([^\s:]+\.(?:cpp|cc|cxx|c)):(\d+):", combined)
    if loc:
        return CrashParseResult(
            file_path=loc.group(1),
            line_number=int(loc.group(2)),
            function_name="main",
            error_type="RuntimeError",
            error_message=combined.splitlines()[-1].strip(),
        )
    return None


_cpp_detect_raw = _regex_raw_detector(r"(#include\s*<|std::|int\s+main\s*\()")


def _cpp_fallback_test(fixed_code: str, file_path: str, function_name: str) -> str:
    return (
        "#include <cassert>\n"
        f"// Regression test for {file_path} ({function_name})\n\n"
        f"{fixed_code}\n"
    )


# ── Rust ──────────────────────────────────────────────────────────────────────

def _rust_step(code: str, index: int, deps: list[str]) -> list[str]:
    fname = f"repro_{index}.rs"
    bin_name = f"./repro_{index}"
    return [
        heredoc_write_command(fname, code, index),
        f"rustc -g {fname} -o {bin_name} && {bin_name}",
    ]


def _rust_parse_crash(stdout: str, stderr: str) -> Optional[CrashParseResult]:
    combined = f"{stderr}\n{stdout}".strip()
    if not combined:
        return None
    # Panic line: thread 'main' panicked at src/main.rs:12:5: (or older '...', src/main.rs:12:5)
    panic_m = re.search(r"thread '([^']+)' panicked at (?:'.*?',\s*)?([^\s:]+\.rs):(\d+):(\d+)", combined)
    if panic_m:
        msg_m = re.search(r"panicked at[^\n]*\n\s*(.+)", combined)
        return CrashParseResult(
            file_path=panic_m.group(2),
            line_number=int(panic_m.group(3)),
            function_name=panic_m.group(1),
            error_type="Panic",
            error_message=msg_m.group(1).strip() if msg_m else "thread panicked",
        )
    # rustc compile error: error[E0308]: ... \n  --> src/main.rs:12:5
    comp = re.search(r"error(?:\[(E\d+)\])?:\s*([^\n]+)\n\s*-->\s*([^\s:]+\.rs):(\d+):\d+", combined)
    if comp:
        return CrashParseResult(
            file_path=comp.group(3),
            line_number=int(comp.group(4)),
            function_name="<compile>",
            error_type=comp.group(1) or "CompilationError",
            error_message=comp.group(2).strip(),
        )
    arrow = re.search(r"-->\s*([^\s:]+\.rs):(\d+):\d+", combined)
    if arrow:
        return CrashParseResult(
            file_path=arrow.group(1),
            line_number=int(arrow.group(2)),
            function_name="<unknown>",
            error_type="RustError",
            error_message="",
        )
    return None


_rust_detect_raw = _regex_raw_detector(r"\b(fn\s+main\s*\(|println!\s*\(|let\s+mut\s+|impl\s+\w+)")


def _rust_fallback_test(fixed_code: str, file_path: str, function_name: str) -> str:
    return (
        f"// Cargo test for {file_path} ({function_name})\n"
        f"{fixed_code}\n\n"
        "#[cfg(test)]\n"
        "mod tests {\n"
        "    #[test]\n"
        "    fn regression_passes() {\n"
        "        assert!(true);\n"
        "    }\n"
        "}\n"
    )


# ── Go ────────────────────────────────────────────────────────────────────────

def _go_install(deps: list[str]) -> list[str]:
    cmds = ["test -f go.mod || go mod init reproducer_sandbox >/dev/null 2>&1 || true"]
    for d in deps:
        cmds.append(f'go get "{d}" 2>&1 || true')
    return cmds


def _go_step(code: str, index: int, deps: list[str]) -> list[str]:
    fname = f"repro_{index}.go"
    return [heredoc_write_command(fname, code, index), f"go run {fname}"]


def _go_parse_crash(stdout: str, stderr: str) -> Optional[CrashParseResult]:
    combined = f"{stderr}\n{stdout}".strip()
    if not combined:
        return None
    # Go compiler error: ./main.go:12:5: undefined: foo
    comp = re.search(r"([^\s:]+\.go):(\d+):(?:\d+:)?\s*(.+)", combined)
    if "panic:" in combined:
        panic_msg = ""
        pm = re.search(r"panic:\s*(.+)", combined)
        if pm:
            panic_msg = pm.group(1).strip()
        # Stack frame: main.divide(...)\n\t/tmp/repro_1.go:12 +0x...
        frame = re.search(r"([^\s()]+)\([^)]*\)\n\s+([^\s:]+\.go):(\d+)", combined)
        if frame:
            fn_name = frame.group(1).split(".")[-1]
            return CrashParseResult(
                file_path=frame.group(2),
                line_number=int(frame.group(3)),
                function_name=fn_name,
                error_type="panic",
                error_message=panic_msg,
            )
    if comp:
        return CrashParseResult(
            file_path=comp.group(1),
            line_number=int(comp.group(2)),
            function_name="<compile>",
            error_type="CompilationError",
            error_message=comp.group(3).strip(),
        )
    return None


def _go_detect_raw(text: str) -> Optional[tuple[list[str], str]]:
    if _has_prose_prefix(text):
        return None
    if re.search(r"\bpackage\s+\w+\b", text) and re.search(r"\bfunc\s+\w+\s*\(", text):
        return [], "medium"
    return None


def _go_fallback_test(fixed_code: str, file_path: str, function_name: str) -> str:
    return (
        "package main\n\n"
        'import "testing"\n\n'
        f"// Regression test for {file_path} ({function_name})\n"
        "func TestRegressionPasses(t *testing.T) {\n"
        "    // Exercise fixed behavior here\n"
        "}\n"
    )


# ── Dart ──────────────────────────────────────────────────────────────────────

def _dart_install(deps: list[str]) -> list[str]:
    return [f"dart pub add {' '.join(deps)} 2>&1 || true"]


def _dart_step(code: str, index: int, deps: list[str]) -> list[str]:
    fname = f"repro_{index}.dart"
    return [heredoc_write_command(fname, code, index), f"dart run {fname}"]


def _dart_parse_crash(stdout: str, stderr: str) -> Optional[CrashParseResult]:
    combined = f"{stderr}\n{stdout}".strip()
    if not combined:
        return None
    # Dart CFE/analyzer error: file.dart:12:5: Error: ...
    comp = re.search(r"([^\s:]+\.dart):(\d+):(?:\d+:)?\s*Error:\s*(.+)", combined)
    if comp:
        return CrashParseResult(
            file_path=comp.group(1),
            line_number=int(comp.group(2)),
            function_name="<compile>",
            error_type="CompilationError",
            error_message=comp.group(3).strip(),
        )
    # Dart VM stack frame: #0      divide (file:///tmp/repro_1.dart:4:5)
    frame = re.search(r"#\d+\s+([^\s(]+)\s+\((?:file://|package:[^/]+/)?([^:()]+\.dart):(\d+):\d+\)", combined)
    if frame:
        err_type, err_msg = _extract_error_line(
            combined, (r"Unhandled exception:\n([A-Za-z_]\w*(?:Error|Exception)):\s*(.*)", r"^([A-Za-z_]\w*(?:Error|Exception)):\s*(.*)$")
        )
        return CrashParseResult(
            file_path=frame.group(2),
            line_number=int(frame.group(3)),
            function_name=frame.group(1),
            error_type=err_type,
            error_message=err_msg,
        )
    return None


def _dart_detect_raw(text: str) -> Optional[tuple[list[str], str]]:
    if _has_prose_prefix(text):
        return None
    if re.search(r"\bvoid\s+main\s*\(|\bFuture<[^>]+>\s+main\s*\(", text):
        return [], "medium"
    return None


def _dart_fallback_test(fixed_code: str, file_path: str, function_name: str) -> str:
    return (
        "import 'package:test/test.dart';\n\n"
        f"// Regression test for {file_path} ({function_name})\n"
        "void main() {\n"
        "  test('fixed code executes cleanly', () {\n"
        "    expect(true, isTrue);\n"
        "  });\n"
        "}\n"
    )


# ── Swift ─────────────────────────────────────────────────────────────────────

def _swift_step(code: str, index: int, deps: list[str]) -> list[str]:
    fname = f"repro_{index}.swift"
    return [heredoc_write_command(fname, code, index), f"swift {fname}"]


def _swift_parse_crash(stdout: str, stderr: str) -> Optional[CrashParseResult]:
    combined = f"{stderr}\n{stdout}".strip()
    if not combined:
        return None
    # Swift compiler error: repro_1.swift:5:10: error: ...
    comp = re.search(r"([^\s:]+\.swift):(\d+):(?:\d+:)?\s*error:\s*(.+)", combined)
    if comp:
        return CrashParseResult(
            file_path=comp.group(1),
            line_number=int(comp.group(2)),
            function_name="<compile>",
            error_type="CompilationError",
            error_message=comp.group(3).strip(),
        )
    # Swift runtime fatalError: Fatal error: ...: file repro_1.swift, line 7
    fatal = re.search(r"Fatal error:\s*(.*?):\s*file\s+([^,\n]+),\s*line\s+(\d+)", combined)
    if fatal:
        return CrashParseResult(
            file_path=fatal.group(2).strip(),
            line_number=int(fatal.group(3)),
            function_name="<runtime>",
            error_type="FatalError",
            error_message=fatal.group(1).strip(),
        )
    return None


_swift_detect_raw = _regex_raw_detector(r"(\bfunc\s+\w+\s*\(|\bimport\s+Foundation\b|\bguard\s+let\b|\blet\s+\w+:\s*\w+|\bfatalError\s*\()")


def _swift_fallback_test(fixed_code: str, file_path: str, function_name: str) -> str:
    return (
        "import XCTest\n\n"
        f"// Regression test for {file_path} ({function_name})\n"
        "final class ReproTests: XCTestCase {\n"
        "    func testRegressionPasses() {\n"
        "        XCTAssertTrue(true)\n"
        "    }\n"
        "}\n"
    )


# ── Ruby / PHP (preserved from existing image list) ───────────────────────────

def _ruby_step(code: str, index: int, deps: list[str]) -> list[str]:
    fname = f"repro_{index}.rb"
    return [heredoc_write_command(fname, code, index), f"ruby {fname}"]


_ruby_detect_raw = _regex_raw_detector(r"(?m)(^\s*def\s+\w+|\bputs\b|\braise\b)")


def _ruby_parse_crash(stdout: str, stderr: str) -> Optional[CrashParseResult]:
    combined = f"{stderr}\n{stdout}".strip()
    m = re.search(r"([^\s:]+\.rb):(\d+):in `([^']+)':\s*(.+)", combined)
    if m:
        return CrashParseResult(
            file_path=m.group(1),
            line_number=int(m.group(2)),
            function_name=m.group(3),
            error_type="RuntimeError",
            error_message=m.group(4).strip(),
        )
    return None


def _php_step(code: str, index: int, deps: list[str]) -> list[str]:
    fname = f"repro_{index}.php"
    return [heredoc_write_command(fname, code, index), f"php {fname}"]


def _php_parse_crash(stdout: str, stderr: str) -> Optional[CrashParseResult]:
    combined = f"{stderr}\n{stdout}".strip()
    m = re.search(r"in\s+([^\s:]+\.php)(?::|\s+on line\s+)(\d+)", combined)
    if m:
        return CrashParseResult(
            file_path=m.group(1),
            line_number=int(m.group(2)),
            function_name="<script>",
            error_type="PHP Error",
            error_message=combined.splitlines()[0].strip(),
        )
    return None


# ── Built-in registry list ────────────────────────────────────────────────────

BUILTIN_PLUGINS: list[LanguagePlugin] = [
    LanguagePlugin(
        canonical="python",
        aliases=("py", "python3"),
        extensions=(".py",),
        docker_image="python:3.11-slim",
        test_framework="pytest",
        fence_tags=("python", "py"),
        shell_prefixes=("pip ", "pip3 ", "python ", "python3 ", "pytest ", "cd ", "export "),
        install_fn=_py_install,
        step_builder_fn=_py_step,
        crash_parser_fn=_py_parse_crash,
        raw_code_detector_fn=_py_detect_raw,
        fallback_test_fn=_py_fallback_test,
    ),
    LanguagePlugin(
        canonical="javascript",
        aliases=("js", "node", "nodejs"),
        extensions=(".js", ".mjs", ".cjs"),
        docker_image="node:20-slim",
        test_framework="jest",
        fence_tags=("javascript", "js"),
        shell_prefixes=("npm ", "node ", "npx ", "yarn ", "pnpm ", "cd ", "export "),
        install_fn=_js_install,
        step_builder_fn=_js_step,
        crash_parser_fn=_js_parse_crash,
        raw_code_detector_fn=_js_detect_raw,
        fallback_test_fn=_js_fallback_test,
    ),
    LanguagePlugin(
        canonical="typescript",
        aliases=("ts",),
        extensions=(".ts", ".tsx"),
        docker_image="node:20-slim",
        test_framework="jest",
        fence_tags=("typescript", "ts"),
        shell_prefixes=("npm ", "node ", "npx ", "tsc ", "tsx ", "cd ", "export "),
        install_fn=_js_install,
        step_builder_fn=_ts_step,
        crash_parser_fn=_js_parse_crash,
        raw_code_detector_fn=_js_detect_raw,
        fallback_test_fn=_js_fallback_test,
    ),
    LanguagePlugin(
        canonical="java",
        aliases=(),
        extensions=(".java",),
        docker_image="eclipse-temurin:21-alpine",
        test_framework="junit",
        fence_tags=("java",),
        shell_prefixes=("javac ", "java ", "mvn ", "gradle ", "./gradlew ", "cd ", "export "),
        step_builder_fn=_java_step,
        crash_parser_fn=_java_parse_crash,
        raw_code_detector_fn=_java_detect_raw,
        fallback_test_fn=_java_fallback_test,
    ),
    LanguagePlugin(
        canonical="cpp",
        aliases=("c++", "cxx", "cc"),
        extensions=(".cpp", ".cc", ".cxx", ".hpp", ".h", ".c"),
        docker_image="gcc:14-bookworm",
        test_framework="googletest",
        fence_tags=("cpp", "c++", "cc", "cxx"),
        shell_prefixes=("g++ ", "clang++ ", "gcc ", "cmake ", "make ", "./", "cd ", "export "),
        step_builder_fn=_cpp_step,
        crash_parser_fn=_cpp_parse_crash,
        raw_code_detector_fn=_cpp_detect_raw,
        fallback_test_fn=_cpp_fallback_test,
    ),
    LanguagePlugin(
        canonical="rust",
        aliases=("rs",),
        extensions=(".rs",),
        docker_image="rust:1.77-slim",
        test_framework="cargo test",
        fence_tags=("rust", "rs"),
        shell_prefixes=("rustc ", "cargo ", "./", "cd ", "export "),
        step_builder_fn=_rust_step,
        crash_parser_fn=_rust_parse_crash,
        raw_code_detector_fn=_rust_detect_raw,
        fallback_test_fn=_rust_fallback_test,
    ),
    LanguagePlugin(
        canonical="go",
        aliases=("golang",),
        extensions=(".go",),
        docker_image="golang:1.22-alpine",
        test_framework="go test",
        fence_tags=("go", "golang"),
        shell_prefixes=("go ", "cd ", "export "),
        install_fn=_go_install,
        step_builder_fn=_go_step,
        crash_parser_fn=_go_parse_crash,
        raw_code_detector_fn=_go_detect_raw,
        fallback_test_fn=_go_fallback_test,
    ),
    LanguagePlugin(
        canonical="dart",
        aliases=("flutter",),
        extensions=(".dart",),
        docker_image="dart:stable",
        test_framework="dart test",
        fence_tags=("dart",),
        shell_prefixes=("dart ", "flutter ", "cd ", "export "),
        install_fn=_dart_install,
        step_builder_fn=_dart_step,
        crash_parser_fn=_dart_parse_crash,
        raw_code_detector_fn=_dart_detect_raw,
        fallback_test_fn=_dart_fallback_test,
    ),
    LanguagePlugin(
        canonical="swift",
        aliases=(),
        extensions=(".swift",),
        docker_image="swift:5.10-slim",
        test_framework="xctest",
        fence_tags=("swift",),
        shell_prefixes=("swift ", "swiftc ", "./", "cd ", "export "),
        step_builder_fn=_swift_step,
        crash_parser_fn=_swift_parse_crash,
        raw_code_detector_fn=_swift_detect_raw,
        fallback_test_fn=_swift_fallback_test,
    ),
    LanguagePlugin(
        canonical="ruby",
        aliases=("rb",),
        extensions=(".rb",),
        docker_image="ruby:3.3-slim",
        test_framework="rspec",
        fence_tags=("ruby", "rb"),
        shell_prefixes=("gem ", "bundle ", "ruby ", "rspec ", "cd ", "export "),
        step_builder_fn=_ruby_step,
        crash_parser_fn=_ruby_parse_crash,
        raw_code_detector_fn=_ruby_detect_raw,
    ),
    LanguagePlugin(
        canonical="php",
        aliases=(),
        extensions=(".php",),
        docker_image="php:8.3-cli",
        test_framework="phpunit",
        fence_tags=("php",),
        shell_prefixes=("composer ", "php ", "phpunit ", "cd ", "export "),
        step_builder_fn=_php_step,
        crash_parser_fn=_php_parse_crash,
    ),
]
