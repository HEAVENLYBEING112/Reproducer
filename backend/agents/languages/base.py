"""
Base abstractions for Reproducer's modular language plugin system.
"""

from dataclasses import dataclass, field
from typing import Callable, Optional
import re


def heredoc_write_command(filename: str, content: str, index: int = 1) -> str:
    """Build a POSIX-portable shell command that writes content to filename without Python."""
    marker = f"__REPRO_EOF_{index}__"
    while marker in content:
        marker += "_X"
    normalized = content.rstrip("\n") + "\n"
    return f"cat << '{marker}' > {filename}\n{normalized}{marker}"


@dataclass(frozen=True)
class CrashParseResult:
    """Structured crash location parsed deterministically from stdout/stderr."""
    file_path: str = "unknown"
    line_number: int = -1
    function_name: str = "<module>"
    error_type: str = "Error"
    error_message: str = ""
    failing_snippet: str = ""

    @property
    def is_resolved(self) -> bool:
        return self.file_path != "unknown" or self.line_number > 0


@dataclass
class LanguagePlugin:
    """Declarative specification and hooks for a supported programming language."""
    canonical: str
    docker_image: str
    test_framework: str
    extensions: tuple[str, ...]
    aliases: tuple[str, ...] = ()
    fence_tags: tuple[str, ...] = ()
    shell_prefixes: tuple[str, ...] = ()
    install_fn: Optional[Callable[[list[str]], list[str]]] = None
    step_builder_fn: Optional[Callable[[str, int, list[str]], list[str]]] = None
    crash_parser_fn: Optional[Callable[[str, str], Optional[CrashParseResult]]] = None
    raw_code_detector_fn: Optional[Callable[[str], Optional[tuple[list[str], str]]]] = None
    fallback_test_fn: Optional[Callable[[str, str, str], str]] = None
    syntax_check_fn: Optional[Callable[[str], Optional[str]]] = None
    extra_compile_adapt_fn: Optional[Callable[[str, str, int], str]] = None

    def matches_name(self, name: str) -> bool:
        key = name.strip().lower()
        return key == self.canonical or key in self.aliases

    def build_install_commands(self, dependencies: list[str]) -> list[str]:
        if not dependencies or not self.install_fn:
            return []
        return self.install_fn(dependencies)

    def build_code_step(self, code: str, index: int, dependencies: list[str]) -> list[str]:
        if self.step_builder_fn:
            return self.step_builder_fn(code, index, dependencies)
        ext = self.extensions[0] if self.extensions else ".txt"
        fname = f"repro_{index}{ext}"
        return [heredoc_write_command(fname, code, index)]

    def parse_crash(self, stdout: str, stderr: str) -> Optional[CrashParseResult]:
        if not self.crash_parser_fn:
            return None
        return self.crash_parser_fn(stdout, stderr)

    def detect_raw_code(self, text: str) -> Optional[tuple[list[str], str]]:
        if not self.raw_code_detector_fn:
            return None
        return self.raw_code_detector_fn(text)

    def build_fallback_test(self, fixed_code: str, file_path: str, function_name: str) -> str:
        if self.fallback_test_fn:
            return self.fallback_test_fn(fixed_code, file_path, function_name)
        return f"// Regression test placeholder for {file_path} ({function_name})\n{fixed_code}"
