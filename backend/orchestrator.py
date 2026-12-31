"""
ReproducerPipeline: Orchestrates all agents in sequence.

Flow:
  Safety → Investigator → GitHub Fetch → Sandbox → Analyzer → Verdict → Patch → Verify → Test → GitHub Post
"""

from copy import deepcopy
from datetime import datetime, timezone
import html as _html
import os
import re
from typing import Optional

from dotenv import load_dotenv
import httpx

load_dotenv()

try:
    from .agents.analyzer import CrashAnalyzer
    from .agents.github_agent import (
        _resolve_base_branch,
        extract_file_paths_from_text,
        fetch_repo_files,
        fetch_repo_tree,
        find_relevant_files,
        format_issue_comment,
        post_issue_comment,
        push_fix,
    )
    from .agents.investigator import SemanticInvestigator
    from .agents.languages import REGISTRY
    from .agents.patch import PatchArchitect
    from .agents.safety import SafetyProxy
    from .agents.sandbox import SandboxPilot
    from .agents.test_gen import TestGenerator
    from .agents.verdict import VerdictGuard
    from .llm_client import LLMClient
    from .models import IssueRequest, LogEntry, PipelineResult, PipelineStatus
except ImportError:
    from agents.analyzer import CrashAnalyzer
    from agents.github_agent import (
        _resolve_base_branch,
        extract_file_paths_from_text,
        fetch_repo_files,
        fetch_repo_tree,
        find_relevant_files,
        format_issue_comment,
        post_issue_comment,
        push_fix,
    )
    from agents.investigator import SemanticInvestigator
    from agents.languages import REGISTRY
    from agents.patch import PatchArchitect
    from agents.safety import SafetyProxy
    from agents.sandbox import SandboxPilot
    from agents.test_gen import TestGenerator
    from agents.verdict import VerdictGuard
    from llm_client import LLMClient
    from models import IssueRequest, LogEntry, PipelineResult, PipelineStatus

GITHUB_REPO = os.environ.get("GITHUB_REPO", "HEAVENLYBEING112/triage")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")

_PYTHON_STDLIB = frozenset({
    "os", "sys", "re", "json", "math", "time", "datetime", "collections",
    "itertools", "functools", "pathlib", "typing", "abc", "io", "copy",
    "random", "string", "struct", "hashlib", "base64", "urllib", "http",
    "threading", "multiprocessing", "subprocess", "tempfile", "shutil",
    "ast", "inspect", "traceback", "logging", "unittest", "argparse",
    "csv", "xml", "html", "email", "socket", "ssl", "uuid", "enum",
    "dataclasses", "contextlib", "warnings", "weakref", "gc",
})


