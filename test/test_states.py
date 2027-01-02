"""Pages that show only what the database gives (plans/data-plan.md, part 4): copies of its rows in the code are found, and every page is looked at
without rows, without an answer and while saving fails. Real PostgreSQL, PostgREST and browser. No model."""
from types import SimpleNamespace

import pytest

from lib.agents import datatest, states
from lib.agents.datatest import DataTest
from lib.backend import admin, testdb
from lib.backend.access_matrix import DataModel
from lib.backend.prompts import CONTENT_CHANGE_RULES, CONTENT_PAGE_RULES
from lib.orchestrator import pipeline
from lib.sandbox.sandbox import TEMPLATE, LocalSandbox
from lib.verify import copies, gate
from test_content import MATRIX, MODEL, ROWS, ROWS_FILE, SEED, TABLES, TABLES_FILE
from test_datatest import library, step                                              # noqa: F401  (also finds PostgREST)

needs_site = pytest.mark.skipif(bool(testdb.problem()) or not (TEMPLATE / "node_modules" / "vite").is_dir(), reason=testdb.problem() or "no template packages")
LOAD = """    const load = async () => {
      setFailed(false)
      if (!supabase) return setFailed(true)
      const { data, error } = await supabase.from("dishes").select("*").order("name")
      if (error) setFailed(true)
      else setDishes(data)
    }
    useEffect(() => { void load() }, [])
"""
APP = """import { useEffect, useState } from "react";
import { Route, Routes } from "react-router-dom";

import type { Database } from "@/integrations/supabase/database.types";
import { supabase } from "@/integrations/supabase/client";

type Dish = Database["public"]["Tables"]["dishes"]["Row"];

function Menu() {
    const [dishes, setDishes] = useState<Dish[] | null>(null)          // null: still loading
    const [failed, setFailed] = useState(false)
    const [note, setNote] = useState("")
    const [said, setSaid] = useState("")
    const [wrong, setWrong] = useState("")
""" + LOAD + """    const send = async () => {
      if (!supabase) return
      setWrong("")
      const { error } = await supabase.from("wishes").insert({ body: note })
      if (error) return setWrong("Your wish was not saved. Please try again.")
      setSaid("Thank you for your wish")
      setNote("")
    }
    return <main><h1>Our kitchen</h1>
      {failed ? <div role="alert">Could not load. Please try again. <button onClick={() => void load()}>Try again</button></div>
        : !dishes ? <p aria-busy="true">Loading</p>
        : !dishes.length ? <p role="status">Nothing here yet</p>
        : <ul>{dishes.map((d) => <li key={d.id}>{d.name}</li>)}</ul>}
      <label>Wish <input value={note} onChange={(e) => setNote(e.target.value)} /></label>
      <button onClick={() => void send()}>Send</button><p>{said}</p>{wrong && <p role="alert">{wrong}</p>}
    </main>
}

function About() {
  return <main><h1>About us</h1><p>We cook.</p></main>;
}

export default function App() {
  return <Routes><Route path="/" element={<Menu />} /><Route path="/about" element={<About />} /></Routes>;
}
"""
WISHES = """CREATE TABLE IF NOT EXISTS public.wishes (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), body text NOT NULL);
ALTER TABLE public.wishes ENABLE ROW LEVEL SECURITY; GRANT INSERT ON public.wishes TO anon; GRANT INSERT ON public.wishes TO authenticated;
CREATE POLICY wishes_add ON public.wishes FOR INSERT WITH CHECK (char_length(body) < 500);
"""
WISH = DataTest(id="d1", name="A visitor sends a wish", covers=["add to wishes (src/App.tsx)"], steps=[
    step("goto", "/"), step("fill", "Wish", "More soup please"), step("click", "Send"), step("expect_text", "Thank you"),
    step("expect_data", "wishes", "added", "More soup")])


@pytest.fixture
def box(tmp_path, library):                                                          # noqa: F811
    found = LocalSandbox("states", tmp_path / "states").create()
    found.overlay(TEMPLATE.with_name("supabase"))
    model = {**MODEL, "tables": [*MODEL["tables"], {"name": "wishes"}]}
    for rel, text in {TABLES_FILE: TABLES + WISHES, ROWS_FILE: ROWS, "supabase/seed.sql": SEED + "\nINSERT INTO public.wishes (body) VALUES ('a'), ('b');", "spec/data-model.json": DataModel.model_validate(model).model_dump_json(),
                      "spec/access-matrix.yaml": MATRIX + "  - {table: wishes, anon: {insert: allow}, owner: {insert: allow}, other_user: {insert: allow}, admin: {select: allow}}\n",
                      "src/App.tsx": APP}.items():
        found.write_file(rel, text)
    admin.write(found)
    yield found
    found.stop()
    if (packages := found.root / "node_modules").is_symlink() or packages.is_junction():           # the link only
        packages.unlink() if packages.is_symlink() else packages.rmdir()


def change(box, *pairs):
    text = APP
    for old, new in pairs:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    box.write_file("src/App.tsx", text)


def tried(box):
    return {r.name: r.detail for r in states.check(box, [WISH], datatest._prepare)}


DOWN, EMPTY, SAVING = "The page / when the database does not answer", "The page / when nothing is in its list yet", "A visitor sends a wish, when saving fails"


