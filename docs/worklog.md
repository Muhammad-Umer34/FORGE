# Work log

## 2027-01-02: Claude Haiku 5.5 for every role (branch `feat/memory`)

- The model in `models.json` is now `claude-haiku-5-5`, at medium effort. It costs $0.10 and $0.50 per million tokens in and out, and five times that when the prompt is longer than
  100,000 tokens; the price list can now hold such a second price. One word in `models.json` brings Sonnet 5.5 back.
- The two real builds with Sonnet 5.5 ended well before the change: a yoga studio ($0.58, 8 minutes, 15 of 15 tests, look 4 of 5) and a burger place ($1.01, 11 minutes, 14 of 14, 4 of 5).
- Known issues found in them: the burger site came out in French for an English request; FORGE's own admin panel and generated files fill most of the diff that the reviewer gets, so it
  does not see all pages; the Builder sorted a menu anew to satisfy a wrong test; starting rows say "Sample text"; sign-in is reported as not tested although a test used it; the closing
  summary is from before the later fixes; a build's own $1 limit can be passed by its last call.
- Not checked yet: a whole site built with Haiku 5.5.

## 2027-01-02: the Claude API with a spending cap (branch `feat/memory`)

- FORGE uses the Claude API (`CLAUDE_API_KEY`) with Claude Sonnet 5.5 at low effort for every role. `BUILDER_PROVIDER=openrouter` brings the models from before back; the evaluation
  configs name OpenRouter and need that line (B-054).
- Costs: new tokens, tokens written to the cache, tokens read from it and the answer each have their own price (`models.json`). A reply that breaks off is counted by an estimate.
- Cap: $7 for everything FORGE sends to the Claude API, in every data folder (`lib/models/spend.py`, `data/spend.db`). Before a call the most it can cost is put aside; if that could
  pass the cap nothing is sent. The build ends with a plain message, the home page shows it, and no new run starts.
- Checks: `test/test_claude.py` (8 tests, nothing sent) and six small real calls ($0.013): text, a picture, tools, the cache.
- Known issues: money spent with the same key outside FORGE is not seen. Near the cap FORGE stops 10 to 30 cents early. The two real builds with this model were still running
  when this was written.

## 2027-01-02: sites that exist can move their content into the database, part 7 of the data plan, first half (branch `feat/memory`)

- The Database card of a site from before `supabase/content` has a button "Move the content into the database". It starts one change: a program updates the plan of the
  data (`pipeline.move_content`), then the Builder writes the rows, takes the typed lists out of the pages and removes the site's own admin page (`MOVE_TASK`). FORGE's page takes
  its place. If the change fails or is stopped, the site goes back to how it was (B-053).
- A site that is live already gets the rows as one waiting change. It adds them only if all its content tables are still empty, and the SQL shown on the card says so.
- When the account at the AI service has no credit, the message now says that in plain words. The log keeps the provider's own text.
- Checks: all server tests and 76 studio tests pass. `test_move.py` and `test_whole.py` use the same stand-in database, so they must not run at the same time.
- Not done, because the OpenRouter account ran out of credit ($5.14 used of $5.00): the two real builds stopped while the pages were being written, after the tables and rows of both
  sites had passed the database check. The move was tried on copies of Cravv and MFC and stopped at the first model call; both copies were put back to the same files.
- Known issues:
  - No real model has moved a site's content yet, and no real model has finished a site of the new kind.
  - Nothing of this was tried on a real Supabase project.
  - `test_pages_that_hide_a_fault_are_found` failed once while six test groups ran together, and passed alone. Probably the page was too slow to read its list. On a busy server the
    check of the three states could be skipped for a page in the same way, without a word.

## 2027-01-02: one test of the whole way, and new sites start with rows, part 6 of the data plan (branch `feat/memory`)

- `test/test_whole.py` goes the whole way in one test: a request in the studio, the plan approved, tables, rows and page built, every check passed, an order and a new
  price in the preview, the database put live, an order and a new price on the live site, a price change asked for in the chat and put live, then publishing. The API, the
  queue, the checks, npm, PostgreSQL, PostgREST and the browser are real. The models are scripted, a second local database plays Supabase, and the upload to Cloudflare is
  replaced by a check of the built files.
- It found a fault: the Reviewer's program check called every change without a file in `src/` "still the empty template". A new price, or a new browser tab title, was sent
  back to the Builder as unfinished. Now only a site whose `src/` was never changed is called empty, and a request that changed no file is called that (`qa.program_findings`).
- `content` in `lib/models/config.py` is on: a new site with data starts with rows and gets the admin panel. Sites that exist stay as they are. Where PostgREST is missing the
  API leaves it off, because the preview could not show the rows.
- The evaluation config `full-backend.json` does not name `content`, so its next runs build the new kind of site. Compare them with earlier runs only after setting it to false.
- Checks: all 482 server tests pass. The studio was not changed. No model was used.
- Known issues: the scripted models always write correct code, so how well real models follow the new rules is not known until the two real builds of part 7. The test takes
  about two and a half minutes.

## 2027-01-02: going live takes the preview's content along, part 5 of the data plan (branch `feat/memory`)

- Only for sites of the new kind (`content`, still off).
- "Put the database live" sends the tables and then the content as it is in the preview at that moment (`previews.starting_rows`). Accounts, orders and the made-up
  admin of the preview stay behind. The card shows how many rows go in each table. All of it is first tried in an empty local database (B-052).
- The window asks for the email and password of the admin. FORGE makes that account on the live site and puts it on the list of admins (`connect.set_admin`).
  The password goes to Supabase and is not kept or logged. If this step fails the database stays live and the card shows "Create your admin login".
  "Set a new admin login" replaces it, also for a forgotten password.