class ReproducerPipeline:
    """Coordinates safety screening, reproduction, diagnosis, patching, verification, and PR creation."""

    def __init__(self, job_id: str, jobs: dict[str, PipelineResult]):
        self.job_id = job_id
        self.jobs = jobs

    @property
    def job(self) -> PipelineResult:
        return self.jobs[self.job_id]

    def _log(self, agent: str, level: str, message: str, data=None) -> None:
        entry = LogEntry(
            timestamp=datetime.now(timezone.utc).isoformat(),
            agent=agent,
            level=level,
            message=message,
            data=data,
        )
        self.job.logs.append(entry)
        self.job.current_agent = agent

    @staticmethod
    def _resolve_repo(repo_url: Optional[str]) -> str:
        if repo_url:
            parts = repo_url.rstrip("/").split("/")
            if len(parts) >= 2:
                return f"{parts[-2]}/{parts[-1]}"
        return GITHUB_REPO

    async def run(self, request: IssueRequest) -> None:
        job = self.job
        job.status = PipelineStatus.RUNNING
        job.started_at = datetime.now(timezone.utc).isoformat()
        repo = self._resolve_repo(request.repo_url)

        try:
            llm = LLMClient()

            if not self._run_safety(request.issue_text):
                return

            investigation = await self._run_investigator(llm, request)
            investigation = await self._fetch_repo_context(repo, request, investigation)

            sandbox = SandboxPilot()
            sandbox_result = await self._run_sandbox(sandbox, investigation)
            crash = await self._run_analyzer(llm, sandbox_result, investigation.language)
            verdict = await self._run_verdict(llm, investigation, sandbox_result, crash)

            if not verdict.reproduced:
                self._log("verdict_guard", "warn", "Bug not reproduced. Skipping patch generation.")
                job.status = PipelineStatus.COMPLETE
                job.completed_at = datetime.now(timezone.utc).isoformat()
                return

            patch = await self._run_patch(llm, crash, investigation)
            verified = await self._verify_patch_in_sandbox(sandbox, investigation, patch)
            test_output = await self._run_test_generator(llm, crash, patch, investigation.language, verified)

            if GITHUB_TOKEN:
                await self._publish_to_github(repo, request, crash, verdict, patch, test_output)

            job.status = PipelineStatus.COMPLETE
            job.completed_at = datetime.now(timezone.utc).isoformat()
            self._log(
                "orchestrator",
                "success",
                f"Pipeline complete ({llm.calls} LLM call(s), {llm.prompt_chars + llm.response_chars} chars). Evidence bundle ready.",
                data={
                    "llm_provider": llm.provider,
                    "llm_model": llm.model,
                    "llm_calls": llm.calls,
                    "prompt_chars": llm.prompt_chars,
                    "response_chars": llm.response_chars,
                    "patch_verified": verified,
                },
            )
        except Exception as exc:
            self._log("orchestrator", "error", f"Pipeline failed: {exc}")
            job.status = PipelineStatus.FAILED
            job.error = str(exc)
            job.completed_at = datetime.now(timezone.utc).isoformat()
            raise

    def _run_safety(self, issue_text: str) -> bool:
        self._log("safety_proxy", "info", "Running safety scan on issue text…")
        safe, reason = SafetyProxy().check(issue_text)
        if not safe:
            self._log("safety_proxy", "error", f"BLOCKED: {reason}")
            self.job.status = PipelineStatus.FAILED
            self.job.error = f"Safety check failed: {reason}"
            return False
        self._log("safety_proxy", "success", "Safety check passed.")
        return True

    async def _run_investigator(self, llm: LLMClient, request: IssueRequest):
        self._log("investigator", "info", "Parsing issue…")
        investigation = await SemanticInvestigator(llm_client=llm).analyze(
            request.issue_text, language_hint=request.language_hint
        )
        self.job.investigation = investigation
        self._log(
            "investigator",
            "success",
            f"Detected {investigation.language} issue. {len(investigation.reproduction_steps)} steps extracted.",
            data=investigation.model_dump(),
        )
        return investigation

    async def _fetch_repo_context(self, repo: str, request: IssueRequest, investigation):
        if not GITHUB_TOKEN:
            self._log("github", "warn", "No GITHUB_TOKEN set — skipping repo file fetch.")
            return investigation

        self._log("github", "info", f"Fetching relevant files from {repo}…")
        try:
            all_files = await fetch_repo_tree(repo)
            relevant = find_relevant_files(all_files, request.issue_text, investigation.language)
            explicit = extract_file_paths_from_text(request.issue_text)
            to_fetch = list(dict.fromkeys(explicit + relevant))[:10]
            if not to_fetch:
                self._log("github", "info", "No relevant files found in repo — using issue text only.")
                return investigation

            repo_files = await fetch_repo_files(repo, to_fetch)
            self.job.repo_files = repo_files
            if repo_files:
                self._log(
                    "github",
                    "success",
                    f"Fetched {len(repo_files)} file(s): {', '.join(repo_files.keys())}",
                    data={"files": list(repo_files.keys())},
                )
                investigation = self._inject_repo_files(investigation, repo_files)
                self.job.investigation = investigation
        except Exception as e:
            self._log("github", "warn", f"GitHub fetch failed (non-fatal): {e}")
        return investigation

    async def _run_sandbox(self, sandbox: SandboxPilot, investigation):
        self._log("sandbox_pilot", "info", "Preparing sandbox execution…")
        result = await sandbox.execute(
            language=investigation.language,
            dependencies=investigation.dependencies,
            steps=investigation.reproduction_steps,
            log_fn=lambda msg: self._log("sandbox_pilot", "info", msg),
        )
        self.job.sandbox_result = result
        if result.exit_code != 0:
            self._log(
                "sandbox_pilot",
                "success",
                "Bug reproduced in sandbox ✓",
                data={"exit_code": result.exit_code, "stderr_tail": result.stderr[-500:]},
            )
        else:
            self._log("sandbox_pilot", "warn", "No crash detected — may be intermittent or env-specific.")
        return result

    async def _run_analyzer(self, llm: LLMClient, sandbox_result, language: str):
        self._log("crash_analyzer", "info", "Parsing stack trace…")
        crash = await CrashAnalyzer(llm_client=llm).analyze(
            stdout=sandbox_result.stdout,
            stderr=sandbox_result.stderr,
            language=language,
        )
        self.job.crash_location = crash
        self._log(
            "crash_analyzer",
            "success",
            f"Fault located: {crash.file_path}:{crash.line_number} in `{crash.function_name}`",
            data=crash.model_dump(),
        )
        return crash

    async def _run_verdict(self, llm: LLMClient, investigation, sandbox_result, crash):
        self._log("verdict_guard", "info", "Evaluating reproduction verdict…")
        verdict = await VerdictGuard(llm_client=llm).evaluate(
            investigation=investigation,
            sandbox_result=sandbox_result,
            crash=crash,
        )
        self.job.verdict = verdict
        self._log(
            "verdict_guard",
            "success" if verdict.reproduced else "warn",
            f"Verdict: {'REPRODUCED' if verdict.reproduced else 'NOT REPRODUCED'} "
            f"| Severity: {verdict.severity.upper()} | Confidence: {verdict.confidence:.0%}",
            data=verdict.model_dump(),
        )
        return verdict

    async def _run_patch(self, llm: LLMClient, crash, investigation):
        self._log("patch_architect", "info", "Generating minimal fix and git diff…")
        patch = await PatchArchitect(llm_client=llm).generate(crash=crash, investigation=investigation)
        self.job.patch = patch
        self._log(
            "patch_architect",
            "success",
            f"Patch generated for {len(patch.files_modified)} file(s).",
            data={"diff_preview": patch.git_diff[:400]},
        )
        return patch

    async def _verify_patch_in_sandbox(self, sandbox: SandboxPilot, investigation, patch) -> Optional[bool]:
        """Re-run patched standalone code in the sandbox to confirm exit_code == 0."""
        if not patch.fixed_code or getattr(investigation, "_repo_files", None):
            return None
        self._log("sandbox_pilot", "info", "Verifying generated patch in sandbox…")
        check = await sandbox.execute(
            language=investigation.language,
            dependencies=investigation.dependencies,
            steps=[patch.fixed_code],
        )
        passed = check.exit_code == 0
        self._log(
            "sandbox_pilot",
            "success" if passed else "warn",
            "Patch verified in sandbox ✓ (exit 0)" if passed else f"Patch verification exited with {check.exit_code}",
        )
        return passed

    async def _run_test_generator(self, llm: LLMClient, crash, patch, language: str, verified: Optional[bool]):
        self._log("test_generator", "info", "Writing failing→passing unit test…")
        test_output = await TestGenerator(llm_client=llm).generate(
            crash=crash, patch=patch, language=language,
        )
        if verified is False:
            test_output.after_result = "FAIL"
        self.job.test_output = test_output
        self.job.test_code = test_output.test_code
        self._log(
            "test_generator",
            "success",
            f"Test `{test_output.test_name}` → before={test_output.before_result} after={test_output.after_result}",
            data=test_output.model_dump(),
        )
        return test_output

    async def _publish_to_github(self, repo: str, request: IssueRequest, crash, verdict, patch, test_output) -> None:
        self._log("github", "info", "Pushing fix to GitHub…")
        try:
            pr_url = None
            if patch.files_modified and patch.fixed_code:
                issue_num = request.issue_number
                branch_name = f"fix/issue-{issue_num}-reproducer" if issue_num else "fix/reproducer-auto-patch"
                self.job.branch_name = branch_name
                per_file = self._split_patch_by_file(patch, self.job.repo_files)

                pushed_any = False
                for fp, fixed_content in per_file.items():
                    self._log("github", "info", f"Pushing {fp} → branch '{branch_name}'…")
                    msg = (
                        f"fix: auto-patch {fp} for issue #{issue_num}\n\n{patch.explanation}"
                        if issue_num
                        else f"fix: auto-patch {fp} by The Reproducer\n\n{patch.explanation}"
                    )
                    commit_sha = await push_fix(repo, fp, fixed_content, msg, branch_name)
                    if commit_sha:
                        pushed_any = True
                        self._log("github", "success", f"Pushed {fp} (commit {commit_sha[:7]})")
                    else:
                        self._log("github", "warn", f"Failed to push {fp}")

                if pushed_any:
                    pr_url = await self._open_pr(repo, issue_num, branch_name, per_file, patch.explanation)

            if request.issue_number:
                comment = format_issue_comment(
                    reproduced=verdict.reproduced,
                    severity=verdict.severity,
                    confidence=verdict.confidence,
                    reasoning=verdict.reasoning,
                    file_path=crash.file_path,
                    line_number=crash.line_number,
                    function_name=crash.function_name,
                    original_code=patch.original_code,
                    fixed_code=patch.fixed_code,
                    git_diff=patch.git_diff,
                    explanation=patch.explanation,
                    test_code=test_output.test_code,
                    test_name=test_output.test_name,
                    pr_url=pr_url,
                )
                posted = await post_issue_comment(repo, request.issue_number, comment)
                self.job.comment_posted = posted
                self._log(
                    "github",
                    "success" if posted else "warn",
                    f"Analysis comment posted to issue #{request.issue_number}." if posted else "Failed to post issue comment.",
                )
        except Exception as e:
            self._log("github", "warn", f"GitHub post failed (non-fatal): {e}")

    async def _open_pr(
        self, repo: str, issue_num: Optional[int], branch_name: str, per_file: dict[str, str], explanation: str
    ) -> Optional[str]:
        headers = {
            "Authorization": f"Bearer {GITHUB_TOKEN}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        async with httpx.AsyncClient(headers=headers, timeout=30) as client:
            base_branch, _ = await _resolve_base_branch(client, repo)
            title = f"fix: auto-patch for issue #{issue_num}" if issue_num else "fix: auto-patch by The Reproducer"
            body = (
                (f"Closes #{issue_num}\n\n" if issue_num else "")
                + "**Auto-generated fix by The Reproducer**\n\n"
                + f"Files patched: {', '.join(per_file.keys())}\n\n"
                + explanation
            )
            resp = await client.post(
                f"https://api.github.com/repos/{repo}/pulls",
                json={"title": title, "body": body, "head": branch_name, "base": base_branch},
            )
            if resp.status_code == 201:
                pr_url = resp.json().get("html_url")
                self.job.pr_url = pr_url
                self._log("github", "success", f"PR opened: {pr_url}")
                return pr_url
            self._log("github", "warn", f"PR creation failed ({resp.status_code}) — fixes were pushed to branch.")
            return None

    def _split_patch_by_file(self, patch, repo_files: dict[str, str]) -> dict[str, str]:
        """Return {file_path: fixed_content} for valid repo files in the patch."""
        def _is_repo_path(fp: str) -> bool:
            return (
                fp not in ("unknown", "<string>", "")
                and not re.match(r"^repro_\d+\.\w+$", os.path.basename(fp))
                and not os.path.isabs(fp)
                and "." in fp
            )

        per_file = getattr(patch, "_per_file_patches", None)
        if per_file:
            return {fp: content for fp, content in per_file.items() if _is_repo_path(fp)}

        valid_files = [f for f in patch.files_modified if _is_repo_path(f)]
        if not valid_files:
            return {}
        if len(valid_files) == 1:
            return {valid_files[0]: patch.fixed_code}

        result: dict[str, str] = {}
        sections = re.split(r"# --- (.+?) ---\n", patch.fixed_code)
        for i in range(1, len(sections) - 1, 2):
            fp, content = sections[i].strip(), sections[i + 1].strip()
            if fp in valid_files:
                result[fp] = content

        for fp in valid_files:
            if fp not in result and fp in repo_files:
                result[fp] = repo_files[fp]
        return result

    def _inject_repo_files(self, investigation, repo_files: dict[str, str]):
        inv = deepcopy(investigation)
        inv._repo_files = repo_files  # type: ignore[attr-defined]
        inv.dependencies = self._detect_dependencies(repo_files, investigation.language)

        plugin = REGISTRY.get(investigation.language)
        install_steps = [
            step for step in investigation.reproduction_steps
            if any(step.strip().startswith(cmd) for cmd in plugin.shell_prefixes)
        ]
        run_steps = [_html.unescape(content) for content in repo_files.values()]
        inv.reproduction_steps = install_steps + run_steps if run_steps else inv.reproduction_steps
        return inv

    def _detect_dependencies(self, repo_files: dict[str, str], language: str) -> list[str]:
        """Scan Python repo files for non-stdlib third-party imports."""
        if language != "python":
            return []
        found = set()
        for content in repo_files.values():
            for m in re.finditer(r"^(?:import|from)\s+([\w]+)", content, re.MULTILINE):
                pkg = m.group(1).lower()
                if pkg not in _PYTHON_STDLIB:
                    found.add(pkg)
        repo_names = {os.path.splitext(os.path.basename(p))[0] for p in repo_files}
        return [p for p in sorted(found) if p not in repo_names]
