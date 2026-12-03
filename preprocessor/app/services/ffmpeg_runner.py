from __future__ import annotations

from dataclasses import dataclass
import subprocess


@dataclass(frozen=True, slots=True)
class CommandExecutionResult:
    stdout: str
    stderr: str


def run_command(command: list[str], *, missing_binary_message: str, failure_prefix: str) -> CommandExecutionResult:
    try:
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
    except FileNotFoundError as exc:
        raise RuntimeError(missing_binary_message) from exc

    if completed.returncode != 0:
        stderr = completed.stderr.strip() or completed.stdout.strip() or "unknown command error"
        raise RuntimeError(f"{failure_prefix}: {stderr}")

    return CommandExecutionResult(stdout=completed.stdout or "", stderr=completed.stderr or "")
