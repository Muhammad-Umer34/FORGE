# D:\FYP\FORGE-1\agents\thumbnail.py
"""
A picture of a built site's home page for the projects list (D-270): the running preview (FORGE's own local site)
opened in a headless browser at a laptop size. Only localhost previews are opened.
"""
from urllib.parse import urlparse

VIEWPORT = {"width": 1280, "height": 800}


def capture(url: str) -> bytes:
    """PNG of the page's first screen. Raises ValueError for anything but a local preview."""
    if urlparse(url).hostname not in ("127.0.0.1", "localhost"):
        raise ValueError("only FORGE's own previews are captured")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page(viewport=VIEWPORT)
            page.goto(url, wait_until="load", timeout=30_000)
            page.wait_for_timeout(1500)                  # fonts and the hero picture settle
            return page.screenshot(type="png")
        finally:
            browser.close()
