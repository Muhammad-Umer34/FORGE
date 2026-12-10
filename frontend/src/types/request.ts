// D:\FYP\FORGE-1\frontend\src\types\request.ts
// Website-request API types. They mirror backend/models/requests.py and the
// payloads built in agents/clarification (question and confirmation screens).

export type RequestStatus =
  | "needs_clarification"
  | "awaiting_confirmation"
  | "complete"
  | "out_of_scope"
  | "failed"
  | "cancelled"
  | "reply"
  | "processing" // a step is running right now
  | "paused" // stopped mid-way (crash or model outage); can be continued
  | "awaiting_plan_approval" // the plan summary is waiting for the user (agents/planning)
  | "planned" // the plan is approved and frozen; building comes next
  | "planning" // the plan is being made in the background; progress comes through .../events (D-400)
  | "built"; // the site is finished (or its build failed): data.build says which (D-400)

// One progress shape for every stage (D-400, shared contract 6.3), sent through GET .../events.
export interface ProgressEvent {
  type: "progress";
  stage: "clarify" | "plan" | "build" | "update";
  step: string; // machine id, e.g. "design_site"
  label: string; // plain words for the owner
  done: number;
  total: number;
}

export interface QuestionOption {
  option_id: string;
  label: string;
  recommended: boolean;
}

export interface QuestionData {
  type: "question";
  question_id: string;
  number: number;
  max_questions: number;
  reask: boolean; // the last answer did not answer this question
  kind: "A" | "B" | "C" | "D" | "E" | "F" | "G" | "R" | "M"; // M: a wish to talk about, in the model's words (D-307)
  slot: string;
  text: string;
  options: QuestionOption[];
  multi_select: boolean;
  max_selections: number | null;
  allow_you_decide: boolean;
  allow_other_text: boolean;
  context?: { asked: string }; // kind M re-ask: FORGE's last question (D-308); the reply is not echoed (D-309)
  note?: string; // kind M re-ask: why the last answer was not enough (D-308)
}

// The last three come from a talk about a wish (D-308).
export type HeardStatus =
  | "Included"
  | "Your choice"
  | "Not possible"
  | "Left out"
  | "Added as you asked"
  | "Built specially for you";

export type FeatureSource =
  | "user_stated"
  | "user_confirmed"
  | "user_delegated"
  | "proposed_accepted"
  | "baseline_default";

/** A generated theme preview: real computed colours (agents/theming.py), fonts and corner radius. */
export interface ThemeCard {
  id: string;
  kind: "match" | "alternative" | "brand" | "contrast" | "logo" | "screenshot" | "reference" | "combined";
  label: string;
  reason: string;
  fonts: { heading: string; body: string };
  radius: string;
  default_mode: "light" | "dark"; // the user asked for a dark site
  notes: string[]; // e.g. a paid font replaced by the closest free one
  /** Only on the theme built from the user's own logo, screenshot or website (agents/theming.py _extracted). */
  extracted: {
    title: string;
    colours: { label: string; hex: string }[];
    colour_note: string | null;
    fonts: { heading: string; body: string };
    font_exact: boolean;
    font_reason: string;
    corners: string;
    mode: string;
  } | null;
  swatch: Record<"light" | "dark", Record<"background" | "card" | "foreground" | "muted" | "primary" | "primary-foreground" | "accent", string>>;
}

export interface ConfirmationData {
  type: "confirmation";
  summary: string;
  pages: string[];
  features: { id: string; name: string; source: FeatureSource; can_untick: boolean }[];
  extras: { id: string; name: string; reason: string }[];
  themes: ThemeCard[];
  theme_selected: string;
  covered_notice?: { asked: string; how: string }[];
  heard?: { asked: string; status: HeardStatus; detail: string; fixed_by_change?: boolean }[];
  limits_notice: { asked: string; reason: string; alternative: string }[];
  assumptions: string[];
  please_check: string[];
  business_type?: string | null;
  theme_preview?: { headline: string; button: string };   // words on the theme cards, from the brief (D-304)
  business_details_note: string;
  edits_left: number;
  actions: ("confirm" | "edit" | "cancel" | "theme_source")[];
  theme_notice: string | null; // a logo, screenshot or website that could not be used
  theme_sources_left: Record<ThemeSourceKind, number>;
}

export interface BriefFeature {
  id: string;
  name: string;
  priority: "must" | "should" | "could";
  source: FeatureSource;
  tier: "catalogued" | "custom" | "unsupported";
}

export interface AcceptanceTest {
  test_id: string;
  requirement_ref: string;
  kind: "happy_path" | "negative" | "visual";
  ears: string;
  description: string;
  expected_result: string;
}

export interface Requirement {
  version: number;
  baseline: string | null;
  business_type: string | null;
  goal: string;
  features: BriefFeature[];
  pages: { name: string; sections: string[] }[];
  theme: { theme_id: string; label: string; fonts: { heading: string; body: string }; radius: string } | null;
  unsupported: { asked: string; reason: string; alternative_text: string }[];
  assumptions: { text: string; reason: string }[];
  clarified_text: string;
  frozen_at: string | null;
}

export interface CompleteData {
  requirement: Requirement;
  test_cases: AcceptanceTest[];
}

export interface OutOfScopeData {
  reason: string;
  alternatives: string[];
}

export interface FailedData {
  category: "understanding" | "missing_info" | "system";
  can_retry_plan?: boolean;       // planning failed after the owner confirmed: plan again, keeping the chat (D-327)
  message: string;
  missing: string[];
}

