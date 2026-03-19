"""
High-level client for job lifecycle management.

Provides a simple interface for submitting, stopping, and monitoring
jobs on the Waggle Edge Scheduler.
"""

import logging
import os
import threading
import time
from pathlib import Path
from typing import Optional

from jobctl.config import JobCtlConfig, load_config
from jobctl.downloader import ensure_sesctl
from jobctl.job import Job
from jobctl.sesctl import SesCtl, SesCtlResult

logger = logging.getLogger(__name__)


class JobClient:
    """
    High-level client for Waggle Edge Scheduler job management.

    This client simplifies the workflow of editing and submitting jobs.
    It always operates on a pre-configured job_id, editing it with new
    content rather than creating new jobs.

    Example:
        >>> from jobctl import JobClient, mobotix_scan_job
        >>> client = JobClient()
        >>> job = mobotix_scan_job(
        ...     directions=["NEH", "NEB"],
        ...     nodes=["V032"],
        ...     ip="130.202.23.119",
        ...     username="admin",
        ...     password=os.environ["SES_MOBO_PASSWORD"],
        ...     south="15"
        ... )
        >>> client.submit(job)
    """

    def __init__(
        self,
        config: Optional[JobCtlConfig] = None,
        job_id: Optional[str] = None,
        auto_download_sesctl: bool = True,
    ):
        """
        Initialize the job client.

        Args:
            config: Configuration object. If not provided, loads from
                    environment/config file.
            job_id: Override the job_id from config.
            auto_download_sesctl: If True, automatically download sesctl
                                  if not found.
        """
        self.config = config or load_config()

        # Override job_id if provided
        if job_id:
            self.config.job_id = job_id

        # Find or download sesctl
        if not self.config.sesctl_path:
            self.config.sesctl_path = ensure_sesctl(auto_download=auto_download_sesctl)

        # Initialize sesctl wrapper
        self._sesctl = SesCtl(
            binary_path=self.config.sesctl_path,
            host=self.config.host,
            token=self.config.token,
        )

        # Ensure job directory exists
        os.makedirs(self.config.job_path, exist_ok=True)

        # Track any background threads for timed jobs
        self._timers: dict[str, threading.Timer] = {}

    @property
    def job_id(self) -> str:
        """Get the configured job ID."""
        return self.config.job_id

    def _validate_config(self) -> None:
        """Validate configuration before operations."""
        missing = self.config.validate()
        if missing:
            raise ValueError(
                f"Missing required configuration: {', '.join(missing)}. "
                "Set environment variables or create ~/.jobctl.yaml"
            )

    def submit(self, job: Job, dry_run: bool = False) -> SesCtlResult:
        """
        Edit the configured job_id with new job content and submit.

        Args:
            job: Job specification to submit.
            dry_run: If True, perform dry run without actual submission.

        Returns:
            SesCtlResult from the submit operation.
        """
        self._validate_config()
        return self.submit_with_id(self.config.job_id, job, dry_run=dry_run)

    def submit_with_id(
        self,
        job_id: str,
        job: Job,
        dry_run: bool = False,
    ) -> SesCtlResult:
        """
        Edit a specific job_id with new job content and submit.

        Args:
            job_id: Job ID to edit (overrides config).
            job: Job specification to submit.
            dry_run: If True, perform dry run without actual submission.

        Returns:
            SesCtlResult from the submit operation.
        """
        # Save job to YAML file
        job_file = job.save(self.config.job_path)
        logger.info(f"Created job file: {job_file}")

        if dry_run:
            # For dry run, just show what would be done
            print(f"[DRY RUN] Would edit job {job_id} with {job_file}")
            print(f"[DRY RUN] Would submit job {job_id}")
            print(f"\nJob YAML content:")
            print(job.to_yaml())
            # Return a mock success result
            from jobctl.sesctl import SesCtlResult
            return SesCtlResult(
                success=True,
                stdout="Dry run - no changes made",
                stderr="",
                return_code=0,
                command=["dry-run"],
            )

        # Edit the existing job
        logger.info(f"Editing job {job_id} with {job_file}")
        edit_result = self._sesctl.edit(job_id, job_file)
        print(f"[sesctl edit output]\n{edit_result.stdout}")

        # Submit the job
        logger.info(f"Submitting job {job_id}")
        submit_result = self._sesctl.submit(job_id=job_id)
        print(f"[sesctl submit output]\n{submit_result.stdout}")

        return submit_result

    def submit_oneshot(self, job: Job) -> SesCtlResult:
        """
        Submit a job configured to run once.

        The job will run and terminate based on success criteria.
        If no success criteria are set, adds a reasonable default.

        Args:
            job: Job specification to submit.

        Returns:
            SesCtlResult from the submit operation.
        """
        # Ensure there's a success criteria for oneshot
        if not job.success_criteria:
            # Use a short wall clock as default oneshot criteria
            job.success_criteria = ["WallClock('5m')"]
            logger.info("Added default success criteria: WallClock('5m')")

        return self.submit(job)

    def submit_timed(
        self,
        job: Job,
        duration_seconds: int = 900,  # Default 15 minutes
        dry_run: bool = False,
    ) -> SesCtlResult:
        """
        Submit a job that auto-suspends after a duration (background timer).

        The job is submitted normally, and a background timer is set
        to suspend it after the specified duration. Note: This requires
        the Python process to keep running. For notebooks, use run_for() instead.

        Args:
            job: Job specification to submit.
            duration_seconds: Duration in seconds before auto-suspend (default: 900 = 15min).
            dry_run: If True, perform dry run without actual submission.

        Returns:
            SesCtlResult from the submit operation.
        """
        result = self.submit(job, dry_run=dry_run)

        if not dry_run:
            # Schedule auto-suspend
            job_id = self.config.job_id

            def auto_suspend():
                logger.info(f"Auto-suspending job {job_id} after {duration_seconds}s")
                try:
                    self.stop(job_id)
                except Exception as e:
                    logger.error(f"Failed to auto-suspend job {job_id}: {e}")
                finally:
                    self._timers.pop(job_id, None)

            timer = threading.Timer(duration_seconds, auto_suspend)
            timer.daemon = True
            timer.start()

            # Cancel any existing timer for this job
            if job_id in self._timers:
                self._timers[job_id].cancel()
            self._timers[job_id] = timer

            logger.info(f"Scheduled auto-suspend for job {job_id} in {duration_seconds}s")

        return result

    def run_for(
        self,
        job: Job,
        duration_seconds: int = 900,  # Default 15 minutes
        dry_run: bool = False,
        show_progress: bool = True,
    ) -> SesCtlResult:
        """
        Submit a job, wait for specified duration, then stop it (blocking).

        This is the recommended method for notebooks. It blocks execution,
        shows a progress indicator, and ensures the job is stopped after
        the duration.

        Args:
            job: Job specification to submit.
            duration_seconds: How long to run the job (default: 900 = 15 minutes).
            dry_run: If True, perform dry run without actual submission.
            show_progress: If True, show countdown progress.

        Returns:
            SesCtlResult from the final stop operation.

        Example:
            >>> client.run_for(job, duration_seconds=300)  # Run for 5 minutes
            >>> client.run_for(job)  # Run for 15 minutes (default)
        """
        self._validate_config()

        # Submit the job
        submit_result = self.submit(job, dry_run=dry_run)

        if dry_run:
            print(f"[DRY RUN] Would run job for {duration_seconds} seconds, then stop")
            return submit_result

        if not submit_result.success:
            return submit_result

        job_id = self.config.job_id
        print(f"\nJob {job_id} submitted. Running for {duration_seconds} seconds...")

        try:
            if show_progress:
                # Show progress countdown
                import sys
                start_time = time.time()
                while True:
                    elapsed = time.time() - start_time
                    remaining = duration_seconds - elapsed
                    if remaining <= 0:
                        break
                    mins, secs = divmod(int(remaining), 60)
                    sys.stdout.write(f"\r  Time remaining: {mins:02d}:{secs:02d}  ")
                    sys.stdout.flush()
                    time.sleep(1)
                print("\r  Time's up!                    ")
            else:
                time.sleep(duration_seconds)

        except KeyboardInterrupt:
            print("\n\nInterrupted! Stopping job...")

        # Stop the job
        print(f"Stopping job {job_id}...")
        stop_result = self.stop(job_id)

        if stop_result.success:
            print(f"Job {job_id} stopped successfully.")
        else:
            print(f"Warning: Failed to stop job: {stop_result.stderr}")

        return stop_result

    def stop(self, job_id: Optional[str] = None) -> SesCtlResult:
        """
        Stop/suspend a running job.

        Args:
            job_id: Job ID to stop. Uses configured job_id if not provided.

        Returns:
            SesCtlResult from the suspend operation.
        """
        self._validate_config()
        target_id = job_id or self.config.job_id

        # Cancel any pending timer
        if target_id in self._timers:
            self._timers[target_id].cancel()
            del self._timers[target_id]

        logger.info(f"Suspending job {target_id}")
        result = self._sesctl.suspend(target_id)
        print(f"[sesctl suspend output]\n{result.stdout}")

        return result

    def status(self, job_id: Optional[str] = None) -> SesCtlResult:
        """
        Get job status.

        Args:
            job_id: Job ID to check. Uses configured job_id if not provided.

        Returns:
            SesCtlResult containing status information.
        """
        target_id = job_id or self.config.job_id
        return self._sesctl.stat(target_id)

    def cancel_timers(self) -> None:
        """Cancel all pending auto-suspend timers."""
        for job_id, timer in list(self._timers.items()):
            timer.cancel()
            logger.info(f"Cancelled timer for job {job_id}")
        self._timers.clear()

    def __del__(self):
        """Clean up timers on deletion."""
        self.cancel_timers()
