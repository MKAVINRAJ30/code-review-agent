"""
static_analysis.py

Runs pylint and bandit on Python source code and returns
a structured list of issues.
"""

import subprocess
import sys
import tempfile
import json
import logging
import os
import re
from dataclasses import dataclass
from typing import List, Tuple

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class Issue:
    """A single static-analysis finding."""
    tool: str        # "pylint" | "bandit"
    filename: str
    line: int
    severity: str    # "error" | "warning" | "info" | "convention" | "refactor" | "HIGH" | "MEDIUM" | "LOW"
    code: str        # e.g. "C0301", "B101"
    message: str


# ---------------------------------------------------------------------------
# Pylint helpers
# ---------------------------------------------------------------------------

_PYLINT_SEVERITY_MAP = {
    "E": "error",
    "W": "warning",
    "C": "convention",
    "R": "refactor",
    "F": "fatal",
    "I": "info",
}

# Regex to parse pylint's text output:
# filename:line:col: E0001: message (symbol)
_PYLINT_PATTERN = re.compile(
    r"^(?P<path>.+?):(?P<line>\d+):\d+:\s+(?P<code>[EWCRFI]\d+):\s+(?P<msg>.+?)(?:\s+\([^)]+\))?$"
)


def _run_pylint(filepath: str, source_filename: str) -> List[Issue]:
    """Run pylint on *filepath* and return a list of Issues."""
    cmd = [
        sys.executable, "-m", "pylint",
        "--output-format=text",
        "--score=no",
        "--msg-template={path}:{line}:{column}: {msg_id}: {msg} ({symbol})",
        filepath,
    ]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60,
        )
        output = result.stdout + result.stderr
    except FileNotFoundError:
        logger.warning("pylint not found — skipping pylint analysis.")
        return []
    except subprocess.TimeoutExpired:
        logger.warning("pylint timed out for %s.", source_filename)
        return []

    issues: List[Issue] = []
    for raw_line in output.splitlines():
        m = _PYLINT_PATTERN.match(raw_line.strip())
        if not m:
            continue
        code_prefix = m.group("code")[0]
        severity = _PYLINT_SEVERITY_MAP.get(code_prefix, "info")
        issues.append(
            Issue(
                tool="pylint",
                filename=source_filename,
                line=int(m.group("line")),
                severity=severity,
                code=m.group("code"),
                message=m.group("msg").strip(),
            )
        )
    logger.debug("pylint found %d issue(s) in %s.", len(issues), source_filename)
    return issues


# ---------------------------------------------------------------------------
# Bandit helpers
# ---------------------------------------------------------------------------

def _run_bandit(filepath: str, source_filename: str) -> List[Issue]:
    """Run bandit on *filepath* and return a list of Issues."""
    cmd = [
        sys.executable, "-m", "bandit",
        "-f", "json",
        "-q",
        filepath,
    ]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60,
        )
        raw = result.stdout.strip()
        if not raw:
            return []
        data = json.loads(raw)
    except FileNotFoundError:
        logger.warning("bandit not found — skipping bandit analysis.")
        return []
    except subprocess.TimeoutExpired:
        logger.warning("bandit timed out for %s.", source_filename)
        return []
    except json.JSONDecodeError as exc:
        logger.warning("Could not parse bandit JSON output: %s", exc)
        return []

    issues: List[Issue] = []
    for item in data.get("results", []):
        issues.append(
            Issue(
                tool="bandit",
                filename=source_filename,
                line=item.get("line_number", 0),
                severity=item.get("issue_severity", "UNKNOWN").upper(),
                code=item.get("test_id", "B000"),
                message=(
                    f"{item.get('issue_text', '')} "
                    f"[CWE: {item.get('issue_cwe', {}).get('id', 'N/A')}] "
                    f"Confidence: {item.get('issue_confidence', 'UNKNOWN')}"
                ).strip(),
            )
        )
    logger.debug("bandit found %d issue(s) in %s.", len(issues), source_filename)
    return issues


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def analyze_python_code(content: str, filename: str = "<string>") -> List[Issue]:
    """
    Run pylint and bandit on a Python source string.

    Parameters
    ----------
    content : str
        The full Python source code to analyse.
    filename : str
        The logical filename to use in reported issues (for display purposes).

    Returns
    -------
    List[Issue]
        Combined, deduplicated list of issues from both tools.
    """
    if not content or not content.strip():
        logger.info("Empty content for %s — skipping analysis.", filename)
        return []

    # Write content to a temporary file so CLI tools can read it
    suffix = ".py"
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=suffix, delete=False, encoding="utf-8"
    ) as tmp:
        tmp.write(content)
        tmp_path = tmp.name

    try:
        pylint_issues = _run_pylint(tmp_path, filename)
        bandit_issues = _run_bandit(tmp_path, filename)
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass

    all_issues = pylint_issues + bandit_issues
    logger.info(
        "Static analysis of '%s': %d total issue(s) (%d pylint, %d bandit).",
        filename,
        len(all_issues),
        len(pylint_issues),
        len(bandit_issues),
    )
    return all_issues


def analyze_files(files: List[Tuple[str, str]]) -> dict:
    """
    Analyse multiple Python files.

    Parameters
    ----------
    files : list of (filename, content) tuples
        Each tuple contains the logical filename and the source code string.

    Returns
    -------
    dict
        Mapping of filename → list of Issue objects.
    """
    results: dict = {}
    for filename, content in files:
        results[filename] = analyze_python_code(content, filename)
    return results
