export type RunStatus = "queued" | "running" | "waiting" | "done" | "failed" | "answered" | "cancelled";

export type BuildMode = "full" | "quick";

export type Question = { text: string; options: string[] };

export type Plan = {
  pages: { title: string; route: string; purpose: string; sections: string[] }[];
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
  kind: "" | "new_site" | "edit" | "question";
  queue_position: number;
  questions: Question[];
  plan: Plan | null;
  plan_changes_left: number;
  summary: string;
  failure: string;
  result: RunResult | null;
  requests: number;
  tokens: number;
  cost_usd: number;
  seconds: number;
  created_at: string;
  finished_at: string;
};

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
};

export type User = {
  id: string;
  email: string;
  name: string;
  is_team: boolean;
  can_publish: boolean;
  builds_left_today: number | null;
  builds_per_day: number;
};

export type Health = {
  ok: boolean;
  invite_needed: boolean;
  model_problem: string;
  template_problem: string;
  first_account: boolean;
};

export type CostRow = {
  role: string;
  requests: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
};

export type NewRun = { message: string; mode: BuildMode; questions: boolean };