/** A message that was not a website request (greeting, question about FORGE, off-topic, unclear). */
export interface ReplyData {
  kind: "greeting" | "about_forge" | "off_topic" | "unclear" | "prohibited" | "two_businesses" | "account_action";
  message: string;
}

/** The plan summary the user approves (agents/planning/nodes.py plan_view). */
export interface PlanData {
  build?: {
    status: "done" | "failed";
    reason: string;
    // each part made for this site: built, or not finished with a plain reason (D-309)
    parts?: { name: string; kind: "custom" | "adapted"; built: boolean; reason: string }[];
  }; // how the build ended, once it has (D-298)
  type: "plan_approval";
  pages: { title: string; route: string; in_menu: boolean; sections: string[] }[];
  site_wide: string[];
  hero_headline: string;
  hero_alternatives: string[];
  custom_parts: { name: string; purpose: string }[];
  adjusted_parts?: { name: string; change: string }[];
  stored: { title: string; columns: string[]; statuses: string[] }[];
  details_needed: string[];
  not_built: { asked: string; reason: string; alternative: string }[];
  assumptions: string[];
  changes_left: number;
  notice: string | null; // e.g. a change that could not be made
  /** The change that was undone, put back in the change box to edit (D-263). */
  refused_change?: string | null;
  /** "What your site will keep" (D-244), written by code in the owner's words. */
  data?: DataTable[];
  data_edits_left?: number;
  can_undo_data_edit?: boolean;
  data_types?: string[];
}

export interface DataField {
  name: string;
  label: string;
  kind: string;
  type?: string;                    // the field type code uses (number, money, reference, ...)
  reference?: string | null;        // a link's list name
  who?: string;                     // "visitors fill it in", "you fill it in", "worked out" (visitor lists only)
  options: string[];
  required: boolean;
  personal: boolean;
  removable: boolean;
  can_toggle_required: boolean;
  why_fixed: string;
}

export interface DataRule {
  rule_id: string;
  label: string;
  enabled: boolean;
  locked: boolean;
  can_toggle: boolean;
  number: { value: number; unit: string; min: number; max: number } | null;
}

export interface DataTable {
  name: string;
  label: string;
  role: "submission" | "catalogue" | "setting";
  fields: DataField[];
  rules: DataRule[];
  can_add_field: boolean;
  can_add_rule?: boolean;
}

/** One owner edit on what the site keeps (agents/planning/data_edits.py DataEdit). */
export interface DataEdit {
  op: "add_field" | "remove_field" | "set_required" | "toggle_rule" | "set_number" | "add_rule" | "undo";
  entity?: string;
  field?: string;
  label?: string;
  type?: string;
  options?: string[];
  required?: boolean;
  rule_id?: string;
  enabled?: boolean;
  value?: number;
  kind?: "unique_together" | "computed" | "narrows";   // add_rule
  params?: Record<string, unknown>;                     // add_rule: the rule's settings
}

export interface PlanDecision {
  decision: "approve" | "change" | "cancel" | "data_edit";
  change_text?: string;
  edit?: DataEdit;
}

/** One message of the clarification chat (D-316). `who`: the owner's words or FORGE's. */
export interface ChatMessage {
  who: "owner" | "forge";
  text: string;
  quick_replies?: string[];
}

/** The chat while FORGE waits for the owner (forge-chatbot plan 5.9). Used instead of QuestionData when the chat is on. */
export interface ChatData {
  type: "chat";
  messages: ChatMessage[];
  quick_replies: string[];          // tap-to-send answers to FORGE's last message; may be empty
  owner_messages_left: number;
  max_messages: number;
}

export type RequestEnvelope =
  | { request_id: string; status: "needs_clarification"; data: QuestionData | ChatData }
  | { request_id: string; status: "awaiting_confirmation"; data: ConfirmationData }
  | { request_id: string; status: "complete"; data: CompleteData }
  | { request_id: string; status: "out_of_scope"; data: OutOfScopeData }
  | { request_id: string; status: "failed"; data: FailedData }
  | { request_id: string; status: "cancelled"; data: Record<string, never> }
  | { request_id: string; status: "reply"; data: ReplyData }
  | { request_id: string; status: "awaiting_plan_approval" | "planned" | "built"; data: PlanData }
  | { request_id: string; status: "paused" | "processing" | "planning"; data: { message: string } };

export interface UserAnswer {
  question_id: string;
  kind: "option" | "you_decide" | "other";
  option_ids?: string[];
  text?: string;
}

export type ThemeSourceKind = "logo" | "screenshot" | "website";

/** The user's own material for the theme (theme Phase 2). Images never go here, only the chosen colours. */
export interface ThemeSource {
  kind: ThemeSourceKind;
  colour?: string | null;
  background?: string | null;
  is_dark?: boolean | null;
  url?: string | null;
}

/** Colours read from an uploaded logo or screenshot by our backend (no model call). */
export interface ImageColours {
  kind: "logo" | "screenshot";
  colours: string[];
  monochrome?: boolean;
  background?: string;
  primary?: string | null;
  is_dark?: boolean;
  /** The logo was kept as the site's logo (D-270). */
  kept_as_logo?: boolean;
}

export interface ConfirmationDecision {
  decision: "confirm" | "edit" | "cancel" | "theme_source";
  theme_source?: ThemeSource;
  ticked_extra_ids?: string[];
  unticked_default_ids?: string[];
  theme_id?: string;
  edit_text?: string;
}