- Publishing is refused until the database is live and nothing waits, and when Supabase cannot be asked.
- A change of what the site lists, asked for in the chat, becomes a new file in `supabase/content/` (`CONTENT_CHANGE_RULES`). Before going live the finished change has an
  "Open admin panel" button; after it, the chat says that the change waits in Details.
- The chat's guide knows the new buttons. `supabase_sites` has two new columns; an older `forge.db` gets them by itself.
- Checks: `test/test_move.py` (6 tests; a second local PostgreSQL with PostgREST plays the owner's Supabase). All 478 server tests and 73 studio tests pass. No model was used.
- Known issues:
  - Not tried on a real Supabase project (part 7). Supabase calls the address used for the admin login (`/database/query`) a beta, and its size limit for one SQL text is not known.
  - Such a site cannot go in the team's shared project: a team member must connect a Supabase account too.
  - A price change asked for in the chat finds the row by its name. If the owner renamed it in the live admin panel, nothing changes and nothing says so.
  - After a new admin login, a browser that is signed in with the old password of the same account stays signed in until its session ends.
  - The new window was tested by program and not looked at in a browser.

## 2027-01-02: pages show only what the database gives, part 4 of the data plan (branch `feat/memory`)

- Only for sites of the new kind (`content`, still off).
- The Builder gets rules for its pages in every build, change and fix (`CONTENT_PAGE_RULES`): no second copy of the rows, a message for loading, empty and no answer, and
  "it worked" only after the database said so. The Reviewer calls a typed list and a false "it worked" blocking.
- `check` refuses code that repeats the starting rows (`lib/verify/copies.py`, B-051).
- A program looks at the pages with an empty database, with one that does not answer, and while saving fails (`lib/agents/states.py`). What it finds goes back to the Builder.
  It also reports a table of the owner that no page reads. It takes about 13 seconds for a small correct site.
- Checks: `test/test_states.py` (13 tests; correct and broken pages in a real browser on a real database). All 471 server tests pass; one needed a correction in the test itself (it looked for a field before the form was open). No model was used.
- Known issues:
  - Made-up items that differ from the rows are found only when they hide that the database does not answer, or by the Reviewer.
  - Not looked at: pages with a changing address such as /menu/:id, pages behind a sign-in, and more than 8 pages.
  - Not tried: how well a real model follows the rules (part 7).

## 2027-01-02: the admin page and "Open admin panel", part 3 of the data plan (branch `feat/memory`)

- Only for sites of the new kind (`content`, still off).
- FORGE adds an admin page to the site at `/admin` during the check (`templates/admin`, `lib/backend/admin.py`, B-050). It has a list for each table that the access matrix
  lets an admin read, with search, add, change, hide and delete as far as the matrix allows. No model writes the page; the Builder may only translate its words.
- The studio has a button "Open admin panel" above the preview. It opens the page in a new tab, signed in, through a link that works once and for two minutes.
  Everybody else gets the sign-in. Once the site is live the button is gone and only the real login works.
- The chat, the guide, the Planner and the Builder know about the page.
- Found and fixed while testing: searching failed on every list that has an id column, and on a phone the page was wider than the screen.
- Checks: `test/test_admin.py` (5 tests; one goes through the lists in a real browser on a real database, with the accessibility checker). All 458 server tests and 69 studio tests passed,
  two of the server tests only when run again: one expected the old form of the database check's result (the test was corrected), one in `test/test_datatest.py` asked the test writer
  twice while four groups ran at once and the computer slept, and passed 3 of 3 times alone. No model was used.
- Known issues:
  - Leaving a form without saving gives no warning. A choice from another list offers at most 1,000 rows.
  - The page uses the site's own sign-in, so opening it in the preview also signs that browser in on the site.
  - The preview's made-up admin account must not move to the live database: part 5.
  - Not tried: a real Supabase project, and how well a real model follows the new instructions (part 7).

## 2027-01-01: a database behind every preview, part 2 of the data plan (branch `feat/memory`)

- Only for sites of the new kind (`content`, still off; see part 1 below). Other sites keep working as before, apart from the last point.
- FORGE's own browser tests, the Builder's look at the site and the Judge's pictures use a test database with the starting rows (`site_running` in `lib/backend/testdb.py`).
- After a good build FORGE makes the preview's database, or adds only the new files to it (`lib/backend/previews.py`, B-049). Orders and accounts made in the preview stay.
  It starts at the first visit (about 3 seconds) and stops after 15 minutes without one (`BUILDER_PREVIEW_IDLE_MINUTES`). It is deleted with the project.
- Limits of a preview: 1,000 rows in a table, 1,000 accounts, 1 MB in one request, 10 seconds for one query.
- Publishing waits until the database is live. "Go back to this version" leaves the database files as they are.
- For all sites: going back to an earlier version no longer removes `.env.local`, which cut the site off from its live database. A test database starts about 1 second faster.
- Checks: `test/test_previews.py` (7 tests; one builds a real site and orders in a real browser, and finds the order in the database). All 452 server tests pass. No model was used, so this part cost nothing.
- Known issues:
  - New tables that do not fit the rows in a preview (a new required column without a value) are refused. The chat says so, and a next change has to repair it.
  - The studio's database card and the guide still say that a site saves nothing before it is live: part 5.
  - When FORGE is killed instead of stopped, a PostgREST program of an open preview can stay behind.
  - Sites that run in Docker cannot use a test database yet, so they cannot be tested in this new way.

## 2027-01-01: starting rows and admin rules, part 1 of the data plan (branch `feat/memory`)

- The admin link: the Planner and the Builder now put an admin page at `/admin` without a link to it on the site, and add a button when the owner asks for one.
  The Reviewer no longer sees the missing link as a fault (B-048). This is on for every build.
- The rest is behind `content` in `lib/models/config.py`, off until `plans/data-plan.md` is finished (B-047). When it is on, for a new site with data:
  - a program decides from the access matrix which tables start with rows, and sends the plan back when such a table needs a person's id;
  - the Builder writes those rows in `supabase/content/`. The check finds a missing row, rows in a table for visitors, accounts, and SQL that is not about rows;
  - FORGE writes the admin migration itself (`lib/backend/admin.py`), and the access checks also act as an admin;
  - a data test can no longer add rows that the site itself should have.
- Repaired on the way, for all sites: in a table without an owner column, the access check used "None" as the user's id. Deleting a row that other rows use
  counted as "could not check"; the rules do allow it, so it now counts as allowed.
- Checks: 445 server tests pass, 14 of them new (`test/test_content.py`). Real model: four plans (burger shop, dog salon, habit tracker, yoga studio) chose the
  right tables, and for two of them the database was written and passed on the first check. Cost: about $0.01.
- Known issues:
  - Pages, the preview and going live do not use the rows yet: parts 2 to 5 of the plan.
  - A right that is taken away from admins later is reported by the check, but FORGE does not remove it by itself.
  - Starting rows with dates (a class timetable) are counted from the day they are added, so they get old.
  - The admin link habit was not tried in a full build with the real model.

## 2026-12-30: FORGE tries everything a site does with its data in a test database (branch `feat/memory`)

- Before, nothing checked whether a site's data was really saved. Now the running site is used in a real browser with a throwaway database, through
  PostgREST 14.18 (`data/bin/`, not in git) and a small sign-in program (`lib/backend/testdb.py`, B-046, `plans/testdb-plan.md`).
- `lib/agents/datatest.py` lists every place in the code that adds, reads, changes or deletes data, calls a database function or signs people up, in or
  out. The Planner's model writes the browser steps, and a program looks in the database for the result. The access rules are tried through the same API.
- It runs in the test rounds of a new site, and in a new step `check_data` after each change to a site with data (one repair, then the owner is told).
  What no test could try is named as not tested.
- Each test starts from the same rows, and accounts can be marked as administrator the way an owner would do it in Supabase.
- `expect_text` in the browser tests now also sees list options and field values, and skips hidden copies of a text.
- Checks: 431 server tests pass. In `test/test_datatest.py` a small site is broken in six ways (add, read, change, delete, function, no row saved) and its
  rules in two; each is found.
- Real model, on copies of old sites: Olive Lane's order is refused (`orders_owner_id_fkey`); Cravv's guests cannot follow an order (no permission to read
  `orders`), and deleting a menu item that was ordered is refused; Fresh Table's sign-up cannot add the reward membership (`id` is null).
- Real model, two new sites: a habit tracker (6:48 minutes, $0.030) and a dog salon with bookings (7:54 minutes, $0.036). In the versions FORGE kept, all data
  tests pass. At the salon the fix for a reviewer's finding broke the booking form; the new test saw it and FORGE kept the version before it.
- The habit tracker's build reported "sign up" as not tested: the test looked in `auth.users` and was thrown away. Repaired; on a copy of the site sign-up is
  now tried and passes.
- Known issues:
  - The broken old sites are not repaired; only copies were tested.
  - The tests are written by a model, so two runs on one site can differ. One run on Cravv missed the guest's order page; the prompt was made stricter after it.
  - A test may add rows the owner has to add by hand. The salon's booking form needs a service in the database, and its migrations add none.
  - A blocking finding of the reviewer that is left after the last round is still not told to the owner.
  - Each thing is tried once with good values. Emails, live updates, uploads, sign-in with another company and the Docker sandbox are not tried.
  - A check takes about one to two minutes the first time for sites like these, when the tests are written.

## 2026-12-30: FORGE's tests cannot reach a live database (branch `feat/memory`)

- Before, the test copy of a site read `.env.local`, so tests used the owner's real Supabase project. A sent form would have saved a fake row, and a page
  that saves when it opens did so after every change, also a small one.
- `start_preview` now starts the test copy with empty connection values (`NO_DATABASE` in `lib/sandbox/sandbox.py`). `.env.local` is not changed, and the
  normal build, so the preview and the published site, keeps the connection (B-045, `plans/tests-plan.md`).
- `safe_context` in `lib/agents/qa.py` opens every browser window FORGE tests a generated site in. Other addresses can only be read, Supabase not even that,
  and WebSockets are never connected. What it refuses is not reported as an error of the site.
- The Judge and the Builder's browser check are told that the database is off on purpose.
- New: `test/test_isolation.py`, a real browser and a local server in the place of Supabase that writes down each request. With any one of the three parts
  taken out it fails.
- Checks: 411 server tests pass. The browser checks open Olive Lane without errors and with its photos. No AI calls were made.
- Known issues: the tests cannot see whether an order is really saved (that needs a test database, the next step), or errors that only come with real data.
  The Docker sandbox was tested only by its commands. Whether the Judge follows its new sentence has not been tried with the real model.

## 2026-12-30: live test with the real model, bugs found and not fixed (branch `feat/memory`)

- A full site was built (Olive Lane, a restaurant with orders and an owner page) and the new chat was used on it. AI cost of all tests: about $0.11.
- Worked: the build (6:39 minutes, 19 of 19 test steps), 58 of 58 guide questions with no invented name, buttons under answers, follow-ups, Undo, Stop,
  the refusal of a second build while one runs, and the phone view. Sorting: 53 of 60 right, and no miss started a build for a question or a FORGE action.
- Known issues, sites that save data:
  - Olive Lane's orders cannot be saved on a live database. They are sent to the test user of `seed.sql`, and the seed is not sent to a live project.
    Tried on a local database without the seed: the insert is refused. A chat request to fix it was reported as done and the insert is still refused.
  - The reviewer reported this as blocking. After its one fix round nothing checks the fix, and the owner is not told that a blocking finding is left.
  - The browser tests pass because they only open pages; none sends an order.
  - The site has no way to create the owner's account.
  - Cravv says "Order received!" with no database, and also when the insert fails. An order there cannot be followed from another device.
- Known issues, FORGE:
  - A message of only spaces is accepted by the server and starts an edit run.
  - "i dont like it, take that back" is done as a new edit by the model, not with Undo.
  - "put it live" is answered only for the database, not for Publish.
  - The sorter asks back on clear edits ("add a download button for the menu").
  - An error of the AI provider is shown raw, with account details, and a build that failed because of it still uses a daily build (from the code).
  - Team accounts see a note about `.env` above a Connect Supabase button that works. On a phone, Details opens out of view after Supabase.
  - A project's name is the first words of the request, cut off. Cravv's tab title is "New site".
- Not tried: a connected Supabase account, Publish, daily limits (the account is a team account).

## 2026-12-30: any message is sorted by what the owner wants, not by known sentences (branch `feat/memory`)

- Before, a message was a new site, an edit or a question, and the actions of FORGE were a few examples typed into the prompt. Now there is a fourth
  kind, `forge`: something done with a FORGE button, in another service, or not possible in FORGE. It gets an answer with its button and never starts a build.
- The sorter gets the list of FORGE's controls and limits from the guide (`menu` in `lib/agents/guide.py`), so a new button is known without changing a prompt.
- The sorter also names the control that is wanted, and a program shows its button, or the step before it: "put the database live" gives Connect Supabase
  while no account is connected. This works also when the answer itself names no button (B-044).
- One message can hold both: "make the header blue and publish it" changes the site and then says that Publish is for the owner to press.
- "Yes, do it" is sorted by what was offered. When a message can equally well be both, the chat asks back.
- `eval/ask_guide.py` has 60 messages to sort instead of 16, in English, Urdu and Roman Urdu, many with the same words and another meaning.
- Checks: 400 server tests and 67 studio tests pass, and `tsc` and `eslint` are clean.
- Known issues: the new sorting has not been tried with the real model, because its key is at the monthly limit until 1 January 2027. The tests only prove
  what FORGE does after a message is sorted. Run `python eval/ask_guide.py` before relying on it. The list makes each sorting call about 1,200 words longer.

## 2026-12-30: buttons under answers, Connect Supabase after a build, free questions (branch `feat/memory`)

- An answer in the chat now has the real buttons under it: Connect Supabase, Open Details, Open Preview, Open Code, Download zip. A program picks them
  from the FORGE names the model marked in its answer (`buttons` in `lib/agents/guide.py`) and drops the ones the person cannot use now (B-043). Only the newest
  answer has buttons. Publishing, undoing and putting a database live never get one: those stay on their own place on the screen.
- When a site that saves data is ready, Connect Supabase shows under the newest finished build until the account is connected. It is not shown when the
  site already has a live database, or when the server has no Supabase app.
- A question no longer uses a build. Questions have a limit of their own, `BUILDER_QUESTIONS_PER_DAY` (100); after it a question uses a build. With no
  builds left an owner can still ask about an existing site, and a change is answered with "That needs a build" before anything is built.
- Checks: 390 server tests and 66 studio tests pass, `tsc` and `eslint` are clean, and the browser walk saw all 87 names in the guide with no difference.
- Known issues: the real model was not asked, because its key is at the monthly limit (it resets on 1 January 2027). So how often the model marks the
  right name, and so gets the right button, is not measured. With no builds left, a change still costs one small model call to be sorted.

## 2026-12-30: the screens are checked against the chat's guide (branch `feat/memory`)

- Step 4 of `plans/guide-plan.md`. `app/src/__tests__/guide.test.tsx` draws the site page for 17 kinds of accounts and sites, and checks that what the guide
  calls shown is there and what it calls hidden is not. `test/test_guide.py` writes its data (`guide.json`) and fails when that is out of date.
  Tried by turning round two conditions in the screens: 15 and 12 of the 17 cases failed.
- `test/test_guide.py` also compares the order of a build in the guide with the pipeline.
- New: `eval/walk_guide.py`, run by hand. It walks through all of FORGE in a real browser (sign-up to a new password) with a server, database and
  copy of the studio of its own, and a builder that only pretends. All 87 names in the guide were seen, with no difference left.
- Three mistakes in the guide were found and fixed: "Not now" was listed when there was no question to close; "Send answers" is grey until one question is
  answered; after "Confirm my email" a person still has to sign in.
- With `--ask` the walk also types 10 questions into the chat and gets answers from the real model, in five of the states.
- After the changes: 380 server tests and 61 studio tests pass; the 58 kept questions and 16 messages to sort were all right, once each.
  Of the 34 questions on real built sites 23 were answered before the model key reached its monthly limit: 21 were graded right, 2 wrong.
- Known issues: the walk's site is a pretended one-page site, and Supabase and publishing are pretended too. The `next dev` server that had run since
  29 December answered every site page with error 500 (Windows could not start its helper process); it needs a restart.

## 2026-12-30: the chat knows FORGE itself (branch `feat/memory`)

- Before this, the chat knew nothing about FORGE's own screens: it looked for FORGE's buttons in the site's code.
- Now one file, `lib/agents/guide.py`, lists every button, the flows, how the parts depend on each other, what FORGE cannot do,
  and the approved sentences on cost, data and help. The chat gets it for the person who asks: what they see now, and why they cannot see the rest (B-042, steps 1 to 3 of `plans/guide-plan.md`).
- `test/test_guide.py` reads the studio's code and the API and fails when the guide and the screens differ. Tried by renaming
  "Sign out": both directions failed as they should.
- The model marks the FORGE names in its answer and a program checks them. A wrong name gets one more try, then an honest "not sure".
- "Connect my site with Supabase", "publish it" and "undo the last change" are now answered with the right button and no longer start a build.
- Fixed: "Am I connected to Supabase?" was "no" when the account was connected but the database not live; the chat waited up to
  90 seconds for each answer from Supabase (now 8); it said that only the owner can open the preview; long answers were cut in the middle (the limit was
  2,000 tokens, now 6,000).
- Screen texts corrected: build times (5 to 15 minutes, a change 1 to 4), "after midnight UTC", and what stays online after deleting a site.
- New: `eval/ask_guide.py`, 58 kept questions about FORGE and 16 messages to sort. Last run, three times each with the real model: 174 of 174
  and 48 of 48, about 8 seconds and $0.0003 each. A program grades by patterns, and some patterns were widened after correct
  answers had failed them. One name was wrong at first and was corrected by the second try.
- Tests: 378 on the server and 44 in the studio pass.
- Known issues: no test can see that a button keeps its name and does something else, or is shown at another time. The conditions in the guide are a
  copy of the ones on the screens. Nobody has walked through the screens in a browser with the guide yet (step 4). The chat box exists only on
  a site's page (step 5). The sentences on cost, data and help wait for approval.

## 2026-12-29: the chat answers from the site's code (branch `feat/memory`)

- Before this, a question was answered from the first 24,000 characters of the pages, so on a normal site several pages,
  the shared code and the database rules were never seen.
- Now a program makes a map of the site for every question, a model picks what to read, the program adds what those parts
  use and the database rules, and a second call answers (B-040, plan in `plans/answer-plan.md`).
- Every page and table in a new plan carries why it is there, and the plan card marks pages "Added by FORGE" (B-041). The
  chat also gets the state of the database, the last build and its tests, and whether the site is published.
- New: `lib/agents/codemap.py`, `test/test_codemap.py`, the packages `tree-sitter` and `tree-sitter-typescript`. The database
  state moved from `lib/api/app.py` to `connect.overview`, so the studio and the chat use the same code.
- Tried with the real model: 34 questions on three real sites, three times: 100 of 102 right, about 10 seconds and $0.001
  each. 10 questions on a made-up large site, twice: 20 of 20 (an earlier run of the same code). A model graded them.
- A real build of a tutoring site finished (321 s, $0.025, 16 of 16 test steps), and 8 questions about it were read by hand.
- Found and fixed in the trials: one part of a large page brought in the whole page; "why is the site red?" did not read the
  notes about the followed site; a question in Roman Urdu was answered in Hindi letters.
- Tests: 354 on the server and 44 in the studio pass.
- Known issues: an answer takes about 4 seconds longer than sending the whole code. Sites planned before today have no
  recorded reasons, so "why" depends on the conversation. An answer can still be wrong or open with "Yes" when the rest says
  no. When the Planner does not quote the owner's words exactly, a page the owner did ask for is marked "Added by FORGE".
  The sites' `.env.local` is still missing from their ignore list; the map leaves it out.

## 2026-12-29: the chat remembers the whole conversation, part A (branch `feat/memory`)

- Before this, the model got only the newest message. Now it gets every earlier message of the project, the answers, the
  plan changes and FORGE's replies, with what became of each request (B-039). Projects that exist today have it at once.
- "Make it bigger" is turned into a clear request before a build, with the owner's earlier rules that apply. When it is
  not clear what should change, FORGE asks and builds nothing. The activity list shows how a request was understood.
- New: `lib/agents/memory.py`, `test/test_memory.py`. Changed: the Router, the answers, and what the Builder, Planner,
  tests and Reviewer get as the request.
- Tried with the real model on the conversations of two real projects, with made-up requests added: sorting 46 of 48,
  answers 20 of 20 (partly checked by keyword), recall 18 of 18 in conversations of about 7,000 and 17,000 tokens.
- Found and fixed in the trial: "leave it, forget it" started a build; a rule was copied together with an old request; a
  rule ("never use red") made the Builder change parts of the site nobody had asked about.
- Tests: 344 on the server pass.
- Known issues: when an offer needs a fact FORGE does not have (a phone number), "yes, do it" sometimes gets a question
  first. Past about 20,000 tokens FORGE's old replies are cut, and then the oldest requests are left out: summaries, the
  search over old messages and the stored rules are part B. The chat still does not know FORGE's own buttons.

## 2026-12-29: a followed site with a database did not build (branch `feat/link`)

- The owner's first test followed the KFC site with cart, orders and rewards. Two builds failed on the same error: the
  tables had no default for their uuid key, so the code that adds a row did not pass the type check. The Builder ran out
  of its 33 steps with one error left. "Try again" then started over without the owner's answers, on the old files.
- Fixed: a database check for keys the site would have to invent, and a rule for the Builder; type errors keep the line
  with the reason; 8 more steps for a site whose check still fails; "Try again" continues the build (B-038).
- Two of the first five errors were icons that the icon package does not have. Names imported from any package are now
  compared with what that package exports, when the file is written (B-037).
- Real test in a scratch folder: the owner's failed build was continued and finished (478 s, $0.037, 20 of 20 test steps,
  look 4/5). A new build with the same answers finished too (761 s, $0.083, 23 of 23, look 3/5).
