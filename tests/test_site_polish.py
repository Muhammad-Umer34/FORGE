"""Friend test Day 5 (D-302): no template text or dead links on a built site, a form that keeps what was typed, no
development badge. Reads the library files: the site build itself is covered by the gate tests."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_no_template_text_or_dead_links_in_the_library_parts():
    assert "Next-Gen AI" not in read("components/Hero.tsx")
    assert 'href="#"' not in read("components/Footer.tsx") and 'href="#"' not in read("components/Navbar.tsx")
    assert "Privacy Policy" not in read("components/Footer.tsx")           # no link to a page that does not exist


def test_the_form_keeps_what_was_typed_until_it_is_sent():
    form = read("site_template/components/DataForm.tsx")
    assert "sessionStorage.getItem(draftKey)" in form and "sessionStorage.removeItem(draftKey)" in form


def test_no_development_badge_on_the_site_or_the_studio():
    assert "devIndicators: false" in read("site_template/next.config.ts") and "devIndicators: false" in read("frontend/next.config.ts")
