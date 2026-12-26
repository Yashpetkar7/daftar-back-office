// Thin typed client for the Daftar API. Every call names the demo user in X-User-Id (demo auth, not real sign-in).
// Empty string means "same address as the web page" (the one-container demo image sends /api/* to the API inside it).
export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type I18n = { en?: string; ar?: string };
export type Pack = {
  id: string; version: string; name: I18n; description: I18n; accent: string; banner: I18n;
  labels: Record<string, I18n>; samples: string[]; demo_note: I18n; menu: { id: string; label: I18n; icon: string }[];
  onboarding: { id: string; ask: I18n; type: "choice" | "int" | "bool" | "text" | "multi"; options?: unknown[]; default?: unknown; help?: I18n }[];
  documents: Record<string, { name: I18n }>;
  checks: { id: string; label: I18n; severity: string }[];
  tickets: { id: string; label: I18n }[];
  actions: { id: string; label: I18n; approval: string }[];
  kpis: { id: string; label: I18n; format: string }[];
  roles: string[]; approval_levels: Record<string, string[]>;
  evidence: { alias: string; name: I18n; fields: { name: string; label: I18n }[] }[];
  set_documents: { alias: string; name: I18n }[];
};
export type User = { id: string; name: string; role: string };
export type Workspace = { id: string; name: string; pack_id: string; pack_version: string; settings: Record<string, unknown>; as_of: string; users: User[]; pack: Pack };

export class ApiError extends Error { status: number; constructor(status: number, msg: string) { super(msg); this.status = status; } }

export async function api<T = any>(path: string, opts: { method?: string; body?: unknown; user?: string; form?: FormData } = {}): Promise<T> {
  const headers: Record<string, string> = {};
  if (opts.user) headers["X-User-Id"] = opts.user;
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(opts.body); }
  let res: Response;
  try {
    res = await fetch(`${API}${path}`, { method: opts.method || (body ? "POST" : "GET"), headers, body, cache: "no-store" });
  } catch {
    throw new ApiError(0, `Cannot reach the Daftar API at ${API}. Start it with "make api".`);
  }
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) throw new ApiError(res.status, (data && (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail))) || res.statusText);
  return data as T;
}
