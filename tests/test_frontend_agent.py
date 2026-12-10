

def test_a_part_links_only_to_the_sites_own_pages():
    """Acceptance run U09 (D-476): an AI part linked to /contact on a site with no Contact page."""
    from agents.frontend_generator.postprocess import own_links
    code = '<a href="/contact">Ask</a><a href="/about#team">Team</a><Link href={"/flats?x=1"}>F</Link>' \
           '<a href="/api/site/x">api</a>'
    out, moved = own_links({"components/custom/a/a.tsx": code, "x.json": '"href": "/contact"'}, {"/", "/about"})
    tsx = out["components/custom/a/a.tsx"]
    assert 'href="/"' in tsx and 'href="/about#team"' in tsx and 'href={"/"}' in tsx and "/api/site/x" in tsx
    assert sorted(moved) == ["/contact", "/flats?x=1"] and out["x.json"] == '"href": "/contact"'
