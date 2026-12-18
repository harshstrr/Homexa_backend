
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any


def _get_sync_config() -> dict[str, Any]:
    """Read deployment configuration from Windows environment variables."""

    repo_path = os.getenv("HOMEXA_REPO_PATH")
    branch = os.getenv("HOMEXA_GIT_BRANCH", "main")
    service_name = os.getenv("HOMEXA_WINDOWS_SERVICE_NAME")

    if not repo_path:
        raise RuntimeError("HOMEXA_REPO_PATH is not configured.")

    if not re.fullmatch(r"[A-Za-z0-9._/-]+", branch):
        raise RuntimeError("Invalid Git branch name.")

    if service_name and not re.fullmatch(
        r"[A-Za-z0-9_.-]+", service_name
    ):
        raise RuntimeError("Invalid Windows service name.")

    path = Path(repo_path).resolve()

    if not path.is_dir():
        raise RuntimeError(f"Repository directory does not exist: {path}")

    if not (path / ".git").exists():
        raise RuntimeError("Configured directory is not a Git repository.")

    return {
        "repo_path": path,
        "branch": branch,
        "service_name": service_name,
    }


def _run(
    command: list[str],
    cwd: Path,
    timeout: int = 120,
) -> str:
    """Run a command without invoking a shell."""

    try:
        result = subprocess.run(
            command,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"Command timed out: {command[0]}"
        ) from exc
    except FileNotFoundError as exc:
        raise RuntimeError(
            f"Required executable not found: {command[0]}"
        ) from exc

    if result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(message or "Command failed.")

    return result.stdout.strip()


def get_sync_status() -> dict[str, Any]:
    """Inspect the local repository without changing it."""

    config = _get_sync_config()
    repo = config["repo_path"]

    branch = _run(
        ["git", "branch", "--show-current"],
        repo,
    )

    commit = _run(
        ["git", "rev-parse", "HEAD"],
        repo,
    )

    changes = _run(
        ["git", "status", "--porcelain"],
        repo,
    )

    return {
        "repository": str(repo),
        "branch": branch,
        "configured_branch": config["branch"],
        "current_commit": commit,
        "has_local_changes": bool(changes),
        "local_changes": changes.splitlines() if changes else [],
        "service_name": config["service_name"],
    }


def _schedule_windows_service_restart(service_name: str) -> None:
    """
    Start a detached PowerShell process to restart the Windows service.

    The detached process survives the Homexa service stopping itself.
    """

    if not re.fullmatch(r"[A-Za-z0-9_.-]+", service_name):
        raise RuntimeError("Invalid Windows service name.")

    command = (
        "Start-Sleep -Seconds 3; "
        f"Restart-Service -Name '{service_name}' -Force"
    )

    creation_flags = (
        subprocess.DETACHED_PROCESS
        | subprocess.CREATE_NEW_PROCESS_GROUP
    )

    try:
        subprocess.Popen(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-Command",
                command,
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=creation_flags,
        )
    except OSError as exc:
        raise RuntimeError(
            f"Could not schedule service restart: {exc}"
        ) from exc


def sync_from_github(
    restart_after_update: bool = True,
) -> dict[str, Any]:

    config = _get_sync_config()

    repo = config["repo_path"]
    branch = config["branch"]
    service_name = config["service_name"]

    before = get_sync_status()

    if before["has_local_changes"]:
        raise RuntimeError(
            "Update cancelled: local repository changes exist. "
            "Commit, stash or safely back them up first."
        )

    current_branch = before["branch"]

    if current_branch != branch:
        raise RuntimeError(
            f"Repository is on '{current_branch}', "
            f"but configured branch is '{branch}'."
        )

    # Fetch the configured branch from origin.
    _run(
        ["git", "fetch", "--prune", "origin", branch],
        repo,
        timeout=300,
    )

    # Ensure the local branch can only move forward.
    counts = _run(
        [
            "git",
            "rev-list",
            "--left-right",
            "--count",
            f"HEAD...origin/{branch}",
        ],
        repo,
    )

    ahead_text, behind_text = counts.split()

    ahead = int(ahead_text)
    behind = int(behind_text)

    if ahead > 0:
        raise RuntimeError(
            "Local branch contains commits not present on GitHub. "
            "Automatic update cancelled."
        )

    if behind == 0:
        return {
            "success": True,
            "updated": False,
            "message": "Homexa is already up to date.",
            "current_commit": before["current_commit"],
            "restart_scheduled": False,
        }

    # Fast-forward only; never overwrite local history.
    _run(
        ["git", "merge", "--ff-only", f"origin/{branch}"],
        repo,
        timeout=300,
    )

    new_commit = _run(
        ["git", "rev-parse", "HEAD"],
        repo,
    )

    # Install dependencies using the same Python interpreter.
    requirements = repo / "requirements.txt"

    if requirements.exists():
        _run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "-r",
                str(requirements),
            ],
            repo,
            timeout=900,
        )

    restart_scheduled = False

    if restart_after_update:
        if not service_name:
            raise RuntimeError(
                "Code updated, but HOMEXA_WINDOWS_SERVICE_NAME "
                "is not configured. Restart manually."
            )

        _schedule_windows_service_restart(service_name)
        restart_scheduled = True

    return {
        "success": True,
        "updated": True,
        "message": "Homexa code updated successfully.",
        "previous_commit": before["current_commit"],
        "current_commit": new_commit,
        "commits_behind": behind,
        "restart_scheduled": restart_scheduled,
    }
