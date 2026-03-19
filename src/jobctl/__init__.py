"""
jobctl - Waggle Edge Scheduler Job Controller

A Python package for controlling job submission, triggering, and lifecycle
management on Waggle edge nodes.
"""

__version__ = "0.1.0"

from jobctl.job import Job, PluginSpec, cron_rule, oneshot_rule, mobotix_scan_job
from jobctl.client import JobClient
from jobctl.config import JobCtlConfig, load_config

__all__ = [
    "Job",
    "PluginSpec",
    "JobClient",
    "JobCtlConfig",
    "load_config",
    "cron_rule",
    "oneshot_rule",
    "mobotix_scan_job",
]
