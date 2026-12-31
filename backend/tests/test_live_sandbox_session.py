"""Live sandbox session validation across locally available runtimes and FastAPI end-to-end pipeline."""

import asyncio
import json
import os
import shutil
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from agents.analyzer import CrashAnalyzer
from agents.investigator import SemanticInvestigator
from agents.sandbox import SandboxPilot
from agents.verdict import VerdictGuard
from llm_client import LLMClient
import main as api_main
from models import IssueRequest, PipelineStatus


class _NoCallLLM(LLMClient):
    async def generate(self, prompt: str, system: str = "", max_tokens: int = 1200, temperature: float = 0.1) -> str:
        raise AssertionError(f"Unexpected LLM call! prompt={prompt[:120]}")


def _has_runtime(binary: str) -> bool:
    return shutil.which(binary) is not None


@pytest.mark.parametrize(
    "language,binary,buggy_code,fixed_code,expected_err",
    [
        (
            "python",
            "python3",
            "def div(a, b):\n    return a / b\nprint(div(10, 0))\n",
            "def div(a, b):\n    return 0 if b == 0 else a / b\nprint(div(10, 0))\n",
            "ZeroDivisionError",
        ),
        (
            "javascript",
            "node",
            "function boom() {\n  throw new TypeError('bad input');\n}\nboom();\n",
            "function boom() {\n  return 'ok';\n}\nconsole.log(boom());\n",
            "TypeError",
        ),
        (
            "java",
            "javac",
            'public class Main {\n  static void run() { throw new IllegalStateException("broken"); }\n  public static void main(String[] args) { run(); }\n}\n',
            'public class Main {\n  static void run() { System.out.println("ok"); }\n  public static void main(String[] args) { run(); }\n}\n',
            "IllegalStateException",
        ),
        (
            "cpp",
            "g++",
            '#include <stdexcept>\nint main() {\n  throw std::runtime_error("boom");\n}\n',
            '#include <iostream>\nint main() {\n  std::cout << "ok" << std::endl;\n  return 0;\n}\n',
            "",
        ),
        (
            "dart",
            "dart",
            "void fail() {\n  throw RangeError('bad index');\n}\nvoid main() {\n  fail();\n}\n",
            "void fail() {}\nvoid main() {\n  fail();\n}\n",
            "RangeError",
        ),
        (
            "swift",
            "swift",
            'func run() {\n    fatalError("boom")\n}\nrun()\n',
            'func run() {\n    print("ok")\n}\nrun()\n',
            "Fatal error",
        ),
        (
            "ruby",
            "ruby",
            "def run\n  raise 'boom'\nend\nrun\n",
            "def run\n  puts 'ok'\nend\nrun\n",
            "boom",
        ),
    ],
)
def test_live_sandbox_buggy_vs_fixed_across_runtimes(language, binary, buggy_code, fixed_code, expected_err):
    if not _has_runtime(binary):
        pytest.skip(f"{binary} not installed on host")

    pilot = SandboxPilot()
    pilot.client = None  # Validate local sandbox workaround directly
    llm = _NoCallLLM()
    analyzer = CrashAnalyzer(llm_client=llm)
    verdict_guard = VerdictGuard(llm_client=llm)

    # 1. Execute buggy code — must reproduce non-zero exit
    bug_res = asyncio.run(pilot.execute(language, [], [buggy_code]))
    assert bug_res.exit_code != 0, f"{language} unexpectedly succeeded: stdout={bug_res.stdout} stderr={bug_res.stderr}"
    if expected_err:
        assert expected_err in (bug_res.stderr + bug_res.stdout)

    # 2. Deterministic crash analysis & verdict (0 LLM calls)
    crash = asyncio.run(analyzer.analyze(bug_res.stdout, bug_res.stderr, language))
    assert crash.file_path != "unknown", f"{language} crash parser failed on: {bug_res.stderr}"
    assert crash.line_number > 0, f"{language} line_number missing on: {bug_res.stderr}"

    inv = asyncio.run(SemanticInvestigator(llm_client=llm).analyze(buggy_code, language_hint=language))
    verdict = asyncio.run(verdict_guard.evaluate(inv, bug_res, crash))
    assert verdict.reproduced is True

    # 3. Execute fixed code — must exit 0
    fix_res = asyncio.run(pilot.execute(language, [], [fixed_code]))
    assert fix_res.exit_code == 0, f"{language} fixed code failed: stderr={fix_res.stderr}"


