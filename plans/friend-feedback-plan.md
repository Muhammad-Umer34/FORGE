# Friend's test report: what is real, what is not, and the plan (2026-12-06)

The report (FORGE_Test_Report.pdf, tested 5 Dec on the deployed FYP-1 build) lists 37 issues. I checked each against the
code on `main` (after the clarification days 1-5 and fix round 1, D-286 to D-293) and, where a check needed a live run,
I say so. Cloudflare and hosting items are ignored as asked.

## 1. Sorting the 37 issues

**Ignore (hosting, Cloudflare, or not for FYP-1):** A4 (tunnel dies, address changes), the production-server half of A5,
E2's source-code download beyond a rename, G1's email/WhatsApp notification (FYP-2), mobile and screen-reader notes,
Section 7 (report wording; keep as a docs to-do for the final report, not code).

**Already fixed or mostly fixed since 5 Dec:** B4 (wrong "Please check" lines: fix round 1), B5 ("Use Edit" now says
"Change something"), B8 (every request line now says Included / Your choice / Not possible), C3 (answers and "let FORGE
decide" shown in "What we heard from you"), C4 and D1 in part (plain labels on the plan screen, `owner_words.py`), D2 in part
(contradicting notes removed), B7 in part (a branch is no longer a delivery radius).

**Real and still open (fix these):**

| Issue | In plain words | Checked |
|---|---|---|
| A1 | A sample row can break the whole build when the notice rule is 3 days or more | Sample dates start 3 days ahead, so a 72-hour rule can still refuse them; a refused sample row stops the build |
| A2, A3 | A failed build looks like success after a reload; no way to try again except Start over | The failed screen has "Try again", but whether the failure is saved and shown after reload needs a live check |
| A6 | The footer newsletter says "Thanks for subscribing" and saves nothing | `components/Footer.tsx` sets "subscribed" with no request at all |
| B1 | Prices, staff names, hours, items the owner typed never reach the site or Site data | No "content facts" exist in the brief, only a few shaping facts (branches, radius, notice time) |
| B2 | An admission form became a job-application form | The only matching recipe is `applications`; `registrations` is for classes |
| B3 | A chosen theme may be lost when a change is applied | No test covers it; check first |
| B6 | A typed answer can start the same question again | Unverified; needs a live check |
| B7 | A salon is told "Delivers only to Johar Town" | `brief.py` prints the service area as a delivery line whenever one is set |
| B9 | Promised alternatives (WhatsApp button, FAQ) are not added; text promises dashboards visitors do not have | Unverified in the plan; copy check missing |
| C1, C2 | Waiting message off-screen; single choices look like checkboxes; no Back | Unverified on the new screens |
| D3 | The bakery form has two "Delivery area" fields; typed fields lost | A form-versus-table check does not exist |
| D4 | Every small plan edit takes a minute (an AI call) | Edits go through a re-plan |
| E1 | The build screen is a developer log | Stage lines name agents and counts |
| F1, F2, G2 | Booking needs the owner to add services, staff and hours first; the contact page shows made-up hours; hours asked in two places | No single source for hours and services; empty list shows owner instructions to visitors (`DataForm.tsx`) |
| F3 | Placeholder text on sites ("Next-Gen AI", "Company name", "Sample text", "00+") | The sample fill still has these strings; no build check for them |
| F4 | The bakery order form loses typed fields when you go to the menu | Cart keeps lines but not the form |
| F5 | Logo, privacy, terms and cookie links go to `#` | `Footer.tsx`, `Navbar.tsx` |
| F6 | Minor booking-page details (Closed days, reset after booking, price and length in the list) | |
| G1, G3, G4 | Site data: server wording, stale counts, tedious hours, no units; Business details labels are component names | |
| H1 | Projects page: no status or "View site", owner links before a site exists | |

## 2. The plan (five days, offline, one paid check at the end)

Each day is one branch commit, with tests first for every Critical issue (regression test), no Supabase migration without
Muhammad's word, no paid call until Day 5.

**Day 1: honesty and the build.** A1: sample dates derive from the rules (notice plus one day) and a refused sample row is
dropped, not fatal; always write the forms spec so the real cause is reported. A2/A3: save the build result (done or failed,
plain reason) with the project, show a red "could not be finished" card from it, keep "Try again" (resume from the last
step) and add "Back to my plan". A6: the newsletter only appears when asked for and saves to a list; build check: a form
that makes no request fails the build. F5: logo links to `/`, remove dead `#` links. F3: build check for placeholder strings.

**Day 2: carry the owner's facts.** B1: the clarification step records content facts (business name = project name,
items with prices and lengths, staff names, opening hours, areas, extra form fields), the plan uses them as sample rows,
Business details is prefilled, and a plan check says every fact is used or asked. G2/F2/F1: hours and services have one
home (Site data) and Business details points to it; visitors see "Online booking opens soon, call ..." when a list is empty.

**Day 3: data that fits.** B2: an admission/registration recipe (student name, class, subjects, batch, parent phone). D3:
fields deduplicated by meaning and conditional fields (address only for delivery); a check that every form matches its table
(same fields, same required flags); never a required link to an empty list. F4: the order form keeps what was typed when the
visitor visits the menu, and sample items can be ordered in the preview.

**Day 4: confirm and plan screens.** B3: regression test, then fix (theme, accepted suggestions and removed items kept
outside the regenerated brief). B6: a typed answer ends the question. B7: service area shown as the location unless the
business delivers. B9: promised alternatives are added; a copy check blocks "log in" and "dashboard" promises to visitors.
C1/C2: progress next to the clicked button; radio style, Back and "type my own" on every question. D4: numeric, required,
add and remove edits apply to the plan directly with no model call, saved automatically.

**Day 5: build screen and owner tools, then one paid run.** E1: five friendly build steps, log behind "Technical
details". E2: rename the download button. G1/G3/G4: quiet retry wording, counts refresh after every add, "Length (minutes)",
"Price (Rs)", weekly hours grid, plain Business details labels. H1: project cards show status and "View site"; owner links
hidden until a build succeeds; new project opens straight into Describe. One paid run of the salon request (about $0.20) to
check the facts reach the site.

## 3. Risks and out of scope
Day 2 is the largest change (the brief and plan gain new facts); if it overruns, move H1 and G3 to later. Hosting
(A4/A5), notifications, mobile, an Urdu toggle and the report wording stay out of scope.
