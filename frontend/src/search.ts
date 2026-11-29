export type SiteId = "arbeitnow" | "remotive";
export type Sites = Record<SiteId, string>;

export interface Preferences {
  period_days: 1 | 7 | 14 | null;
  remote_only: boolean;
  description_keywords: string[];
  site_ids: SiteId[];
}

interface Listing {
  title: string;
  company: string | null;
  url: string;
  site: SiteId;
}

export interface SearchResults {
  results: Listing[];
  incomplete_reason: string | null;
}

interface AuthStatus {
  signed_in: boolean;
  setup_required: boolean;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function request(path: string, method: string, payload?: object): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`http://${location.hostname}:8000/api/${path}`, {
      method, credentials: "include",
      headers: payload ? { "Content-Type": "application/json" } : undefined,
      body: payload ? JSON.stringify(payload) : undefined,
    });
  } catch {
    throw new Error("Could not reach the local API. Start the backend and retry.");
  }
  if (!response.ok) {
    const error = await response.json();
    throw new ApiError(response.status, typeof error.detail === "string" ? error.detail :
      `Request failed (HTTP ${response.status}). Check your input and retry.`);
  }
  return response;
}

export async function authStatus(): Promise<AuthStatus> {
  const body = await (await request("auth/status", "GET")).json();
  if (typeof body?.signed_in !== "boolean" || typeof body.setup_required !== "boolean")
    throw new Error("Unexpected account response. Check the local API version.");
  return body;
}

export async function authenticate(action: "setup" | "login", credentials: {
  username: string; password: string;
}): Promise<void> {
  await request(`auth/${action}`, "POST", credentials);
}

export async function logout(): Promise<void> { await request("auth/logout", "POST"); }

export async function loadProfile(): Promise<{ preferences: Preferences; sites: Sites }> {
  const [profile, catalog] = await Promise.all([request("preferences", "GET"), request("sites", "GET")]);
  const preferences = await profile.json();
  const sites = await catalog.json();
  if (!sites || typeof sites.arbeitnow !== "string" || typeof sites.remotive !== "string" ||
      !preferences || ![null, 1, 7, 14].includes(preferences.period_days) ||
      typeof preferences.remote_only !== "boolean" || !Array.isArray(preferences.description_keywords) ||
      !preferences.description_keywords.every((term: string) => typeof term === "string") ||
      !Array.isArray(preferences.site_ids) || !preferences.site_ids.length ||
      !preferences.site_ids.every((id: SiteId) => id === "arbeitnow" || id === "remotive")) {
    throw new Error("Unexpected search preferences. Check the local API version.");
  }
  return { preferences, sites };
}

export async function savePreferences(preferences: Preferences): Promise<void> {
  await request("preferences", "PUT", preferences);
}

export async function searchVacancies(site: SiteId, payload: Preferences & { keyword: string }): Promise<SearchResults> {
  const body = await (await request(`search?site=${site}`, "POST", payload)).json();
  const destinations = {
    arbeitnow: /^https:\/\/www\.arbeitnow\.(com|co\.uk|fr|nl|ch)\/jobs\/companies\/[\p{L}\p{N}_-]+\/[\p{L}\p{N}_-]+$/u,
    remotive: /^https:\/\/remotive\.com\/remote-jobs\/[\p{L}\p{N}_-]+\/[\p{L}\p{N}_-]+-\d+$/u,
  };
  if (!body || !Array.isArray(body.results) || body.results.length > 20 ||
      !(body.incomplete_reason === null || typeof body.incomplete_reason === "string") ||
      !body.results.every((row: Partial<Listing> | null) => row &&
        typeof row.title === "string" && typeof row.url === "string" &&
        row.site === site && destinations[site].test(row.url) &&
        (row.company === null || typeof row.company === "string"))) {
    throw new Error("Unexpected search response. Check the local API version and retry.");
  }
  return body;
}
