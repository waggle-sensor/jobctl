"""
Command-line interface for jobctl.

Provides CLI commands for job submission, control, and management.
"""

import logging
import os
import re
import sys
from pathlib import Path
from typing import Optional

import click

from jobctl.client import JobClient
from jobctl.config import create_config_template, load_config
from jobctl.downloader import download_sesctl, ensure_sesctl, find_sesctl, SESCTL_VERSION
from jobctl.job import Job, PluginSpec, cron_rule, mobotix_scan_job


def handle_error(e: Exception) -> None:
    """Handle exceptions with helpful error messages."""
    error_msg = str(e)

    # Provide helpful hints for common errors
    if "must provide a valid token" in error_msg or "SES_USER_TOKEN" in error_msg:
        click.echo("Error: SES_USER_TOKEN environment variable not set", err=True)
        click.echo("", err=True)
        click.echo("  Get your token from: https://portal.sagecontinuum.org/", err=True)
        click.echo("  Then set the environment variable:", err=True)
        click.echo("    export SES_USER_TOKEN=<your_token>", err=True)
    elif "401" in error_msg or "Invalid token" in error_msg:
        click.echo("Error: Authentication failed - invalid or expired token", err=True)
        click.echo("", err=True)
        click.echo("  Get your token from: https://portal.sagecontinuum.org/", err=True)
        click.echo("  Then set the environment variable:", err=True)
        click.echo("    export SES_USER_TOKEN=<your_token>", err=True)
    elif "400" in error_msg and "job" in error_msg.lower():
        click.echo(f"Error: Bad request - check your job configuration", err=True)
        click.echo(error_msg, err=True)
    else:
        click.echo(f"Error: {e}", err=True)


def parse_duration(duration_str: str) -> int:
    """
    Parse duration string to seconds.

    Supports formats like: 30s, 5m, 1h, 1h30m, 90
    """
    if duration_str.isdigit():
        return int(duration_str)

    total = 0
    pattern = r"(\d+)([smh])"
    matches = re.findall(pattern, duration_str.lower())

    if not matches:
        raise click.BadParameter(f"Invalid duration format: {duration_str}")

    for value, unit in matches:
        value = int(value)
        if unit == "s":
            total += value
        elif unit == "m":
            total += value * 60
        elif unit == "h":
            total += value * 3600

    return total


@click.group()
@click.option("--config", "-c", "config_file", help="Config file path")
@click.option("--job-id", "-j", help="Override configured job ID")
@click.option("--verbose", "-v", is_flag=True, help="Verbose output")
@click.pass_context
def main(ctx, config_file: Optional[str], job_id: Optional[str], verbose: bool):
    """
    jobctl - Waggle Edge Scheduler Job Controller

    Submit, control, and manage jobs on Waggle edge nodes.

    \b
    Quick start:
      1. jobctl init              # Download sesctl & create config
      2. Edit ~/.jobctl.yaml      # Set your job_id and credentials
      3. jobctl submit job.yaml   # Submit a job

    \b
    Environment variables:
      SES_HOST          Waggle scheduler URL
      SES_USER_TOKEN    Authentication token
      JOBCTL_JOB_ID     Pre-existing job ID to edit
    """
    # Set up logging
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(levelname)s: %(message)s",
    )

    # Store context for subcommands
    ctx.ensure_object(dict)
    ctx.obj["config_file"] = config_file
    ctx.obj["job_id"] = job_id
    ctx.obj["verbose"] = verbose


