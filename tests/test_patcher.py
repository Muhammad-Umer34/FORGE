"""The patch applier for customised components (D-284): exact, all-or-nothing, and guarded. No model, no cost."""
import pytest

from agents.frontend_generator import patcher
from agents.frontend_generator.custom_writer import CATALOGUE, variant_part
from agents.planning.content_schema import load_needs
from agents.state import Customise, ExtraProp, PlannedComponent

BASE = """import React from "react"
import { Button } from "@/components/ui/button"

export interface CardProps {
  title?: string
}

export function Card({ title = "Hi" }: CardProps) {
  return (
    <section>
      <h2>{title}</h2>
      <p>one</p>
      <p>two</p>
    </section>
  )
}
"""
HELLO = "<<<<<<< SEARCH\n      <p>one</p>\n=======\n      <p>uno</p>\n>>>>>>> REPLACE"


def _apply(reply, base=BASE):
    return patcher.apply_blocks(base, reply)


def test_apply_exact_block():
    assert "<p>uno</p>" in _apply(HELLO).text and "<p>two</p>" in _apply(HELLO).text


def test_insert_after_keeps_the_anchor():
    out = _apply("<<<<<<< INSERT_AFTER\n      <p>one</p>\n=======\n      <p>one and a half</p>\n>>>>>>> END").text
    assert out.index("<p>one</p>") < out.index("one and a half") < out.index("<p>two</p>")


def test_refuse_no_match():
    assert "not found" in _apply(HELLO.replace("<p>one</p>", "<p>three</p>")).why


def test_refuse_duplicate_anchor():
    base = BASE.replace("<p>two</p>", "<p>one</p>")
    assert "more than once" in _apply(HELLO, base).why


def test_refuse_overlapping_blocks():
    two = HELLO + "\n" + HELLO.replace("<p>one</p>", "<p>uno</p>").replace("<p>uno</p>\n>>>", "<p>eins</p>\n>>>")
    assert "overlaps" in _apply(two).why


def test_all_or_nothing():
    bad = HELLO + "\n<<<<<<< SEARCH\n      <p>nope</p>\n=======\nx\n>>>>>>> REPLACE"
    assert _apply(bad).text is None


def test_refuse_trivial_anchor_and_empty_search_and_whole_files():
    assert "not a real anchor" in _apply("<<<<<<< SEARCH\n  )\n=======\nx\n>>>>>>> REPLACE").why
    assert "empty" in _apply("<<<<<<< SEARCH\n\n=======\nx\n>>>>>>> REPLACE").why
    assert "no SEARCH/REPLACE" in _apply("export function Card() {}").why


def test_crlf_base_normalised_and_hashes_the_lf_text():
    assert _apply(HELLO, BASE.replace("\n", "\r\n")).text is not None
    assert patcher.lf("a\r\nb\rc") == "a\nb\nc"


def test_tabs_and_unicode_exact():
    base = "export function Card() {\n\treturn <p>caf\u00e9 \u2013 open</p>\n}\n"
    ok = "<<<<<<< SEARCH\n\treturn <p>caf\u00e9 \u2013 open</p>\n=======\n\treturn <p>caf\u00e9 \u2013 shut</p>\n>>>>>>> REPLACE"
    assert "shut" in _apply(ok, base).text
    assert "not found" in _apply(ok.replace("\t", "    "), base).why          # no whitespace-tolerant matching


def test_jsx_comment_anchor():
    base = BASE.replace("<p>one</p>", "{/* price */}\n      <p>one</p>")
    out = _apply("<<<<<<< INSERT_AFTER\n      {/* price */}\n=======\n      <b>size</b>\n>>>>>>> END", base).text
    assert out.index("{/* price */}") < out.index("<b>size</b>") < out.index("<p>one</p>")


def test_append_at_eof():
    out = _apply("<<<<<<< INSERT_AFTER\n  )\n}\n=======\n\nexport const X = 1\n>>>>>>> END").text
    assert out.rstrip().endswith("export const X = 1")


def _patch(reply, base=BASE):
    return patcher.patch(base, reply, "Card")


def test_size_guard_rejects_large_insert():
    many = "\n".join(f"      <p>line {i}</p>" for i in range(30))
    r = _patch(f"<<<<<<< INSERT_AFTER\n      <p>two</p>\n=======\n{many}\n>>>>>>> END")
    assert r.text is None and r.why.startswith("too_big")
    assert _patch(HELLO).text is not None


def test_export_renamed_once():
    out = patcher.prepare(BASE, "Card", "VariantHomeCard", [])
    assert out.count("export function VariantHomeCard") == 1 and "export function Card(" not in out


