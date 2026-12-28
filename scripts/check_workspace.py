"""Exercise the launcher, storage and private exports against disposable local data."""

import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

SCRIPT = """
import sys
import tracemeter as tm

with tm.span("private_step") as step:
    step.set_attributes({
        "gen_ai.request.model": "gpt-4o",
        "gen_ai.usage.input_tokens": 1000,
        "gen_ai.usage.output_tokens": 200,
        "tracemeter.cost.usd": float(sys.argv[1]),
        "private": "sensitive prompt",
    })
"""


@contextmanager
def start(python, env, folder, port="0"):
    process = subprocess.Popen(
        [python, "-m", "tracemeter", "start", "--no-open", "--port", port],
        cwd=folder,
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        yield process.stdout.readline().split()[1]
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)


def exports(page, *, comparison):
    page.click("dialog .share")
    for button, ext in (("savePng", "png"), ("saveHtml", "html")):
        with page.expect_download() as download:
            page.click("#" + button)
        assert download.value.suggested_filename == "tracemeter-results." + ext
        data = download.value.path().read_bytes()
        if ext == "png":
            assert data.startswith(b"\x89PNG")
        else:
            assert b"1,200" in data and b"$0.0045" in data
            if comparison:
                assert b"50%" in data
            assert b"<script" not in data and b"http" not in data
        for private in (b"private_task", b"private_step", b"sensitive prompt", b"gpt-4o"):
            assert private not in data
    page.keyboard.press("Escape")


def check(page, python, folder):
    env = dict(
        os.environ,
        HOME=str(folder),
        USERPROFILE=str(folder),
        TRACEMETER_DB_PATH=str(folder / "local.db"),
    )
    (folder / "task.py").write_text(SCRIPT)
    for cost in ("0.0045", "0.00225"):
        subprocess.run(
            [
                python,
                "-m",
                "tracemeter",
                "run",
                "--project",
                "support",
                "--name",
                "private_task",
                "task.py",
                cost,
            ],
            cwd=folder,
            env=env,
            check=True,
        )
    find = page.locator
    with start(python, env, folder) as url:
        page.goto(url)
        page.click('a[href$="#connect"]')
        expect(find("#runCommand")).to_be_visible()
        page.click("#nodeSetup")
        expect(find("#nodeGuide")).to_contain_text(url + "/space/local/v1/traces")
        with page.expect_download() as sdk:
            page.click("#nodeGuide a[download]")
        assert sdk.value.suggested_filename == "tracemeter-node.tgz"
        page.click("#pythonSetup")
        page.click("#offlineTest")
        expect(find("#offlineResult")).to_contain_text("read back")
        find("#client").select_option("gemini")
        expect(find("#runCommand")).to_contain_text("--provider gemini")
        expect(find("#captureStatus")).to_contain_text("Waiting for a new run")
        page.keyboard.press("Escape")
        page.click("#spaces")
        page.click('a[href="/space/p-support/"]')
        page.click('nav a[href="#traces"]')
        expect(find(".trace")).to_have_count(2)
        find(".trace").last.click()
        expect(find("dialog .forecast")).to_contain_text("$45.00")
        page.click("dialog .pin")
        expect(find("dialog .pin")).to_have_text("Remove baseline")
        exports(page, comparison=False)
        page.goto(url)
        expect(find("#resume small")).to_contain_text("support")
        page.click("#resume")
        expect(find("h1")).to_have_text("Traces")
        expect(find(".trace")).to_have_count(2)
        instance = find("body").get_attribute("data-instance")
    expect(find("#connection")).to_be_visible(timeout=8000)
    with start(python, env, folder, url.rsplit(":", 1)[1]):
        expect(find("body")).not_to_have_attribute("data-instance", instance, timeout=8000)
        page.set_viewport_size({"width": 375, "height": 810})
        find(".trace").first.click()
        page.click(".compareBase")
        expect(find(".before-after")).to_contain_text("−50%")
        assert find("dialog").evaluate("el=>el.scrollWidth <= el.clientWidth")
        exports(page, comparison=True)
        find(".trace").first.click()
        page.click(".remove-run")
        expect(find("#deleteNow")).to_be_disabled()
        page.fill("#confirmText", "DELETE")
        page.click("#deleteNow")
        expect(find(".trace")).to_have_count(1)
        page.click("#spaces")
        page.click("#clearRuns")
        page.fill("#confirmText", "DELETE")
        page.click("#deleteNow")
        expect(find("#start")).to_be_visible()
        assert not (folder / "local.db").exists()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=shutil.which("chromium"))
        try:
            check(
                browser.new_page(locale="en-US"),
                sys.argv[1] if len(sys.argv) > 1 else sys.executable,
                Path(tmp),
            )
        finally:
            browser.close()
    print("Workspace, restart, private exports, baseline and deletion checks passed")
