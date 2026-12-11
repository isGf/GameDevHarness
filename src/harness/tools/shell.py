from __future__ import annotations

import asyncio
import os
import signal
import subprocess
import sys
from contextlib import suppress

from pydantic import BaseModel, Field

from harness.safety.policy import SafetyPolicy
from harness.tools.registry import ToolRegistry

_WINDOWS_GATE = (
    "import subprocess, sys; "
    "sys.exit(subprocess.call(sys.argv[1], shell=True) if sys.stdin.buffer.read(1) == b'1' else 1)"
)


class RunCommandArgs(BaseModel):
    command: str = Field(description="Shell command to execute inside the workspace.")
    timeout_seconds: int = Field(
        default=30, ge=1, le=300, description="Maximum execution time in seconds."
    )


def register_shell_tools(registry: ToolRegistry, policy: SafetyPolicy) -> None:
    """Register shell command execution tool."""

    @registry.register(
        name="run_command",
        description="Execute a shell command in the workspace root directory.",
        args_model=RunCommandArgs,
        risk_level="exec",
    )
    async def run_command(args: RunCommandArgs) -> str:
        options = {
            "cwd": str(policy.workspace_root),
            "stdout": asyncio.subprocess.PIPE,
            "stderr": asyncio.subprocess.PIPE,
        }
        job = None
        proc = None
        launch = None
        try:
            if sys.platform == "win32":
                from harness.tools.windows_job import WindowsJob

                job = WindowsJob()
                gate_cmd = (
                    [sys.executable, "--shell-gate", args.command]
                    if getattr(sys, "frozen", False)
                    else [sys.executable, "-I", "-S", "-c", _WINDOWS_GATE, args.command]
                )
                launch = asyncio.create_task(asyncio.create_subprocess_exec(
                    *gate_cmd,
                    stdin=asyncio.subprocess.PIPE,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                    **options,
                ))
            else:
                launch = asyncio.create_task(
                    asyncio.create_subprocess_shell(args.command, start_new_session=True, **options)
                )
            proc = await asyncio.shield(launch)
            if job:
                job.assign(proc.pid)
            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                proc.communicate(b"1" if job else None), timeout=args.timeout_seconds
            )
        except asyncio.TimeoutError:
            return f"Command timed out after {args.timeout_seconds}s: {args.command}"
        finally:
            if job:
                job.close()
            if proc is None and launch is not None:
                with suppress(OSError):
                    proc = await launch
            if proc is not None:
                with suppress(ProcessLookupError):
                    if sys.platform != "win32":
                        os.killpg(proc.pid, signal.SIGKILL)
                    elif proc.returncode is None:
                        proc.kill()
                await proc.wait()

        stdout = stdout_bytes.decode("utf-8", errors="replace").strip()
        stderr = stderr_bytes.decode("utf-8", errors="replace").strip()

        parts = [f"Exit code: {proc.returncode}"]
        if stdout:
            parts.append(f"STDOUT:\n{stdout}")
        if stderr:
            parts.append(f"STDERR:\n{stderr}")
        return "\n\n".join(parts)
