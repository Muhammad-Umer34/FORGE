"""
What the chat knows about FORGE itself: its screens and buttons, its flows, how the parts depend on each other, and what
FORGE cannot do. `text` writes the guide that is true for one person now.

When FORGE changes, change this file in the same commit. test/test_guide.py reads the studio's code and the API and fails
when a button, link, field, tab, page or route is missing here, or is here and no longer there. No test can see that a
button now does something else, or that a flow runs in another order: read the entry again when you change one.
Limits are written as {NAMES} and filled in from the settings.
"""
import re
from dataclasses import dataclass
from typing import Callable

from lib import settings
from lib.auth import links

FULL_BUILD, CHANGE = "5 to 15 minutes", "1 to 4 minutes"          # the studio's screens say the same (tested)


@dataclass(frozen=True)
class Now:
    """The person who asks and their site. The defaults are a new person with no site."""
    team: bool = False
    builds_left: int | None = None     # None: no limit
    built: bool = False
    published: bool = False
    known: bool = True                 # False: the database state could not be read
    has_database: bool = False
    supabase: bool = False             # this server can connect Supabase accounts
    linked: bool = False               # this person has connected theirs
    project: bool = False              # this site has a project in Supabase
    waiting: int = 0                   # database changes that are not live
    can_push: bool = False
    problem: bool = False
    admin: bool = False                # the preview has an admin panel
    joined: bool = False               # the pages use the live database
    can_move: bool = False             # the site is from before its content was kept in the database
    login: str = ""                    # for the live admin page: "needed", "set", or "" when the site has none


# ---------------------------------------------------------------- when a button cannot be seen, and why. "": it can.
def _unbuilt(now: Now) -> str:
    return "" if now.built else "this site has not been built successfully yet"


def _publish(now: Now) -> str:
    return _unbuilt(now) or ("" if now.team else "only team accounts can publish, and this is not a team account; they can use Download zip and put the site online elsewhere")


def _first(now: Now) -> str:
    return _publish(now) or ("this site is published already, so the button is called \"Publish again\"" if now.published else "")


def _again(now: Now) -> str:
    return _publish(now) or ("" if now.published else "this site is not published yet, so the button is called \"Publish\"")


def _admin(now: Now) -> str:
    return _unbuilt(now) or ("" if now.admin or not now.known else "this site has no admin panel in its preview: it has nothing to manage, was made before "
                             "FORGE added admin panels, or its database is live already (then the owner signs in at the site's address /admin with the login from the database card)")


def _card(now: Now) -> str:
    return _unbuilt(now) or ("" if now.has_database or not now.known else "this site saves no data, so it has no database card")


def _connect(now: Now) -> str:
    return _card(now) or ("connecting Supabase is not set up on this FORGE server" if not now.supabase else
                          "this person's Supabase account is connected already" if now.linked else "")


def _linked(now: Now) -> str:
    return _card(now) or ("" if now.linked else "no Supabase account is connected")


def _opened(now: Now) -> str:
    return _linked(now) or ("" if now.project else "this site has no project in Supabase yet")


def _sql(now: Now) -> str:
    return _linked(now) or ("" if now.waiting else "no database change is waiting")


def _go(now: Now) -> str:
    return _card(now) or ("nothing can go live now" if now.problem or not now.can_push else "")


def _live(label: str) -> Callable[[Now], str]:
    """One button with three names (DatabaseCard.tsx)."""
    def why(now: Now) -> str:
        if gone := _card(now):
            return gone
        if now.problem:
            return ("a Supabase account must be connected first" if now.supabase and not now.linked else
                    "the card shows a problem that must be solved first")
        if not (now.waiting or now.can_push):
            return "nothing is waiting to go live"
        if not (now.linked or now.can_push):
            return "a Supabase account must be connected first"
        shown = ("Connect the site" if not now.waiting else
                 "Use the team's project instead" if now.supabase and not now.linked else "Put the database live")
        return "" if shown == label else f"the button is called \"{shown}\" now"
    return why


