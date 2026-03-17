"""
ReproducerPipeline: Orchestrates all agents in sequence.

Flow:
  Safety → Investigator → GitHub Fetch → Sandbox → Analyzer → Verdict → Patch → Test → GitHub Post
"""

import os
import re
import httpx
from datetime import datetime, timezone

from dotenv import load_dotenv
load_dotenv()

try:
    from .models import IssueRequest, PipelineResult, PipelineStatus, LogEntry
    from .agents.safety import SafetyProxy
    from .agents.investigator import SemanticInvestigator
    from .agents.sandbox import SandboxPilot
    from .agents.analyzer import CrashAnalyzer
    from .agents.verdict import VerdictGuard
    from .agents.patch import PatchArchitect
    from .agents.test_gen import TestGenerator
    from .agents.github_agent import (
        fetch_repo_tree, fetch_repo_files, find_relevant_files,
        extract_file_paths_from_text, post_issue_comment,
        format_issue_comment, push_fix, _resolve_base_branch,
    )
except ImportError:
    from models import IssueRequest, PipelineResult, PipelineStatus, LogEntry
    from agents.safety import SafetyProxy
    from agents.investigator import SemanticInvestigator
    from agents.sandbox import SandboxPilot
    from agents.analyzer import CrashAnalyzer
    from agents.verdict import VerdictGuard
    from agents.patch import PatchArchitect
    from agents.test_gen import TestGenerator
    from agents.github_agent import (
        fetch_repo_tree, fetch_repo_files, find_relevant_files,
        extract_file_paths_from_text, post_issue_comment,
        format_issue_comment, push_fix, _resolve_base_branch,
    )

GITHUB_REPO = os.environ.get("GITHUB_REPO", "HEAVENLYBEING112/triage")
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")


