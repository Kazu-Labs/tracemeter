"""Check run --open against a temporary, offline workload. Requires Playwright."""

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

WORKLOAD = """
from pathlib import Path
import time
import tracemeter as tm

def wait_for(file):
    deadline = time.monotonic() + 30
    while not Path(file).exists():
        if time.monotonic() > deadline:
            raise TimeoutError(file)
        time.sleep(.05)

wait_for("start")
with tm.span("retrieve"):
    pass
wait_for("next")
with tm.span("answer") as step:
    step.set_attribute("gen_ai.request.model", "test")
    step.set_attribute("tracemeter.cost.usd", 0.005)
Path("recorded").write_text("ready")
wait_for("finish")
"""


def wait_for(path, process):
    deadline = time.monotonic() + 15
    while not path.exists() or not path.stat().st_size:
        if process.poll() is not None or time.monotonic() > deadline:
            raise RuntimeError(f"Did not receive {path.name} from test run")
        time.sleep(0.05)


def check(page, folder, process):
    url = folder / "url"
    wait_for(url, process)
    assert "/#traces?run=" in url.read_text()
    page.goto(url.read_text())
    watch = page.locator("#watch")
    steps = watch.locator("details")
    expect(watch).to_contain_text("Waiting for the first step")
    (folder / "start").touch()
    expect(steps).to_have_count(1)
    expect(watch.locator(".takeaway")).to_have_count(0)
    page.click("#live")
    (folder / "next").touch()
    wait_for(folder / "recorded", process)
    # Stay paused for longer than one complete poll interval.
    page.wait_for_timeout(2500)
    expect(steps).to_have_count(1)
    page.click("#live")
    expect(steps).to_have_count(2)
    expect(watch).to_contain_text("$0.005")
    (folder / "finish").touch()
    expect(steps).to_have_count(3)
    expect(watch.locator("h2")).to_contain_text("Complete")
    expect(watch.locator(".takeaway")).to_contain_text("Highest cost")
    watch.locator("[data-step]").click()
    expect(watch.locator("details[open]")).to_contain_text("answer")


def main():
    with TemporaryDirectory() as tmp, sync_playwright() as playwright:
        folder = Path(tmp)
        (folder / "orders.py").write_text(WORKLOAD)
        (folder / "browser.py").write_text(
            "from pathlib import Path\nimport sys\nPath('url').write_text(sys.argv[1])"
        )
        browser = playwright.chromium.launch(executable_path=shutil.which("chromium"))
        python = sys.argv[1] if len(sys.argv) > 1 else sys.executable
        env = dict(os.environ, BROWSER=f'"{sys.executable}" browser.py %s')
        process = subprocess.Popen(
            [
                python,
                "-m",
                "tracemeter",
                "run",
                "--open",
                "--port",
                "0",
                "--db",
                "test.db",
                "orders.py",
            ],
            cwd=folder,
            env=env,
        )
        try:
            check(browser.new_page(), folder, process)
            process.send_signal(signal.SIGINT)
            assert process.wait(timeout=10) == 0
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            browser.close()
    print("Live dashboard checks passed")


if __name__ == "__main__":
    main()
