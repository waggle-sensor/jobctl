"""
Job definition dataclasses and YAML serialization.

Provides dataclasses for defining Waggle Edge Scheduler jobs with
support for YAML serialization/deserialization.
"""

import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import yaml


@dataclass
class PluginSpec:
    """
    Plugin specification for a job.

    Attributes:
        image: Container image (e.g., registry.sagecontinuum.org/user/plugin:tag)
        args: Command-line arguments for the plugin.
        env: Environment variables as key-value pairs.
        privileged: If True, run with elevated privileges (for USB devices, etc.)
        selector: Resource selector (e.g., {"resource.gpu": "true"})
    """

    image: str
    args: list[str] = field(default_factory=list)
    env: Optional[dict[str, str]] = None
    privileged: bool = False
    selector: Optional[dict[str, str]] = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for YAML serialization."""
        result: dict[str, Any] = {
            "image": self.image,
        }
        if self.args:
            result["args"] = self.args
        if self.env:
            result["env"] = self.env
        if self.privileged:
            result["privileged"] = True
        if self.selector:
            result["selector"] = self.selector
        return result


@dataclass
class Job:
    """
    Waggle Edge Scheduler job definition.

    Attributes:
        name: Job name (lowercase, numbers, hyphens only - no underscores or uppercase)
        nodes: Target nodes as dict (e.g., {"V032": True, "W057": True})
        plugins: List of plugin specifications.
        science_rules: Scheduling rules (cron expressions, triggers, etc.)
        success_criteria: Termination criteria (e.g., ["WallClock('1day')"])
        node_tags: Optional node tags for targeting.
    """

    name: str
    nodes: dict[str, bool]
    plugins: list[PluginSpec]
    science_rules: list[str]
    success_criteria: list[str] = field(default_factory=list)
    node_tags: list[str] = field(default_factory=list)

    def __post_init__(self):
        """Validate job name format."""
        # Job names must be lowercase, numbers, and hyphens only
        if not re.match(r"^[a-z0-9][a-z0-9-]*[a-z0-9]$|^[a-z0-9]$", self.name):
            raise ValueError(
                f"Invalid job name '{self.name}'. "
                "Use only lowercase letters, numbers, and hyphens. "
                "Cannot start or end with a hyphen."
            )

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for YAML serialization."""
        result: dict[str, Any] = {
            "name": self.name,
            "nodes": self.nodes,
            "plugins": [],
        }

        # Add plugins with their specs
        for plugin in self.plugins:
            plugin_entry = {
                "name": self.name,  # Plugin name typically matches job name
                "pluginSpec": plugin.to_dict(),
            }
            result["plugins"].append(plugin_entry)

        # Add optional fields
        if self.node_tags:
            result["nodeTags"] = self.node_tags
        else:
            result["nodeTags"] = []

        result["scienceRules"] = self.science_rules
        result["successCriteria"] = self.success_criteria

        return result

    def to_yaml(self) -> str:
        """Serialize to YAML string."""
        return yaml.dump(self.to_dict(), sort_keys=False, default_flow_style=False)

    def save(self, path: str) -> str:
        """
        Save job to YAML file.

        Args:
            path: Directory or file path. If directory, filename is auto-generated.

        Returns:
            Path to the saved file.
        """
        path_obj = Path(path)

        if path_obj.is_dir() or not path_obj.suffix:
            # It's a directory, generate filename
            path_obj.mkdir(parents=True, exist_ok=True)
            filepath = path_obj / f"{self.name}.yaml"
        else:
            # It's a file path
            path_obj.parent.mkdir(parents=True, exist_ok=True)
            filepath = path_obj

        with open(filepath, "w") as f:
            f.write(self.to_yaml())

        return str(filepath)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Job":
        """
        Create Job from dictionary.

        Args:
            data: Dictionary with job configuration.

        Returns:
            Job instance.
        """
        plugins = []
        for plugin_data in data.get("plugins", []):
            spec = plugin_data.get("pluginSpec", {})
            plugins.append(
                PluginSpec(
                    image=spec.get("image", ""),
                    args=spec.get("args", []),
                    env=spec.get("env"),
                    privileged=spec.get("privileged", False),
                    selector=spec.get("selector"),
                )
            )

        return cls(
            name=data.get("name", ""),
            nodes=data.get("nodes", {}),
            plugins=plugins,
            science_rules=data.get("scienceRules", []),
            success_criteria=data.get("successCriteria", []),
            node_tags=data.get("nodeTags", []),
        )

    @classmethod
    def from_yaml(cls, path: str) -> "Job":
        """
        Load Job from YAML file.

        Args:
            path: Path to YAML file.

        Returns:
            Job instance.
        """
        with open(path) as f:
            data = yaml.safe_load(f)
        return cls.from_dict(data)


