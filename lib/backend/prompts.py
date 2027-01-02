"""Prompt text for the backend work: the rules the Builder follows when it writes a Supabase backend, and the
checklist a fresh Reviewer uses to judge it. The program checks in this package enforce most of these rules."""

from lib.agents.prompts import ADMIN_READY

BUILDER_BACKEND_RULES = """\
Rules for the database (Supabase / Postgres)

Migrations
- Every database change is a new SQL file in supabase/migrations/.
- Name it <14-digit timestamp>_<short_snake_case_description>.sql, for example 20260101120000_create_notes.sql.
- Never edit, rename or delete a migration that already exists. To change something, add a new file.
- Write CREATE TABLE IF NOT EXISTS, never a bare CREATE TABLE.
- Give every uuid key DEFAULT gen_random_uuid(), unless it is a person's id from auth.users. Give created-at times
  DEFAULT now(). The site then adds a row without inventing these values.
- Do not write BEGIN, COMMIT, ROLLBACK or START TRANSACTION. Each file already runs in one transaction.
- No destructive SQL: no DROP, no TRUNCATE, no DROP COLUMN, no DELETE or UPDATE without a WHERE, and never
  DISABLE ROW LEVEL SECURITY. If the task truly needs one of these, stop and ask the user first.

Row Level Security (RLS)
- In the same file as each CREATE TABLE, write ALTER TABLE <table> ENABLE ROW LEVEL SECURITY.
- Give every table that holds a person's data an owner column that references auth.users(id).
- Write one policy per operation (SELECT, INSERT, UPDATE, DELETE). Do not use one FOR ALL policy.
- A policy compares auth.uid() with the owner column. SELECT and DELETE need USING. INSERT needs WITH CHECK.
  UPDATE needs both, so a user cannot hand a row to someone else or take one.
- Follow the access matrix exactly. If the matrix denies something, write no policy and no grant for it.

Grants
- GRANT decides whether a role can reach a table at all. RLS decides which rows that role then sees. A table
  needs both to be right.
- Grant the authenticated role only the operations the matrix allows for signed-in users.
- Grant nothing to anon unless the matrix says visitors may do that operation on that table.
  When it does, write one plain statement per table, with only those operations:
  GRANT SELECT ON public.messages TO anon;  Never GRANT ALL, never ALL TABLES IN SCHEMA.
- Never grant to PUBLIC.

Keys and secrets
- Browser code may use two values only: the project URL (VITE_SUPABASE_URL) and the publishable key
  (VITE_SUPABASE_PUBLISHABLE_KEY).
- Never put the service-role key, a secret key or a database connection string in any file that reaches the
  browser, in a VITE_ variable, or in the repository.
- If the user pastes a secret into the chat, do not repeat it and do not write it to a file.

Authorisation
- Decide who may do what from auth.uid() and from tables that users cannot edit.
- Never trust user_metadata for authorisation. A signed-in user can change their own user_metadata.
- A function that needs a signed-in user must verify the token and read the user id from it. Checking that an
  Authorization header exists proves nothing.
- Do not write SECURITY DEFINER functions unless there is no other way. If you write one, revoke EXECUTE from
  PUBLIC and anon, and set its search_path.

Views
- Create every view WITH (security_invoker = true). Without it the view ignores the RLS of its tables.

Seed data
- Write supabase/seed.sql. It creates two test users, A and B, and for every table at least one row owned by A
  and one row owned by B.
- The access checks sign in as A and B and try to reach each other's rows. Without these rows the checks
  prove nothing.
"""

# Only for a site that starts with rows (DataModel.content).
BUILDER_CONTENT_RULES = """
Starting rows (supabase/content/)
- A table that visitors read and only an admin changes (menu, services, branches, opening hours) holds what the site's owner writes.
  Write its rows in supabase/content/, in files named like migrations, for example 20260101120001_menu.sql. Only INSERT, UPDATE and
  DELETE go in there. A saved file is never edited: a later change is a new file.
- First everything the owner gave, complete and with their words. When they gave nothing, 4 to 8 sample rows for a list and 1 to 3 for
  things like branches, in the site's language. Never a phone number, address or person that looks real: write plain sample text.
- Every other table (orders, bookings, messages, accounts, reviews) is filled by visitors and starts empty. Put no rows for it in
  supabase/content/ or in a migration, and no user accounts.
- supabase/seed.sql is only for the access checks. It runs after the starting rows: give it the two test users and their rows in the
  tables that visitors fill, not rows for the tables above. Where it needs one of their rows, select it:
  (SELECT id FROM public.menu_items LIMIT 1).
- Never use an id of a test user or of a starting row in the site's code.
- When such a table has a column like is_available, the pages for visitors show only the rows where it is true.
Admins
- The check writes one more migration, ..._site_admin.sql, with what an admin may do in each table. Do not edit it and write no
  policies for admins yourself. private.is_admin() tells the database, and supabase.rpc("am_i_admin") tells a page, whether the
  signed-in person is an admin. Never decide it from an email address, a column or an account's metadata.
"""