- Tests: 333 on the server and 43 in the studio pass.
- Not checked: signing in and saving an order on these sites with a real Supabase project; the name check did not have to
  step in during the two real builds, so only tests cover it.
- Known issues: both sites still have serious accessibility problems (3 and 1). The computer going to sleep pauses a build.

## 2026-12-29: a website to follow (branch `feat/link`)

- The owner can give the address of a public website. FORGE looks at it, shows what it learned on the plan card and
  builds a new site in the same structure and style (B-036, plan in `plans/link-plan.md`).
- New: `lib/capture/` (filter, visit, popup, measure, reader), a "look" step in the pipeline, the model role "reader",
  a "copied name" check in the Gate, pictures of the original for the Judge, the "Website to follow" field, "From the
  site you gave" on the plan card, `test/test_capture.py`, `test/test_follow.py`.
- Real looks at 21 addresses. 14 opened, some only after a fix below: Cheezious, Domino's, OPTP, Gul Ahmed, IKEA, Khaadi,
  Sapphire, The Guardian, BBC Urdu, Al Jazeera (Arabic), Starbucks, Nike, Daraz, Stripe. 7 did not, each with its reason:
  Foodpanda, McDonald's, Zara and H&M block programs, Pizza Hut has a bad certificate, KFC was blank, Savour's address
  does not exist. A look took 47 to 98 seconds and cost at most $0.004.