def _login(state: str) -> Callable[[Now], str]:
    def why(now: Now) -> str:
        if gone := _linked(now):
            return gone
        if not now.login:
            return "this site has no admin page that needs a login"
        if now.problem or not now.joined:
            return "the database is not live yet" if not now.joined else "the card shows a problem that must be solved first"
        return "" if now.login == state else ("there is no login yet" if state == "set" else "there is a login already")
    return why


def _typed(now: Now) -> str:
    return "" if not (_login("needed")(now) and _login("set")(now)) or (now.login == "needed" and not _go(now)) else "nothing asks for a login now"


def _move(now: Now) -> str:
    return _card(now) or ("" if now.can_move else "this site's content is in its database already")


def _links(now: Now) -> str | None:
    return "" if settings.LINKS else None              # None: this server does not have it, so the guide leaves it out


# ---------------------------------------------------------------- everything a person can press or fill in
@dataclass(frozen=True)
class Control:
    file: str                          # the studio file that draws it
    name: str                          # as on the screen; {} stands for a number
    does: str
    hidden: Callable[[Now], str | None] = lambda now: ""


C = Control
SCREENS: dict[str, list[Control]] = {
    "Home page (after sign-in), top bar. It also shows how many builds are left today, except for team accounts": [
        C("TopBar.tsx", "Sign out", "signs out on this device."),
    ],
    "Home page, the form for a new site": [
        C("BuildForm.tsx", "Describe it in your own words", "the text for the new site, at most 4,000 characters."),
        C("BuildForm.tsx", "Website to follow", "optional: one web address. The new site follows its layout and style, never its words, photos, name or logo.", _links),
        C("BuildForm.tsx", "Ask me a few questions first", "a checkbox, on at the start. Off: FORGE goes straight to the plan."),
        C("BuildForm.tsx", "Start", "makes the site and opens its page. Grey when no builds are left today or builds cannot start."),
        *(C("BuildForm.tsx", name, "an example that only fills in the text.") for name in ("Bakery landing page", "Portfolio", "To-do app", "Event page")),
    ],
    "Home page, \"Your sites\": one card per site with its state (Building, Needs you, Failed, Stopped, Ready, Not built yet)": [
        C("SiteList.tsx", "Open site", "opens the site's page."),
        C("SiteList.tsx", "Delete this site", "the bin icon on the card. Asks first."),
        C("SiteList.tsx", "Delete site", "in that question: removes the site and its conversation for good. A published copy and a Supabase project stay online."),
        C("SiteList.tsx", "Keep it", "in that question: nothing is deleted."),
    ],
    "Site page, top": [
        C("StudioHeader.tsx", "All sites", "back to the home page."),
        C("StudioHeader.tsx", "Rename this site", "click the site's name (it has a pencil). Enter saves, Esc cancels. The public address does not change."),
        C("StudioHeader.tsx", "Download zip", "downloads all code of the site. To run it: npm install, then npm run dev.", _unbuilt),
        C("StudioHeader.tsx", "Publish", "puts the finished site online at a free pages.dev address, at once, without asking. The address then shows at the top.", _first),
        C("StudioHeader.tsx", "Publish again", "puts the newest version online. Until then visitors see the older one.", _again),
    ],
    "Site page while a request is being worked on (full screen for the first build, later in the chat on the left)": [
        C("StopBuild.tsx", "Stop this build", "asks first."),
        C("StopBuild.tsx", "Stop build", "in that question: stops this request. Earlier versions stay."),
        C("StopBuild.tsx", "Keep building", "in that question: goes on."),
        C("QuestionCard.tsx", "Send answers", "sends the answers to FORGE's questions. Grey until at least one is answered; empty ones are skipped."),
        C("QuestionCard.tsx", "Skip the questions", "goes on without answers."),
        C("PlanCard.tsx", "Approve and build", "starts the build from the plan."),
        C("PlanCard.tsx", "Ask for a change", "changes the plan before the build. Possible once."),
        C("PlanCard.tsx", "What should change?", "the text for that change."),
        C("PlanCard.tsx", "Send", "sends that change; a new plan follows."),
        C("PlanCard.tsx", "Back to the plan", "goes back without a change."),
        C("PlanCard.tsx", "Show all {} checks", "shows every test FORGE will do."),
        C("PlanCard.tsx", "Show fewer checks", "shows only the first ones."),
        *(C("PlanCard.tsx", name, "a list on the plan, only when a website is followed.", _links)
          for name in ("What FORGE follows", "What will be yours", "Features it has", "What FORGE could not see")),
        C("ActivityList.tsx", "Show all {} steps", "shows every step of this request."),
        C("ActivityList.tsx", "Show only the latest steps", "shows the last ones."),
    ],
    "Site page, the chat on the left, called \"Changes\"": [
        C("Conversation.tsx", "Ask for a change, or ask a question", "the message box, at most 4,000 characters. It is off while a request is being worked on.", _unbuilt),
        C("Conversation.tsx", "Describe the site you want", "the message box when no site has been built yet.",
          lambda now: "the site is built, so the box is called \"Ask for a change, or ask a question\"" if now.built else ""),
        C("Conversation.tsx", "Send", "sends the message. Ctrl+Enter does the same."),
        C("RunBlock.tsx", "Undo this change", "under the newest change only. Takes it back at once.", _unbuilt),
        C("RunBlock.tsx", "Go back to this version", "under every older finished request. Asks first.", _unbuilt),
        C("RunBlock.tsx", "Go back", "in that question: the site becomes as it was after that request.", _unbuilt),
        C("RunBlock.tsx", "Keep the site as it is", "in that question: nothing changes.", _unbuilt),
        C("RunBlock.tsx", "Try again", "under the newest request when it failed or was stopped. Goes on from the approved plan if there is one."),
        C("RunBlock.tsx", "What you asked for", "opens the first description of the site.", _unbuilt),
        C("ResultCard.tsx", "Test steps passed", "a number after the first build: how many planned checks worked in a real browser.", _unbuilt),
        C("ResultCard.tsx", "Look", "a number after the first build: the reviewer's score, 1 (poor) to 5 (excellent).", _unbuilt),
        C("ResultCard.tsx", "Accessibility issues", "a number after the first build: serious problems for people with disabilities. 0 is best.", _unbuilt),
        C("ResultCard.tsx", "Build time", "how long the first build took.", _unbuilt),
        C("Studio.tsx", "Hide chat", "hides this side.", _unbuilt),
        C("Studio.tsx", "Show chat", "beside the tabs, only while the chat is hidden.", _unbuilt),
    ],
    "Site page, the site on the right, with three tabs": [
        C("Studio.tsx", "Preview", "tab: the site itself, working.", _unbuilt),
        C("PreviewPane.tsx", "Desktop", "in Preview: full width.", _unbuilt),
        C("PreviewPane.tsx", "Tablet", "in Preview: tablet width.", _unbuilt),
        C("PreviewPane.tsx", "Phone", "in Preview: phone width.", _unbuilt),
        C("PreviewPane.tsx", "Reload", "in Preview: loads the preview again.", _unbuilt),
        C("PreviewPane.tsx", "Open in new tab", "in Preview: opens the preview alone. Whoever has that address can open it, without signing in.", _unbuilt),
        C("ChatButtons.tsx", "Open admin panel", "in Preview, and in the chat under a change of what the site lists: opens the site's admin page in a new tab, signed in without a password: look at, add, change, hide and delete what the site has saved, such as menu items and orders. Each press gives a link that works once.", _admin),
        C("Studio.tsx", "Code", "tab: all files of the site, to read only.", _unbuilt),
        C("Studio.tsx", "Details", "tab: the database card (only when the site saves data) and what the latest request used.", _unbuilt),
        C("DetailsPane.tsx", "Download full log", "in Details: a file with every step, useful to report a problem.", _unbuilt),
    ],
    "Site page, Details tab, the database card \"This site saves data\"": [
        C("DatabaseCard.tsx", "Connect Supabase", "opens Supabase, where the person approves FORGE and picks one organization on the free plan. Then they come back here. Until the site has a database, the same button is in the chat under the newest finished build.", _connect),
        C("DatabaseCard.tsx", "See the exact SQL that will be sent", "shows the waiting database changes.", _sql),
        C("DatabaseCard.tsx", "Put the database live", "asks first, then sends the waiting changes. The first time the content of the preview goes along, a site with an admin page asks for the login the owner wants for it, and it also creates a free Supabase project, which takes a few minutes.", _live("Put the database live")),
        C("DatabaseCard.tsx", "Use the team's project instead", "for team accounts: the same, in the team's shared project.", _live("Use the team's project instead")),
        C("DatabaseCard.tsx", "Connect the site", "the database is live, and this joins the site to it.", _live("Connect the site")),
        C("DatabaseCard.tsx", "Put it live", "in the question after one of the three buttons above: does it. It cannot be undone from FORGE.", _go),
        C("DatabaseCard.tsx", "Not now", "in that question and in the one for the admin login: nothing is sent.", lambda now: _go(now) and _typed(now)),
        C("DatabaseCard.tsx", "Move the content into the database", "for a site made before FORGE kept the content in the database: one change, which uses a build, puts the menu, prices and the like in the site's tables, and the site gets an admin page to change them. It can be undone in the chat.", _move),
        C("DatabaseCard.tsx", "Create your admin login", "when the database is live and the admin page has no login: asks for one.", _login("needed")),
        C("DatabaseCard.tsx", "Set a new admin login", "replaces the login of the live admin page, also for a forgotten password.", _login("set")),
        C("DatabaseCard.tsx", "Email for the admin panel", "a field in that question.", _typed),
        C("DatabaseCard.tsx", "Password for the admin panel", "a field in that question, 8 to 72 characters. FORGE does not keep it and cannot show it again.", _typed),
        C("DatabaseCard.tsx", "Repeat that password", "a field in that question.", _typed),
        C("DatabaseCard.tsx", "Save this login", "in that question: does it.", lambda now: _login("needed")(now) and _login("set")(now)),
        C("DatabaseCard.tsx", "Open the project in Supabase", "shows the saved data: orders, sign-ups and so on.", _opened),
        C("DatabaseCard.tsx", "Disconnect Supabase", "asks first.", _linked),
        C("DatabaseCard.tsx", "Disconnect", "in that question: FORGE loses access for all of this person's sites. Projects, data and live sites stay.", _linked),
        C("DatabaseCard.tsx", "Stay connected", "in that question: nothing changes.", _linked),
    ],
    "Signed out: sign in, create an account, reset a password": [
        C("AuthForm.tsx", "Sign in", "signs in with email and password. After {WRONG_PASSWORDS} wrong passwords it is locked for 15 minutes."),
        C("AuthForm.tsx", "Email", "a field."),
        C("AuthForm.tsx", "Password", "a field. A new password has at least 8 characters."),
        C("AuthForm.tsx", "Forgot password?", "sends a reset link by email, if this server can send email."),
        C("AuthForm.tsx", "Create an account", "opens the form for a new account."),
        C("AuthForm.tsx", "Your name", "a field in that form."),
        C("AuthForm.tsx", "Invite code", "a field in that form, only when this server needs a code."),
        C("AuthForm.tsx", "Create account", "makes the account. With email on, the address must be confirmed first."),
        C("AuthForm.tsx", "Start again", "after a wrong address."),
        C("AuthForm.tsx", "Reset my password", "on the locked sign-in."),
        C("ForgotForm.tsx", "Email", "a field."),
        C("ForgotForm.tsx", "Send reset link", "sends a link that works once, for {RESET_MINUTES} minutes."),
        C("CheckEmail.tsx", "Send the link again", "at most {MAILS} emails an hour."),
        C("ConfirmEmail.tsx", "Confirm my email", "on the page that the email opens. After it, sign in."),
        C("ResetForm.tsx", "New password", "a field."),
        C("ResetForm.tsx", "Repeat new password", "a field."),
        C("ResetForm.tsx", "Save and sign in", "saves it and signs out every other device."),
        C("ResetForm.tsx", "Send me a new link", "when the old link no longer works."),
    ],
}

