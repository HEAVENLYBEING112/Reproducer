"""
GitHub Webhook Handler: Translates GitHub issue events into IssueRequest objects.
"""

import hashlib
import hmac
import os
from typing import Optional

try:
    from .models import IssueRequest
except ImportError:
    from models import IssueRequest


GITHUB_WEBHOOK_SECRET = os.environ.get("GITHUB_WEBHOOK_SECRET", "")


async def handle_github_webhook(payload: dict) -> Optional[IssueRequest]:
    """
    Parse a GitHub webhook payload.
    Returns an IssueRequest if this is a new issue or 'bug' label added.
    Returns None for events we don't act on.
    """
    action = payload.get("action")
    issue = payload.get("issue", {})

    # Only act on new issues or issues labeled with 'bug'
    should_process = (
        action == "opened"
        or (
            action == "labeled"
            and any(
                label.get("name", "").lower() == "bug"
                for label in issue.get("labels", [])
            )
        )
    )

    if not should_process:
        return None

    title = issue.get("title", "")
    body = issue.get("body", "")
    repo_url = payload.get("repository", {}).get("html_url")
    issue_number = issue.get("number")
    labels = [label.get("name", "") for label in issue.get("labels", [])]

    # Compose full issue text
    issue_text = f"Title: {title}\n\n{body}"

    # Hint the language from labels (e.g. "python", "node", "java")
    language_hint = next(
        (
            lbl.lower()
            for lbl in labels
            if lbl.lower() in ("python", "javascript", "typescript", "java", "go", "rust")
        ),
        None,
    )

    return IssueRequest(
        issue_text=issue_text,
        repo_url=repo_url,
        issue_number=issue_number,
        language_hint=language_hint,
    )


def verify_github_signature(payload_bytes: bytes, signature_header: str) -> bool:
    """
    Verify that the webhook came from GitHub using the shared secret.
    Returns True if valid, False otherwise.
    """
    if not GITHUB_WEBHOOK_SECRET:
        return True  # Skip verification if secret not configured

    if not signature_header or not signature_header.startswith("sha256="):
        return False

    expected = hmac.new(
        key=GITHUB_WEBHOOK_SECRET.encode("utf-8"),
        msg=payload_bytes,
        digestmod=hashlib.sha256,
    ).hexdigest()

    actual = signature_header.removeprefix("sha256=")
    return hmac.compare_digest(expected, actual)
