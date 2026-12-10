export type SiteId = string;
interface ListingLinks {
  hosts: string[];
  path: string;
}

const segmentRules: Record<string, RegExp> = {
  "{slug}": /^[\p{L}\p{N}_-]+$/u,
  "{slug-id}": /^[\p{L}\p{N}_-]+-[0-9]+$/u,
  "{id}": /^[0-9]+$/,
  "{id-slug}": /^[0-9]+-[\p{L}\p{N}_-]+$/u,
};

function validLinks(rules: ListingLinks | null | undefined): rules is ListingLinks {
  return !!rules && Array.isArray(rules.hosts) && rules.hosts.length > 0 &&
    rules.hosts.every(host => typeof host === "string" && /^[a-z0-9-]+(?:\.[a-z0-9-]+)+$/.test(host)) &&
    typeof rules.path === "string" && rules.path.startsWith("/") &&
    rules.path.slice(1).split("/").every(part => Object.prototype.hasOwnProperty.call(segmentRules, part) || /^[a-z0-9_-]+$/i.test(part));
}

function allowsListing(url: string, rules: ListingLinks): boolean {
  const match = /^https:\/\/([a-z0-9.-]+)\/(.+)$/u.exec(url);
  if (!match || match[0] !== url || !rules.hosts.includes(match[1])) return false;
  const parts = match[2].split("/");
  const template = rules.path.slice(1).split("/");
  return parts.length === template.length && template.every((part, i) =>
    Object.prototype.hasOwnProperty.call(segmentRules, part) ? segmentRules[part].test(parts[i]) : part === parts[i]);
}
const statuses = ["Ready to search", "Setup required", "Search manually", "Integration needed", "Search access needs review", "Search method unverified", "Method discovered"] as const;
export interface SavedSite {
  entry_id: string;
  url: string;
  hostname: string;
  checked_at: number | null;
  enabled: boolean;
  site_id: SiteId | null;
  name: string;
  method: string;
  status: typeof statuses[number];
  reason: string;
  action: string;
  manual_url: string | null;
  listing_links: ListingLinks | null;
}

export interface Preferences {
  period_days: 1 | 7 | 14 | null;
  remote_only: boolean;
  description_keywords: string[];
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

async function readSites(response: Response): Promise<SavedSite[]> {
  const sites = await response.json();
  if (!Array.isArray(sites) || !sites.every((row: Partial<SavedSite> | null) => row &&
      typeof row.entry_id === "string" && typeof row.url === "string" && row.url.startsWith(`https://${row.hostname}/`) &&
      (row.checked_at === null || Number.isSafeInteger(row.checked_at)) && typeof row.hostname === "string" && typeof row.enabled === "boolean" &&
      (row.site_id === null || (typeof row.site_id === "string" && /^[a-z][a-z0-9_-]{0,63}$/.test(row.site_id))) &&
      (row.status === "Ready to search" ? row.site_id !== null && validLinks(row.listing_links) : row.listing_links === null) &&
      typeof row.name === "string" && typeof row.method === "string" && row.status && statuses.includes(row.status) &&
      typeof row.reason === "string" && typeof row.action === "string" &&
      (row.manual_url === null || (typeof row.manual_url === "string" && row.manual_url.startsWith(`https://${row.hostname}/`))))) {
    throw new Error("Unexpected saved sites. Check the local API version.");
  }
  return sites;
}

export async function loadSites(): Promise<SavedSite[]> {
  return readSites(await request("my-sites", "GET"));
}

export async function addSite(entry: string): Promise<SavedSite[]> {
  return readSites(await request("my-sites", "POST", { entry }));
}

export async function enableSite(site: SavedSite): Promise<SavedSite[]> {
  return readSites(await request(`my-sites/${encodeURIComponent(site.entry_id)}`, "PATCH", { enabled: !site.enabled }));
}

export async function removeSite(site: SavedSite): Promise<SavedSite[]> {
  return readSites(await request(`my-sites/${encodeURIComponent(site.entry_id)}`, "DELETE"));
}

export async function loadProfile(): Promise<{ preferences: Preferences; sites: SavedSite[] }> {
  const [profile, sites] = await Promise.all([request("preferences", "GET"), loadSites()]);
  const preferences = await profile.json();
  if (!preferences || ![null, 1, 7, 14].includes(preferences.period_days) ||
      typeof preferences.remote_only !== "boolean" || !Array.isArray(preferences.description_keywords) ||
      !preferences.description_keywords.every((term: string) => typeof term === "string")) {
    throw new Error("Unexpected search preferences. Check the local API version.");
  }
  return { preferences, sites };
}

export async function savePreferences(preferences: Preferences): Promise<void> {
  await request("preferences", "PUT", preferences);
}

export async function searchVacancies(site: SiteId, entries: SavedSite[], payload: Preferences & { keyword: string }): Promise<SearchResults> {
  const query = new URLSearchParams({ site });
  const rules = entries[0]?.listing_links;
  if (!rules) throw new Error("Missing listing link rules. Reload My job sites.");
  for (const entry of entries) query.append("entry_id", entry.entry_id);
  const body = await (await request(`search?${query}`, "POST", payload)).json();
  if (!body || !Array.isArray(body.results) || body.results.length > 20 ||
      !(body.incomplete_reason === null || typeof body.incomplete_reason === "string") ||
      !body.results.every((row: Partial<Listing> | null) => row &&
        typeof row.title === "string" && typeof row.url === "string" &&
        row.site === site && allowsListing(row.url, rules) &&
        (row.company === null || typeof row.company === "string"))) {
    throw new Error("Unexpected search response. Check the local API version and retry.");
  }
  return body;
}