# =============================================================================
# Science Rule Helpers
# =============================================================================


def cron_rule(plugin_name: str, cron_expr: str) -> str:
    """
    Generate a cron schedule rule.

    Args:
        plugin_name: Name of the plugin to schedule.
        cron_expr: Cron expression (e.g., "*/5 * * * *" for every 5 minutes).
                   Use https://crontab.guru/ for help.

    Returns:
        Science rule string for the job.

    Examples:
        >>> cron_rule("my-plugin", "*/15 * * * *")  # Every 15 minutes
        'schedule(my-plugin): cronjob("my-plugin", "*/15 * * * *")'

        >>> cron_rule("sampler", "0 * * * *")  # Every hour
        'schedule(sampler): cronjob("sampler", "0 * * * *")'
    """
    return f'schedule({plugin_name}): cronjob("{plugin_name}", "{cron_expr}")'


def oneshot_rule(plugin_name: str) -> str:
    """
    Generate a oneshot rule (runs every minute until success criteria met).

    Args:
        plugin_name: Name of the plugin to schedule.

    Returns:
        Science rule string for the job.
    """
    return cron_rule(plugin_name, "* * * * *")


# =============================================================================
# Job Factory Functions
# =============================================================================


def generate_job_name(prefix: str = "job") -> str:
    """
    Generate a unique job name with timestamp.

    Args:
        prefix: Prefix for the job name.

    Returns:
        Job name like "prefix-20251204-143052"
    """
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"{prefix}-{timestamp}"


def mobotix_scan_job(
    directions: list[str],
    nodes: list[str],
    ip: str,
    username: str,
    password: str,
    south: str,
    name: Optional[str] = None,
    cron: str = "* * * * *",
    success_criteria: Optional[list[str]] = None,
    image: str = "registry.sagecontinuum.org/bhupendraraut/mobotix-scan:0.24.8.16",
) -> Job:
    """
    Create a Mobotix camera scan job.

    This is a factory function that creates a Job configured for
    Mobotix thermal camera scanning.

    Args:
        directions: List of scan directions (e.g., ["NEH", "NEB", "NEG"]).
        nodes: List of target node names (e.g., ["V032"]).
        ip: Camera IP address or hostname.
        username: Camera username.
        password: Camera password.
        south: South azimuth parameter value.
        name: Optional job name. Auto-generated if not provided.
        cron: Cron expression for scheduling. Default is every minute.
        success_criteria: Optional success criteria for termination.
        image: Container image for the plugin.

    Returns:
        Job instance configured for Mobotix scanning.
    """
    job_name = name or generate_job_name("sdl-mobo")

    # Build plugin arguments
    directions_str = ",".join(directions)
    plugin_args = [
        "--ip",
        ip,
        "--mode",
        "direction",
        "-south",
        str(south),
        "-pt",
        directions_str,
        "-u",
        username,
        "-p",
        password,
    ]

    # Create nodes dict
    nodes_dict = {n: True for n in nodes}

    return Job(
        name=job_name,
        nodes=nodes_dict,
        plugins=[PluginSpec(image=image, args=plugin_args)],
        science_rules=[cron_rule(job_name, cron)],
        success_criteria=success_criteria or [],
    )
