"""Exercise the multi-product UI and team onboarding with a temporary home and synthetic calls."""

import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

from check_workspace import SCRIPT, start
from playwright.sync_api import expect, sync_playwright


@contextmanager
def server(python, env, folder):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    url = "http://127.0.0.1:" + port
    process = subprocess.Popen(
        [python, "-m", "tracemeter", "team", "--directory", str(folder), "--port", port],
        env=env,
        cwd=folder,
        stdout=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            try:
                with urlopen(url, timeout=2):
                    break
            except OSError:
                if process.poll() is not None:
                    raise RuntimeError("Could not start team server") from None
                time.sleep(0.1)
        else:
            raise TimeoutError("Server readiness")
        yield url
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)


def check(p, python, folder):
    env = dict(
        os.environ,
        HOME=str(folder),
        USERPROFILE=str(folder),
        TRACEMETER_DB_PATH=str(folder / "local.db"),
    )
    (folder / "task.py").write_text(SCRIPT)

    def command(*args):
        subprocess.run([python, "-m", "tracemeter", *args], env=env, cwd=folder, check=True)

    def add():
        p.locator("#add:visible, [data-do=add]:visible").first.click()
        p.fill("[name=name]", "Support")
        p.select_option("[name=environment]", "production")
        expect(p.locator("[name=key]:visible")).to_have_value("support")
        p.click("#editForm button[type=submit]")
        expect(p.locator("#capture")).to_be_visible()

    def capture():
        expect(p.locator("#capture")).to_contain_text("1 priced", timeout=10000)
        p.click("#close")
        expect(p.locator("#tiles")).to_contain_text("$0.0045")

    def record():
        command("run", "--project", "support", "--name", "task", "task.py", "0.0045")

    with start(python, env, folder) as url:
        p.goto(url)
        p.click('a[href="/portfolio"]')
        add()
        p.select_option("[name=runtime]", "node")
        expect(p.locator("#code")).to_contain_text(url + "/space/p-support/v1/traces")
        p.select_option("[name=runtime]", "otel")
        expect(p.locator("#code")).to_contain_text("OTLP")
        p.select_option("[name=runtime]", "python")
        p.select_option("[name=client]", "gemini")
        expect(p.locator("#code")).to_contain_text(
            "--project support --name task --provider gemini"
        )
        record()
        capture()
        p.click("[data-do=detail]")
        p.click("[data-do=edit]")
        p.fill("[name=budget]", "0.005")
        p.click("#editForm button")
        expect(p.locator("#alerts")).to_contain_text("90%")
        p.click('a[href="#billing"]')
        p.click("[data-do=import]")
        stamp = datetime.now(timezone.utc).date().isoformat()
        p.set_input_files(
            "[name=file]",
            {
                "name": "daily.csv",
                "mimeType": "text/csv",
                "buffer": f"date,cost_usd\n{stamp},2.50".encode(),
            },
        )
        p.click("#editForm button")
        expect(p.locator("#preview")).to_contain_text("$2.50")
        expect(p.locator("[name=use_bill]")).not_to_be_checked()
        p.click("#editForm button")
        expect(p.locator("dialog")).to_contain_text("Billed $2.50")
        p.click("#close")
        p.click('a[href="#business"]')
        p.click("[data-do=units]")
        p.fill("[name=customers]", "2")
        p.click("#editForm button")
        expect(p.locator("#panel")).to_contain_text("$0.00225")
        p.click("#reports")
        with p.expect_download() as download:
            p.click("dialog a[download]")
        html = download.value.path().read_text()
        assert "Support" in html and "private_step" not in html
        p.click("#close")
        p.click("#theme")
        p.set_viewport_size({"width": 360, "height": 780})
        for tab in ["products", "billing", "business", "savings"]:
            p.click(f'a[href="#{tab}"]')
            expect(p.locator(f'a[href="#{tab}"]')).to_have_attribute("aria-current", "page")
            assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
        p.click("[data-do=suggestion]")
        p.click("[data-do=track]")
        expect(p.locator("[data-do=stop]")).to_be_visible()
        p.click("[data-do=suggestion]")
        p.get_by_text("Compare quality", exact=True).click()
        expect(p.locator("#qualityRows")).to_be_visible()

        # Follow the bill-first path from the guide on a narrow screen.
        p.goto(url + "/portfolio?environment=production")
        p.click("#add")
        p.fill("[name=name]", "Search")
        p.select_option("[name=next]", "import")
        p.click("#editForm button[type=submit]")
        p.set_input_files(
            "[name=file]",
            {
                "name": "costs.csv",
                "mimeType": "text/csv",
                "buffer": b"date,cost_usd\n2026-06-01,40\n2026-06-02,60",
            },
        )
        p.click("#editForm button")
        use_bill = p.locator("[name=use_bill]")
        expect(use_bill).to_be_checked()
        use_bill.uncheck()
        use_bill.check()
        p.get_by_text("Confirm import", exact=True).click()
        p.click("dialog [data-do=units]")
        p.fill("[name=conversations]", "250")
        p.fill("[name=revenue]", "2000")
        p.click("#editForm button[type=submit]")
        expect(p.locator("#panel")).to_contain_text("$0.40")
        p.reload()
        expect(p.locator("#month")).to_have_value("2026-06")
        expect(p.locator("#env")).to_have_value("production")
        expect(p.locator("#panel")).to_contain_text("5%")
    env["TRACEMETER_ADMIN_KEY"] = secrets.token_urlsafe(32)
    with server(python, env, folder) as url:

        def login(key):
            p.fill("#signin input", key)
            p.click("#signin button")
            expect(p.locator("#workspace")).to_be_visible()

        p.goto(url)
        login(env["TRACEMETER_ADMIN_KEY"])
        add()
        p.click("[data-do=collector]")
        expect(p.locator("#title")).to_have_text("Ingestion key")
        env["TRACEMETER_INGEST_KEY"] = p.locator("dialog pre").first.inner_text()
        p.click("[data-do=connect]")
        record()
        command(
            "send",
            "--project",
            "support",
            "--last",
            "--endpoint",
            url + "/collect/support/v1/traces",
        )
        capture()
        p.click("[data-do=detail]")
        p.click('dialog a[href*="overview"]')
        expect(p.locator("#runs .trace")).to_have_count(1)
        p.click("#spaces")
        p.click("#settings")
        p.click("[data-do=invite]")
        p.fill("[name=name]", "Alex")
        p.click("#editForm button")
        invite = p.locator("dialog pre").inner_text()
        p.click("#close")
        p.click("#logout")
        login(invite)
        expect(p.locator("#title")).to_have_text("Save your personal key")
        p.click("#close")
        expect(p.locator("#add")).to_be_hidden()
        p.click("[data-do=detail]")
        expect(p.locator("dialog a[href*='/space/']")).to_have_count(0)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        errors = []
        try:
            page = browser.new_page(locale="en-US")
            page.set_default_timeout(7000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on(
                "console",
                lambda msg: (
                    errors.append(msg.text) if "Content Security Policy" in msg.text else None
                ),
            )
            check(page, sys.argv[1] if len(sys.argv) > 1 else sys.executable, Path(tmp))
            assert not errors, errors
        finally:
            browser.close()
    print("Product onboarding, billing, units, savings, team sharing and viewer checks passed")
