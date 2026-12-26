"""Offline setup instructions. Never put a local path or arbitrary URL in a command."""

import json
import re
from importlib.metadata import PackageNotFoundError, distribution

from tracemeter import __version__

_REPO = "https://github.com/Kazu-Labs/tracemeter"
_ARCHIVE = f"{_REPO}/archive/refs/heads/main.zip"
_DASHBOARD = ".[server]" if __version__ == "0.0.0+unknown" else f"tracemeter[server]=={__version__}"
DASHBOARD_INSTALL = f'python -m pip install "{_DASHBOARD}"'


def app_install():
    """Suggest the matching install for someone moving from a demo to their app."""
    try:
        raw = distribution("tracemeter").read_text("direct_url.json")
        origin = json.loads(raw) if raw else {}
    except (PackageNotFoundError, OSError, ValueError):
        origin = {}
    if not isinstance(origin, dict):
        origin = {}
    url = origin.get("url")
    wheel = f"tracemeter-{__version__}-py3-none-any.whl"
    if url in (_ARCHIVE, _REPO, _REPO + ".git"):
        archive = _ARCHIVE
        vcs = origin.get("vcs_info")
        if isinstance(vcs, dict) and re.fullmatch("[0-9a-f]{40}", str(vcs.get("commit_id"))):
            archive = f"{_REPO}/archive/{vcs['commit_id']}.zip"
        return "GitHub", f'python -m pip install "tracemeter[server] @ {archive}"'
    if "dir_info" in origin or __version__ == "0.0.0+unknown":
        return "Checkout", 'python -m pip install ".[server]"'
    if isinstance(url, str) and url.startswith("file:") and url.endswith("/" + wheel):
        return "Wheel", f'python -m pip install "./{wheel}[server]"'
    return "Package", DASHBOARD_INSTALL
