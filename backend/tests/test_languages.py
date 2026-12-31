"""Tests for the modular multi-language registry, parsers, and sandbox scripts."""

import asyncio
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from agents.languages import LANGUAGE_IMAGES, REGISTRY
from agents.sandbox import SandboxPilot


@pytest.mark.parametrize(
    "alias,expected_canonical,expected_framework",
    [
        ("python", "python", "pytest"),
        ("py", "python", "pytest"),
        ("javascript", "javascript", "jest"),
        ("js", "javascript", "jest"),
        ("typescript", "typescript", "jest"),
        ("ts", "typescript", "jest"),
        ("java", "java", "junit"),
        ("cpp", "cpp", "googletest"),
        ("c++", "cpp", "googletest"),
        ("rust", "rust", "cargo test"),
        ("rs", "rust", "cargo test"),
        ("go", "go", "go test"),
        ("golang", "go", "go test"),
        ("dart", "dart", "dart test"),
        ("swift", "swift", "xctest"),
    ],
)
def test_registry_aliases_and_frameworks(alias, expected_canonical, expected_framework):
    plugin = REGISTRY.get(alias)
    assert plugin.canonical == expected_canonical
    assert plugin.test_framework == expected_framework
    assert LANGUAGE_IMAGES[alias] == plugin.docker_image


def test_parse_python_traceback():
    stderr = (
        'Traceback (most recent call last):\n'
        '  File "app/mathutils.py", line 14, in divide\n'
        '    return a / b\n'
        'ZeroDivisionError: division by zero\n'
    )
    res = REGISTRY.get("python").parse_crash("", stderr)
    assert res is not None
    assert res.file_path == "app/mathutils.py"
    assert res.line_number == 14
    assert res.function_name == "divide"
    assert res.error_type == "ZeroDivisionError"


def test_parse_java_compile_and_runtime():
    compile_err = "Main.java:7: error: ';' expected\n        int x = 5\n"
    c1 = REGISTRY.get("java").parse_crash("", compile_err)
    assert c1 is not None
    assert c1.file_path == "Main.java"
    assert c1.line_number == 7
    assert c1.error_type == "CompilationError"

    runtime_err = (
        'Exception in thread "main" java.lang.NullPointerException: Cannot invoke "String.length()"\n'
        '\tat com.example.App.run(App.java:23)\n'
    )
    c2 = REGISTRY.get("java").parse_crash("", runtime_err)
    assert c2 is not None
    assert c2.file_path == "App.java"
    assert c2.line_number == 23
    assert c2.function_name == "run"
    assert c2.error_type == "NullPointerException"


def test_parse_cpp_compile_and_asan():
    compile_err = "src/calc.cpp:19:12: error: 'nullptr' was not declared in this scope\n"
    c1 = REGISTRY.get("cpp").parse_crash("", compile_err)
    assert c1 is not None
    assert c1.file_path == "src/calc.cpp"
    assert c1.line_number == 19
    assert c1.error_type == "CompilationError"

    asan_err = (
        "==123==ERROR: AddressSanitizer: heap-buffer-overflow on address 0x6020\n"
        "    #0 0x401122 in sum_array src/array.cpp:11\n"
    )
    c2 = REGISTRY.get("cpp").parse_crash("", asan_err)
    assert c2 is not None
    assert c2.file_path == "src/array.cpp"
    assert c2.line_number == 11
    assert c2.function_name == "sum_array"


def test_parse_rust_compile_and_panic():
    rustc_err = "error[E0308]: mismatched types\n  --> src/lib.rs:42:9\n"
    c1 = REGISTRY.get("rust").parse_crash("", rustc_err)
    assert c1 is not None
    assert c1.file_path == "src/lib.rs"
    assert c1.line_number == 42
    assert c1.error_type == "E0308"

    panic_err = (
        "thread 'main' panicked at src/main.rs:8:5:\n"
        "index out of bounds: the len is 2 but the index is 5\n"
    )
    c2 = REGISTRY.get("rust").parse_crash("", panic_err)
    assert c2 is not None
    assert c2.file_path == "src/main.rs"
    assert c2.line_number == 8
    assert c2.error_type == "Panic"


def test_parse_go_panic_and_compile():
    panic_err = (
        "panic: runtime error: integer divide by zero\n\n"
        "goroutine 1 [running]:\n"
        "main.divide(0xa, 0x0)\n"
        "\t/tmp/repro_1.go:12 +0x24\n"
    )
    c1 = REGISTRY.get("go").parse_crash("", panic_err)
    assert c1 is not None
    assert c1.file_path == "/tmp/repro_1.go"
    assert c1.line_number == 12
    assert c1.function_name == "divide"
    assert c1.error_type == "panic"

    comp_err = "./main.go:5:2: undefined: missingVar\n"
    c2 = REGISTRY.get("go").parse_crash("", comp_err)
    assert c2 is not None
    assert c2.file_path == "./main.go"
    assert c2.line_number == 5


def test_parse_dart_compile_and_vm():
    comp_err = "lib/main.dart:10:5: Error: Method not found: 'unknownFn'.\n"
    c1 = REGISTRY.get("dart").parse_crash("", comp_err)
    assert c1 is not None
    assert c1.file_path == "lib/main.dart"
    assert c1.line_number == 10

    vm_err = (
        "Unhandled exception:\n"
        "RangeError: Index out of range: index should be less than 2: 5\n"
        "#0      List.[] (dart:core-patch/growable_array.dart:264:36)\n"
        "#1      fetchItem (file:///app/bin/main.dart:6:12)\n"
    )
    c2 = REGISTRY.get("dart").parse_crash("", vm_err)
    assert c2 is not None
    assert c2.line_number in (264, 6)
    assert c2.error_type == "RangeError"


def test_parse_swift_compile_and_fatal():
    comp_err = "Sources/App.swift:14:9: error: cannot find 'missing' in scope\n"
    c1 = REGISTRY.get("swift").parse_crash("", comp_err)
    assert c1 is not None
    assert c1.file_path == "Sources/App.swift"
    assert c1.line_number == 14

    fatal_err = "Fatal error: Index out of range: file repro_1.swift, line 7\n"
    c2 = REGISTRY.get("swift").parse_crash("", fatal_err)
    assert c2 is not None
    assert c2.file_path == "repro_1.swift"
    assert c2.line_number == 7
    assert c2.error_type == "FatalError"


def test_sandbox_script_builders_do_not_require_python_for_other_langs():
    pilot = SandboxPilot()
    for lang, expected_cmd in [
        ("java", "javac -d . Main.java && java Main"),
        ("cpp", "g++ -std=c++20 -g -O0 repro_1.cpp -o ./repro_1 && ./repro_1"),
        ("rust", "rustc -g repro_1.rs -o ./repro_1 && ./repro_1"),
        ("go", "go run repro_1.go"),
        ("dart", "dart run repro_1.dart"),
        ("swift", "swift repro_1.swift"),
    ]:
        sample = "public class Main { public static void main(String[] a) {} }" if lang == "java" else "code()"
        script = pilot._build_script(lang, [], [sample])
        assert "python -c" not in script
        assert expected_cmd in script


def test_sandbox_local_python_execution():
    pilot = SandboxPilot()
    pilot.client = None  # force local isolated execution
    res = asyncio.run(
        pilot.execute("python", [], ["def f():\n    return 1 / 0\nf()"])
    )
    assert res.exit_code != 0
    assert res.reproduced is True
    assert "ZeroDivisionError" in res.stderr
