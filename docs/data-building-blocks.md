# What a site keeps, built from general blocks (design, 2026-12-10)

Status: draft for Muhammad's review. Nothing is built yet.

## 1. The problem

FORGE plans a site's data from 16 fixed recipes (booking, orders, classes and so on). The planner may pick a recipe,
flip its switches, and add a few fields. It may not drop a recipe's fields or rules, may not put fields on its own
record types ("extra field … which no recipe makes"), and may add at most 3 record types of its own.

That keeps sites safe, but a business that works a little differently is refused. Example: the driving school
(`req_cf0718ef9756`) asked for set slots per day instead of working hours, no double booking of an instructor or a
car in the same slot, and a lesson fee that is the instructor fee plus the car fee. Every part of that is ordinary,
but no recipe has it, so the change was undone with "the saved data would break its own rules".

The safety does not really come from the recipes. It comes from two checks that already exist:

- the plan checks (20 to 26) prove that every field, link and rule is well formed and names real fields;
- the database check (D-340) builds the real database and tests every rule against it, with a row that must pass
  and a row that must be refused.

So the recipes can become starting points, as long as everything the planner writes is made of blocks that code
knows how to build and test.

## 2. The idea in one paragraph

A site's data is record types (lists) with fields and rules. Fields have a small fixed set of types. Rules come from
a small fixed menu of **general blocks**, each with parameters that name fields: any fields, any number of them, on
any list. Code turns each block into database rules, into the site form's behaviour, into the dashboard's
behaviour, and into a plain sentence the owner reads. The model only chooses blocks and fills in field names; it never
writes SQL or form code. Recipes stay, but only as good first drafts the planner may change.

## 3. General use cases the blocks must cover

Each line is a family of businesses, not one business.

| # | Use case | Examples |
|---|---|---|
| U1 | Visitors choose one or more things from the owner's lists | instructor, car, stylist, room, court, table, doctor, tutor |
| U2 | Time is free within opening hours | salon, clinic, consultant (what booking does today) |
| U3 | Time is a set slot the owner lists per day | driving school, tutor, test centre, clinic with fixed times |
| U4 | Time is whole days or a date range | car or dress rental, room or venue hire |
| U5 | No time at all | enquiry, quote, order for now |
| U6 | No double booking over any combination of 1 to 5 fields | same instructor + same slot; same car + same slot; same room + same date; same table + same date + same sitting |
| U7 | Limited places, counted per group | 12 seats per class; 40 covers per evening; 5 tickets per person |
| U8 | A value worked out from other values | lesson fee = instructor fee + car fee; end = start + length; total = price × quantity |
| U9 | One choice narrows another | only the chosen day's slots; only instructors at the chosen branch; only automatic cars |
| U10 | The form only offers what is still free | slots with no clash for the chosen instructor and car |
| U11 | Who fills a field: the visitor, the owner, or code | the fee is shown, never typed; status is set by the owner |
| U12 | Time limits | at least 2 hours ahead; at most 60 days ahead; end after start |
| U13 | Required only sometimes | address required when delivery is chosen |
| U14 | Status steps | New → Confirmed → Done |
| U15 | Number limits | 1 to 20 people; price 0 to 100,000 |

## 4. The blocks

### 4.1 Field types (unchanged)

text, long text, number, money, date, time, date and time, email, phone, web link, yes/no, choice, photo, length of
time, link to another list (one or many).

New on every field: **filled_by** = `visitor`, `owner` or `code`.
- `visitor`: on the site form.
- `owner`: only in the dashboard (status, internal notes).
- `code`: worked out by a rule (U8). Shown read-only on the form, never accepted from the visitor.

This answers "visitors don't pick the fee": the fee field is `filled_by: code`.

### 4.2 Rules

Existing blocks are kept, made general where they were narrow. New ones are marked **new**.