# Seen by the test and not told to the chat. (file, name): why.
LEFT_OUT = {
    ("layout.tsx", "Forge"): "the title of the browser tab",
    ("BuildForm.tsx", "Full team"): "switched off with QUICK_BUILD",
    ("BuildForm.tsx", "Quick build"): "switched off with QUICK_BUILD",
    ("BuildForm.tsx", "Starting..."): "a button while it works",
    ("StopBuild.tsx", "Stopping..."): "a button while it works",
    ("StudioHeader.tsx", "Publishing..."): "a button while it works",
    **{("ChatButtons.tsx", name): "under an answer (see `buttons`): a second way to something that is listed"
       for name in ("Connect Supabase", "Open Details", "Open Preview", "Open Code", "Download zip")},
    ("page.tsx", "Try again"): "only when the page could not load",
    ("Studio.tsx", "Try again"): "only when the page could not load",
    ("Studio.tsx", "Back to all sites"): "only when the page could not load",
    ("Studio.tsx", "Reload"): "only when the page could not refresh",
    **{(file, "Back to sign in"): "a way back" for file in ("AuthForm.tsx", "ConfirmEmail.tsx", "ForgotForm.tsx", "ResetForm.tsx")},
    ("ConfirmEmail.tsx", "Sign in"): "the same link as on the sign-in page",
    # The text is only known when the page runs. Its fixed texts, if any, are in the list above.
    ("AuthCard.tsx", ""): "the field names, which are listed one by one",
    ("BuildForm.tsx", ""): "the examples, which are listed",
    ("CodePane.tsx", ""): "the names of the site's files",
    ("ForgotForm.tsx", ""): "Send reset link or Reset my password",
    ("QuestionCard.tsx", ""): "the answers to choose from",
    ("Studio.tsx", ""): "the tabs, which are listed",
    ("StudioHeader.tsx", ""): "the site's public address",
}