@needs_site
def test_a_page_written_as_the_rules_say_passes_everything(box):
    assert all(line.strip() in CONTENT_PAGE_RULES for line in [*LOAD.splitlines(), 'type Dish = Database["public"]["Tables"]["dishes"]["Row"]'])      # the shape in the rules is the one tried here
    result = gate.run_gate(box)
    assert result.ok, gate.report(result)
    assert tried(box) == {DOWN: "", EMPTY: "", SAVING: ""}                            # /about reads nothing, so it is not in the list


@needs_site
def test_pages_that_hide_a_fault_are_found(box):
    change(box, ("if (error) setFailed(true)", 'if (error) setDishes([{ id: "1", name: "Soup" }, { id: "2", name: "Bread" }] as Dish[])'),
           ('if (error) return setWrong("Your wish was not saved. Please try again.")', "if (error) console.log(error)"),
           ('<p role="status">Nothing here yet</p>', "null"))
    found = tried(box)
    assert 'it still shows "Soup", "Bread" of dishes' in found[DOWN] and "could not load" in found[DOWN]
    assert "no fault" in found[EMPTY]
    assert 'it says "Thank you", but the database refused' in found[SAVING] and "not saved" in found[SAVING]
    result = gate.run_gate(box)
    assert [(s.name, i.file) for s in result.steps if not s.ok for i in s.issues] == [("copies", "src/App.tsx")]


@needs_site
def test_a_list_that_loads_for_ever_and_one_that_nobody_reads_are_found(box):
    change(box, ("if (error) setFailed(true)\n", "if (error) return\n"), ("      else setDishes(data)", "      if (data?.length) setDishes(data)"))
    found = tried(box)
    assert "nothing says that it could not load" in found[DOWN] and "no fault" in found[EMPTY]
    change(box, (LOAD, ""), ("const [dishes, setDishes]", "const [dishes]"), ("const [failed, setFailed]", "const [failed]"), ('<button onClick={() => void load()}>Try again</button>', ""), ('type Dish = Database["public"]["Tables"]["dishes"]["Row"]', "type Dish = { id: string; name: string }"))
    text = box.read_file("src/App.tsx").replace("dishes", "meals")
    box.write_file("src/App.tsx", text)
    assert "no page reads the table dishes" in tried(box)["The site shows its dishes"]


ROWS_SAID = {("dishes", "name"): ["Soup", "Bread", "Apple pie"], ("dishes", "kind"): ["warm", "warm", "sweet"],
             ("branches", "phone"): ["+49 30 1234567"], ("branches", "about"): ["A quiet place by the river, open all year."], ("branches", "town"): ["Ulm"]}


@pytest.mark.parametrize("code, copied", [
    ('const menu = [{ name: "Soup", price: 4 }, { name: "Bread", price: 2 }]', ['"Soup", "Bread" of dishes']),
    ("export const A = () => <ul><li>Soup</li><li>\n  Apple pie\n</li></ul>", ['"Soup", "Apple pie" of dishes']),
    ('export const A = () => <a href="tel:+49301234567">Call</a>', ['"+49 30 1234567" of branches']),
    ("const t = `Welcome! A quiet place by the river,\n open all year.`", ['"A quiet place by the river, open all year." of branches']),
    ('const h = "Soup"', []),                                                         # one short word can be there by chance
    ('const h = "Our Soup and Bread"', []),
    ('const k = ["warm", "sweet"]; const t = "Ulm"', []),                             # a kind that rows share, and a single short row
    ('const icons = { "Soup": 1, "Bread": 2 }; type T = "Soup" | "Bread"; const a = (x: string) => x === "Soup" || x === "Bread"', []),
    ('// "Soup", "Bread"\nconst a = 1', []),
])
def test_copies_of_rows_are_found_and_words_that_only_look_like_one_are_not(tmp_path, code, copied):
    box = LocalSandbox("copies", tmp_path / "c")
    box.root.mkdir()
    box.git("init", "-q")
    box.write_file("src/pages/Home.tsx", code)
    box.write_file("src/photos.json", '["Soup", "Bread"]')                            # FORGE's own list of photos
    assert [what for _, _, what in copies.in_code(box, ROWS_SAID)] == copied
    box.write_file("src/pages/Home.tsx", "export const a = 1")
    box.write_file("src/data/menu.json", '{"items": [{"name": "Soup"}, {"name": "Bread"}]}')
    assert [rel for rel, _, _ in copies.in_code(box, ROWS_SAID)] == ["src/data/menu.json"]


def test_the_builder_gets_the_page_rules_for_every_turn_on_such_a_site_only(tmp_path, monkeypatch):
    box, tasks = LocalSandbox("rules", tmp_path / "r"), []
    box.root.mkdir()
    box.git("init", "-q")
    ctx = SimpleNamespace(sandbox=box, config=SimpleNamespace(backend=True, backend_split=False, limits=SimpleNamespace(fix_steps=3)), runlog=None)
    monkeypatch.setattr(pipeline.builder, "run_builder", lambda sandbox, task, *a, **k: tasks.append(task) or SimpleNamespace(status="done", gate_ok=False, summary=""))
    for content in (True, False):
        box.write_file("spec/data-model.json", DataModel(content=content, tables=[]).model_dump_json())
        pipeline.build({"kind": "edit", "message": "Make it blue"}, ctx)
        pipeline.fix({"message": "Make it blue", "tickets": ["x"], "build": {}}, ctx)
    assert [CONTENT_PAGE_RULES in task for task in tasks] == [True, True, False, False]
    assert [CONTENT_CHANGE_RULES in task for task in tasks] == [CONTENT_PAGE_RULES in task for task in tasks]
