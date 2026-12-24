"""Optional UI smoke test. Start tracemeter demo first."""

import shutil
import sys

from playwright.sync_api import expect, sync_playwright


def check(url):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page(color_scheme="light")
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.goto(url)
        find = page.locator
        expect(find(".source")).to_have_text("Demo data")
        expect(find("#runs tbody tr")).to_have_count(6)
        find("#theme").click()
        page.reload()
        expect(find("html")).to_have_attribute("data-theme", "dark")
        find("#series button").last.click()
        find("#plot svg").focus()
        page.keyboard.press("ArrowLeft")
        expect(find("#plot [role=status]")).to_contain_text("UTC")
        find(".legend button").first.click()
        expect(find("#model")).to_have_value("gpt-4o")
        find("#reset").click()
        expect(find("#runs tbody tr")).to_have_count(25)
        find("#next").click()
        expect(find("#pages span")).to_contain_text("Page 2")
        find("#status").select_option("error")
        expect(find("#runs tbody tr")).to_have_count(3)
        find(".trace").first.click()
        expect(find("dialog")).to_contain_text("timed out")
        find("summary").first.click()
        expect(find("details pre").first).to_be_visible()
        page.keyboard.press("Escape")
        for i in range(2):
            find(".choose input").nth(i).check()
        find("#compare").click()
        expect(find("dialog")).to_contain_text("Change (B − A)")
        find("#close").click()
        find("#export").click()
        with page.expect_download() as info:
            find("dialog a").last.click()
        assert info.value.suggested_filename == "tracemeter.json"
        page.keyboard.press("Escape")
        find("#name").fill("missing-run")
        expect(find("#message")).to_contain_text("No matching traces")
        find("#message button").click()
        expect(find("#runs tbody tr")).to_have_count(25)
        find("nav a").last.click()
        find("#group").select_option("day")
        expect(find("#breakdown th").first).to_have_text("Date (UTC)")
        page.set_viewport_size({"width": 375, "height": 812})
        for link in find("nav a").all():
            link.click()
            expect(find("#content")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    check(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765")
    print("Dashboard checks passed")