# Every address of the studio and every route of the API: the screen or button that a person reaches it by.
PAGES = {"/": "Home page", "/projects/[id]": "Site page", "/login": "Sign in", "/register": "Create an account", "/forgot": "Forgot password?",
         "/reset": "Save and sign in", "/confirm": "Confirm my email"}
ROUTES = {
    "POST /api/auth/register": "Create account", "POST /api/auth/login": "Sign in", "POST /api/auth/resend": "Send the link again",
    "POST /api/auth/forgot": "Send reset link", "POST /api/auth/confirm": "Confirm my email", "POST /api/auth/reset": "Save and sign in",
    "POST /api/auth/logout": "Sign out", "POST /api/projects": "Start", "GET /api/projects": "Open site", "GET /api/projects/{project_id}": "Open site",
    "PATCH /api/projects/{project_id}": "Rename this site", "DELETE /api/projects/{project_id}": "Delete site",
    "POST /api/projects/{project_id}/runs": "Send", "GET /api/projects/{project_id}/files": "Code", "GET /api/projects/{project_id}/file": "Code",
    "GET /api/projects/{project_id}/image": "Code", "GET /api/projects/{project_id}/zip": "Download zip",
    "POST /api/projects/{project_id}/admin": "Open admin panel", "POST /api/projects/{project_id}/publish": "Publish", "GET /api/projects/{project_id}/database": "Details",
    "GET /api/supabase/connect": "Connect Supabase", "GET /api/supabase/callback": "Connect Supabase", "POST /api/supabase/disconnect": "Disconnect",
    "POST /api/projects/{project_id}/database/push": "Put it live", "POST /api/projects/{project_id}/database/admin": "Save this login",
    "POST /api/projects/{project_id}/database/move": "Move the content into the database",
    "POST /api/runs/{run_id}/answers": "Send answers",
    "POST /api/runs/{run_id}/plan": "Approve and build", "POST /api/runs/{run_id}/cancel": "Stop build", "POST /api/runs/{run_id}/restore": "Go back",
    "GET /api/runs/{run_id}/activity": "Show all {} steps", "GET /api/runs/{run_id}/stream": "Show all {} steps",
    "GET /api/runs/{run_id}/log": "Download full log", "GET /api/runs/{run_id}/cost": "Details",
    "GET /api/health": "(internal: is the server ready)", "GET /api/me": "(internal: who is signed in)", "GET /api/runs/{run_id}": "(internal: one request)",
}

