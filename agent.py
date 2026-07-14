"""
agent.py

Orchestrates the code review pipeline:
  1. Fetch PR diff via github_client
  2. Run static analysis on each changed Python file via static_analysis
  3. Send diff + static-analysis results to Groq (free cloud LLM) for AI review
  4. Combine everything into a structured review object
"""

import logging
import os
from dataclasses import dataclass, field
from typing import List, Optional

from groq import Groq

from github_client import PRDiff, ChangedFile, get_pr_diff, get_file_content
from static_analysis import Issue, analyze_python_code

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

@dataclass
class FileReview:
    """Review results for a single changed file."""
    filename: str
    status: str                       # added | modified | removed | renamed
    patch: Optional[str]
    static_issues: List[Issue] = field(default_factory=list)
    llm_review: str = ""              # Raw markdown from the LLM


@dataclass
class PRReview:
    """Complete review of a pull request."""
    repo_name: str
    pr_number: int
    pr_title: str
    pr_body: Optional[str]
    base_branch: str
    head_branch: str
    file_reviews: List[FileReview] = field(default_factory=list)
    overall_summary: str = ""


# ---------------------------------------------------------------------------
# LLM helpers
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """\
You are an expert software engineer conducting a thorough code review.
You will be given a unified diff of a file from a pull request, along with
any static analysis findings (from pylint and bandit) already detected.

Your job is to identify issues that the linters may have MISSED, such as:
- Logic errors and incorrect algorithm implementations
- Missed edge cases (empty inputs, None values, integer overflow, off-by-one, etc.)
- Code smells (duplicated logic, overly complex functions, poor naming, etc.)
- Security concerns not caught by bandit
- Performance issues
- Missing error handling or insufficient exception handling
- Concurrency / thread-safety issues
- Design-pattern violations

Respond ONLY with a structured markdown list. For each issue use this format:

**Line <N>** — `<SHORT_TITLE>` [Severity: HIGH | MEDIUM | LOW]
> <Description of the issue>
> **Suggested fix:** <Concrete recommendation>

If there are no additional issues beyond what the linters found, respond with:
> ✅ No additional issues found beyond the linter output.

Do NOT repeat issues already reported by the linters.
"""


def _build_user_prompt(file: ChangedFile, static_issues: List[Issue]) -> str:
    """Compose the prompt to send to the LLM for one file."""
    linter_section = ""
    if static_issues:
        lines = []
        for iss in static_issues:
            lines.append(
                f"- Line {iss.line} [{iss.severity.upper()}] ({iss.tool}/{iss.code}): {iss.message}"
            )
        linter_section = "### Linter Findings (already known)\n" + "\n".join(lines)
    else:
        linter_section = "### Linter Findings\nNo issues detected by pylint or bandit."

    patch_section = f"### Unified Diff\n```diff\n{file.patch}\n```" if file.patch else \
        "### Unified Diff\n*(no textual diff available — binary or empty file)*"

    return (
        f"## File: `{file.filename}` (status: {file.status})\n\n"
        f"{patch_section}\n\n"
        f"{linter_section}\n\n"
        "Please identify any issues **not already covered** by the linter findings above."
    )


def _call_llm(prompt: str, model: str = "") -> str:
    """
    Send a prompt to Groq and return the text response.
    Model defaults to GROQ_MODEL env var, then 'llama3-70b-8192'.
    """
    if not model:
        model = os.environ.get("GROQ_MODEL", "llama3-70b-8192")

    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        raise EnvironmentError(
            "GROQ_API_KEY environment variable is not set. "
            "Get a free key at https://console.groq.com"
        )

    client = Groq(api_key=api_key)
    logger.info("Calling Groq model '%s' ...", model)

    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user",   "content": prompt},
        ],
        max_tokens=2048,
        temperature=0.3,
    )
    return response.choices[0].message.content.strip()


# ---------------------------------------------------------------------------
# Main agent logic
# ---------------------------------------------------------------------------

