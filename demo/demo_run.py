"""
Demo script: runs The Reproducer on a known Python bug.

Bug: divide() silently returns None instead of raising ZeroDivisionError
when denominator is 0, because of a missing `return` statement.
"""

import asyncio
import os
import sys

# Add backend to path for direct script execution
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from models import IssueRequest, PipelineResult, PipelineStatus
from orchestrator import ReproducerPipeline

SAMPLE_ISSUE = """
**Title:** `divide()` function returns None instead of raising error on division by zero

**Environment:**
- Python 3.11
- Library version: mathutils 1.2.3

**Description:**
When calling `divide(10, 0)`, the function should raise a `ZeroDivisionError`
or return a proper error. Instead, it silently returns `None`, causing downstream
`NoneType` errors that are hard to trace.

**Steps to reproduce:**
```python
from mathutils import divide

result = divide(10, 0)
print(result + 5)  # TypeError: unsupported operand type(s) for +: 'NoneType' and 'int'
```

**Expected behavior:**
Either raise `ZeroDivisionError: division by zero` or return `None` with documented behavior.

**Actual behavior:**
Returns `None` silently, causing confusing downstream `TypeError`.

**Stack trace:**
```
Traceback (most recent call last):
  File "test_divide.py", line 4, in <module>
    print(result + 5)
TypeError: unsupported operand type(s) for +: 'NoneType' and 'int'
```
"""


async def main():
    print("=" * 60)
    print("  THE REPRODUCER — Demo Run")
    print("=" * 60)
    print()

    # Create a fake job store
    jobs: dict[str, PipelineResult] = {}

    job_id = "demo-001"
    request = IssueRequest(issue_text=SAMPLE_ISSUE)

    jobs[job_id] = PipelineResult(
        job_id=job_id,
        status=PipelineStatus.PENDING,
        issue_text=SAMPLE_ISSUE,
    )

    # Attach a live log printer
    pipeline = ReproducerPipeline(job_id=job_id, jobs=jobs)

    original_log = pipeline._log

    def logged_log(agent, level, message, data=None):
        icons = {
            "info": "  ▶",
            "warn": "  ⚠",
            "error": "  ✗",
            "success": "  ✓",
        }
        print(f"{icons.get(level, '  ?')} [{agent.upper()}] {message}")
        original_log(agent, level, message, data)

    pipeline._log = logged_log

    await pipeline.run(request)

    job = jobs[job_id]
    print()
    print("=" * 60)
    print(f"  STATUS: {job.status.upper()}")
    print("=" * 60)

    if job.verdict:
        print(f"\n  Reproduced: {job.verdict.reproduced}")
        print(f"  Severity:   {job.verdict.severity.upper()}")
        print(f"  Confidence: {job.verdict.confidence:.0%}")
        print(f"  Reasoning:  {job.verdict.reasoning}")

    if job.patch:
        print(f"\n  Patch:")
        print(job.patch.git_diff)
        print(f"\n  Explanation: {job.patch.explanation}")

    if job.test_output:
        print(f"\n  Test: {job.test_output.test_name}")
        print(f"    Before fix: {job.test_output.before_result}")
        print(f"    After fix:  {job.test_output.after_result}")

    print()


if __name__ == "__main__":
    asyncio.run(main())
