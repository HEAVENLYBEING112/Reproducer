"""
THE REPRODUCER — FastAPI Backend
Autonomous Issue Triage + Bug Reproduction + Self-Healing Agent
"""

from fastapi import FastAPI, BackgroundTasks, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
import asyncio
import json
import uuid
import sys
import os

from dotenv import load_dotenv
load_dotenv()

# Add backend dir to path for direct script execution
sys.path.insert(0, os.path.dirname(__file__))

try:
    # When running as a package (recommended)
    from .models import IssueRequest, PipelineResult, PipelineStatus
    from .orchestrator import ReproducerPipeline
    from .webhook import handle_github_webhook
except ImportError:
    # When running as a standalone script (e.g. `python backend/main.py`)
    from models import IssueRequest, PipelineResult, PipelineStatus
    from orchestrator import ReproducerPipeline
    from webhook import handle_github_webhook

app = FastAPI(
    title="The Reproducer API",
    description="Autonomous bug reproduction and self-healing agent",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory job store (swap for Redis in production)
jobs: dict[str, PipelineResult] = {}


@app.post("/api/analyze", response_model=dict)
async def analyze_issue(request: IssueRequest, background_tasks: BackgroundTasks):
    """Submit an issue for autonomous analysis."""
    job_id = str(uuid.uuid4())
    jobs[job_id] = PipelineResult(
        job_id=job_id,
        status=PipelineStatus.PENDING,
        issue_text=request.issue_text,
    )
    background_tasks.add_task(run_pipeline, job_id, request)
    return {"job_id": job_id, "status": "accepted"}


@app.get("/api/status/{job_id}")
async def get_status(job_id: str):
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    return jobs[job_id]


@app.get("/api/stream/{job_id}")
async def stream_logs(job_id: str):
    """Stream live pipeline logs via Server-Sent Events."""
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="Job not found")

    async def event_generator():
        last_sent = 0
        while True:
            job = jobs.get(job_id)
            if not job:
                break
            if len(job.logs) > last_sent:
                for log in job.logs[last_sent:]:
                    yield f"data: {json.dumps(log)}\n\n"
                last_sent = len(job.logs)
            if job.status in (PipelineStatus.COMPLETE, PipelineStatus.FAILED):
                yield f"data: {json.dumps({'type': 'done', 'status': job.status})}\n\n"
                break
            await asyncio.sleep(0.3)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.post("/api/webhook/github")
async def github_webhook(request: Request, background_tasks: BackgroundTasks):
    payload = await request.json()
    issue_request = await handle_github_webhook(payload)
    if issue_request:
        job_id = str(uuid.uuid4())
        jobs[job_id] = PipelineResult(
            job_id=job_id,
            status=PipelineStatus.PENDING,
            issue_text=issue_request.issue_text,
        )
        background_tasks.add_task(run_pipeline, job_id, issue_request)
        return {"job_id": job_id}
    return {"message": "Event ignored"}


@app.get("/api/jobs")
async def list_jobs(limit: int = 10):
    recent = list(jobs.values())[-limit:]
    return {"jobs": [j.model_dump() for j in reversed(recent)]}


@app.get("/api/download/{job_id}/bundle")
async def download_bundle(job_id: str):
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    job = jobs[job_id]
    return {
        "job_id": job_id,
        "issue": job.issue_text,
        "verdict": job.verdict,
        "patch": job.patch,
        "test_code": job.test_code,
        "logs": job.logs,
    }


async def run_pipeline(job_id: str, request: IssueRequest):
    pipeline = ReproducerPipeline(job_id=job_id, jobs=jobs)
    await pipeline.run(request)