| Block | What it says (the owner's sentence) | Parameters | Covers |
|---|---|---|---|
| `unique_together` | No two {list} with the same {A} + {B} + … (cancelled ones do not count) | fields: 1 to 5 fields of the list, or of a linked list; ignore_statuses | U6 |
| `no_overlap` | No two {list} for the same {resource} at overlapping times | start, end, resources: 0 to 3 fields; ignore_statuses | U2, U4 |
| `capacity` | At most {n} {list} per {group}, or as many as {parent}'s {places} | group_by: 1 to 5 fields, or parent + parent field; sum field; refuse or waitlist | U7 |
| `computed` **new** | {field} is worked out as {formula} | target field; formula: sum, difference, product, or min/max of 2 to 5 terms; a term is a field of this list or a field of a linked list (`instructor.fee`) or a number | U8 (replaces `end_from_duration` as one case: end = start + service.length) |
| `narrows` **new** | Only {B} whose {match} is the chosen {A} | field B (a link), match: a field of B's list, A: an earlier field on the form | U9 |
| `only_free` **new** | The form offers only free {field} | field (a link or a time); which rules count (by default every `unique_together`, `no_overlap` and `capacity` that uses the field) | U10 |
| `within_hours` | Only inside opening hours and not on days off | start, end, hours list, days-off list, resource | U2 |
| `lead_time`, `max_advance` | At least {n} hours ahead / at most {n} days ahead | start, here or through a link (`slot.date`) | U12 |
| `date_order` | {end} must be after {start} (by at least {n} days) | start, end, min_days | U4, U12 |
| `required_if` | {field} is required when {other} is {value} | field, when_field, when_value | U13 |
| `range` | {field} must be between {min} and {max} | field, min, max | U15 |
| `status_flow` | {status} can only move … | field, moves | U14 |

Limits (kept on purpose, so forms stay usable): at most 25 fields and 10 rules per list, at most 8 lists per site
(today: 3 lists of the planner's own plus the recipes). `unique_together`, `capacity` and `computed` take at most 5
fields or terms.

**Why a list of combinations, not one "combination" rule.** "The same instructor and the same car in the same slot"
is two rules: `unique_together(slot, instructor)` and `unique_together(slot, car)`. One rule over all three would still
let two learners take the same car at the same time with different instructors. Any combination of 1 to 5 fields is
one block. Several independent limits are several blocks. The chat and the planner are told this in one sentence,
with this example.

### 4.3 How each block reaches every place it matters

| Block | Database | Site form | Dashboard | Database check test |
|---|---|---|---|---|
| unique_together | unique index (with the status filter) | `only_free` hides taken options; a clash shows the rule's sentence | a clash on edit shows the sentence | two rows with the same values: second refused; different values: allowed |
| no_overlap | exclusion constraint or trigger | free times only | same | overlapping rows refused |
| capacity | trigger | full groups hidden or marked "waitlist" | counts shown | n+1th row refused |
| computed | trigger sets the value on insert and update | shown read-only, worked out live from the picks | read-only | inserted row gets the right value; a typed value is overwritten |
| narrows | trigger checks B's match equals A | B's options load after A is picked | same filter in the edit form | a row with a non-matching B refused |
| only_free | none of its own (the rules above refuse) | options endpoint | n/a | the options endpoint leaves out a taken option |
| the rest | as today | as today | as today | as today |

The site form already reads `lib/forms.json` (fields, links, free times), so the new blocks are new entries in that
file, not new components. The free-times endpoint (`/api/data/[table]/availability`) becomes a general
**options** endpoint: given the visitor's picks so far, it returns the options of one field that break no rule.
The database re-checks every save, so the endpoint is only a helper.

## 5. What changes in planning

1. **Recipes become first drafts.** The planner may:
   - drop a recipe field (code also drops the rules that use it, and the plan screen says so in one line);
   - drop or change a recipe rule, unless the owner's own answer locked it;
   - add fields to any list, including its own (the "no recipe makes" refusal goes away);
   - add lists of its own (up to the site limit);
   - add any block to any list.
2. **The plan patch** gets `remove_fields`, `rules` and `remove_rules`, matched by id like pages and sections, so a
   plain-English change ("no working hours, set slots per day") becomes a patch the checks can judge.
3. **Checks.** Check 29 stops asking "does this match a recipe". It asks "does every block name real fields of the
   right type" (check 22 extended to the new blocks). The database check then proves every block. A refused change
   names the broken rule in the owner's words ("'No two appointments with the same car and slot' has no slot to
   check"), not "the saved data would break its own rules".
4. **The owner's locked answers win over recipes, and a later change of mind wins over an earlier answer.** If the
   owner said "set slots" in the chat and later asks for free times, the new words replace the old answer instead of
   failing check 28.

## 6. What changes in the chat (clarification agent)

- `record(kind=rule)` **new**: saves a rule the owner states, with their words ("an instructor can't have two learners
  at once"). The planner must turn each into one or more blocks. A new check makes sure every saved owner rule ended
  up as a block, or was told as not possible.
- The prompt gets the block menu in plain words: no double booking of any combination, limited places, a value
  worked out from others, one choice narrowing another, only free options shown, time limits. Then Luna can promise
  them, and the promise check knows they are buildable.
- Asking: the chat asks how time works only when it changes the site (free time, set slots, whole days, or none),
  and which things must not be double booked.

## 7. What changes on the plan screen

- Each list shows its rules as the sentences above (already true).
- **"+ Add a rule"** **new**: pick a sentence shape, then pick fields from drop-downs ("No two Appointments with the
  same [Slot] + [Car]"). Code checks it exactly like the planner's rules.
- A field shows who fills it (visitor, you, or worked out).

## 8. The driving school, worked through

- Lists: Branches, Cars (name, car fee, branch), Instructors (name, fee, branch), Slots (date, starts, ends, branch),
  Lessons (learner name, phone, email, branch, slot, car, instructor, lesson fee, status, notes).
- Rules on Lessons:
  - `narrows`: slot by date and branch; car by branch; instructor by branch.
  - `unique_together(slot, instructor)` and `unique_together(slot, car)`, ignoring Cancelled.
  - `only_free` on slot, car and instructor.
  - `computed`: lesson fee = instructor.fee + car.car_fee, filled_by code.
  - `lead_time` 2 hours through `slot.date` + `slot.starts`; `status_flow` New → Confirmed → Done / Cancelled.
- Gone: Working hours, Days off, Date and time, Ends at, Services.
- Visitor: picks a branch, a day, sees only that day's free slots, then a free car and a free instructor, sees the
  fee worked out, sends.

Other businesses with the same blocks:
- Salon: free time, `no_overlap` per stylist.
- Rental: date range, `no_overlap` per item, `date_order`.
- Restaurant: `capacity` per date + sitting.
- Class: `capacity` from the session's seats, `unique_together(session, email)` for one place per person.
- Shop: `computed` total = price × quantity.

## 9. Build order

Each step ends with its tests passing and the full suite green.

1. `filled_by` on fields; `unique_together` over linked fields and 5 fields; `no_overlap` with up to 3 resources.
   Database check tests for each.
2. `computed` block (sum, difference, product, min, max over this list's and linked lists' fields), replacing
   `end_from_duration` (old plans are read as `computed`). Database and form tests.
3. `narrows` and the general options endpoint (`only_free`), with the site form reading both from `forms.json`.
   Site tests with a real build.
4. Planning: recipes as first drafts (remove fields and rules, fields and blocks on any list), the patch fields, check
   29 replaced, refusals that name the rule, a later answer replacing an earlier one.
5. Plan screen: "+ Add a rule", who-fills-it labels.
6. Chat: `record(kind=rule)`, the block menu in the prompt, the owner-rule check.
7. Paid check (needs your OK): the driving school, a salon, a rental and a class, run end to end, about $0.50 in
   total.

## 10. Risks and limits

- More freedom means the planner can make odd but valid designs. The checks catch broken ones, not odd ones. The
  plan screen is where the owner sees and fixes those, so its sentences must stay clear.
- `computed` covers sums and products, not free formulas (no discounts by date, no tax rules). Anything else is told
  as not possible.
- Slots are entered by the owner one by one. "Make slots from a weekly pattern" is a useful later step, left out
  here.
- Fees are shown, never charged: FORGE still takes no payments.
- Old plans keep working: recipes still expand the same way, and an old `end_from_duration` rule is read as
  `computed`.

## 11. What was built (D-345, merged with D-344)

Built as planned, with these differences:

- `unique_together` takes 1 to 5 fields of its own list (a link counts as one field: slot, car). Fields of a linked
  list were left out: no case needed them.
- `end_from_duration` stays as it is beside `computed`; old plans are unchanged.
- `only_free` is not a rule of its own. Every link field named by a `unique_together` gets "only free options" on the
  form, through one `taken` endpoint (`GET /api/data/{table}/taken?field=car&slot=...`). Free times now count every
  `no_overlap` rule, each for its own resource.
- `narrows` is checked in the database (a trigger) and on the form (the list is filtered, and a pick that no longer
  fits is cleared).
- The form shows each worked-out value as the visitor picks; the database works it out again on save. A typed value
  is ignored.
- Planning: `drop_entities`, `remove_fields`, `remove_rules`, `extra_rules` and `owner_rules` in the design and the
  patch. What depends on a dropped thing goes with it, except what the owner's answers locked.
- The owner fills `filled_by: owner` fields on the dashboard; worked-out fields can never be edited.