class ReproducerPipeline:

    def __init__(self, job_id: str, jobs: dict):
        self.job_id = job_id
        self.jobs = jobs

    @property
    def job(self) -> PipelineResult:
        return self.jobs[self.job_id]

    def _log(self, agent: str, level: str, message: str, data=None):
        entry = LogEntry(
            timestamp=datetime.now(timezone.utc).isoformat(),
            agent=agent,
            level=level,
            message=message,
            data=data,
        )
        self.job.logs.append(entry)
        self.job.current_agent = agent

    async def run(self, request: IssueRequest):
        job = self.job
        job.status = PipelineStatus.RUNNING
        job.started_at = datetime.now(timezone.utc).isoformat()

        # Determine which repo to use
        repo = GITHUB_REPO
        if request.repo_url:
            # Extract owner/repo from URL e.g. https://github.com/owner/repo
            parts = request.repo_url.rstrip("/").split("/")
            if len(parts) >= 2:
                repo = f"{parts[-2]}/{parts[-1]}"

        try:
            # ── Step 0: Safety ─────────────────────────────────────────────
            self._log("safety_proxy", "info", "Running safety scan on issue text…")
            safety = SafetyProxy()
            safe, reason = safety.check(request.issue_text)
            if not safe:
                self._log("safety_proxy", "error", f"BLOCKED: {reason}")
                job.status = PipelineStatus.FAILED
                job.error = f"Safety check failed: {reason}"
                return
            self._log("safety_proxy", "success", "Safety check passed.")

            # ── Step 1: Investigator ───────────────────────────────────────
            self._log("investigator", "info", "Parsing issue with LLM…")
            investigator = SemanticInvestigator()
            investigation = await investigator.analyze(request.issue_text)
            job.investigation = investigation
            self._log(
                "investigator", "success",
                f"Detected {investigation.language} issue. "
                f"{len(investigation.reproduction_steps)} steps extracted.",
                data=investigation.model_dump(),
            )

            # ── Step 2: GitHub — Fetch repo files ──────────────────────────
            repo_files: dict[str, str] = {}
            if GITHUB_TOKEN:
                self._log("github", "info", f"Fetching relevant files from {repo}…")
                try:
                    all_files = await fetch_repo_tree(repo)
                    relevant = find_relevant_files(
                        all_files, request.issue_text, investigation.language
                    )
                    # Also grab any files explicitly named in the issue
                    explicit = extract_file_paths_from_text(request.issue_text)
                    to_fetch = list(dict.fromkeys(explicit + relevant))[:10]

                    if to_fetch:
                        repo_files = await fetch_repo_files(repo, to_fetch)
                        job.repo_files = repo_files
                        self._log(
                            "github", "success",
                            f"Fetched {len(repo_files)} file(s) from repo: "
                            + ", ".join(repo_files.keys()),
                            data={"files": list(repo_files.keys())},
                        )
                        # Inject fetched file contents into reproduction steps
                        # so the sandbox runs the ACTUAL repo code, not LLM-generated code
                        if repo_files:
                            investigation = self._inject_repo_files(
                                investigation, repo_files
                            )
                            job.investigation = investigation
                    else:
                        self._log("github", "info", "No relevant files found in repo — using issue text only.")
                except Exception as e:
                    self._log("github", "warn", f"GitHub fetch failed (non-fatal): {e}")
            else:
                self._log("github", "warn", "No GITHUB_TOKEN set — skipping repo file fetch.")

            # ── Step 3: Sandbox ────────────────────────────────────────────
            self._log("sandbox_pilot", "info", "Spinning up ephemeral Docker container…")
            sandbox = SandboxPilot()
            sandbox_result = await sandbox.execute(
                language=investigation.language,
                dependencies=investigation.dependencies,
                steps=investigation.reproduction_steps,
                log_fn=lambda msg: self._log("sandbox_pilot", "info", msg),
            )
            job.sandbox_result = sandbox_result

            if sandbox_result.exit_code != 0:
                self._log("sandbox_pilot", "success", "Bug reproduced in sandbox ✓", data={
                    "exit_code": sandbox_result.exit_code,
                    "stderr_tail": sandbox_result.stderr[-500:],
                })
            else:
                self._log("sandbox_pilot", "warn",
                          "No crash detected — may be intermittent or env-specific.")

            # ── Step 4: Crash Analyzer ─────────────────────────────────────
            self._log("crash_analyzer", "info", "Parsing stack trace…")
            analyzer = CrashAnalyzer()
            crash = await analyzer.analyze(
                stdout=sandbox_result.stdout,
                stderr=sandbox_result.stderr,
                language=investigation.language,
            )
            job.crash_location = crash
            self._log("crash_analyzer", "success",
                      f"Fault located: {crash.file_path}:{crash.line_number} "
                      f"in `{crash.function_name}`",
                      data=crash.model_dump())

            # ── Step 5: Verdict ────────────────────────────────────────────
            self._log("verdict_guard", "info", "Evaluating reproduction verdict…")
            guard = VerdictGuard()
            verdict = await guard.evaluate(
                investigation=investigation,
                sandbox_result=sandbox_result,
                crash=crash,
            )
            job.verdict = verdict
            self._log(
                "verdict_guard",
                "success" if verdict.reproduced else "warn",
                f"Verdict: {'REPRODUCED' if verdict.reproduced else 'NOT REPRODUCED'} "
                f"| Severity: {verdict.severity.upper()} "
                f"| Confidence: {verdict.confidence:.0%}",
                data=verdict.model_dump(),
            )

            if not verdict.reproduced:
                self._log("verdict_guard", "warn", "Bug not reproduced. Skipping patch generation.")
                job.status = PipelineStatus.COMPLETE
                job.completed_at = datetime.now(timezone.utc).isoformat()
                return

            # ── Step 6: Patch ──────────────────────────────────────────────
            self._log("patch_architect", "info", "Generating corrected code and git diff…")
            patcher = PatchArchitect()
            patch = await patcher.generate(crash=crash, investigation=investigation)
            job.patch = patch
            self._log("patch_architect", "success",
                      f"Patch generated for {len(patch.files_modified)} file(s).",
                      data={"diff_preview": patch.git_diff[:400]})

            # ── Step 7: Test Generator ─────────────────────────────────────
            self._log("test_generator", "info", "Writing failing→passing unit test…")
            test_gen = TestGenerator()
            test_output = await test_gen.generate(
                crash=crash, patch=patch, language=investigation.language,
            )
            job.test_output = test_output
            job.test_code = test_output.test_code
            self._log(
                "test_generator", "success",
                f"Test `{test_output.test_name}` → "
                f"before={test_output.before_result} after={test_output.after_result}",
                data=test_output.model_dump(),
            )

            # ── Step 8: GitHub — Push fix + open PR + post comment ─────────
            if GITHUB_TOKEN:
                self._log("github", "info", "Pushing fix to GitHub…")
                try:
                    pr_url = None
                    if patch.files_modified and patch.fixed_code:
                        issue_num = request.issue_number
                        branch_name = (
                            f"fix/issue-{issue_num}-reproducer"
                            if issue_num
                            else "fix/reproducer-auto-patch"
                        )
                        job.branch_name = branch_name

                        # Split merged PatchOutput back into per-file fixed content
                        per_file = self._split_patch_by_file(
                            patch, job.repo_files
                        )

                        pushed_any = False
                        for fp, fixed_content in per_file.items():
                            self._log("github", "info",
                                      f"Pushing {fp} \u2192 branch '{branch_name}'\u2026")
                            commit_sha = await push_fix(
                                repo=repo,
                                file_path=fp,
                                fixed_code=fixed_content,
                                commit_message=(
                                    f"fix: auto-patch {fp} for issue #{issue_num}\n\n{patch.explanation}"
                                    if issue_num
                                    else f"fix: auto-patch {fp} by The Reproducer\n\n{patch.explanation}"
                                ),
                                branch_name=branch_name,
                            )
                            if commit_sha:
                                pushed_any = True
                                self._log("github", "success",
                                          f"Pushed {fp} (commit {commit_sha[:7]})")
                            else:
                                self._log("github", "warn",
                                          f"Failed to push {fp}")

                        if pushed_any:
                            # Open one PR covering all pushed files
                            _gh_headers = {
                                "Authorization": f"Bearer {GITHUB_TOKEN}",
                                "Accept": "application/vnd.github+json",
                                "X-GitHub-Api-Version": "2022-11-28",
                            }
                            async with httpx.AsyncClient(headers=_gh_headers, timeout=30) as _c:
                                base_branch, _ = await _resolve_base_branch(_c, repo)
                                title = (
                                    f"fix: auto-patch for issue #{issue_num}"
                                    if issue_num else "fix: auto-patch by The Reproducer"
                                )
                                body = (
                                    (f"Closes #{issue_num}\n\n" if issue_num else "")
                                    + "**Auto-generated fix by The Reproducer**\n\n"
                                    + f"Files patched: {', '.join(per_file.keys())}\n\n"
                                    + patch.explanation
                                )
                                pr_resp = await _c.post(
                                    f"https://api.github.com/repos/{repo}/pulls",
                                    json={"title": title, "body": body,
                                          "head": branch_name, "base": base_branch},
                                )
                                if pr_resp.status_code == 201:
                                    pr_url = pr_resp.json().get("html_url")
                                    job.pr_url = pr_url
                                    self._log("github", "success",
                                              f"PR opened: {pr_url}")
                                else:
                                    self._log("github", "warn",
                                              f"PR creation failed ({pr_resp.status_code}) — fixes were pushed to branch.")
                        else:
                            self._log("github", "warn",
                                      "No files were pushed successfully.")

                    # Post analysis comment only when there's an issue to comment on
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
                        posted = await post_issue_comment(
                            repo, request.issue_number, comment
                        )
                        job.comment_posted = posted
                        if posted:
                            self._log("github", "success",
                                      f"Analysis comment posted to issue #{request.issue_number}.")
                        else:
                            self._log("github", "warn", "Failed to post issue comment.")

                except Exception as e:
                    self._log("github", "warn", f"GitHub post failed (non-fatal): {e}")

            # ── Done ───────────────────────────────────────────────────────
            job.status = PipelineStatus.COMPLETE
            job.completed_at = datetime.now(timezone.utc).isoformat()
            self._log("orchestrator", "success", "Pipeline complete. Evidence bundle ready.")

        except Exception as exc:
            self._log("orchestrator", "error", f"Pipeline failed: {exc}")
            job.status = PipelineStatus.FAILED
            job.error = str(exc)
            job.completed_at = datetime.now(timezone.utc).isoformat()
            raise

    def _split_patch_by_file(
        self, patch, repo_files: dict
    ) -> dict[str, str]:
        """
        Return {file_path: fixed_content} for every valid repo file in the patch.
        Uses _per_file_patches attached by PatchArchitect when available —
        avoids the lossy merge/split round-trip entirely.
        """
        # Fast path: patch agent attached the map directly
        per_file = getattr(patch, "_per_file_patches", None)
        if per_file:
            return {
                fp: content
                for fp, content in per_file.items()
                if fp not in ("unknown", "<string>", "", "repro.py")
                and not os.path.isabs(fp)
                and "." in fp
            }

        # Fallback: parse the merged fixed_code with '# --- path ---' headers
        valid_files = [
            f for f in patch.files_modified
            if f not in ("unknown", "<string>", "", "repro.py")
            and not os.path.isabs(f)
            and "." in f
        ]
        if not valid_files:
            return {}
        if len(valid_files) == 1:
            return {valid_files[0]: patch.fixed_code}

        result: dict[str, str] = {}
        sections = re.split(r"# --- (.+?) ---\n", patch.fixed_code)
        i = 1
        while i + 1 < len(sections):
            fp = sections[i].strip()
            content = sections[i + 1].strip()
            if fp in valid_files:
                result[fp] = content
            i += 2

        # Any valid file missing from the split gets its original repo content
        for fp in valid_files:
            if fp not in result and fp in repo_files:
                result[fp] = repo_files[fp]
        return result

    def _match_repo_file(self, crash_path: str, repo_files: dict) -> str:
        """
        Return the repo_files key that best matches the crash file path.
        Tries exact → suffix (basename) → partial path → first key.
        """
        if crash_path in repo_files:
            return crash_path
        crash_name = crash_path.replace("\\", "/").split("/")[-1]
        for key in repo_files:
            if key.replace("\\", "/").split("/")[-1] == crash_name:
                return key
        for key in repo_files:
            if key.endswith(crash_name):
                return key
        return next(iter(repo_files))

    def _inject_repo_files(self, investigation, repo_files: dict[str, str]):
        from copy import deepcopy
        import html as _html
        inv = deepcopy(investigation)
        inv._repo_files = repo_files  # type: ignore[attr-defined]

        # When we have real repo files, clear LLM-hallucinated dependencies
        # and re-detect from actual file content
        inv.dependencies = self._detect_dependencies(repo_files, investigation.language)

        # Build one step per file: write it to /tmp/<filename> then run it
        # Each file is a separate step so the sandbox runs them independently
        install_steps = []
        run_steps = []

        for step in investigation.reproduction_steps:
            stripped = step.strip()
            if any(stripped.startswith(cmd) for cmd in ("pip ", "npm ", "cd ", "export ")):
                install_steps.append(step)

        for path, content in repo_files.items():
            # Unescape any HTML entities that may have come from the GitHub API response
            clean_content = _html.unescape(content)
            run_steps.append(clean_content)

        inv.reproduction_steps = install_steps + run_steps if run_steps else inv.reproduction_steps
        return inv

    def _detect_dependencies(self, repo_files: dict[str, str], language: str) -> list[str]:
        """Scan repo files for import statements and return only stdlib-external packages."""
        if language != "python":
            return []
        stdlib = {
            "os", "sys", "re", "json", "math", "time", "datetime", "collections",
            "itertools", "functools", "pathlib", "typing", "abc", "io", "copy",
            "random", "string", "struct", "hashlib", "base64", "urllib", "http",
            "threading", "multiprocessing", "subprocess", "tempfile", "shutil",
            "ast", "inspect", "traceback", "logging", "unittest", "argparse",
            "csv", "xml", "html", "email", "socket", "ssl", "uuid", "enum",
            "dataclasses", "contextlib", "warnings", "weakref", "gc",
        }
        found = set()
        for content in repo_files.values():
            for m in re.finditer(r"^(?:import|from)\s+([\w]+)", content, re.MULTILINE):
                pkg = m.group(1).lower()
                if pkg not in stdlib:
                    found.add(pkg)
        # Only return packages that are clearly third-party (not the repo's own modules)
        # Heuristic: skip single-word names that match a repo filename
        repo_names = {
            p.split("/")[-1].replace(".py", "").replace(".js", "")
            for p in repo_files.keys()
        }
        return [p for p in sorted(found) if p not in repo_names]