def _is_python_file(filename: str) -> bool:
    return filename.endswith(".py")


def _fetch_file_content_from_patch(patch: Optional[str]) -> str:
    """
    Extract the added/context lines from a unified diff patch.

    This gives us *approximate* file content for static analysis.
    Lines starting with '+' (additions) and ' ' (context) are included.
    """
    if not patch:
        return ""
    lines = []
    for line in patch.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            lines.append(line[1:])  # strip leading '+'
        elif not line.startswith("-") and not line.startswith("\\"):
            lines.append(line)
    return "\n".join(lines)


def review_pr(repo_name: str, pr_number: int) -> PRReview:
    """
    Run the full code review pipeline on a pull request.

    Parameters
    ----------
    repo_name : str
        GitHub repository in ``owner/repo`` format.
    pr_number : int
        The pull request number.

    Returns
    -------
    PRReview
        Fully populated review object with static and LLM findings.
    """
    logger.info("Fetching PR #%d from %s …", pr_number, repo_name)
    pr_diff: PRDiff = get_pr_diff(repo_name, pr_number)

    review = PRReview(
        repo_name=pr_diff.repo_name,
        pr_number=pr_diff.pr_number,
        pr_title=pr_diff.pr_title,
        pr_body=pr_diff.pr_body,
        base_branch=pr_diff.base_branch,
        head_branch=pr_diff.head_branch,
    )

    python_files = [f for f in pr_diff.changed_files if _is_python_file(f.filename)]
    non_python_files = [f for f in pr_diff.changed_files if not _is_python_file(f.filename)]

    logger.info(
        "PR contains %d Python file(s) and %d non-Python file(s).",
        len(python_files),
        len(non_python_files),
    )

    # --- Non-Python files: record them but skip analysis ---
    for f in non_python_files:
        review.file_reviews.append(
            FileReview(
                filename=f.filename,
                status=f.status,
                patch=f.patch,
                static_issues=[],
                llm_review="*(Skipped — not a Python file)*",
            )
        )

    # --- Python files: full analysis ---
    for f in python_files:
        logger.info("Analysing '%s' ...", f.filename)

        # Fetch the FULL file from the PR head commit for accurate static analysis.
        # Fall back to reconstructing from the patch if the fetch fails.
        content = get_file_content(
            pr_diff.repo_name, f.filename, pr_diff.head_branch
        )
        if not content:
            logger.warning(
                "Could not fetch full content of '%s'; falling back to patch extraction.",
                f.filename,
            )
            content = _fetch_file_content_from_patch(f.patch)
        static_issues = analyze_python_code(content, f.filename)

        logger.info("Sending '%s' to LLM for review …", f.filename)
        prompt = _build_user_prompt(f, static_issues)
        try:
            llm_review = _call_llm(prompt)
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("LLM call failed for '%s': %s", f.filename, exc)
            llm_review = f"⚠️ LLM review unavailable: {exc}"

        review.file_reviews.append(
            FileReview(
                filename=f.filename,
                status=f.status,
                patch=f.patch,
                static_issues=static_issues,
                llm_review=llm_review,
            )
        )

    # --- Overall summary from LLM ---
    logger.info("Generating overall PR summary …")
    summary_prompt = (
        f"Pull Request: **{pr_diff.pr_title}**\n"
        f"Base: `{pr_diff.base_branch}` ← Head: `{pr_diff.head_branch}`\n\n"
        f"PR Description:\n{pr_diff.pr_body or '*(none)*'}\n\n"
        f"Files changed: {', '.join(f.filename for f in pr_diff.changed_files) or 'none'}\n\n"
        "Please write a concise 2-4 sentence overall summary of this pull request, "
        "noting its apparent purpose and any high-level concerns."
    )
    try:
        review.overall_summary = _call_llm(summary_prompt)
    except Exception as exc:  # pylint: disable=broad-except
        logger.error("LLM overall summary failed: %s", exc)
        review.overall_summary = f"⚠️ Overall summary unavailable: {exc}"

    return review
