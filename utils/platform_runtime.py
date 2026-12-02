"""Platform-specific runtime helpers for browser automation.

The application is primarily distributed on Windows, but the channel layer is
also used from macOS during development and for the unsigned local .app build.
Keep the platform assumptions in one place so login, product sync and the
packaged app resolve browsers and Playwright paths consistently.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Dict, Iterable, Optional, Tuple


def is_windows() -> bool:
    return os.name == "nt"


def is_macos() -> bool:
    return sys.platform == "darwin"


def playwright_browsers_dir() -> Path:
    """Return the per-user Playwright browser cache for this platform."""
    if is_windows():
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        return Path(base) / "ms-playwright"
    if is_macos():
        return Path.home() / "Library" / "Caches" / "ms-playwright"
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "ms-playwright"


def configure_playwright_browsers_path(app_dir: Path) -> Path:
    """Prefer a project-local .browsers directory, else the user cache.

    Must run before importing playwright. Returns the selected directory.
    """
    bundled = Path(app_dir) / ".browsers"
    target = bundled if bundled.exists() else playwright_browsers_dir()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(target)
    return target


def configure_frozen_playwright_driver() -> Optional[Tuple[Path, Path]]:
    """Point Playwright at the driver bundled by PyInstaller.

    Playwright normally locates its driver through ``inspect.getfile``, which
    points at the build machine after freezing. ``node`` is ``node.exe`` on
    Windows and a plain executable elsewhere.
    """
    if not getattr(sys, "frozen", False):
        return None

    meipass = getattr(sys, "_MEIPASS", None)
    if not meipass:
        return None

    driver_dir = Path(meipass) / "playwright" / "driver"
    node = driver_dir / ("node.exe" if is_windows() else "node")
    cli = driver_dir / "package" / "cli.js"
    if not node.exists() or not cli.exists():
        return None

    os.environ["PLAYWRIGHT_NODEJS_PATH"] = str(node)
    from playwright._impl import _driver as pw_driver

    pw_driver.compute_driver_executable = lambda: (
        os.environ.get("PLAYWRIGHT_NODEJS_PATH", str(node)),
        str(cli),
    )
    return node, cli


def _windows_browser_paths() -> Dict[str, list[Path]]:
    localappdata = os.environ.get("LOCALAPPDATA", "")
    return {
        "chrome": [
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
            Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
            Path(localappdata) / "Google" / "Chrome" / "Application" / "chrome.exe",
        ],
        "msedge": [
            Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
        ],
    }


def _macos_browser_paths() -> Dict[str, list[Path]]:
    home = Path.home()
    applications = [Path("/Applications"), home / "Applications"]
    chrome = [
        app / "Google Chrome.app" / "Contents" / "MacOS" / "Google Chrome"
        for app in applications
    ]
    edge = [
        app / "Microsoft Edge.app" / "Contents" / "MacOS" / "Microsoft Edge"
        for app in applications
    ]
    chromium = [
        app / "Chromium.app" / "Contents" / "MacOS" / "Chromium"
        for app in applications
    ]
    return {"chrome": chrome + chromium, "msedge": edge}


def _linux_browser_paths() -> Dict[str, list[Path]]:
    return {
        "chrome": [
            Path("/usr/bin/google-chrome"),
            Path("/usr/bin/google-chrome-stable"),
            Path("/usr/bin/chromium"),
            Path("/usr/bin/chromium-browser"),
        ],
        "msedge": [
            Path("/usr/bin/microsoft-edge"),
            Path("/usr/bin/microsoft-edge-stable"),
        ],
    }


def local_browser_candidates() -> Dict[str, list[Path]]:
    """Return known local Chrome/Edge executables by Playwright channel."""
    if is_windows():
        return _windows_browser_paths()
    if is_macos():
        return _macos_browser_paths()
    return _linux_browser_paths()


def find_local_browser(
    preferred: Iterable[str] = ("chrome", "msedge"),
) -> Tuple[Optional[str], Optional[str]]:
    """Find an installed Chrome/Edge, respecting the caller's preference."""
    candidates = local_browser_candidates()
    for channel in preferred:
        for path in candidates.get(channel, []):
            if path.is_file():
                return str(path), channel
    return None, None


def new_session_kwargs() -> Dict[str, object]:
    """Popen kwargs that put the browser in its own process group on POSIX."""
    return {} if is_windows() else {"start_new_session": True}


def kill_process_tree(proc, timeout: float = 5.0) -> None:
    """Terminate a browser process and its children.

    Windows uses taskkill /T; POSIX browsers launched with
    ``start_new_session=True`` are killed through their process group.
    """
    if proc is None or proc.poll() is not None:
        return

    if is_windows():
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        except Exception:
            pass
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except (OSError, ProcessLookupError):
            try:
                proc.terminate()
            except Exception:
                pass
        try:
            proc.wait(timeout=timeout)
            return
        except Exception:
            pass
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (OSError, ProcessLookupError):
            try:
                proc.kill()
            except Exception:
                pass

    if proc.poll() is None:
        try:
            proc.kill()
        except Exception:
            pass


__all__ = [
    "configure_frozen_playwright_driver",
    "configure_playwright_browsers_path",
    "find_local_browser",
    "is_macos",
    "is_windows",
    "kill_process_tree",
    "local_browser_candidates",
    "new_session_kwargs",
    "playwright_browsers_dir",
]