FLOWS = """\
- New site, from start to online: 1. On the home page describe the site and press [[Start]]. 2. FORGE may ask up to 5 questions: [[Send answers]] or [[Skip the questions]]. 3. FORGE shows the plan: [[Approve and build]], or [[Ask for a change]] once. Nothing is built before that. 4. FORGE builds, tests the site in a real browser, repairs what failed and reviews it. This takes about {FULL_BUILD}; the page can be closed meanwhile. 5. The site opens with the chat on the left and [[Preview]], [[Code]] and [[Details]] on the right. 6. If the site saves data, do the database steps below. 7. A team account presses [[Publish]]. Anyone else uses [[Download zip]] and puts the site online elsewhere.
- Change something: write it in the chat and press [[Send]]. FORGE changes the site, checks that it still builds and reviews it. If the site saves data, FORGE also tries saving, changing and deleting in a test database, never in the live one. No questions, no plan. It takes about {CHANGE}. If FORGE cannot tell what is meant, it asks back and changes nothing. A very large change gets a plan to approve first.
- Ask something: the same box. Nothing on the site changes.
- Take something back: [[Undo this change]] for the newest change, [[Go back to this version]] for any older one. Later versions stay in the chat, so this can be reversed too.
- Database: 1. Open [[Details]]. 2. [[Connect Supabase]] and approve it there within 10 minutes. 3. Back in Details: [[Put the database live]], then [[Put it live]]. FORGE tests the SQL again, creates the free project, sends the SQL with the content of the preview and builds the site again with the connection. A site with an admin page also asks for the login its owner wants there. 4. The preview then uses the live database, so what is saved there is real. Accounts and orders from before stay in the trial database. 5. If the site was published before, publish it again.
- Something failed: [[Try again]] under the message. If it fails twice, describe it in simpler words, or start a new site.
- See orders and messages, or change a menu or prices by hand: before the database is live, in [[Preview]] press [[Open admin panel]], when the site has one. After that, open the site's address with /admin and sign in with the login chosen when it went live ([[Set a new admin login]] in Details replaces it). Visitors see no link to that page; ask in the chat if the site should have one. A new price or dish can also be asked for in the chat. What the live database has: [[Details]], then [[Open the project in Supabase]]."""