def test_end_to_end_fastapi_zero_llm_syntax_repair_and_verification(monkeypatch):
    monkeypatch.setattr("orchestrator.GITHUB_TOKEN", "")
    monkeypatch.setattr("main.ReproducerPipeline", __import__("orchestrator").ReproducerPipeline)
    api_main.jobs.clear()

    client = TestClient(api_main.app)
    resp = client.post(
        "/api/analyze",
        json={"issue_text": "def greet(name):\n    print('hi', name\ngreet('world')", "language_hint": "python"},
    )
    assert resp.status_code == 200
    job_id = resp.json()["job_id"]

    status_resp = client.get(f"/api/status/{job_id}")
    assert status_resp.status_code == 200
    job = status_resp.json()
    assert job["status"] == PipelineStatus.COMPLETE.value
    assert job["verdict"]["reproduced"] is True
    assert job["patch"]["fixed_code"].strip().endswith("greet('world')")
    assert job["test_output"]["after_result"] == "PASS"

    bundle_resp = client.get(f"/api/download/{job_id}/bundle")
    assert bundle_resp.status_code == 200
    assert bundle_resp.json()["job_id"] == job_id


def test_end_to_end_fastapi_with_openai_compatible_mock_server(monkeypatch):
    """Validate full HTTP LLM flow + real C++ sandbox execution + sandbox patch verification."""
    if not _has_runtime("g++"):
        pytest.skip("g++ not installed on host")

    fixed_cpp = '#include <iostream>\nint main() {\n  std::cout << 42 << std::endl;\n  return 0;\n}\n'

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length).decode("utf-8")
            req_json = json.loads(body)
            user_prompt = req_json["messages"][-1]["content"]

            if "FIXED_CODE" in user_prompt or "Generate" in user_prompt or "Diff:" in user_prompt:
                content = json.dumps({
                    "test_code": fixed_cpp,
                    "test_name": "test_cpp_no_abort",
                    "before_result": "FAIL",
                    "after_result": "PASS",
                    "framework": "googletest",
                })
            else:
                content = json.dumps({
                    "fixed_code": fixed_cpp,
                    "explanation": "Return 0 cleanly instead of throwing.",
                    "files_modified": ["repro_1.cpp"],
                })

            payload = json.dumps({"choices": [{"message": {"content": content}}]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        monkeypatch.setenv("LLM_PROVIDER", "openai_compatible")
        monkeypatch.setenv("LLM_BASE_URL", f"http://127.0.0.1:{port}")
        monkeypatch.setenv("LLM_MODEL", "mock-coder")
        monkeypatch.setattr("orchestrator.GITHUB_TOKEN", "")
        api_main.jobs.clear()

        issue = (
            "**Title:** C++ runtime abort\n"
            "```cpp\n"
            '#include <stdexcept>\nint main() {\n  throw std::runtime_error("boom");\n}\n'
            "```\n"
            "RuntimeError: boom\n"
        )
        client = TestClient(api_main.app)
        resp = client.post("/api/analyze", json={"issue_text": issue, "language_hint": "cpp"})
        assert resp.status_code == 200
        job_id = resp.json()["job_id"]

        job = client.get(f"/api/status/{job_id}").json()
        assert job["status"] == PipelineStatus.COMPLETE.value
        assert job["investigation"]["language"] == "cpp"
        assert job["sandbox_result"]["exit_code"] != 0
        assert job["verdict"]["reproduced"] is True
        assert job["test_output"]["framework"] == "googletest"
        assert job["test_output"]["after_result"] == "PASS"
        assert any("Patch verified in sandbox" in entry["message"] for entry in job["logs"])
    finally:
        server.shutdown()
        server.server_close()