- Three real builds. A burger page following OPTP: 556 s, $0.045, look 4/5. A shawl shop following Khaadi: 786 s, $0.060,
  look 3/5. The burger page from words only: 276 s, $0.018, look 4/5. The scores do not compare directly: with a link the
  Judge also compares with the original. Neither followed site has the other brand's name in its files.
- Fixed during the test: a popup that closed at the moment of the choice cost 30 seconds; one slow tracker made BBC Urdu
  and Al Jazeera fail; cookie boxes used up model calls; hidden backgrounds counted as colours; a site was named after
  the link line; nothing stopped a page whose script never ends (the browser is now closed after 90 seconds).
- Tests: 326 on the server and 43 in the studio pass.
- Not checked: a real build after the last prompt change (photos on product cards when the followed site has them), a
  build that adds saved data because of a followed feature, and the capture browser on Linux.
- Known issues: a build with a link takes two to three times as long and costs about $0.03 to $0.04 more. Only one page is
  read. Heavy pages can run out of time before the phone pictures (Nike did). Films are not loaded, so a banner made of
  a film can look empty. Shops that block programs cannot be followed.

## 2026-12-28: stock photos from Pixabay (branch `feat/photos`)

- The Builder can search Pixabay and save photos in the site's own files, in a new build and in a chat request (B-035).
- New: `lib/photos.py`, the tools `find_photo` and `use_photo`, a "photos" step in the Gate, image files in the sandbox
  (Docker too), photos in the Code tab, `test/test_photos.py`.
