"""
api.py

FastAPI web service for the Code Review Agent.

Endpoints
---------
GET  /health          — liveness check
POST /review          — run a review synchronously, return markdown
POST /review/async    — start a background review, return job_id
GET  /review/{job_id} — poll job status + retrieve result

Environment variables
---------------------
GITHUB_TOKEN   — GitHub personal access token (required)
OLLAMA_MODEL   — Ollama model name (default: llama3.2)
OLLAMA_HOST    — Ollama base URL (default: http://localhost:11434)
"""

import time
import uuid
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

from groq import Groq
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.responses import PlainTextResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agent import review_pr, PRReview
from output import format_review
from github_client import (
    GitHubClientError,
    InvalidTokenError,
    RepoNotFoundError,
    PRNotFoundError,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Code Review Agent",
    description=(
        "Automatically reviews GitHub pull requests using static analysis "
        "(pylint + bandit) and a local Ollama LLM."
    ),
    version="1.0.0",
)

# Allow browser requests from the UI
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve the frontend static files
_static_dir = Path(__file__).parent / "static"
if _static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(_static_dir)), name="static")


@app.get("/", include_in_schema=False)
def serve_ui():
    """Serve the web UI."""
    index = _static_dir / "index.html"
    if index.exists():
        return FileResponse(str(index))
    return {"message": "Code Review Agent API. See /docs for the API reference."}

# ---------------------------------------------------------------------------
# In-memory job store  (for async reviews)
# ---------------------------------------------------------------------------

class JobStatus:
    PENDING   = "pending"
    RUNNING   = "running"
    DONE      = "done"
    ERROR     = "error"


class Job:
    def __init__(self, repo: str, pr_number: int):
        self.id          = str(uuid.uuid4())
        self.repo        = repo
        self.pr_number   = pr_number
        self.status      = JobStatus.PENDING
        self.created_at  = datetime.now(timezone.utc).isoformat()
        self.finished_at: Optional[str] = None
        self.duration_s: Optional[float] = None
        self.markdown: Optional[str] = None
        self.error: Optional[str] = None
        self.files_reviewed: int = 0
        self.total_issues: int = 0


_jobs: Dict[str, Job] = {}
_executor = ThreadPoolExecutor(max_workers=4)


# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------

class ReviewRequest(BaseModel):
    repo: str       = Field(..., example="psf/requests",  description="owner/repo")
    pr_number: int  = Field(..., example=6700,            description="Pull request number")


class ReviewResponse(BaseModel):
    repo: str
    pr_number: int
    markdown: str
    files_reviewed: int
    total_issues: int
    duration_seconds: float


class AsyncJobResponse(BaseModel):
    job_id: str
    status: str
    message: str


class JobStatusResponse(BaseModel):
    job_id: str
    status: str
    repo: str
    pr_number: int
    created_at: str
    finished_at: Optional[str]
    duration_seconds: Optional[float]
    files_reviewed: Optional[int]
    total_issues: Optional[int]
    markdown: Optional[str]
    error: Optional[str]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _run_review(repo: str, pr_number: int):
    """Run the review pipeline and return (PRReview, duration_seconds)."""
    t0 = time.perf_counter()
    pr_review = review_pr(repo, pr_number)
    duration = round(time.perf_counter() - t0, 2)
    return pr_review, duration


def _map_github_error(exc: GitHubClientError) -> HTTPException:
    if isinstance(exc, InvalidTokenError):
        return HTTPException(status_code=401, detail=str(exc))
    if isinstance(exc, RepoNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, PRNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    return HTTPException(status_code=502, detail=str(exc))


# ---------------------------------------------------------------------------
# Background job runner
# ---------------------------------------------------------------------------

def _run_job(job: Job):
    job.status = JobStatus.RUNNING
    try:
        pr_review, duration = _run_review(job.repo, job.pr_number)
        job.markdown      = format_review(pr_review)
        job.files_reviewed = len(pr_review.file_reviews)
        job.total_issues  = sum(len(fr.static_issues) for fr in pr_review.file_reviews)
        job.duration_s    = duration
        job.status        = JobStatus.DONE
    except GitHubClientError as exc:
        job.status = JobStatus.ERROR
        job.error  = str(exc)
    except Exception as exc:  # pylint: disable=broad-except
        job.status = JobStatus.ERROR
        job.error  = f"Unexpected error: {exc}"
    finally:
        job.finished_at = datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/health", summary="Health check")
def health():
    """
    Returns service status and whether Groq API key is configured.
    """
    import os
    groq_key = os.environ.get("GROQ_API_KEY", "")
    groq_ok = False
    if groq_key:
        try:
            client = Groq(api_key=groq_key)
            client.models.list()
            groq_ok = True
        except Exception:  # pylint: disable=broad-except
            pass

    return {
        "status": "ok",
        "llm_backend": "groq",
        "groq": "configured" if groq_ok else "missing or invalid GROQ_API_KEY",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.post("/review", response_model=ReviewResponse, summary="Synchronous review")
def review_sync(req: ReviewRequest):
    """
    Run a full code review and wait for the result.
    Returns the markdown report and summary statistics.

    ⚠️ This can take 1-5 minutes depending on the number of files and LLM speed.
    For large PRs, prefer POST /review/async.
    """
    try:
        pr_review, duration = _run_review(req.repo, req.pr_number)
    except GitHubClientError as exc:
        raise _map_github_error(exc) from exc
    except EnvironmentError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    markdown = format_review(pr_review)
    return ReviewResponse(
        repo=req.repo,
        pr_number=req.pr_number,
        markdown=markdown,
        files_reviewed=len(pr_review.file_reviews),
        total_issues=sum(len(fr.static_issues) for fr in pr_review.file_reviews),
        duration_seconds=duration,
    )


@app.get("/review/markdown", response_class=PlainTextResponse, summary="Review as plain markdown")
def review_markdown(repo: str, pr_number: int):
    """
    Same as POST /review but returns raw markdown text (easier for curl).

    Example:
        curl "http://localhost:8000/review/markdown?repo=psf/requests&pr_number=6700"
    """
    try:
        pr_review, _ = _run_review(repo, pr_number)
    except GitHubClientError as exc:
        raise _map_github_error(exc) from exc
    return format_review(pr_review)


@app.post("/review/async", response_model=AsyncJobResponse, status_code=202,
          summary="Async review (background)")
def review_async(req: ReviewRequest, background_tasks: BackgroundTasks):
    """
    Start a review in the background and immediately return a job_id.
    Poll GET /review/{job_id} to check status and retrieve the result.
    """
    job = Job(repo=req.repo, pr_number=req.pr_number)
    _jobs[job.id] = job
    background_tasks.add_task(_run_job, job)
    return AsyncJobResponse(
        job_id=job.id,
        status=job.status,
        message=f"Review started. Poll GET /review/{job.id} for status.",
    )


@app.get("/review/{job_id}", response_model=JobStatusResponse, summary="Get async job result")
def get_job(job_id: str):
    """
    Check the status of an async review job.
    When status == 'done', the 'markdown' field contains the full report.
    """
    job = _jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
    return JobStatusResponse(
        job_id=job.id,
        status=job.status,
        repo=job.repo,
        pr_number=job.pr_number,
        created_at=job.created_at,
        finished_at=job.finished_at,
        duration_seconds=job.duration_s,
        files_reviewed=job.files_reviewed if job.status == JobStatus.DONE else None,
        total_issues=job.total_issues if job.status == JobStatus.DONE else None,
        markdown=job.markdown,
        error=job.error,
    )
