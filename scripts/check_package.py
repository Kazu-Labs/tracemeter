"""Check the distribution and its documented quickstart in a fresh Python 3.12 venv."""

import argparse
import json
import os
import subprocess
import tempfile
import tomllib
import venv
import zipfile
from email.parser import BytesParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check(wheel, tag=None):
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    if tag and tag != f"v{version}":
        raise SystemExit(f"Release tag {tag} does not match v{version}")
    with zipfile.ZipFile(wheel) as archive:
        metadata = BytesParser().parsebytes(
            archive.read(f"tracemeter-{version}.dist-info/METADATA")
        )
    readme = metadata.get_payload(decode=True).decode()
    requirement = f"tracemeter[server]=={version}"
    if (
        f'uvx --from "{requirement}" tracemeter demo --open' not in readme
        or f'python -m pip install "{requirement}"' not in readme
        or "archive/refs/heads/main.zip" in readme
        or "preview-only" in readme
    ):
        raise SystemExit("The package quickstart must install the version being released")

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        venv.create(folder / "env", with_pip=True)
        python = folder / "env" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        env = {
            k: v for k, v in os.environ.items() if not k.startswith(("TRACEMETER_", "PYTHONPATH"))
        }
        env.update(HOME=tmp, USERPROFILE=tmp, TRACEMETER_DB_PATH=str(folder / "trace.db"))

        def run(module, *args):
            return subprocess.check_output(
                [python, "-m", module, *args], text=True, cwd=folder, env=env, timeout=180
            )

        # Test the base install first, then the exact upgrade path it prints.
        run("pip", "install", "-q", str(wheel.resolve()))
        if run("tracemeter", "--version").strip() != f"tracemeter {version}":
            raise SystemExit("Installed version does not match project metadata")
        result = run("tracemeter", "demo")
        if "71 sample runs" not in result or f'pip install "{requirement}"' not in result:
            raise SystemExit("Base install did not offer the matching dashboard extra")
        run("pip", "install", "-q", requirement)
        run("pip", "check")
        checks = json.loads(run("tracemeter", "doctor", "--json"))
        if not any(c["name"] == "Dashboard" and c["status"] == "ok" for c in checks):
            raise SystemExit("Dashboard unavailable after installing the server extra")
        run("tracemeter", "demo", "--no-serve", "--db", "sample.db")
        run(
            "tracemeter",
            "check",
            "--db",
            "sample.db",
            "--name",
            "rag_pipeline",
            "--max-cost",
            "0.20",
            "--require-model-calls",
        )
        run("tracemeter", "report", "--db", "sample.db", "-o", "summary.html")
        if not (folder / "summary.html").stat().st_size or (folder / "trace.db").exists():
            raise SystemExit("Expected a standalone report and an untouched default database")
    print(f"Verified TraceMeter {version} packaging, dashboard install, demo and report")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    parser.add_argument("--tag", help="Expected GitHub release tag")
    args = parser.parse_args()
    check(args.wheel, args.tag)
