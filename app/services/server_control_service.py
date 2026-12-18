
import os
import platform
import subprocess
from typing import Literal


ShutdownAction = Literal["restart", "shutdown"]


def is_windows_host() -> bool:
    """Check whether Homexa is running on Windows."""

    return os.name == "nt"


def _run_shutdown_command(
    arguments: list[str],
) -> dict:
    """Execute a Windows shutdown command without using a shell."""

    if not is_windows_host():
        raise RuntimeError(
            "Server control is supported only on Windows hosts."
        )

    try:
        result = subprocess.run(
            ["shutdown.exe", *arguments],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            shell=False,
        )

    except FileNotFoundError as exc:
        raise RuntimeError(
            "Windows shutdown utility was not found."
        ) from exc

    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            "Windows shutdown command timed out."
        ) from exc

    if result.returncode != 0:
        message = (
            result.stderr.strip()
            or result.stdout.strip()
            or "Windows rejected the shutdown command."
        )

        raise RuntimeError(message)

    return {
        "success": True,
        "message": result.stdout.strip() or "Command accepted by Windows.",
    }


def schedule_server_action(
    action: ShutdownAction,
    delay_seconds: int = 30,
    reason: str = "Homexa administrator requested server control",
) -> dict:
    """
    Schedule a Windows shutdown or restart.

    A delay gives the administrator time to cancel the operation.
    """

    if action not in ("restart", "shutdown"):
        raise ValueError("Action must be restart or shutdown.")

    if not 15 <= delay_seconds <= 300:
        raise ValueError(
            "Delay must be between 15 and 300 seconds."
        )

    if not reason.strip():
        raise ValueError("A reason is required.")

    # Keep the comment short and remove control characters.
    safe_reason = " ".join(reason.split())[:200]

    arguments = [
        "/r" if action == "restart" else "/s",
        "/t",
        str(delay_seconds),
        "/c",
        safe_reason,
    ]

    result = _run_shutdown_command(arguments)

    result.update({
        "action": action,
        "delay_seconds": delay_seconds,
        "cancel_command_available": True,
    })

    return result


def restart_server(
    delay_seconds: int = 30,
    reason: str = "Homexa administrator requested restart",
) -> dict:
    """Schedule a Windows restart."""

    return schedule_server_action(
        action="restart",
        delay_seconds=delay_seconds,
        reason=reason,
    )


def shutdown_server(
    delay_seconds: int = 30,
    reason: str = "Homexa administrator requested shutdown",
) -> dict:
    """Schedule a Windows shutdown."""

    return schedule_server_action(
        action="shutdown",
        delay_seconds=delay_seconds,
        reason=reason,
    )


def cancel_server_action() -> dict:
    """Cancel a pending Windows shutdown or restart."""

    result = _run_shutdown_command(["/a"])

    result["message"] = (
        "Pending shutdown or restart cancellation requested."
    )

    return result


def get_server_control_info() -> dict:
    """Return local host information and control availability."""

    windows = is_windows_host()

    return {
        "hostname": platform.node(),
        "operating_system": platform.platform(),
        "is_windows": windows,
        "control_available": windows,
        "supported_actions": (
            ["restart", "shutdown", "cancel"]
            if windows
            else []
        ),
    }
