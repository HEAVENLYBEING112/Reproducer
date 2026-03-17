"""
GitHub Agent: Fetches repo files for context, posts issue comments,
and opens Pull Requests with generated patches.
"""

import base64
import os
import re
from typing import Optional

import httpx

GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
GITHUB_REPO  = os.environ.get("GITHUB_REPO", "HEAVENLYBEING112/triage")
API_BASE     = "https://api.github.com"


def _headers() -> dict:
    return {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


# ── File fetching ─────────────────────────────────────────────────────────────

async def fetch_repo_files(
    repo: str,
    file_paths: list[str],
    ref: str = "main",
) -> dict[str, str]:
    """
    Fetch the content of specific files from a GitHub repo.
    Returns {path: content} for each file found.
    """
    results: dict[str, str] = {}
    async with httpx.AsyncClient(headers=_headers(), timeout=20) as client:
        for path in file_paths:
            url = f"{API_BASE}/repos/{repo}/contents/{path}?ref={ref}"
            resp = await client.get(url)
            if resp.status_code == 200:
                data = resp.json()
                if data.get("encoding") == "base64":
                    content = base64.b64decode(data["content"]).decode("utf-8", errors="replace")
                    results[path] = content
            elif resp.status_code == 404:
                # Try 'master' branch as fallback
                url2 = f"{API_BASE}/repos/{repo}/contents/{path}?ref=master"
                resp2 = await client.get(url2)
                if resp2.status_code == 200:
                    data2 = resp2.json()
                    if data2.get("encoding") == "base64":
                        results[path] = base64.b64decode(data2["content"]).decode("utf-8", errors="replace")
    return results


async def fetch_repo_tree(repo: str, ref: str = "main") -> list[str]:
    """
    Return a flat list of all file paths in the repo (up to 1000 files).
    Used to find relevant files when the issue doesn't name them explicitly.
    """
    async with httpx.AsyncClient(headers=_headers(), timeout=20) as client:
        url = f"{API_BASE}/repos/{repo}/git/trees/{ref}?recursive=1"
        resp = await client.get(url)
        if resp.status_code != 200:
            # Try master
            url = f"{API_BASE}/repos/{repo}/git/trees/master?recursive=1"
            resp = await client.get(url)
        if resp.status_code == 200:
            tree = resp.json().get("tree", [])
            return [
                item["path"] for item in tree
                if item["type"] == "blob"
                and not item["path"].startswith(".")
                and not any(item["path"].startswith(d) for d in (
                    "node_modules/", "__pycache__/", ".git/", "dist/", "build/"
                ))
            ]
    return []


def extract_file_paths_from_text(text: str) -> list[str]:
    """
    Pull file paths mentioned in issue text or stack traces.
    Matches patterns like: File "foo/bar.py", line 12
    or plain paths like src/utils.py
    """
    paths = set()

    # Python traceback: File "path/to/file.py", line N
    for m in re.finditer(r'File ["\']([^"\']+\.(py|js|ts|go|java|rb|php|rs))["\']', text):
        p = m.group(1)
        if not p.startswith("<"):  # skip <string>, <stdin>
            paths.add(p)

    # Plain file references: something.py or src/foo/bar.ts
    for m in re.finditer(r'\b([\w./\-]+\.(py|js|ts|go|java|rb|php|rs))\b', text):
        p = m.group(1)
        if "/" in p or len(p) > 6:  # skip bare 'foo.py' with no path context
            paths.add(p)

    return list(paths)


def find_relevant_files(
    all_files: list[str],
    issue_text: str,
    language: str,
    max_files: int = 10,
) -> list[str]:
    """
    From the full repo tree, pick the most relevant files for the issue.
    Priority: files mentioned by name > files matching error keywords > source files.
    """
    ext_map = {
        "python": ".py", "javascript": ".js", "typescript": ".ts",
        "go": ".go", "java": ".java", "rust": ".rs", "ruby": ".rb",
    }
    ext = ext_map.get(language.lower(), ".py")

    # Files explicitly named in the issue
    mentioned = extract_file_paths_from_text(issue_text)
    scored: list[tuple[int, str]] = []

    issue_lower = issue_text.lower()
    for path in all_files:
        if not path.endswith(ext):
            continue
        score = 0
        filename = path.split("/")[-1].replace(ext, "")
        # Mentioned directly
        if any(path.endswith(m) or m in path for m in mentioned):
            score += 100
        # Filename appears in issue text
        if filename.lower() in issue_lower:
            score += 50
        # Common source dirs
        if any(path.startswith(d) for d in ("src/", "lib/", "app/", "core/")):
            score += 10
        # Skip tests for fetching (we generate our own)
        if "test" in path.lower():
            score -= 20
        scored.append((score, path))

    scored.sort(key=lambda x: -x[0])
    return [p for _, p in scored[:max_files] if _ >= 0]


# ── Issue comments ────────────────────────────────────────────────────────────

async def post_issue_comment(
    repo: str,
    issue_number: int,
    body: str,
) -> bool:
    """Post a comment on a GitHub issue. Returns True on success."""
    async with httpx.AsyncClient(headers=_headers(), timeout=20) as client:
        url = f"{API_BASE}/repos/{repo}/issues/{issue_number}/comments"
        resp = await client.post(url, json={"body": body})
        return resp.status_code == 201


def format_issue_comment(
    reproduced: bool,
    severity: str,
    confidence: float,
    reasoning: str,
    file_path: str,
    line_number: int,
    function_name: str,
    original_code: str,
    fixed_code: str,
    git_diff: str,
    explanation: str,
    test_code: str,
    test_name: str,
    pr_url: Optional[str] = None,
) -> str:
    """Build a structured markdown comment for the GitHub issue."""
    status_icon = "✅" if reproduced else "❓"
    sev_emoji = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🟢"}.get(severity, "🟡")

    pr_section = f"\n\n**Pull Request:** {pr_url}" if pr_url else ""

    return f"""## {status_icon} The Reproducer — Automated Bug Analysis

**Status:** {'Bug Reproduced' if reproduced else 'Could Not Reproduce'}
**Severity:** {sev_emoji} `{severity.upper()}`
**Confidence:** {confidence:.0%}

> {reasoning}

---

### 📍 Crash Location
- **File:** `{file_path}`
- **Line:** `{line_number}`
- **Function:** `{function_name}()`

---

### 🔧 Suggested Fix

**Before (buggy):**
```python
{original_code}
```

**After (fixed):**
```python
{fixed_code}
```

**Explanation:** {explanation}

<details>
<summary>Git Diff</summary>

```diff
{git_diff}
```
</details>

---

### 🧪 Failing → Passing Test (`{test_name}`)

```python
{test_code}
```
{pr_section}

---
*Generated by [The Reproducer](https://github.com/HEAVENLYBEING112/triage) 🤖*
"""


# ── Push & Pull Requests ──────────────────────────────────────────────────────

async def _resolve_base_branch(client: httpx.AsyncClient, repo: str) -> tuple[str, str]:
    """
    Returns (base_branch, base_sha). Tries 'main' then 'master'.
    Raises RuntimeError if neither exists.
    """
    for branch in ("main", "master"):
        resp = await client.get(f"{API_BASE}/repos/{repo}/git/ref/heads/{branch}")
        if resp.status_code == 200:
            return branch, resp.json()["object"]["sha"]
    raise RuntimeError(f"Could not resolve base branch for {repo}")


async def push_fix(
    repo: str,
    file_path: str,
    fixed_code: str,
    commit_message: str,
    branch_name: str,
) -> Optional[str]:
    """
    Creates a branch (if needed), commits the fixed file to that branch,
    and returns the commit SHA on success.
    Each call commits exactly one file — call multiple times on the same
    branch_name to push fixes to separate files without overwriting each other.
    Returns None on failure.
    """
    async with httpx.AsyncClient(headers=_headers(), timeout=30) as client:
        base_branch, base_sha = await _resolve_base_branch(client, repo)

        # Create branch if it doesn't exist yet (422 = already exists, fine)
        branch_resp = await client.post(
            f"{API_BASE}/repos/{repo}/git/refs",
            json={"ref": f"refs/heads/{branch_name}", "sha": base_sha},
        )
        if branch_resp.status_code not in (201, 422):
            return None

        # Get the current file SHA on the branch (required to update an existing file)
        file_resp = await client.get(
            f"{API_BASE}/repos/{repo}/contents/{file_path}?ref={branch_name}"
        )
        file_sha = file_resp.json().get("sha") if file_resp.status_code == 200 else None

        commit_body: dict = {
            "message": commit_message,
            "content": base64.b64encode(fixed_code.encode()).decode(),
            "branch": branch_name,
        }
        if file_sha:
            commit_body["sha"] = file_sha

        commit_resp = await client.put(
            f"{API_BASE}/repos/{repo}/contents/{file_path}",
            json=commit_body,
        )
        if commit_resp.status_code in (200, 201):
            return commit_resp.json().get("commit", {}).get("sha")

    return None


async def create_pull_request(
    repo: str,
    issue_number: Optional[int],
    file_path: str,
    fixed_code: str,
    explanation: str,
    branch_name: Optional[str] = None,
) -> Optional[str]:
    """
    Pushes the fix to a branch and opens a PR.
    Returns the PR URL on success, None on failure.
    """
    if branch_name is None:
        branch_name = (
            f"fix/issue-{issue_number}-reproducer"
            if issue_number
            else "fix/reproducer-auto-patch"
        )

    commit_msg = (
        f"fix: auto-patch for issue #{issue_number}\n\n{explanation}"
        if issue_number
        else f"fix: auto-patch by The Reproducer\n\n{explanation}"
    )

    commit_sha = await push_fix(
        repo=repo,
        file_path=file_path,
        fixed_code=fixed_code,
        commit_message=commit_msg,
        branch_name=branch_name,
    )
    if not commit_sha:
        return None

    async with httpx.AsyncClient(headers=_headers(), timeout=30) as client:
        base_branch, _ = await _resolve_base_branch(client, repo)

        title = (
            f"fix: auto-patch for issue #{issue_number}"
            if issue_number
            else "fix: auto-patch by The Reproducer"
        )
        body = (
            (f"Closes #{issue_number}\n\n" if issue_number else "")
            + f"**Auto-generated fix by The Reproducer**\n\n{explanation}"
        )

        pr_resp = await client.post(
            f"{API_BASE}/repos/{repo}/pulls",
            json={"title": title, "body": body, "head": branch_name, "base": base_branch},
        )
        if pr_resp.status_code == 201:
            return pr_resp.json().get("html_url")

    return None