@main.command()
@click.option("--force", "-f", is_flag=True, help="Overwrite existing config")
@click.pass_context
def init(ctx, force: bool):
    """
    Initialize jobctl: download sesctl and create config template.

    This command will:
    1. Download the sesctl binary for your platform
    2. Create a config template at ~/.jobctl.yaml
    """
    click.echo("Initializing jobctl...")
    click.echo()

    # Check for existing sesctl
    existing = find_sesctl()
    if existing:
        click.echo(f"Found existing sesctl: {existing}")
    else:
        click.echo("Downloading sesctl...")
        try:
            path = download_sesctl(version=SESCTL_VERSION, progress=True)
            click.echo(f"Downloaded sesctl to: {path}")
        except Exception as e:
            click.echo(f"Error downloading sesctl: {e}", err=True)
            sys.exit(1)

    click.echo()

    # Create config template
    config_path = Path.home() / ".jobctl.yaml"
    if config_path.exists() and not force:
        click.echo(f"Config file already exists: {config_path}")
        click.echo("Use --force to overwrite")
    else:
        path = create_config_template()
        click.echo(f"Created config template: {path}")
        click.echo()
        click.echo("Next steps:")
        click.echo(f"  1. Edit {path}")
        click.echo("  2. Set your job_id (create one via Sage UI first)")
        click.echo("  3. Set your SES_USER_TOKEN environment variable")


@main.command()
@click.argument("job_file", type=click.Path(exists=True))
@click.option("--dry-run", is_flag=True, help="Dry run without actual submission")
@click.option("--oneshot", is_flag=True, help="Submit as oneshot (auto-terminate)")
@click.option("--duration", "-d", help="Auto-stop after duration (e.g., 30m, 1h)")
@click.pass_context
def submit(
    ctx,
    job_file: str,
    dry_run: bool,
    oneshot: bool,
    duration: Optional[str],
):
    """
    Submit a job from a YAML file.

    The job file is used to edit the configured job_id, then submitted.

    \b
    Examples:
      jobctl submit my_job.yaml
      jobctl submit my_job.yaml --dry-run
      jobctl submit my_job.yaml --oneshot
      jobctl submit my_job.yaml --duration 30m
    """
    try:
        config = load_config(ctx.obj.get("config_file"))
        if ctx.obj.get("job_id"):
            config.job_id = ctx.obj["job_id"]

        client = JobClient(config=config)

        # Load job from file
        job = Job.from_yaml(job_file)
        click.echo(f"Loaded job '{job.name}' from {job_file}")
        click.echo(f"Target job ID: {client.job_id}")

        if oneshot:
            click.echo("Submitting as oneshot...")
            result = client.submit_oneshot(job)
        elif duration:
            seconds = parse_duration(duration)
            click.echo(f"Submitting with auto-stop after {seconds}s...")
            result = client.submit_timed(job, duration_seconds=seconds, dry_run=dry_run)
        else:
            result = client.submit(job, dry_run=dry_run)

        if result.success:
            click.echo("Job submitted successfully!")
        else:
            click.echo(f"Job submission failed: {result.stderr}", err=True)
            sys.exit(1)

    except Exception as e:
        handle_error(e)
        sys.exit(1)


@main.command()
@click.pass_context
def stop(ctx):
    """
    Stop/suspend the configured job.

    Suspends the job specified in the config or via --job-id.
    """
    try:
        config = load_config(ctx.obj.get("config_file"))
        if ctx.obj.get("job_id"):
            config.job_id = ctx.obj["job_id"]

        client = JobClient(config=config)
        click.echo(f"Stopping job {client.job_id}...")

        result = client.stop()

        if result.success:
            click.echo("Job suspended successfully!")
        else:
            click.echo(f"Failed to suspend job: {result.stderr}", err=True)
            sys.exit(1)

    except Exception as e:
        handle_error(e)
        sys.exit(1)


@main.command()
@click.pass_context
def status(ctx):
    """
    Show status of the configured job.

    Shows status of the job specified in the config or via --job-id.
    """
    try:
        config = load_config(ctx.obj.get("config_file"))
        if ctx.obj.get("job_id"):
            config.job_id = ctx.obj["job_id"]

        client = JobClient(config=config)
        click.echo(f"Getting status for job {client.job_id}...")

        result = client.status()

        if result.stdout:
            click.echo(result.stdout)
        if result.stderr:
            click.echo(result.stderr, err=True)

    except Exception as e:
        handle_error(e)
        sys.exit(1)


