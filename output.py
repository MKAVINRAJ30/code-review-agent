"""
output.py

Formats a PRReview object into a readable Markdown report.
"""

from datetime import datetime
from typing import List

from agent import PRReview, FileReview
from static_analysis import Issue

# ---------------------------------------------------------------------------
# Severity styling helpers
# ---------------------------------------------------------------------------

_SEVERITY_EMOJI = {
    # pylint severities
    "fatal":       "🔴",
    "error":       "🔴",
    "warning":     "🟡",
    "convention":  "🔵",
    "refactor":    "🟣",
    "info":        "⚪",
    # bandit severities
    "HIGH":        "🔴",
    "MEDIUM":      "🟡",
    "LOW":         "🟢",
    # fallback
    "UNKNOWN":     "⚪",
}


def _severity_badge(severity: str) -> str:
    emoji = _SEVERITY_EMOJI.get(severity, _SEVERITY_EMOJI.get(severity.upper(), "⚪"))
    return f"{emoji} **{severity.upper()}**"


# ---------------------------------------------------------------------------
# Section renderers
# ---------------------------------------------------------------------------

def _render_static_issues(issues: List[Issue]) -> str:
    if not issues:
        return "> ✅ No static-analysis issues detected.\n"

    lines = ["| Tool | Line | Severity | Code | Message |",
             "|------|------|----------|------|---------|"]
    for iss in sorted(issues, key=lambda i: i.line):
        emoji = _SEVERITY_EMOJI.get(iss.severity, "⚪")
        lines.append(
            f"| `{iss.tool}` | {iss.line} | {emoji} {iss.severity.upper()} "
            f"| `{iss.code}` | {iss.message} |"
        )
    return "\n".join(lines) + "\n"


def _render_file_review(file_review: FileReview) -> str:
    status_badge = {
        "added":    "🟩 added",
        "modified": "🟦 modified",
        "removed":  "🟥 removed",
        "renamed":  "🟧 renamed",
    }.get(file_review.status, file_review.status)

    sections = []

    # --- Header ---
    sections.append(f"## 📄 `{file_review.filename}` — {status_badge}\n")

    # --- Diff (collapsed) ---
    if file_review.patch:
        sections.append("<details>")
        sections.append(f"<summary>Show diff ({file_review.patch.count(chr(10))+1} lines)</summary>\n")
        sections.append(f"```diff\n{file_review.patch}\n```")
        sections.append("</details>\n")

    # --- Static analysis ---
    sections.append("### 🔍 Static Analysis (pylint + bandit)\n")
    sections.append(_render_static_issues(file_review.static_issues))

    # --- LLM review ---
    sections.append("### 🤖 AI Review (Claude)\n")
    if file_review.llm_review:
        sections.append(file_review.llm_review)
    else:
        sections.append("> *(No AI review available)*")
    sections.append("")

    return "\n".join(sections)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def format_review(review: PRReview) -> str:
    """
    Convert a PRReview into a formatted Markdown string.

    Parameters
    ----------
    review : PRReview
        The structured review produced by agent.review_pr().

    Returns
    -------
    str
        Full Markdown document ready for printing or saving.
    """
    parts: List[str] = []

    # ---- Title block -------------------------------------------------------
    parts.append(f"# 🔎 Code Review: PR #{review.pr_number} — {review.pr_title}\n")
    parts.append(f"> **Repository:** `{review.repo_name}`  ")
    parts.append(f"> **Base ← Head:** `{review.base_branch}` ← `{review.head_branch}`  ")
    parts.append(f"> **Generated:** {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}\n")
    parts.append("---\n")

    # ---- PR description ----------------------------------------------------
    if review.pr_body and review.pr_body.strip():
        parts.append("## 📝 PR Description\n")
        parts.append(review.pr_body.strip())
        parts.append("\n---\n")

    # ---- Overall summary ---------------------------------------------------
    parts.append("## 💡 Overall Summary\n")
    parts.append(review.overall_summary or "*(No summary available)*")
    parts.append("\n---\n")

    # ---- Statistics --------------------------------------------------------
    total_static = sum(len(fr.static_issues) for fr in review.file_reviews)
    python_files = [fr for fr in review.file_reviews if fr.filename.endswith(".py")]
    other_files  = [fr for fr in review.file_reviews if not fr.filename.endswith(".py")]

    parts.append("## 📊 Review Statistics\n")
    parts.append(f"| Metric | Count |")
    parts.append(f"|--------|-------|")
    parts.append(f"| Total files changed | {len(review.file_reviews)} |")
    parts.append(f"| Python files analysed | {len(python_files)} |")
    parts.append(f"| Other files | {len(other_files)} |")
    parts.append(f"| Total static-analysis issues | {total_static} |")
    parts.append("\n---\n")

    # ---- Per-file reviews --------------------------------------------------
    parts.append("## 📁 File-by-File Review\n")

    for fr in review.file_reviews:
        parts.append(_render_file_review(fr))
        parts.append("---\n")

    # ---- Footer ------------------------------------------------------------
    parts.append(
        "_Review generated by the Code Review Agent using "
        "pylint, bandit, and Ollama (deepseek-coder)._"
    )

    return "\n".join(parts)


def print_review(review: PRReview) -> None:
    """Print the formatted Markdown review to stdout."""
    print(format_review(review))


def save_review(review: PRReview, filepath: str) -> None:
    """Save the formatted Markdown review to a file."""
    content = format_review(review)
    with open(filepath, "w", encoding="utf-8") as fh:
        fh.write(content)
    print(f"[OK] Review saved to: {filepath}")
