"""Prompt text for the backend work: the rules the Builder follows when it writes a Supabase backend, and the
checklist a fresh Reviewer uses to judge it. The program checks in this package enforce most of these rules."""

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
- Does seed.sql create users A and B with rows owned by each, in every table?

Report each problem with the file, the line and one plain sentence saying who could do what they should not.
If you find nothing, say which of these points you checked.
"""
