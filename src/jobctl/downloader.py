"""
Automatic sesctl binary downloader.

Downloads the appropriate sesctl binary for the user's platform
from the Waggle Edge Scheduler GitHub releases.
"""

import os
import platform
import stat
import sys
from pathlib import Path
from typing import Optional

import requests

# Latest sesctl version
SESCTL_VERSION = "0.28.0"

# GitHub release URL template
RELEASE_URL = "https://github.com/waggle-sensor/edge-scheduler/releases/download"

# Supported platforms mapping
PLATFORMS = {
    ("Darwin", "x86_64"): "darwin-amd64",
    ("Darwin", "arm64"): "darwin-arm64",
    ("Linux", "x86_64"): "linux-amd64",
    ("Linux", "aarch64"): "linux-arm64",
    ("Windows", "AMD64"): "windows-amd64",
}


def get_platform() -> str:
    """
    Detect the current platform.

    Returns:
        Platform string like "darwin-amd64", "linux-arm64", etc.

    Raises:
        RuntimeError: If platform is not supported.
    """
    system = platform.system()
    machine = platform.machine()

    key = (system, machine)
    if key not in PLATFORMS:
        raise RuntimeError(
            f"Unsupported platform: {system}/{machine}. "
            f"Supported: {list(PLATFORMS.values())}"
        )

    return PLATFORMS[key]


def get_sesctl_filename(platform_str: Optional[str] = None) -> str:
    """
    Get the sesctl filename for a platform.

    Args:
        platform_str: Platform string. Auto-detected if not provided.

    Returns:
        Filename like "sesctl-darwin-amd64"
    """
    platform_str = platform_str or get_platform()
    return f"sesctl-{platform_str}"


def get_download_url(version: str = SESCTL_VERSION, platform_str: Optional[str] = None) -> str:
    """
    Get the download URL for sesctl.

    Args:
        version: Version to download.
        platform_str: Platform string. Auto-detected if not provided.

    Returns:
        Full download URL.
    """
    filename = get_sesctl_filename(platform_str)
    return f"{RELEASE_URL}/{version}/{filename}"


def get_default_install_dir() -> Path:
    """
    Get the default installation directory.

    Returns:
        Path to ~/.jobctl/bin/
    """
    return Path.home() / ".jobctl" / "bin"


def download_sesctl(
    dest_dir: Optional[str] = None,
    version: str = SESCTL_VERSION,
    platform_str: Optional[str] = None,
    progress: bool = True,
) -> str:
    """
    Download sesctl binary for the current platform.

    Args:
        dest_dir: Destination directory. Defaults to ~/.jobctl/bin/
        version: Version to download.
        platform_str: Platform string. Auto-detected if not provided.
        progress: If True, show download progress.

    Returns:
        Path to the downloaded binary.

    Raises:
        RuntimeError: If download fails.
    """
    platform_str = platform_str or get_platform()
    filename = get_sesctl_filename(platform_str)
    url = get_download_url(version, platform_str)

    # Determine destination
    dest_path = Path(dest_dir) if dest_dir else get_default_install_dir()
    dest_path.mkdir(parents=True, exist_ok=True)
    binary_path = dest_path / filename

    if progress:
        print(f"Downloading sesctl {version} for {platform_str}...")
        print(f"  URL: {url}")
        print(f"  Destination: {binary_path}")

    # Download with progress
    try:
        response = requests.get(url, stream=True, timeout=300)
        response.raise_for_status()

        total_size = int(response.headers.get("content-length", 0))
        downloaded = 0

        with open(binary_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)
                    downloaded += len(chunk)

                    if progress and total_size > 0:
                        pct = int(100 * downloaded / total_size)
                        mb_done = downloaded / (1024 * 1024)
                        mb_total = total_size / (1024 * 1024)
                        print(f"\r  Progress: {pct}% ({mb_done:.1f}/{mb_total:.1f} MB)", end="")

        if progress:
            print()  # Newline after progress

    except requests.RequestException as e:
        raise RuntimeError(f"Failed to download sesctl: {e}") from e

    # Make executable (Unix only)
    if platform.system() != "Windows":
        binary_path.chmod(binary_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    if progress:
        print(f"  Successfully downloaded sesctl to {binary_path}")

    return str(binary_path)


def find_sesctl() -> Optional[str]:
    """
    Find an existing sesctl binary.

    Searches in the following order:
    1. SESCTL_PATH environment variable
    2. ~/.jobctl/bin/sesctl-*
    3. Current directory (sesctl-*)
    4. System PATH

    Returns:
        Path to sesctl binary, or None if not found.
    """
    # Check SESCTL_PATH env var
    env_path = os.environ.get("SESCTL_PATH")
    if env_path and Path(env_path).exists():
        return env_path

    # Check ~/.jobctl/bin/
    install_dir = get_default_install_dir()
    if install_dir.exists():
        platform_str = get_platform()
        binary = install_dir / get_sesctl_filename(platform_str)
        if binary.exists():
            return str(binary)

    # Check current directory
    cwd = Path.cwd()
    platform_str = get_platform()
    for pattern in [
        get_sesctl_filename(platform_str),
        "sesctl-*",
        "sesctl",
    ]:
        matches = list(cwd.glob(pattern))
        for match in matches:
            if match.is_file():
                return str(match)

    # Check system PATH (try running sesctl --version)
    import shutil

    sesctl_in_path = shutil.which("sesctl")
    if sesctl_in_path:
        return sesctl_in_path

    return None


def ensure_sesctl(
    version: str = SESCTL_VERSION,
    auto_download: bool = True,
    progress: bool = True,
) -> str:
    """
    Find or download sesctl binary.

    Args:
        version: Version to download if not found.
        auto_download: If True, automatically download if not found.
        progress: If True, show download progress.

    Returns:
        Path to sesctl binary.

    Raises:
        RuntimeError: If sesctl not found and auto_download is False.
    """
    # Try to find existing binary
    existing = find_sesctl()
    if existing:
        return existing

    # Download if allowed
    if auto_download:
        return download_sesctl(version=version, progress=progress)

    raise RuntimeError(
        "sesctl binary not found. Run 'jobctl init' to download, "
        "or set SESCTL_PATH environment variable."
    )
