"""
main.py

Entry point for the Code Review Agent.

Usage
-----
    python main.py <owner/repo> <pr_number> [--save <output_file>]

Environment variables
---------------------
    GITHUB_TOKEN      GitHub personal access token (required)
    ANTHROPIC_API_KEY Anthropic API key (required)

Examples
--------
    python main.py psf/requests 6700
    python main.py psf/requests 6700 --save review.md
"""

import argparse
import io
import logging
import sys

# --- Ensure stdout/stderr can handle Unicode (emoji, etc.) on Windows ---
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from agent import review_pr
from github_client import GitHubClientError, InvalidTokenError, RepoNotFoundError, PRNotFoundError
from output import print_review, save_review

# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Code Review Agent — fetches a GitHub PR diff, "
                    "runs static analysis, and sends it to Claude for review.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "repo",
        metavar="OWNER/REPO",
        help="GitHub repository in owner/repo format (e.g. psf/requests)",
    )
    parser.add_argument(
        "pr_number",
        metavar="PR_NUMBER",
        type=int,
        help="Pull request number to review",
    )
    parser.add_argument(
        "--save",
        metavar="FILE",
        default=None,
        help="Save the markdown review to this file in addition to printing",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity (default: INFO)",
    )
    return parser.parse_args(argv)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(argv=None):
    args = parse_args(argv)

    # Apply log level from CLI
    logging.getLogger().setLevel(getattr(logging, args.log_level))

    repo_name  = args.repo
    pr_number  = args.pr_number
    save_path  = args.save

    print(f"\n[*] Starting code review for PR #{pr_number} in '{repo_name}' ...\n")

    # --- Run the review pipeline ---
    try:
        pr_review = review_pr(repo_name, pr_number)
    except InvalidTokenError as exc:
        logger.error("Token error: %s", exc)
        print(f"\n[ERROR] Authentication failed:\n   {exc}", file=sys.stderr)
        sys.exit(1)
    except RepoNotFoundError as exc:
        logger.error("Repo not found: %s", exc)
        print(f"\n[ERROR] Repository not found:\n   {exc}", file=sys.stderr)
        sys.exit(1)
    except PRNotFoundError as exc:
        logger.error("PR not found: %s", exc)
        print(f"\n[ERROR] Pull request not found:\n   {exc}", file=sys.stderr)
        sys.exit(1)
    except GitHubClientError as exc:
        logger.error("GitHub API error: %s", exc)
        print(f"\n[ERROR] GitHub error:\n   {exc}", file=sys.stderr)
        sys.exit(1)
    except EnvironmentError as exc:
        logger.error("Environment error: %s", exc)
        print(f"\n[ERROR] Environment configuration issue:\n   {exc}", file=sys.stderr)
        sys.exit(1)

    # --- Output ---
    print("\n" + "=" * 70 + "\n")
    print_review(pr_review)

    if save_path:
        save_review(pr_review, save_path)

    return 0


if __name__ == "__main__":
    sys.exit(main())