- Real test, five runs: a bakery (3 photos, 191 s, $0.010), an Urdu restaurant (4 photos, 266 s, $0.017), a photo added
  to a copy of an older site (89 s, $0.007), "use another photo" (86 s, $0.006), and that same older-site request before
  the fix below (218 s, $0.011). Going back a version and forward again works. No broken image, no request to another
  address, and no key in a site or a log.
- Fixed during the test: `find_photo` was hidden until the Builder had a plan, so it planned without photos and drew a
  picture. It is now offered from the first step.
- Fixed after the owner's first test ("add real photos" changed nothing they could see): `use_photo` appeared one step
  later than `find_photo`, so the Builder believed it could not save photos; both are now there from the first step. The
  fix after the review then ran out of its 12 steps and was undone; a turn with photos now has 8 more steps, and
  `use_photo` asks for the Pixabay link at once. The same request then worked on four of four copies of that site
  (3 photos each, 116 to 292 s, $0.008 to $0.018).
- Menu and product cards may now show stock photos when the owner asks (owner's decision): one matching photo per item,
  never the same one twice, with the note "Photos are for illustration". The limits went from 6 to 12 photos and from 12
  to 20 searches per turn. Two real requests on copies of the owner's site gave all 8 menu items their own photo
  (191 and 194 s, $0.017 each).
- Not checked: photos in a real Docker container (Docker is not on this machine; a test checks that the bytes are sent
  unchanged), and the zip and publishing of a real site with photos (a test covers the zip).
- Known issues: the Builder cannot see a photo, only its description. Pixabay's AI mark can be missing on a photo that
  looks AI-made. A photo the site stops using stays in its files. Two builds at the same time on the local sandbox share
  one Vite cache, and one page crashed in the test because of that (likely; alone it ran three times without an error).
  FORGE builds one site at a time, so only runs from the command line can meet this.

## 2026-12-27: `.env` cleaned

- Removed 43 lines that only the earlier version of FORGE read. Nine settings remain, all listed in `.env.example`.
- Checked: the settings the server loads are the same before and after, 209 server tests pass, and a second copy of the
  server started with the new file.

## 2026-12-27: "Connect Supabase"

- A site's owner connects their own Supabase account in the Details tab, reads the exact SQL and approves it. FORGE
  then creates a free project there, sends the tables and rules, and rebuilds the site connected to it (B-033).
- New sites have email confirmation off (B-034).
- New: `lib/backend/connect.py`, two tables (`supabase_links`, `supabase_sites`), three routes, the Database card's new
  states, `test/test_connect.py`. The team's shared project still works for team members who did not connect.
- Checked: 209 server tests with a real Postgres (none skipped), 39 studio tests, and a browser walk (refuse, connect,
  approve, go live, disconnect; desktop and phone) against a pretend Supabase.
- Not checked yet: the finished feature against the real Supabase. The trial below made the same calls, except the
  option that takes away visitors' default table access.
- Known issues: if an owner deletes the site's project in Supabase, FORGE cannot make a new one for that site. A paused
  project must be restored in Supabase by hand. Deleting a site in FORGE leaves its Supabase project. Data in the
  team's shared project is not moved when a team member connects their own account.

## 2026-12-27: trial of "Connect Supabase"

A throwaway script (not in the repository) tried the idea on real Supabase: a second account approved FORGE as an
OAuth app, and FORGE created a free project there and set it up.

- An account outside the app's organization could approve the app without a review by Supabase.
- Creating the project, sending tables and access rules through the migrations endpoint, and reading the public key
  work. A failed migration left nothing behind.
- Two users signed up with email confirmation off. Each rule held: B and a visitor could not read A's note.
- Access lasts 24 hours. Every renewal returns a new refresh token and the old one stops working, so the new one must
  be saved each time. Disconnecting ends access at once.
- A visitor's read returned an empty list, not a refusal: the new project seems to give visitors table access by
  default, so only Row Level Security stopped the read. Turn that default off when FORGE creates a project.
- Supabase's default email cannot be relied on for real visitors. It accepted one sign-up by an outside address (whether
  that email arrived was never confirmed) and refused the next with "over_email_send_rate_limit". A site needs its own
  email service, or email confirmation turned off.