# For every change to such a site, also one that does not touch its database.
ADMIN_PAGE_RULES = f"""The admin page
- {ADMIN_READY}
- check writes src/main.tsx, src/admin/Admin.tsx and src/admin/tables.json; you cannot change them. src/admin/words.json has the page's words, and under
  "names" the names of the lists, fields and choices. When the site is not in English, translate the values in words.json (never the keys, and keep parts
  such as {{name}}). In English, change only names that would be unclear to the owner. The file is there after the first check that finds the database right."""

# For a site from before supabase/content (pipeline.move_content).
MOVE_TASK = """What to do
- Until now this site's content (menu, services, prices, branches, opening hours, phone number) was typed in src/, and its tables were empty. Write every
  such item that has a table as rows in a new file in supabase/content/, complete and unchanged: same names, texts, prices, pictures and order. Something the
  tables have no column for (a picture, a badge) gets one in a new migration. Never edit a saved migration.
- Then delete those lists from src/ and show what the database gives, with the three states. Nothing else on the pages changes: same look, words and pages.
- If the site has an admin page of its own, remove that page, its route, its links and what only it used: FORGE's page at /admin takes its place.
- supabase/seed.sql may hold rows for those tables. Take them out, and select a row of supabase/content/ where the seed needs one."""

# Also for every change to such a site: "the burger costs 9 now" does not look like work on a database.
CONTENT_CHANGE_RULES = """When the owner changes what the site lists
- A new price, name, text, opening hour or phone number, one more dish, or "here is our real menu" is a change of rows, not of code. Write one new file
  in supabase/content/, named <14-digit time, later than every file there>_<what_it_changes>.sql, and nothing in src/. Only INSERT, UPDATE and DELETE.
  Never edit a file that is there: its rows are saved already.
- The owner may have changed rows by hand in the admin panel since. So change only what was asked, and find the row by its name:
  UPDATE public.dishes SET price = 9 WHERE name = 'Burger'; for "everything 10% more" count from the value in the row, price = price * 1.1.
- For a whole new list, delete the old rows by their names and insert the new ones. When visitors' rows point at the old ones (orders), do not delete them:
  set their is_available, or a column like it, to false.
"""

# Also for every change to such a site. lib/agents/states.py tests the three states.
CONTENT_PAGE_RULES = """What the pages show
- The rows of supabase/content/ are only in the database. Never type them in src/ a second time: no list of dishes, services, branches, prices or
  opening hours, no phone number or address, no "sample" or "fallback" list for when the database gives nothing. Options to choose from
  (a service, a branch) are read too. check finds such copies.
- Every part of a page that reads rows has three other states, in the site's language:
  loading: aria-busy="true" on that part, and a short text or grey blocks;
  empty: a short message with role="status", such as "Nothing here yet";
  no answer: a message with role="alert", such as "Could not load. Please try again.", with a button that tries again.
  A small part, such as the phone number in the footer, is left out while it is empty. An empty answer is never a fault, and a fault is never
  shown as an empty list. Use this shape:
    type Dish = Database["public"]["Tables"]["dishes"]["Row"]          // Database: a type in database.types.ts
    const [dishes, setDishes] = useState<Dish[] | null>(null)          // null: still loading
    const [failed, setFailed] = useState(false)
    const load = async () => {
      setFailed(false)
      if (!supabase) return setFailed(true)
      const { data, error } = await supabase.from("dishes").select("*").order("name")
      if (error) setFailed(true)
      else setDishes(data)
    }
    useEffect(() => { void load() }, [])
- After saving (insert, update, delete, rpc), look at `error` first. Only without one say that it worked, empty the form or go to another page.
  With one show a message with role="alert" and keep what the person typed. Never catch a fault and go on as if it worked."""

REVIEWER_BACKEND_CHECKLIST = """\
Backend review checklist

You did not write this code. Read the access matrix first, then the migrations, then the browser code.
For each table in the matrix:
- Is Row Level Security enabled in the same migration that creates the table?
- Is there a policy for every operation the matrix allows, and no policy for an operation it denies?
- Does each policy compare auth.uid() with the owner column? Look for USING (true), WITH CHECK (true), and a
  comparison turned the wrong way round.
- Does the UPDATE policy have both USING and WITH CHECK, so a row cannot change owner?
- Do the grants match the matrix? Anything granted to anon or PUBLIC that the matrix does not allow is a failure.
- Is there a table in the migrations that the matrix does not mention? That is a failure too.

Across the whole backend:
- Does any policy or function trust data the user can edit, such as user_metadata, a role sent in the request
  body, or a column the same user may update? That is not authorisation.
- Does any function only check that an Authorization header exists, without verifying the token and reading
  the user from it?
- Is any view created without security_invoker = true?
- Is any SECURITY DEFINER function callable by anon or PUBLIC?
- Does the service-role key, a secret key or a database connection string appear in browser code, in a VITE_
  variable or in a committed file?
- Was an old migration edited or deleted instead of a new one being added?
- Is there destructive SQL (DROP, TRUNCATE, DELETE or UPDATE without WHERE, DISABLE ROW LEVEL SECURITY)?
- Does seed.sql create users A and B with rows owned by each, in every table that supabase/content/ does not fill?
- The migration ..._site_admin.sql is written by a program and is right. Does another file put anyone on the list private.site_admins? That is a failure.

Report each problem with the file, the line and one plain sentence saying who could do what they should not.
If you find nothing, say which of these points you checked.
"""
