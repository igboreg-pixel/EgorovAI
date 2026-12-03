"""End-to-end smoke test for Pulse Station in a controlled Chromium page."""
from __future__ import annotations
from pathlib import Path
import base64
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1] / "web"


def main() -> None:
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    art = ROOT / "assets" / "station-keyart.webp"
    assert art.is_file() and art.stat().st_size > 20_000, "Original station key art is missing or unexpectedly small"
    art_data = base64.b64encode(art.read_bytes()).decode("ascii")
    html = html.replace(
        'src="assets/station-keyart.webp"',
        f'src="data:image/webp;base64,{art_data}"',
        1,
    )
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            executable_path="/usr/bin/chromium",
            args=["--no-sandbox"],
        )
        page = browser.new_page(
            viewport={"width": 390, "height": 844},
            device_scale_factor=1,
            is_mobile=True,
            has_touch=True,
        )
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_content(html, wait_until="load")
        assert page.locator("#intro.active").count() == 1
        art_state = page.locator(".hero-art img").evaluate("e => ({complete:e.complete, width:e.naturalWidth})")
        assert art_state["complete"] and art_state["width"] >= 1000, art_state
        page.locator("#continueBtn").click()

        for level in range(6):
            assert page.locator("#game.active").count() == 1
            assert page.locator("#board .cell").count() == 49
            # Return every unlocked channel to its authored solution orientation.
            entries = page.evaluate(
                "state.tiles.map((t,k)=>t && !t.locked && t.type!=='ice' "
                "? ({k,rot:t.rot,max:(t.base.length===2 && OPP[t.base[0]]===t.base[1])?2:4}) "
                ": null).filter(Boolean)"
            )
            for item in entries:
                turns = (-item["rot"]) % item["max"]
                for _ in range(turns):
                    page.locator(f'#board [data-k="{item["k"]}"]').click()
            page.locator("#pulseBtn").click()
            page.wait_for_selector("#overlay.show", timeout=5000)
            assert page.locator("#modal h2").inner_text() == "Импульс принят"
            if level < 5:
                page.locator("#modalNext").click()
                page.wait_for_timeout(80)
            else:
                page.locator("#modalNext").click()
                page.wait_for_selector("#endingOpen", timeout=2000)
                page.locator("#endingOpen").click()
                page.wait_for_selector("#finishBtn", timeout=2000)
                page.locator("#finishBtn").click()

        assert page.locator("#intro.active").count() == 1
        print("POST GAME:", page.locator("#continueBtn").inner_text(), page.evaluate("({completed:state.completed, screen:state.screen, ending:state.ending})"))
        assert not errors, errors

        viewport_results = []
        for width, height in [(320, 720), (390, 844), (844, 390), (1365, 768)]:
            page.set_viewport_size({"width": width, "height": height})
            result = page.evaluate(
                "({width:document.documentElement.clientWidth, scrollWidth:document.documentElement.scrollWidth})"
            )
            viewport_results.append(result)
            assert result["scrollWidth"] <= result["width"] + 1, result
        browser.close()

    print("PASS: original station artwork loaded; all 6 sectors solved; ending flow; no JS errors. (Persistence requires a real-origin browser test.)")
    print("PASS: no horizontal overflow at 320x720, 390x844, 844x390, 1365x768.")


if __name__ == "__main__":
    main()