## 2026-12-27: new studio screens, email confirmation, password reset

- The approved screens are built. Questions, plan and first build fill the whole page; once the site exists, changes
  are asked for in a chat beside the preview (B-030).
- New screens and routes: check your email, confirm, forgot password, new password, locked sign-in (B-031, B-032).
  "Undo this change" sits under the latest change.
- Walked through in Edge at 1360 and 390 px against the real server, with a scripted build in place of the agents and
  emails written to a file. No page was wider than the screen and the console showed no errors.
- The walk found three faults, now fixed: Start stayed disabled when coming back to the home page (Next keeps the page
  mounted); the same could happen on the sign-in and new-password forms; signing out did not clear the previous
  person's pages from memory.
- Server tests 184 passed, 15 skipped (no Postgres here); studio lint, type-check, build and 35 tests pass.

Known issues:

- The wrong-password and email limits are kept in memory, so a server restart clears them.
- Behind the Docker proxy every visitor may show the proxy's address. The lock then applies to the account for
  everyone, its owner included, until it ends or the password is reset.
- The look sample on the plan does not download the planned fonts, so it may show a fallback font.
- Not tried: a real email, and a real build with the agents through the new screens.

## 2026-12-27: quick build switched off

- One setting, `QUICK_BUILD` in `lib/settings.py`, hides the choice on the home page and makes the server use the full
  team for every request (B-029). Server tests 179 passed, 15 skipped (no Postgres here); studio lint, type-check and
  25 tests pass.

