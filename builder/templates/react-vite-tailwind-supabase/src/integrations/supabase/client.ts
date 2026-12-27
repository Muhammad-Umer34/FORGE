import { createClient } from "@supabase/supabase-js";

import type { Database } from "./database.types";

const url = import.meta.env.VITE_SUPABASE_URL;
const publishableKey = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY;

// False until the site is connected to a Supabase project: the pages must still open, and say so.
export const isSupabaseConfigured = Boolean(url && publishableKey);

// Only the project URL and the publishable key belong in browser code. Row Level Security protects the data.
export const supabase = isSupabaseConfigured ? createClient<Database>(url, publishableKey) : null;
