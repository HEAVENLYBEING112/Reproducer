"""
Sandbox Pilot: Executes reproduction steps in an ephemeral Docker container
(with clean local fallback on macOS/Linux/Windows when Docker is unavailable).

Security constraints in Docker mode:
  - Memory limited to 256MB
  - No network access (--network none)
  - Non-root user
  - Auto-removed after execution
"""

import asyncio
import base64
import os
import platform
import re
import shutil
import subprocess
import tempfile
import time
from typing import Callable, Optional

try:
    import docker
    from docker.errors import ContainerError
except ImportError:
    docker = None
    ContainerError = Exception

try:
    from ..models import SandboxResult
    from .languages import LANGUAGE_IMAGES, REGISTRY
except ImportError:
    from models import SandboxResult
    from agents.languages import LANGUAGE_IMAGES, REGISTRY

MAX_RETRIES = 3
TIMEOUT_SECONDS = 60
MEMORY_LIMIT = "256m"
CPU_QUOTA = 50000


class SandboxPilot:

    def __init__(self):
        self.client = None
        if docker is not None:
            try:
                self.client = docker.from_env()
                self.client.ping()
            except Exception:
                self.client = None

    async def execute(
        self,
        language: str,
        dependencies: list[str],
        steps: list[str],
        log_fn: Optional[Callable] = None,
    ) -> SandboxResult:
        plugin = REGISTRY.get(language)
        image = plugin.docker_image
        script = self._build_script(language, dependencies, steps)

        result = SandboxResult(reproduced=False, exit_code=-1, execution_time_ms=0)
        for attempt in range(1, MAX_RETRIES + 1):
            if log_fn:
                mode = image if self.client else f"local:{plugin.canonical}"
                log_fn(f"Sandbox attempt {attempt}/{MAX_RETRIES} ({mode})…")

            result = await asyncio.get_running_loop().run_in_executor(
                None, self._run_container, image, script
            )

            if result.exit_code != 0:
                adapted = self._adapt_commands(script, result.stderr, plugin.canonical, attempt)
                if adapted != script:
                    if log_fn:
                        log_fn("Environment mismatch detected — adapting commands.")
                    script = adapted
                    result.retry_count = attempt
                    continue

            result.retry_count = attempt - 1
            return result

        return result

    def _run_container(self, image: str, script: str) -> SandboxResult:
        if self.client is None:
            return self._run_local(script)

        container_script = f"cd /tmp\n{script}"
        start_ms = int(time.time() * 1000)
        try:
            container = self.client.containers.run(
                image=image,
                command=["sh", "-c", container_script],
                mem_limit=MEMORY_LIMIT,
                cpu_quota=CPU_QUOTA,
                network_disabled=True,
                read_only=False,
                remove=False,
                detach=True,
                stdout=True,
                stderr=True,
                user="nobody",
                tmpfs={"/tmp": "size=64m,mode=1777"},
                security_opt=["no-new-privileges"],
            )
            exit_info = container.wait(timeout=TIMEOUT_SECONDS)
            exit_code = exit_info.get("StatusCode", 0)
            stdout_bytes = container.logs(stdout=True, stderr=False)
            stderr_bytes = container.logs(stdout=False, stderr=True)
            container.remove(force=True)
            elapsed = int(time.time() * 1000) - start_ms
            return SandboxResult(
                reproduced=exit_code != 0,
                stdout=stdout_bytes.decode("utf-8", errors="replace"),
                stderr=stderr_bytes.decode("utf-8", errors="replace"),
                exit_code=exit_code,
                execution_time_ms=elapsed,
            )
        except ContainerError as e:
            elapsed = int(time.time() * 1000) - start_ms
            return SandboxResult(
                reproduced=True,
                stdout=(e.output or b"").decode("utf-8", errors="replace"),
                stderr=(e.stderr or b"").decode("utf-8", errors="replace"),
                exit_code=e.exit_status,
                execution_time_ms=elapsed,
            )
        except Exception as e:
            elapsed = int(time.time() * 1000) - start_ms
            return SandboxResult(
                reproduced=False,
                stdout="",
                stderr=str(e),
                exit_code=-1,
                execution_time_ms=elapsed,
            )

    def _run_local(self, script: str) -> SandboxResult:
        """Fallback execution inside an isolated temporary directory when Docker is unavailable."""
        start_ms = int(time.time() * 1000)
        with tempfile.TemporaryDirectory() as tmpdir:
            try:
                if platform.system() == "Windows":
                    return self._run_local_windows(script, tmpdir, start_ms)

                sh_bin = shutil.which("bash") or shutil.which("sh") or "sh"
                proc = subprocess.run(
                    [sh_bin, "-c", script],
                    cwd=tmpdir,
                    capture_output=True,
                    text=True,
                    timeout=TIMEOUT_SECONDS,
                )
                elapsed = int(time.time() * 1000) - start_ms
                return SandboxResult(
                    reproduced=proc.returncode != 0,
                    stdout=proc.stdout,
                    stderr=proc.stderr,
                    exit_code=proc.returncode,
                    execution_time_ms=elapsed,
                )
            except subprocess.TimeoutExpired:
                elapsed = int(time.time() * 1000) - start_ms
                return SandboxResult(
                    reproduced=False,
                    stdout="",
                    stderr="Timeout expired",
                    exit_code=-1,
                    execution_time_ms=elapsed,
                )
            except Exception as e:
                elapsed = int(time.time() * 1000) - start_ms
                return SandboxResult(
                    reproduced=False,
                    stdout="",
                    stderr=str(e),
                    exit_code=-1,
                    execution_time_ms=elapsed,
                )

    def _run_local_windows(self, script: str, tmpdir: str, start_ms: int) -> SandboxResult:
        """Windows fallback: materialize heredoc/base64 files in tmpdir and run commands."""
        stdout_acc = ""
        stderr_acc = ""
        b64_pattern = re.compile(
            r"""python -c "import base64.*?open\('([^']+)','w'\)\.write\(base64\.b64decode\('([A-Za-z0-9+/=]+)'\)\.decode\(\)\)"""
        )

        lines = script.splitlines()
        i = 0
        while i < len(lines):
            line = lines[i]
            stripped = line.strip()
            i += 1
            if not stripped or stripped.startswith("cd "):
                continue

            heredoc_m = re.match(r"cat\s+<<\s+'([^']+)'\s+>\s+(.+)$", stripped)
            if heredoc_m:
                marker, rel_file = heredoc_m.group(1), heredoc_m.group(2).strip()
                content_lines = []
                while i < len(lines) and lines[i] != marker:
                    content_lines.append(lines[i])
                    i += 1
                if i < len(lines) and lines[i] == marker:
                    i += 1
                dest = os.path.join(tmpdir, os.path.basename(rel_file))
                with open(dest, "w", encoding="utf-8") as f:
                    f.write("\n".join(content_lines) + "\n")
                continue

            m = b64_pattern.search(stripped)
            if m:
                dest_path = os.path.join(tmpdir, os.path.basename(m.group(1)))
                code = base64.b64decode(m.group(2)).decode("utf-8")
                with open(dest_path, "w", encoding="utf-8") as f:
                    f.write(code)
                continue

            is_nonfatal = "|| true" in stripped
            cmd = stripped.replace("|| true", "").strip()
            proc = subprocess.run(
                cmd, shell=True, cwd=tmpdir,
                capture_output=True, text=True, timeout=TIMEOUT_SECONDS,
            )
            stdout_acc += proc.stdout
            stderr_acc += proc.stderr
            if proc.returncode != 0 and not is_nonfatal:
                elapsed = int(time.time() * 1000) - start_ms
                return SandboxResult(
                    reproduced=True,
                    stdout=stdout_acc,
                    stderr=stderr_acc,
                    exit_code=proc.returncode,
                    execution_time_ms=elapsed,
                )

        elapsed = int(time.time() * 1000) - start_ms
        return SandboxResult(
            reproduced=False,
            stdout=stdout_acc,
            stderr=stderr_acc,
            exit_code=0,
            execution_time_ms=elapsed,
        )

    def _build_script(
        self, language: str, dependencies: list[str], steps: list[str]
    ) -> str:
        """Build a POSIX-portable script for the requested language using its plugin."""
        plugin = REGISTRY.get(language)
        lines: list[str] = []
        lines.extend(plugin.build_install_commands(dependencies))

        step_idx = 0
        for step in steps:
            stripped = step.strip()
            if not stripped:
                continue
            if any(stripped.startswith(prefix) for prefix in plugin.shell_prefixes):
                lines.append(stripped)
                continue
            step_idx += 1
            lines.extend(plugin.build_code_step(stripped, step_idx, dependencies))

        return "\n".join(lines)

    def _adapt_commands(self, script: str, stderr: str, language: str, attempt: int) -> str:
        lang = REGISTRY.normalize(language)
        if lang == "python":
            if re.search(r"requires Python [23]\.\d+", stderr):
                return re.sub(r"python3\.\d+", f"python3.{10 + attempt}", script)
            if "no matching distribution found" in stderr.lower():
                return re.sub(r"([a-zA-Z0-9_-]+)==[\d.]+", r"\1", script)
        elif lang in ("javascript", "typescript"):
            if "unsupported node.js version" in stderr.lower():
                return script.replace("node ", f"node{16 + attempt} ")
        elif lang == "cpp":
            if "c++20" in stderr.lower() or "unrecognized command-line option" in stderr.lower():
                return script.replace("-std=c++20", "-std=c++17")
        return script
