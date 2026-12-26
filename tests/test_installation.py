"""Setup commands must work in a new environment without revealing the demo's paths."""

import json
from importlib.metadata import PackageNotFoundError
from types import SimpleNamespace

import pytest

from tracemeter import __version__, installation

ARCHIVE = "https://github.com/Kazu-Labs/tracemeter/archive/refs/heads/main.zip"
WHEEL = f"tracemeter-{__version__}-py3-none-any.whl"


def origin(monkeypatch, raw):
    package = SimpleNamespace(read_text=lambda path: raw)
    monkeypatch.setattr(installation, "distribution", lambda name: package)


@pytest.mark.parametrize(
    "raw",
    [None, "broken", "[]", '{"url":"https://private.example.org/secret.whl"}'],
)
def test_registry_or_unknown_origin(monkeypatch, raw):
    origin(monkeypatch, raw)
    assert installation.app_install() == (
        "Package",
        f'python -m pip install "tracemeter[server]=={__version__}"',
    )


@pytest.mark.parametrize(
    ("info", "source", "spec"),
    [
        ({"url": ARCHIVE}, "GitHub", f"tracemeter[server] @ {ARCHIVE}"),
        (
            {
                "url": "https://github.com/Kazu-Labs/tracemeter.git",
                "vcs_info": {"commit_id": "a" * 40},
            },
            "GitHub",
            "tracemeter[server] @ https://github.com/Kazu-Labs/tracemeter/archive/"
            + "a" * 40
            + ".zip",
        ),
        ({"url": "file:///private/app", "dir_info": {}}, "Checkout", ".[server]"),
        ({"url": "file:///private/dist/" + WHEEL}, "Wheel", f"./{WHEEL}[server]"),
    ],
)
def test_reuse_install_source(monkeypatch, info, source, spec):
    origin(monkeypatch, json.dumps(info))
    assert installation.app_install() == (source, f'python -m pip install "{spec}"')


def test_source_without_metadata(monkeypatch):
    def missing(name):
        raise PackageNotFoundError(name)

    monkeypatch.setattr(installation, "distribution", missing)
    monkeypatch.setattr(installation, "__version__", "0.0.0+unknown")
    assert installation.app_install() == ("Checkout", 'python -m pip install ".[server]"')
