"""Check the distribution and its documented quickstart in a fresh Python 3.12 venv."""

import argparse
import json
import os
import subprocess
import tempfile
import tomllib
import venv
import zipfile
from urllib.request import urlopen
from email.parser import BytesParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check(wheel, tag=None):
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    if tag and tag != f"v{version}":
        raise SystemExit(f"Release tag {tag} does not match v{version}")
    with zipfile.ZipFile(wheel) as archive:
        for name in ("package.json", "index.d.ts", "index.js", "README.md"):
            assert (
                archive.read(f"tracemeter/node_sdk/{name}") == (ROOT / "sdk/js" / name).read_bytes()
            )
        metadata = BytesParser().parsebytes(
            archive.read(f"tracemeter-{version}.dist-info/METADATA")
        )
    readme = metadata.get_payload(decode=True).decode()
    requirement = f"tracemeter=={version}"
    if (
        readme.strip() != (ROOT / "README.md").read_text(encoding="utf-8").strip()
        or f"uvx tracemeter@{version}" not in readme
        or f'python -m pip install "{requirement}"' not in readme
        or "archive/refs/heads/main.zip" in readme
        or "preview-only" in readme
    ):
        raise SystemExit("The packaged README must match README.md and pin the release version")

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

        run("pip", "install", "-q", str(wheel.resolve()))
        if run("tracemeter", "--version").strip() != f"tracemeter {version}":
            raise SystemExit("Installed version does not match project metadata")
        if "71 sample runs" not in run("tracemeter", "demo", "--summary"):
            raise SystemExit("Offline demo unavailable")
        run("pip", "check")
        checks = json.loads(run("tracemeter", "doctor", "--test", "--json"))
        if not any(c["name"] == "Dashboard" and c["status"] == "ok" for c in checks):
            raise SystemExit("Dashboard unavailable")
        sample = json.loads(run("tracemeter", "evaluate", "--example", "--json"))
        assert sample["recommended"] == "sample-large"
        assert any(c["name"] == "Capture" and c["status"] == "ok" for c in checks)
        process = subprocess.Popen(
            [python, "-m", "tracemeter", "start", "--no-open", "--port", "0"],
            cwd=folder,
            env=env,
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            url = process.stdout.readline().split()[1]
            with urlopen(url, timeout=10) as page:
                assert b"Explore sample data" in page.read()
            with urlopen(url + "/portfolio/api", timeout=10) as summary:
                assert json.load(summary)["products"] == []
            for asset in ("portfolio.js", "portfolio-forms.js", "portfolio.css", "theme.js"):
                with urlopen(url + "/static/" + asset, timeout=10) as response:
                    assert response.read()
            with urlopen(url + "/space/sample/api/stats", timeout=10) as stats:
                assert json.load(stats)["trace_count"] == 71
        finally:
            process.terminate()
            process.wait(timeout=10)
        run("pip", "install", "-q", f"tracemeter[server]=={version}")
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
