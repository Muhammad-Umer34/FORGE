"""The map of a site's code: what it lists, what belongs to a question, and what must never be in it."""
from lib.agents import codemap

KEY = "sk-" + "a" * 40
LONG = "// a long page\n" * 500


class Files:
    """Only what the map asks of a sandbox."""

    def __init__(self, **files):
        self.files = {k.replace("__", "/"): v for k, v in files.items()} if files else dict(SITE)

    def list_files(self):
        return sorted(self.files)

    def read_file(self, rel):
        return self.files[rel]


SITE = {
    "src/App.tsx": '''import Home from "@/pages/Home";
import Admin from "./pages/Admin";
const Lazy = lazy(() => import("@/pages/Lazy"));
export default function App() { return <Routes>
  <Route index element={<Home />} /><Route path="/admin" element={<Guard><Admin /></Guard>} />
  <Route path="/lazy" element={<Lazy />} /></Routes>; }''',
    "src/pages/Home.tsx": f'''import {{ saveOrder }} from "@/lib/orders";
import {{ Button }} from "@/components/ui/button";
export default function Home() {{
  const [page] = useState("/");
  useEffect(() => {{ supabase.from("shops").select(); }}, []);
  {LONG}
  const send = () => {{ saveOrder(1); }};
  const login = async () => {{ await supabase.auth.signInWithPassword({{}}); }};
  if (page === "/cart") {{ {LONG} return <main><h1>Your <b>Cart</b></h1><button onClick={{send}} /></main>; }}
  else {{ {LONG} return <a href="/cart">Open</a>; }}
}}''',
    "src/pages/Admin.tsx": f'export default function Admin() {{ const k = "{KEY}"; return <h2>Dashboard</h2>; }}',
    "src/pages/Lazy.tsx": "export default function Lazy( { return <",
    "src/lib/orders.ts": '''const total = (n: number) => n * 2;
export async function saveOrder(n: number) { localStorage.setItem("last", "1");
  return supabase
    .from('orders')
    .insert({ n: total(n) }).select("id"); }
export async function other(name: string) { return supabase.from(name).select(); }''',
    "src/components/ui/button.tsx": "export const Button = 1;",
    "src/integrations/supabase/database.types.ts": "export type Database = {};",
    "src/hero.jpg": "",
    ".env.local": f"KEY={KEY}", "src/.env": f"KEY={KEY}",
    "spec/sitemap.json": "[]",
    "supabase/migrations/1.sql": '''create table if not exists public.orders (id uuid, note text default 'a;b');
create table "public"."shops" (id uuid);
alter table public.orders enable row level security;
create policy "Own orders; mine" on public.orders for select to authenticated using (auth.uid() = owner_id);
create policy anyone on public.shops using (true);
create function public.count_orders() returns int as $$ begin select 1; return (select count(*) from orders); end $$ language plpgsql;
drop policy if exists anyone on public.shops;''',
}


def test_the_map_lists_every_own_file_page_part_table_and_rule():
    text = codemap.read(Files()).text
    for line in ("src/pages/Home.tsx", "src/pages/Lazy.tsx", "spec/sitemap.json", "page /lazy", "sign-in: signInWithPassword",
                 '#when page === "/cart"', "headings: Your Cart", "#otherwise", "links to: /cart", "data: insert orders",
                 "browser storage: setItem", "data: unknown table", "  table orders\n", "  table shops", "data: select shops", "access rules on for orders",
                 'access rule "Own orders; mine" on orders: select for authenticated with a condition', "access rule anyone on shops: all for everyone\n",
                 "function count_orders", "access rule anyone on shops removed"):
        assert line in text, line
    assert " page / uses src/lib/orders.ts" in text and "src/pages/Admin.tsx" in text and " page /admin" in text


def test_keys_env_files_and_stock_code_are_never_in_it():
    site = codemap.read(Files())
    everything = site.text + codemap.whole(site) + codemap.gather(site, list(Files().files))
    assert KEY not in everything and ".env" not in everything
    assert "button.tsx" not in site.text and "database.types" not in site.text and "hero.jpg" not in site.text


def test_a_picked_part_brings_what_it_uses_and_not_the_rest():
    site = codemap.read(Files())
    code = codemap.gather(site, ['src/pages/Home.tsx#when page === "/cart"', "src/pages/Nowhere.tsx", "rubbish"])
    assert "const send" in code and "function saveOrder" in code and "const total" in code          # three links away
    assert 'const [page] = useState("/")' in code
    assert "Own orders; mine" in code and "count_orders" in code and "Dashboard" not in code       # the table's rules
    assert "signInWithPassword" not in code and "Open</a>" not in code and "Dashboard" not in code
    assert codemap.gather(site, ["src/pages/Nowhere.tsx"]) == ""


def test_the_routes_file_does_not_bring_every_page():
    code = codemap.gather(codemap.read(Files()), ["src/App.tsx"])
    assert "<Routes>" in code and "Dashboard" not in code


def test_a_part_of_a_component_can_be_asked_for_by_the_components_name():
    code = codemap.gather(codemap.read(Files()), ["src/pages/Home.tsx#Home"])
    assert "signInWithPassword" in code and "Open</a>" in code


def test_too_much_code_is_left_out_and_said(monkeypatch):
    site = codemap.read(Files())
    monkeypatch.setattr(codemap, "MAX_CODE", 300)
    assert codemap.whole(site) == ""
    assert "[left out, too long: --- src/pages/Home.tsx ---]" in codemap.gather(site, ["src/pages/Home.tsx"])


def test_a_site_without_files_has_an_empty_map():
    site = codemap.read(Files(README="x"))
    assert (site.text, codemap.whole(site), codemap.gather(site, ["README"])) == ("", "", "")
