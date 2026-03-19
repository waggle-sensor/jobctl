"""
Configuration management for jobctl.

Supports loading configuration from:
1. Environment variables (highest priority)
2. Config file (~/.jobctl.yaml or ./jobctl.yaml)
3. Default values (lowest priority)
"""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml


@dataclass
class JobCtlConfig:
    """Configuration for jobctl."""

    host: str = ""
    job_id: str = ""
    sesctl_path: str = ""
    default_nodes: list[str] = field(default_factory=list)
    job_path: str = "./jobs"
    # Mobotix camera defaults
    camera_username: str = "admin"
    camera_ip: str = ""
    camera_password: str = ""

    @property
    def token(self) -> str:
        """Get token from environment variable (never stored in config)."""
        return os.environ.get("SES_USER_TOKEN", "")

    def validate(self) -> list[str]:
        """Validate configuration and return list of missing required fields."""
        missing = []
        if not self.host:
            missing.append("host (SES_HOST)")
        if not self.token:
            missing.append("token (SES_USER_TOKEN env var)")
        if not self.job_id:
            missing.append("job_id (JOBCTL_JOB_ID)")
        return missing

    def is_valid(self) -> bool:
        """Check if configuration has all required fields."""
        return len(self.validate()) == 0


def _expand_env_vars(value: str) -> str:
    """Expand environment variable references like ${VAR} or $VAR in a string."""
    if not isinstance(value, str):
        return value

    # Match ${VAR} or $VAR patterns
    pattern = r"\$\{([^}]+)\}|\$([A-Za-z_][A-Za-z0-9_]*)"

    def replacer(match):
        var_name = match.group(1) or match.group(2)
        return os.environ.get(var_name, match.group(0))

    return re.sub(pattern, replacer, value)


def _find_config_file() -> Optional[Path]:
    """Find config file in standard locations."""
    locations = [
        Path("./jobctl.yaml"),
        Path("./.jobctl.yaml"),
        Path.home() / ".jobctl.yaml",
        Path.home() / ".config" / "jobctl" / "config.yaml",
    ]

    for loc in locations:
        if loc.exists():
            return loc

    return None


def load_config(config_file: Optional[str] = None) -> JobCtlConfig:
    """
    Load configuration from environment variables and config file.

    Priority (highest to lowest):
    1. Environment variables
    2. Config file values
    3. Default values

    Environment variables:
        SES_HOST: Waggle Edge Scheduler server URL
        SES_USER_TOKEN: Authentication token
        JOBCTL_JOB_ID: Pre-existing job ID to edit
        SESCTL_PATH: Path to sesctl binary
        JOBCTL_JOB_PATH: Directory for job YAML files

    Args:
        config_file: Optional path to config file. If not provided,
                     searches standard locations.

    Returns:
        JobCtlConfig instance with merged configuration.
    """
    config = JobCtlConfig()

    # Load from config file first (lower priority)
    config_path = Path(config_file) if config_file else _find_config_file()

    if config_path and config_path.exists():
        with open(config_path) as f:
            file_config = yaml.safe_load(f) or {}

        # Apply file config with env var expansion
        if "host" in file_config:
            config.host = _expand_env_vars(file_config["host"])
        # Note: token is ONLY read from SES_USER_TOKEN env var (security)
        if "job_id" in file_config:
            config.job_id = _expand_env_vars(str(file_config["job_id"]))
        if "sesctl_path" in file_config:
            config.sesctl_path = _expand_env_vars(file_config["sesctl_path"])
        if "default_nodes" in file_config:
            config.default_nodes = file_config["default_nodes"]
        if "job_path" in file_config:
            config.job_path = _expand_env_vars(file_config["job_path"])
        if "camera_username" in file_config:
            config.camera_username = _expand_env_vars(file_config["camera_username"])
        if "camera_ip" in file_config:
            config.camera_ip = _expand_env_vars(file_config["camera_ip"])
        if "camera_password" in file_config:
            config.camera_password = _expand_env_vars(file_config["camera_password"])

    # Override with environment variables (higher priority)
    if os.environ.get("SES_HOST"):
        config.host = os.environ["SES_HOST"]
    # Note: token is always from SES_USER_TOKEN env var (via property)
    if os.environ.get("JOBCTL_JOB_ID"):
        config.job_id = os.environ["JOBCTL_JOB_ID"]
    if os.environ.get("SESCTL_PATH"):
        config.sesctl_path = os.environ["SESCTL_PATH"]
    if os.environ.get("JOBCTL_JOB_PATH"):
        config.job_path = os.environ["JOBCTL_JOB_PATH"]
    if os.environ.get("JOBCTL_CAMERA_USERNAME"):
        config.camera_username = os.environ["JOBCTL_CAMERA_USERNAME"]
    if os.environ.get("JOBCTL_CAMERA_IP"):
        config.camera_ip = os.environ["JOBCTL_CAMERA_IP"]
    if os.environ.get("SES_MOBO_PASSWORD"):
        config.camera_password = os.environ["SES_MOBO_PASSWORD"]

    return config


def create_config_template(path: Optional[str] = None) -> Path:
    """
    Create a config file template.

    Args:
        path: Optional path for the config file.
              Defaults to ~/.jobctl.yaml

    Returns:
        Path to created config file.
    """
    config_path = Path(path) if path else Path.home() / ".jobctl.yaml"

    template = """\
# jobctl configuration file
# Environment variables can be referenced with ${VAR} syntax
#
# IMPORTANT: Authentication token must be set via environment variable:
#   export SES_USER_TOKEN=<your_token>
#
# Get your token from: https://portal.sagecontinuum.org/

# Waggle Edge Scheduler server URL
host: https://es.sagecontinuum.org

# Pre-existing job ID to edit (create one via Sage UI first)
job_id: ""

# Default target nodes (can be overridden per job)
default_nodes:
  - V032

# Directory to save generated job YAML files
job_path: ./jobs

# Path to sesctl binary (auto-detected if not set)
# sesctl_path: ~/.jobctl/bin/sesctl-darwin-amd64

# Mobotix camera defaults (for 'jobctl mobotix' command)
camera_username: admin
camera_ip: ""
camera_password: ${SES_MOBO_PASSWORD}
"""

    config_path.parent.mkdir(parents=True, exist_ok=True)
    with open(config_path, "w") as f:
        f.write(template)

    return config_path
