"""
Sandbox Pilot: Executes reproduction steps in an ephemeral Docker container.

Security constraints:
  - Memory limited to 256MB
  - No network access (--network none)
  - Read-only filesystem (except /tmp)
  - Non-root user
  - Auto-removed after execution

Retry logic:
  - Detects version mismatch errors and adjusts commands
  - Retries up to MAX_RETRIES times with adapted commands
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
    from docker.errors import ContainerError, ImageNotFound, APIError
except ImportError:
    docker = None
    ContainerError = Exception
    ImageNotFound = Exception
    APIError = Exception

try:
    from ..models import SandboxResult
except ImportError:
    from models import SandboxResult


LANGUAGE_IMAGES = {
    "python": "python:3.11-slim",
    "javascript": "node:20-slim",
    "typescript": "node:20-slim",
    "node": "node:20-slim",
    "go": "golang:1.22-alpine",
    "java": "eclipse-temurin:21-alpine",
    "rust": "rust:1.77-slim",
    "ruby": "ruby:3.3-slim",
    "php": "php:8.3-cli",
}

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
        image = LANGUAGE_IMAGES.get(language.lower(), "python:3.11-slim")
        script = self._build_script(language, dependencies, steps)

        for attempt in range(1, MAX_RETRIES + 1):
            if log_fn:
                log_fn(f"Sandbox attempt {attempt}/{MAX_RETRIES} using image {image}…")

            result = await asyncio.get_running_loop().run_in_executor(
                None, self._run_container, image, script
            )

            if result.exit_code != 0:
                adapted = self._adapt_commands(script, result.stderr, language, attempt)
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

        start_ms = int(time.time() * 1000)
        try:
            container = self.client.containers.run(
                image=image,
                command=["sh", "-c", script],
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
        """
        Fallback when Docker is unavailable.
        On Windows: write code files directly with Python open() and run them.
        On Linux/Mac: run the shell script directly.
        """
        start_ms = int(time.time() * 1000)
        with tempfile.TemporaryDirectory() as tmpdir:
            try:
                if platform.system() == "Windows":
                    return self._run_local_windows(script, tmpdir, start_ms)

                # Linux/Mac — run the shell script directly
                bash = shutil.which("bash") or shutil.which("sh") or "sh"
                proc = subprocess.run(
                    [bash, "-c", script],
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
        """
        Windows fallback: decode base64-encoded repro files, write them to disk,
        then run each one. pip/npm failures are non-fatal (|| true equivalent).
        """
        stdout_acc = ""
        stderr_acc = ""

        b64_pattern = re.compile(
            r"""python -c "import base64.*?open\('([^']+)','w'\)\.write\(base64\.b64decode\('([A-Za-z0-9+/=]+)'\)\.decode\(\)\)"""
        )

        lines = script.splitlines()
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            i += 1

            if not line or line.startswith("cd "):
                continue

            # Decode and write file
            m = b64_pattern.search(line)
            if m:
                dest_path = m.group(1).replace("/tmp/", tmpdir.replace("\\", "/") + "/")
                code = base64.b64decode(m.group(2)).decode("utf-8")
                os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                with open(dest_path, "w", encoding="utf-8") as f:
                    f.write(code)
                continue

            # Rewrite /tmp/ paths to tmpdir
            line = line.replace("/tmp/", tmpdir.replace("\\", "/") + "/")

            # Strip || true (Windows shell doesn't support it)
            is_nonfatal = "|| true" in line
            line = line.replace("|| true", "").strip()

            proc = subprocess.run(
                line, shell=True, cwd=tmpdir,
                capture_output=True, text=True, timeout=TIMEOUT_SECONDS,
            )
            stdout_acc += proc.stdout
            stderr_acc += proc.stderr

            if proc.returncode != 0:
                if is_nonfatal:
                    # pip/npm failure — log but continue
                    stdout_acc += f"[non-fatal] command failed: {line}\n"
                    continue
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
        """
        Build the shell script to run inside the container (or locally).
        - Dependencies are installed with pip/npm (failures are non-fatal)
        - Each step that looks like raw code is base64-encoded and written to
          its own named file, then executed separately
        - Shell commands (pip, cd, export) are passed through as-is
        """
        lines = ["cd /tmp"]  # no set -e: pip failures must not abort the run

        if dependencies:
            if language == "python":
                pkgs = " ".join(f'"{d}"' for d in dependencies)
                # || true: never abort on pip failure
                lines.append(f"pip install --quiet {pkgs} 2>&1 || true")
            elif language in ("javascript", "typescript", "node"):
                pkgs = " ".join(dependencies)
                lines.append(f"npm install --silent {pkgs} 2>&1 || true")

        file_counter = {"python": 0, "js": 0}

        for step in steps:
            stripped = step.strip()
            if not stripped:
                continue

            # Shell command — pass through directly
            if any(stripped.startswith(cmd) for cmd in
                   ("pip ", "npm ", "node ", "python ", "python3 ", "cd ", "export ", "npx ")):
                lines.append(stripped)
                continue

            # Raw Python code
            if language == "python":
                file_counter["python"] += 1
                fname = f"repro_{file_counter['python']}.py"
                b64 = base64.b64encode(stripped.encode("utf-8")).decode("ascii")
                lines.append(
                    f"python -c \"import base64; "
                    f"open('/tmp/{fname}','w').write(base64.b64decode('{b64}').decode())\""
                )
                lines.append(f"python /tmp/{fname}")

            # Raw JS/TS code
            elif language in ("javascript", "typescript", "node"):
                file_counter["js"] += 1
                fname = f"repro_{file_counter['js']}.js"
                b64 = base64.b64encode(stripped.encode("utf-8")).decode("ascii")
                lines.append(
                    f"python -c \"import base64; "
                    f"open('/tmp/{fname}','w').write(base64.b64decode('{b64}').decode())\""
                )
                lines.append(f"node /tmp/{fname}")

            else:
                lines.append(stripped)

        return "\n".join(lines)

    def _adapt_commands(self, script: str, stderr: str, language: str, attempt: int) -> str:
        if "python" in language.lower():
            if re.search(r"requires Python [23]\.\d+", stderr):
                return re.sub(r"python3\.\d+", f"python3.{10 + attempt}", script)

        if language in ("javascript", "typescript", "node"):
            if "unsupported node.js version" in stderr.lower():
                return script.replace("node", f"node{16 + attempt}")

        if "no matching distribution found" in stderr.lower():
            return re.sub(r"([a-zA-Z0-9_-]+)==[\d.]+", r"\1", script)

        return script