def test_export_rename_refuses_ambiguous():
    with pytest.raises(ValueError):
        patcher.prepare(BASE + "export function Card() {}\n", "Card", "X", [])
    with pytest.raises(ValueError):
        patcher.prepare(BASE, "Missing", "X", [])


def test_extra_props_inserted_optional():
    out = patcher.prepare(BASE, "Card", "V", [("sizes", "string"), ("big", "boolean")])
    assert "  sizes?: string\n  big?: boolean\n  title?: string" in out


def test_base_props_kept():
    gone = "<<<<<<< SEARCH\n  title?: string\n=======\n  heading?: string\n>>>>>>> REPLACE"
    r = _patch(gone)
    assert r.text is None and "props must stay" in r.why
    assert "must stay" in _patch("<<<<<<< SEARCH\nexport function Card(\n=======\nexport function Other(\n>>>>>>> REPLACE").why


def test_base_imports_allowed_new_import_flagged():
    from agents.frontend_generator.postprocess import postprocess
    code = 'import { useCart } from "@/lib/cart"\nexport function A() { const c = useCart(); return <p>{String(c)}</p> }\n'
    _, _, issues = postprocess({"components/custom/v/v.tsx": code}, "components/custom/v/")
    assert issues                                                                    # refused for a model-written part
    _, _, issues = postprocess({"components/custom/v/v.tsx": code}, "components/custom/v/",
                               patcher.imports_of('import { useCart } from "@/lib/cart"'))
    assert not issues                                                                # allowed: the library file had it
    _, _, issues = postprocess({"components/custom/v/v.tsx": code.replace("@/lib/cart", "left-pad")},
                               "components/custom/v/", patcher.imports_of('import {a} from "@/lib/cart"'))
    assert issues


@pytest.mark.parametrize("added", ["<div dangerouslySetInnerHTML={{ __html: x }} />", "const a = eval('1')",
                                   "<script>x</script>", "<iframe src='a' />", '<a href="https://evil.example">x</a>',
                                   "document.cookie = 'a'", "localStorage.setItem('a', '1')", "const m = import('x')"])
def test_added_lines_security_scan(added):
    r = _patch(f"<<<<<<< INSERT_AFTER\n      <p>one</p>\n=======\n      {added}\n>>>>>>> END")
    assert r.text is None and "added code uses" in r.why


def test_the_scan_ignores_lines_the_library_already_had():
    base = BASE.replace("<p>one</p>", '<a href="https://example.com">one</a>')
    assert _patch("<<<<<<< INSERT_AFTER\n      <p>two</p>\n=======\n      <p>three</p>\n>>>>>>> END", base).text


def test_base_hash_lf():
    import hashlib
    h = lambda t: hashlib.sha256(patcher.lf(t).encode()).hexdigest()
    assert h(BASE) == h(BASE.replace("\n", "\r\n"))


# ---- the real library file: a hand-written patch of MenuCatalogGrid becomes a checked per-site part
MENU_PATCH = """<<<<<<< SEARCH
  cartKey,
  className,
}: MenuCatalogGridProps) {
=======
  cartKey,
  className,
  sizes = [],
}: MenuCatalogGridProps) {
>>>>>>> REPLACE
<<<<<<< INSERT_AFTER
                        {item.price}
                      </span>
=======
                      {sizes.length > 0 && <span className="text-xs text-muted-foreground">{sizes.join(" / ")}</span>}
>>>>>>> END"""


def menu_section():
    return PlannedComponent(section_id="menu.menu-catalog", page="menu", component_id="menu-catalog-grid",
                            customise=Customise(change="show sizes next to the price",
                                                extra_props=[ExtraProp(name="sizes", type="string[]", sample=["S", "M", "L"])]))


def test_variant_part_from_the_real_menu_file():
    section = menu_section()
    part, files, why = variant_part(section, MENU_PATCH)
    assert why == "" and part.kind == "variant" and part.max_rounds == 2
    code = files[part.file]
    assert part.file == "components/custom/variant-menu-menu-catalog/variant-menu-menu-catalog.tsx"
    assert f"export function {part.export_name}(" in code and "sizes?: string[]" in code and "sizes.join" in code
    assert '"@/lib/cart"' in code                                  # the library's own import is allowed


def test_variant_part_refuses_a_bad_patch_and_a_section_without_customise():
    assert variant_part(menu_section(), "export function X() {}")[0] is None
    plain = PlannedComponent(section_id="menu.m", page="menu", component_id="menu-catalog-grid")
    assert variant_part(plain, MENU_PATCH)[2] == "a customised section needs a library component"