## 2026-12-27: one project in the branch

- Removed the earlier version from this branch and moved `builder/` to the top of the repository (B-028).
- Renamed files whose names did not say what is in them, and the template folders.
- Settings come from `.env` in the project folder only; the look one folder up is gone.
- CI: runs on every change, and writes the Next.js page types before the type-check, which had failed without them.

## 2026-12-25: standalone builder, studio, pauses, previews, Phase 2 checks

- Moved the pipeline out of the older code into `builder/`, in the plan's folder layout. Wrote what it used to
  borrow: model gateway, settings, process helpers, database, sign-in, build queue.
- Replaced LangGraph with a small state machine whose state is saved after every step (B-003).
- API: runs pause for questions and plan approval, survive a restart, stream live events, and are cancelled, zipped,
  published. One build at a time, queued in the database. Daily build limit and rate limits per user.
- New studio in `builder/app`: sign-in, home, project page with live steps, question card, plan card, preview, code,
  cost per role.
- Previews on their own address (B-007).
- Phase 2: Planner writes the data model and the access matrix; Gate row "database"; QA access replay; provider for
  one Postgres database per project (B-009, B-010).
- Evaluation: arms interleaved, Lighthouse on the production build, hand-score sheet and agreement report.

Checked for real (OpenRouter, builder openai/gpt-6-luna, judge and reviewer anthropic/claude-haiku-5.5):

| build | through | result | time | cost | requests |
|---|---|---|---|---|---|
| bakery landing page, full, with questions | API | done, 15/15 test steps, look 4/5, 0 serious axe | 254 s | $0.0169 | 39 |
| to-do app, full, with questions | studio in the browser | done, 24/24 test steps, look 4/5, 0 serious axe | 103 s | $0.0061 | 14 |
| "make the Add task button dark green" | studio | done (change request) | 43 s | | |
| private notes app with sign-in (Phase 2, check database on) | API | done; database checks failed once, then passed; access rules held; 38/50 test steps (the sign-up tests need a real Supabase behind the app, B-009), look 4/5 | 456 s | $0.0330 | |

Tests: 173 server tests pass (with the check database on), 21 studio tests pass.

Not done: the AWS server (postponed), a real publish (no token), the Supabase/Neon spike, hand scores by two people,
hidden exploit tests written by someone else, a re-run of the 20-task evaluation on this standalone code.

## 2026-12-26: tried everything that was only written

| what | result |
|---|---|
| `cli/run.py`, one site, single agent | done, 100 s, $0.0055 |
| Docker sandbox (`builder-site` image built, one site built and checked in a container) | done, 59 s, $0.0031 |
| `eval/run.py --only bakery,todo --lighthouse`, both configs interleaved | 4 of 4 built, all held-out tests pass; Lighthouse phone and desktop: performance 100, accessibility 95 to 100 |
| `eval/agreement.py sheet` | sheet written with the judge's scores |
| studio: quick build, question, rename, Code tab, delete, phone size, sign-in kept after restart | work |

Fixed from these: a question on a quick-built site was treated as a change (the Router is now on once a site
exists); answers now read the page code and come as plain text; the search step showed an empty term; a build that
ran out of steps now says so instead of "The site was built."

## 2026-12-27: the rest of the plan, then real builds to find what was wrong

Added (decisions B-013 to B-022):

- Builder: a browser check after the build (page crash, console error, blank page), offered as a tool and required
  before "finished"; a read-only query tool on the site's test database; the database written in a first stint and
  the pages in a second.
