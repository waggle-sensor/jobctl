"""
Python wrapper around the sesctl CLI binary.

Provides a Pythonic interface to the Waggle Edge Scheduler CLI.
"""

import logging
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class SesCtlResult:
    """Result from a sesctl command."""

    success: bool
    stdout: str
    stderr: str
    return_code: int
    command: list[str]

    def __bool__(self) -> bool:
        return self.success


class SesCtlError(Exception):
    """Exception raised when sesctl command fails."""

    def __init__(self, result: SesCtlResult):
        self.result = result
        message = f"sesctl command failed: {' '.join(result.command)}\n"
        if result.stderr:
            message += f"stderr: {result.stderr}\n"
        if result.stdout:
            message += f"stdout: {result.stdout}"
        super().__init__(message)


class SesCtl:
    """Python wrapper around the sesctl CLI binary."""

    def __init__(self, binary_path: str, host: str, token: str):
        """
        Initialize sesctl wrapper.

        Args:
            binary_path: Path to the sesctl binary executable.
            host: Waggle Edge Scheduler server URL (e.g., https://es.sagecontinuum.org)
            token: Authentication token.
        """
        self.binary_path = Path(binary_path)
        self.host = host
        self.token = token

        if not self.binary_path.exists():
            raise FileNotFoundError(f"sesctl binary not found: {binary_path}")

    def _run(
        self,
        args: list[str],
        check: bool = True,
        timeout: Optional[int] = 60,
    ) -> SesCtlResult:
        """
        Execute a sesctl command.

        Args:
            args: Command arguments (without binary path).
            check: If True, raise SesCtlError on failure.
            timeout: Command timeout in seconds.

        Returns:
            SesCtlResult with command output.

        Raises:
            SesCtlError: If check=True and command fails.
        """
        cmd = [str(self.binary_path), *args]

        # Set environment variables for sesctl
        env = os.environ.copy()
        env["SES_USER_TOKEN"] = self.token
        env["SES_HOST"] = self.host

        # Log command without token for security
        safe_cmd = cmd.copy()
        logger.debug(f"Running: {' '.join(safe_cmd)} (with SES_USER_TOKEN and SES_HOST env vars)")

        try:
            process = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=env,
            )

            result = SesCtlResult(
                success=process.returncode == 0,
                stdout=process.stdout.strip(),
                stderr=process.stderr.strip(),
                return_code=process.returncode,
                command=safe_cmd,
            )

            if check and not result.success:
                raise SesCtlError(result)

            return result

        except subprocess.TimeoutExpired as e:
            result = SesCtlResult(
                success=False,
                stdout="",
                stderr=f"Command timed out after {timeout} seconds",
                return_code=-1,
                command=safe_cmd,
            )
            if check:
                raise SesCtlError(result) from e
            return result

    def create(self, job_file: str, dry_run: bool = False) -> SesCtlResult:
        """
        Create a new job from a YAML file.

        Args:
            job_file: Path to the job YAML file.
            dry_run: If True, perform dry run without actual creation.

        Returns:
            SesCtlResult with command output.
        """
        args = ["create", "-f", str(job_file)]
        if dry_run:
            args.append("--dry-run")
        return self._run(args)

    def edit(self, job_id: str, job_file: str) -> SesCtlResult:
        """
        Edit an existing job with new configuration.

        Args:
            job_id: Existing job ID to edit.
            job_file: Path to the job YAML file with new configuration.

        Returns:
            SesCtlResult with command output.
        """
        args = ["edit", str(job_id), "-f", str(job_file)]
        return self._run(args)

    def submit(
        self,
        job_id: Optional[str] = None,
        job_file: Optional[str] = None,
        dry_run: bool = False,
    ) -> SesCtlResult:
        """
        Submit a job to the scheduler.

        Can either submit an existing job by ID, or create and submit
        a new job from a file in one step.

        Args:
            job_id: Existing job ID to submit.
            job_file: Path to job YAML file (creates new job and submits).
            dry_run: If True, perform dry run without actual submission.

        Returns:
            SesCtlResult with command output.
        """
        args = ["submit"]
        if job_id:
            args.extend(["-j", str(job_id)])
        if job_file:
            args.extend(["-f", str(job_file)])
        if dry_run:
            args.append("--dry-run")
        return self._run(args)

    def suspend(self, job_id: str) -> SesCtlResult:
        """
        Suspend a running job.

        Uses 'sesctl rm --suspend' to suspend the job.
        The job remains in the scheduler but nodes stop serving it.

        Args:
            job_id: Job ID to suspend.

        Returns:
            SesCtlResult with command output.
        """
        args = ["rm", "--suspend", str(job_id)]
        return self._run(args)

    def rm(self, job_id: str, force: bool = False) -> SesCtlResult:
        """
        Remove a job from the scheduler.

        Args:
            job_id: Job ID to remove.
            force: If True, force removal.

        Returns:
            SesCtlResult with command output.
        """
        args = ["rm", str(job_id)]
        if force:
            args.append("--force")
        return self._run(args)

    def stat(self, job_id: Optional[str] = None) -> SesCtlResult:
        """
        Get job status.

        Args:
            job_id: Optional job ID. If not provided, returns all jobs.

        Returns:
            SesCtlResult with command output.
        """
        args = ["stat"]
        if job_id:
            args.extend(["-j", str(job_id)])
        return self._run(args)

    def version(self) -> str:
        """Get sesctl version."""
        result = self._run(["version"], check=False)
        return result.stdout if result.success else "unknown"
