"""
Data models for The Reproducer pipeline.
"""

from pydantic import BaseModel, Field
from typing import Optional, Any
from enum import Enum
from datetime import datetime


class PipelineStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETE = "complete"
    FAILED = "failed"


class IssueRequest(BaseModel):
    issue_text: str = Field(..., description="Raw issue text from GitHub/Jira")
    repo_url: Optional[str] = Field(None, description="Optional repo URL for context")
    issue_number: Optional[int] = None
    language_hint: Optional[str] = None


class InvestigatorOutput(BaseModel):
    language: str = "python"
    dependencies: list[str] = []
    reproduction_steps: list[str] = []
    expected_behavior: str = ""
    error_signatures: list[str] = []
    risk_assessment: Optional[str] = None


class SandboxResult(BaseModel):
    reproduced: bool
    stdout: str = ""
    stderr: str = ""
    exit_code: int
    execution_time_ms: int
    retry_count: int = 0


class CrashLocation(BaseModel):
    file_path: str = "unknown"
    line_number: int = -1
    function_name: str = "unknown"
    stack_trace: str = ""
    failing_snippet: str = ""


class VerdictOutput(BaseModel):
    reproduced: bool
    severity: str = "medium"
    confidence: float = 0.5
    reasoning: str = ""
    suggested_labels: list[str] = []


class PatchOutput(BaseModel):
    original_code: str = ""
    fixed_code: str = ""
    git_diff: str = ""
    explanation: str = ""
    files_modified: list[str] = []


class TestOutput(BaseModel):
    __test__ = False

    test_code: str = "# Test generation failed"
    test_name: str = "test_unknown"
    before_result: str = "FAIL"
    after_result: str = "PASS"
    framework: str = "pytest"


class LogEntry(BaseModel):
    timestamp: str
    agent: str
    level: str   # info | warn | error | success
    message: str
    data: Optional[Any] = None


class PipelineResult(BaseModel):
    job_id: str
    status: PipelineStatus
    issue_text: str
    started_at: Optional[str] = None
    completed_at: Optional[str] = None

    # Agent outputs (populated as pipeline progresses)
    investigation: Optional[InvestigatorOutput] = None
    sandbox_result: Optional[SandboxResult] = None
    crash_location: Optional[CrashLocation] = None
    verdict: Optional[VerdictOutput] = None
    patch: Optional[PatchOutput] = None
    test_output: Optional[TestOutput] = None

    # GitHub integration
    repo_files: dict = {}          # {path: content} fetched from repo
    pr_url: Optional[str] = None   # PR opened with the fix
    branch_name: Optional[str] = None  # Branch the fix was pushed to
    comment_posted: bool = False   # Whether issue comment was posted

    # Convenience fields for UI
    logs: list[LogEntry] = []
    current_agent: Optional[str] = None
    test_code: Optional[str] = None
    error: Optional[str] = None