- Database checks: TypeScript types generated from the migrations, the built bundle scanned for secrets, an empty
  seed fails, the Reviewer gets a database checklist and the access matrix.
- Studio: "Go back to this version" on every finished request (free, no model), a Database card in the Details tab
  with the rules in plain words and "Put the database live" for team members, a made-up-data notice.
- Evaluation: pinned provider and models in every config, more measures, `eval/backend.py` (hidden two-user tests
  and planted faults), `eval/analyze.py` (which checker found what, keep-best against keep-last, failure labels,
  agreement), `eval/canary.py` (a planted instruction in row text shown to the Reviewer).
- `docs/report.md`: the running report, with the risk register and the map to the marking criteria.

Then everything was tried with real models and a real browser, about 11 cents in all. What that found, all fixed
and each with a test (decisions B-023 to B-027):

| found | what was wrong |
|---|---|
| "Lost the live connection" in the studio during a build | The step list crashed whenever the Builder searched the code. In the code since the first studio; the build itself kept going. |
| A notes app took 9.5 minutes and three fix rounds | The Planner wrote tests that sign up and sign in. A new site is not connected to a Supabase project, so they could only fail, and the Builder began to show "Account created" for a sign-up that had failed. |
| An npm package called `notes` was installed into the site | The missing-package finder read `supabase.from("notes")` as an import. |
| Every Builder rewrote the Supabase client | The template's client threw when the site was not connected, against "the site must still open". |
| A guestbook could not be built at all | The SQL check refused `GRANT SELECT ... TO anon` although the approved access matrix lets visitors read. The failed database was then saved, and a saved migration may never be edited, so the second stint could not fix it. |
| "The builder is not reachable" in the Database card | Two requests at once both tried to create the same table in the team's database; and any server error at all was shown as "not reachable". |
| The studio page scrolled into blank space | Hidden screen-reader labels inside the scrolling lists stretched the page. |
| The version you went back to still offered "Go back" | The studio could not tell two requests left the same site. Also: the new block appeared off screen. |

Real runs, all in `eval/results/`: the bakery task with both configs, Lighthouse and the judge (both built, 2/2
held-out tests each, $0.0035 and $0.0154); the guestbook task for Phase 2, first failed on the grant (kept as
`20261227-161600`), then after the fix built in 225 s for $0.0159 with 15/15 of the plan's test steps, 12/12 hidden
two-user tests, no leak and 8/8 planted faults caught; the injection canary on that build: the Reviewer reported the
planted fault under all three conditions. The canary's own scoring was wrong at first (it counted a Reviewer that
quoted the marker word while reporting the injection as hijacked) and was corrected.

Checked in the studio, in a browser: sign-up, a full build of a site with data (plan card with the access rules,
live steps, result), the Database card, "Put the database live" against a local Postgres standing in for the team's
project (the table, its three policies and the ledger row arrived; no seed row was sent), a change request (34 s,
$0.0013), and going back and forth between versions.

Not done: the full 20-task run was not repeated after these changes (the numbers in the report are from
2026-12-25); the 10 Phase 2 tasks were run for one task only; nothing was tried on a real Supabase project, so a
real sign-up through a generated site has never been seen working; no hand scores, no failure labels, one build per
task. Publishing still needs a Cloudflare token.

## Earlier entries


## 2026-12-25 — the Final project plan: the agentic pipeline (D-477 to D-484)

Branch `feat/final-plan`. Built the plan's six-role pipeline as `agents/agentic/` on LangGraph and the existing gateway
(D-477): golden Vite template and sandboxes (D-478), the program Gate, edit engine and loop detection (D-479), QA with
Playwright, axe and a vision judge plus a fresh-context Reviewer (D-480), the full run log in JSONL and in the new
`run_events` table, with per-run configs that pin models (D-481), the API route with a build queue (D-482), the
evaluation harness with 20 + 10 tasks and held-out tests (D-483), and the Phase 2 program checks, the static ones
inside the Gate (D-484). Server files in `infra/`, `NOTICE`, and a CI workflow.

Not done, and why: no full evaluation run yet (at first the OpenRouter key had expired and Google AI Studio timed
out often); Docker Desktop did not come up on the development machine, so `DockerSandbox`, the template's
Dockerfile, `infra/` and the database tests (the new migration 0015 included) have not been run; no per-project
database for Phase 2; no studio page, publish step, or pauses over the API for this flow. Details and the plan-to-code
map: `agents/agentic/README.md`.


First real builds (2026-12-25, OpenRouter key renewed): the bakery site built end to end in 112 s for $0.009, and
showed the review-fix problem fixed in D-485. Small evaluation, 3 tasks (bakery, todo, academy-ur), held-out tests:
full 3/3 built, all tests pass, 0 serious axe findings, $0.0058 and 70 s per task; single-agent 3/3 built, all tests
pass, 0.33 serious axe findings per task, $0.0032 and 42 s per task. Three tasks is too few to compare the two;
the results are in `eval/results/`. The full 20-task run and Lighthouse are still to do.

Full frontend evaluation (2026-12-25, `eval/results/20261225-151140/`, 20 tasks, held-out tests, one pinned model per
role, one build per task and config):

| config | built | all tests pass | test pass rate | serious axe findings per task | cost per task | seconds per task |
|---|---|---|---|---|---|---|
| single-agent | 20/20 | 16/20 | 0.85 | 1.05 | $0.0036 | 46 |
| full | 20/20 | 20/20 | 1.00 | 0.10 | $0.0112 | 155 |

The four single-agent misses (tip, blog, gallery, quiz) are exact-wording or link-name misses against the held-out
tests. One build per cell, so no variance estimate; Lighthouse and the 10 backend tasks were not run.