@main.command()
@click.option("--directions", "-d", required=True, help="Scan directions (e.g., NEH,NEB,NEG)")
@click.option("--nodes", "-n", default=None, help="Target nodes (comma-separated, default from config)")
@click.option("--ip", default=None, help="Camera IP address (default from config)")
@click.option("--username", "-u", default=None, help="Camera username (default from config)")
@click.option("--south", "-s", default="15", help="South azimuth value")
@click.option("--cron", default="* * * * *", help="Cron schedule (default: every minute)")
@click.option("--dry-run", is_flag=True, help="Dry run without actual submission")
@click.option("--oneshot", is_flag=True, help="Submit as oneshot")
@click.option("--duration", help="Auto-stop after duration (e.g., 30m)")
@click.pass_context
def mobotix(
    ctx,
    directions: str,
    nodes: Optional[str],
    ip: Optional[str],
    username: Optional[str],
    south: str,
    cron: str,
    dry_run: bool,
    oneshot: bool,
    duration: Optional[str],
):
    """
    Create and submit a Mobotix camera scan job.

    This is a convenience command for quickly submitting Mobotix jobs
    without writing a YAML file.

    \b
    Examples:
      jobctl mobotix --directions NEH,NEB --ip 130.202.23.119
      jobctl mobotix -d NEH,NEB,NEG -n V032 --ip 130.202.23.119 --oneshot
      jobctl mobotix -d NEH -n V032 --ip camera-mobotix-thermal --duration 30m
    """
    try:
        config = load_config(ctx.obj.get("config_file"))

        # Get password from config or environment
        password = config.camera_password or os.environ.get("SES_MOBO_PASSWORD")
        if not password:
            click.echo("Error: Camera password not set.", err=True)
            click.echo("  Set SES_MOBO_PASSWORD env var or camera_password in config", err=True)
            sys.exit(1)
        if ctx.obj.get("job_id"):
            config.job_id = ctx.obj["job_id"]

        # Use config defaults if not provided via CLI
        if not ip:
            ip = config.camera_ip
        if not ip:
            click.echo("Error: Camera IP required. Set via --ip or camera_ip in config", err=True)
            sys.exit(1)

        if not username:
            username = config.camera_username or "admin"

        if not nodes:
            if config.default_nodes:
                nodes = ",".join(config.default_nodes)
            else:
                nodes = "V032"

        client = JobClient(config=config)

        # Parse directions and nodes
        direction_list = [d.strip() for d in directions.split(",")]
        node_list = [n.strip() for n in nodes.split(",")]

        # Create job
        job = mobotix_scan_job(
            directions=direction_list,
            nodes=node_list,
            ip=ip,
            username=username,
            password=password,
            south=south,
            cron=cron,
        )

        click.echo(f"Created Mobotix job '{job.name}'")
        click.echo(f"  Directions: {directions}")
        click.echo(f"  Nodes: {nodes}")
        click.echo(f"  IP: {ip}")
        click.echo(f"  Schedule: {cron}")
        click.echo(f"Target job ID: {client.job_id}")
        click.echo()

        if oneshot:
            click.echo("Submitting as oneshot...")
            result = client.submit_oneshot(job)
        elif duration:
            seconds = parse_duration(duration)
            click.echo(f"Submitting with auto-stop after {seconds}s...")
            result = client.submit_timed(job, duration_seconds=seconds, dry_run=dry_run)
        else:
            result = client.submit(job, dry_run=dry_run)

        if result.success:
            click.echo("Job submitted successfully!")
        else:
            click.echo(f"Job submission failed: {result.stderr}", err=True)
            sys.exit(1)

    except Exception as e:
        handle_error(e)
        sys.exit(1)


@main.command()
def version():
    """Show jobctl and sesctl versions."""
    from jobctl import __version__

    click.echo(f"jobctl version: {__version__}")

    existing = find_sesctl()
    if existing:
        click.echo(f"sesctl path: {existing}")
        # Try to get sesctl version
        try:
            from jobctl.sesctl import SesCtl

            # Note: Can't get version without token/host, just show path
            click.echo(f"sesctl expected version: {SESCTL_VERSION}")
        except Exception:
            pass
    else:
        click.echo("sesctl: not found (run 'jobctl init' to download)")


if __name__ == "__main__":
    main()