CONNECTED = """\
- One request at a time per site, and one on the whole server. Others wait in line, also questions.
- Each account has {BUILDS_PER_DAY} builds a day, counted again from midnight UTC. New sites, changes, undoing and trying again each use one. Questions do not, up to {QUESTIONS_PER_DAY} a day; after that a question uses a build too. Without builds left a person can still ask, but not change the site. Team accounts have no limit.
- A Supabase connection belongs to the person and covers all their sites. Each site gets its own project in it.
- "Account connected" and "database live" are two steps. Before the second one only the preview saves data, in a trial database on FORGE's server; sites made before FORGE had that save nothing.
- When the database is live, a change of its tables or of what the site lists (a new price asked for in the chat) waits on the database card until the person puts it live. A change made by hand in the admin panel counts at once.
- A site that keeps its content in a database can be published only when that database is live and nothing waits.
- Going back to an older version changes the site's files only. The live database and the published copy stay as they are.
- The published copy is separate from the preview. Changes, going back and connecting a database reach it only by publishing again.
- Deleting a site in FORGE does not remove its published copy or its Supabase project.
- Supabase pauses free projects that nobody uses. They are started again in Supabase.
- Photos on the sites are free stock photos. FORGE cannot follow websites that need a login, block programs, or belong to banks, government, adult or gambling."""

