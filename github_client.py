"""
github_client.py

Connects to a public GitHub repository via PyGithub,
fetches the list of changed files and their diffs for a given PR.
"""

import os
import logging
from dataclasses import dataclass, field
from typing import List, Optional

from github import Github, GithubException, UnknownObjectException, BadCredentialsException

logger = logging.getLogger(__name__)


@dataclass
class ChangedFile:
    """Represents a file changed in a pull request."""
    filename: str
    status: str          # added | modified | removed | renamed
    patch: Optional[str] # unified diff patch; None for binary files
    additions: int
    deletions: int
    raw_url: Optional[str] = None
    previous_filename: Optional[str] = None


@dataclass
class PRDiff:
    """Aggregates all changed files for a pull request."""
    repo_name: str
    pr_number: int
    pr_title: str
    pr_body: Optional[str]
    base_branch: str
    head_branch: str
    changed_files: List[ChangedFile] = field(default_factory=list)


class GitHubClientError(Exception):
    """Base exception for GitHub client errors."""


class InvalidTokenError(GitHubClientError):
    """Raised when the GitHub token is missing or invalid."""


class RepoNotFoundError(GitHubClientError):
    """Raised when the repository cannot be found."""


class PRNotFoundError(GitHubClientError):
    """Raised when the pull request cannot be found."""


def get_pr_diff(repo_name: str, pr_number: int) -> PRDiff:
    """
    Fetch the diff of a pull request from GitHub.

    Parameters
    ----------
    repo_name : str
        Full repository name in ``owner/repo`` format.
    pr_number : int
        The pull request number.

    Returns
    -------
    PRDiff
        Structured object containing the PR metadata and changed files.

    Raises
    ------
    InvalidTokenError
        If GITHUB_TOKEN is missing or rejected by GitHub.
    RepoNotFoundError
        If the repository does not exist or is not accessible.
    PRNotFoundError
        If the PR number does not exist in the repository.
    GitHubClientError
        For any other GitHub API error.
    """
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise InvalidTokenError(
            "Environment variable GITHUB_TOKEN is not set. "
            "Export a valid GitHub personal access token before running."
        )

    try:
        gh = Github(token)
        # Validate credentials by calling the API
        _ = gh.get_user().login
    except BadCredentialsException as exc:
        raise InvalidTokenError(
            f"The provided GITHUB_TOKEN is invalid or has been revoked: {exc}"
        ) from exc
    except GithubException as exc:
        raise GitHubClientError(f"GitHub API error during authentication: {exc}") from exc

    # --- Fetch repository ---
    try:
        repo = gh.get_repo(repo_name)
    except UnknownObjectException as exc:
        raise RepoNotFoundError(
            f"Repository '{repo_name}' not found or is not accessible with the current token."
        ) from exc
    except GithubException as exc:
        raise GitHubClientError(
            f"GitHub API error while fetching repository '{repo_name}': {exc}"
        ) from exc

    # --- Fetch pull request ---
    try:
        pr = repo.get_pull(pr_number)
    except UnknownObjectException as exc:
        raise PRNotFoundError(
            f"Pull request #{pr_number} not found in repository '{repo_name}'."
        ) from exc
    except GithubException as exc:
        raise GitHubClientError(
            f"GitHub API error while fetching PR #{pr_number}: {exc}"
        ) from exc

    # --- Collect changed files ---
    changed_files: List[ChangedFile] = []
    try:
        for file in pr.get_files():
            changed_files.append(
                ChangedFile(
                    filename=file.filename,
                    status=file.status,
                    patch=getattr(file, "patch", None),
                    additions=file.additions,
                    deletions=file.deletions,
                    raw_url=file.raw_url,
                    previous_filename=getattr(file, "previous_filename", None),
                )
            )
    except GithubException as exc:
        raise GitHubClientError(
            f"GitHub API error while fetching changed files for PR #{pr_number}: {exc}"
        ) from exc

    logger.info(
        "Fetched PR #%d from '%s': %d changed file(s).",
        pr_number,
        repo_name,
        len(changed_files),
    )

    return PRDiff(
        repo_name=repo_name,
        pr_number=pr_number,
        pr_title=pr.title,
        pr_body=pr.body,
        base_branch=pr.base.ref,
        head_branch=pr.head.ref,
        changed_files=changed_files,
    )


def get_file_content(repo_name: str, filename: str, ref: str) -> Optional[str]:
    """
    Fetch the full decoded content of a file at a specific git ref.

    Parameters
    ----------
    repo_name : str
        Full repository name in ``owner/repo`` format.
    filename : str
        Path to the file within the repository.
    ref : str
        Git ref (branch name, tag, or commit SHA) to fetch from.

    Returns
    -------
    str or None
        Decoded file content, or None if the file cannot be fetched
        (e.g. binary file, file too large, or removed file).
    """
    token = os.environ.get("GITHUB_TOKEN", "")
    try:
        gh = Github(token)
        repo = gh.get_repo(repo_name)
        contents = repo.get_contents(filename, ref=ref)
        # get_contents can return a list for directories — guard against that
        if isinstance(contents, list):
            return None
        return contents.decoded_content.decode("utf-8", errors="replace")
    except GithubException as exc:
        logger.warning(
            "Could not fetch full content of '%s' at ref '%s': %s",
            filename, ref, exc,
        )
        return None
    except Exception as exc:  # pylint: disable=broad-except
        logger.warning("Unexpected error fetching '%s': %s", filename, exc)
        return None
