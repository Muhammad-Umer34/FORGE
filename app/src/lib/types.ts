export type RunStatus = "queued" | "running" | "waiting" | "done" | "failed" | "answered" | "cancelled";

export type BuildMode = "full" | "quick";

export type Question = { text: string; options: string[] };

export type Plan = {
  pages: { title: string; route: string; purpose: string; sections: string[]; added?: boolean; reason?: string }[];
  look: {
    tone: string;
    primary: string;
    secondary: string;
    accent: string;
    background: string;
    foreground: string;
    heading_font: string;
    body_font: string;
  };
  tests: string[];
  /** Only for sites that keep data in a database: the access rules in plain words. */
  data?: string[];
  /** Only when the site follows another website. */
  reference?: { address: string; took: string[]; yours: string[]; features: string[]; unseen: string[] };
};

export type RunResult = {
  tests_passed: number | null;
  tests_total: number | null;
  look_score: number | null;
  qa_rounds: number;
  accessibility_serious: number;
};

export type Run = {
  id: string;
  project_id: string;
  message: string;
  status: RunStatus;
  waiting: "" | "questions" | "plan";
  mode: "full" | "single-agent";
  kind: "" | "new_site" | "edit" | "question" | "restore";
  /** The version of the site this request left, "" when it left none. Two requests with the same one left the same site. */
  version: string;
  queue_position: number;
  questions: Question[];
  plan: Plan | null;
  plan_changes_left: number;
  summary: string;
  failure: string;
  result: RunResult | null;
  /** What an answer named and the owner can use: shown as buttons under the newest answer. */
  buttons: ("connect_supabase" | "open_details" | "open_preview" | "open_code" | "open_admin" | "download")[];
  requests: number;
  tokens: number;
  cost_usd: number;
  seconds: number;
  created_at: string;
  finished_at: string;
};

/** The three views of a finished site. */
export type Tab = "preview" | "code" | "details";

export type Stage = "understand" | "plan" | "build" | "test" | "review";

export type Activity = {
  seq: number;
  role: string;
  stage: "" | Stage;
  kind: string;
  ok: boolean | null;
  text: string;
  elapsed_s: number;
};

export type Project = {
  id: string;
  name: string;
  built: boolean;
  published_url: string;
  preview_url: string;
  created_at: string;
  updated_at: string;
  last_status: RunStatus | "";
  /** Only on the site's own page. "first": the site saves data and has no database yet. "again": the connection to Supabase ended. */
  connect?: "" | "first" | "again";
  /** Only on the site's own page: its preview has an admin panel that opens without a password. */
  admin?: boolean;
};

export type User = {
  id: string;
  email: string;
  name: string;
  is_team: boolean;
  can_publish: boolean;
  /** The server offers "Quick build" (QUICK_BUILD in lib/settings.py). */
  quick_build: boolean;
  /** A new site may follow another website (LINKS in lib/settings.py). */
  links: boolean;
  builds_left_today: number | null;
  builds_per_day: number;
};

export type Health = {
  ok: boolean;
  invite_needed: boolean;
  model_problem: string;
  template_problem: string;
  first_account: boolean;
  /** The studio can send email: new accounts confirm their address, and passwords can be reset. */
  email_ready: boolean;
};

/** The Database card of a site that saves data. */
export type SiteDatabase = {
  has_database: boolean;
  /** Who can see and change the data, one plain sentence per kind of data. */
  rules: string[];
  /** A team member may approve the waiting changes now. */
  can_push: boolean;
  applied: string[];
  pending: string[];
  /** Why the database cannot go live right now, in plain words. Empty when nothing is in the way. */
  problem: string;
  /** The site's pages talk to the live database. */
  connected: boolean;
  /** The preview saves in a trial database on this server, because the site is not live yet. */
  trial: boolean;
  /** The site is from before its content was kept in the database, and can be changed to that. */
  can_move: boolean;
  /** The owner's login for the live admin page. Empty: the site has no such page. */
  login: "" | "needed" | "set";
  /** Only right after going live: why the login could not be made. */
  login_problem?: string;
  /** The exact SQL that waits for approval. Only for an owner who connected their own Supabase. `rows`: how many go in each table. */
  sql: { name: string; sql: string; rows?: Record<string, number> }[];
  /** Sent back with the approval, so only the SQL shown here can go live. */
  approval: string;
  supabase: {
    /** This server lets people connect their own Supabase account. */
    available: boolean;
    linked: boolean;
    /** The site's own project in Supabase. Empty until it exists. */
    dashboard: string;
  };
};

export type AdminLogin = { email: string; password: string };

export type CostRow = {
  role: string;
  requests: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
};

export type NewRun = { message: string; mode: BuildMode; questions: boolean; /** Go on from the last build, which did not work. */ retry?: boolean };