# (what people ask for, the nearest thing that works, a word that a new button or route for it would carry)
IMPOSSIBLE = [
    ("an own domain, or choosing the public address", "download the zip and host it elsewhere", r"domain"),
    ("taking a published site offline", "ask the person who runs this FORGE", r"unpublish|offline"),
    ("editing the code or moving things by hand in FORGE", "ask for the change in the chat, or edit the downloaded zip", r"edit code|save file"),
    ("uploading photos, logos or files", "ask for free stock photos, or give the web address of a picture in the chat", r"upload|attach"),
    ("pictures made by AI", "free stock photos", r"generate (image|photo|picture)"),
    ("sending the code to GitHub, or bringing in an existing site", "download the zip", r"github|import"),
    ("a page in FORGE for orders, customers or form messages", "the site's own admin panel when it has one, or the project in Supabase", r"orders|customers"),
    ("card payments, live delivery tracking and emails sent by the built site", "a simple order or contact form that saves to the database", r"payment|tracking"),
    ("another database than Supabase", "download the zip and change it", r"mysql|firebase|mongo"),
    ("working on one site with other people, or sharing it inside FORGE", "send the preview address", r"invite (a|people|member)|share|comment"),
    ("copying a site", "start a new one with the same description", r"duplicate|copy site"),
    ("changing the account's name, email or password while signed in, or deleting the account", "for the password: sign out and use Forgot password?", r"profile|account settings|delete account"),
    ("signing in with Google or GitHub", "email and password", r"google"),
    ("a paid plan, billing or buying more builds", "wait until midnight UTC, when the count starts again", r"billing|upgrade|credits|pricing"),
    ("visitor numbers", "none", r"analytics|visitors"),
    ("a message when a build is finished", "leave the page and come back later", r"notif"),
    ("another language or a dark look for FORGE's own screens", "the built site can have any language and colours", r"language|dark mode"),
]

# Rules and promises. Only these sentences may be used for them; the owner of FORGE approves changes here.
APPROVED = """\
- Cost: FORGE takes no payment and has no plans. The cost shown in Details is what the AI models cost the people who run this FORGE. Supabase's free plan is enough.
- Data: sites, descriptions and conversations are kept on the server of this FORGE. What people write and their site's code are sent to AI services to do the work. FORGE is a study project: use made-up details, never real personal data. Keys and passwords pasted into the chat are removed before the AI sees them, as far as FORGE recognises them.
- Data that visitors enter on a site with a live database is in the Supabase project of the site's owner (or the team's project), not in FORGE.
- Ownership: the code can be downloaded and used elsewhere. For legal questions there is no answer here.
- Help from a person: ask the person who runs this FORGE. The file from [[Download full log]] helps them. There is no support address."""

_MARK = re.compile(r"\[\[(.+?)\]\]")


def _fill(words: str) -> str:
    from lib.auth import accounts
    for name, value in {"FULL_BUILD": FULL_BUILD, "CHANGE": CHANGE, "BUILDS_PER_DAY": settings.BUILDS_PER_DAY, "QUESTIONS_PER_DAY": settings.QUESTIONS_PER_DAY,
                        "RESET_MINUTES": links.LIFETIME["reset"].seconds // 60, "MAILS": links.PER_HOUR, "WRONG_PASSWORDS": accounts.WRONG_PASSWORDS}.items():
        words = words.replace("{%s}" % name, str(value))
    return words


def text(now: Now) -> str:
    """The guide for one person now: what they can see, and why they cannot see the rest."""
    screens = []
    for place, controls in SCREENS.items():
        lines = []
        for control in controls:
            why = control.hidden(now)
            if why is not None:
                lines.append(f"- [[{control.name.replace('{}', 'N')}]]: {control.does}" + (f" NOT ON THE SCREEN NOW: {why}." if why else ""))
        screens.append(f"{place}:\n" + "\n".join(lines))
    left = "no daily limit" if now.builds_left is None else f"{now.builds_left} builds left today"
    person = [f"A {'team' if now.team else 'normal (not a team)'} account with {left}. They are on the site page now."]
    if not now.built:
        person.append("Their site is not built yet: the three tabs, the zip and publishing appear when the first build has worked.")
    if not now.known:
        person.append("The state of the database could not be read, so do not say which button of the database card they see.")
    cannot = "\n".join(f"- {what}. Nearest: {near}." for what, near, _ in IMPOSSIBLE)
    return _fill(f"This person now:\n{' '.join(person)}\n\nScreens and buttons (the complete list):\n\n" + "\n\n".join(screens) +
                 f"\n\nHow things are done:\n{FLOWS}\n\nHow things depend on each other:\n{CONNECTED}\n\n"
                 f"What FORGE cannot do (it has no button for these):\n{cannot}\n\nCost, data and help:\n{APPROVED}")


def menu() -> str:
    """What FORGE itself does and cannot do, for sorting a message: the same for everyone."""
    lines = [f"- {c.name.replace('{}', 'N')}: {c.does}" for controls in SCREENS.values() for c in controls if c.hidden(Now()) is not None
             and not c.does.startswith(("in that question", "an example"))]            # "To-do app" is an example, not something FORGE does
    return _fill("The controls of FORGE:\n" + "\n".join(lines) + "\n\nFORGE cannot do these, so asking for one is forge with no control:\n" +
                 "\n".join(f"- {what}" for what, _, _ in IMPOSSIBLE))


# ---------------------------------------------------------------- the names in an answer
def _plain(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\d+|\{\}|\bN\b", "#", name)).strip(" .:\"'[]").casefold()


_NAMES = {_plain(c.name) for controls in SCREENS.values() for c in controls}


def invented(answer: str, site: str = "") -> list[str]:
    """The marked names that FORGE does not have. A name from the site's own code was marked by mistake and is real."""
    return [name for name in dict.fromkeys(_MARK.findall(answer)) if _plain(name) not in _NAMES and name not in site]


def _controls() -> dict[str, Control]:
    return {_plain(c.name): c for controls in SCREENS.values() for c in controls}


def real(names: list[str]) -> list[str]:
    """The names a model gave, as they are on the screen, without the ones FORGE does not have."""
    known = _controls()
    return list(dict.fromkeys(known[_plain(name)].name for name in names if _plain(name) in known))


def next_step(names: list[str], now: Now) -> str:
    """For a request that was built and also asked for something in FORGE: what the owner still does."""
    known = _controls()
    return " ".join(f'You also asked for "{name}", which you do yourself in the studio.' + (f" Right now {why}." if (why := known[_plain(name)].hidden(now)) else "")
                    for name in names)


# The buttons that can be shown under an answer: by the name in the answer, or by the part of the screen the name is in.
_BUTTONS = {"Connect Supabase": "connect_supabase", "Download zip": "download", "Open admin panel": "open_admin", "Preview": "open_preview", "Code": "open_code", "Details": "open_details",
            "PreviewPane.tsx": "open_preview", "DetailsPane.tsx": "open_details", "DatabaseCard.tsx": "open_details"}


def buttons(answer: str, now: Now, wanted: list[str] = ()) -> list[str]:
    """The real buttons for what the owner wants done and for the names in an answer, without the ones this person cannot use now. Each only opens
    something: what goes live, is published or is deleted stays behind its own question on the screen."""
    known, found = _controls(), []
    for name in [*wanted, *_MARK.findall(answer)]:
        control = known.get(_plain(name))
        if control and control.hidden(now) and control.file == "DatabaseCard.tsx":        # the next step on that card is another button
            control = known["details" if _connect(now) else "connect supabase"] if not _card(now) else None
        if control and control.hidden(now) == "" and (button := _BUTTONS.get(control.name) or _BUTTONS.get(control.file)):
            found.append(button)
    return list(dict.fromkeys(found))


def unmarked(answer: str) -> str:
    """The answer as the person reads it: [[Publish]] becomes "Publish"."""
    return re.sub(r'"?\[\[(.+?)\]\]"?', r'"\1"', answer)
