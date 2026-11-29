export interface Listing {
  title: string;
  company: string | null;
  url: string;
}

export interface SearchResults {
  results: Listing[];
  incomplete_reason: string | null;
}

export interface SearchRequest {
  keyword: string;
  period_days: 1 | 7 | 14 | null;
  remote_only: boolean;
  description_keywords: string[];
}

export async function searchVacancies(request: SearchRequest): Promise<SearchResults> {
  let response: Response;
  try {
    response = await fetch("http://127.0.0.1:8000/api/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
    });
  } catch {
    throw new Error("Could not reach the local API. Start the backend and retry.");
  }
  if (!response.ok) {
    if (response.status === 502) {
      const error = await response.json();
      if (typeof error.detail === "string") throw new Error(error.detail);
    }
    throw new Error(`Search failed (HTTP ${response.status}). Retry the search.`);
  }
  const body = await response.json();
  if (!body || !Array.isArray(body.results) ||
      !(body.incomplete_reason === null || typeof body.incomplete_reason === "string") ||
      !body.results.every((row: Partial<Listing> | null) => row &&
        typeof row.title === "string" && typeof row.url === "string" &&
        /^https:\/\/www\.arbeitnow\.(com|co\.uk|fr|nl|ch)\/jobs\/companies\//.test(row.url) &&
        (row.company === null || typeof row.company === "string"))) {
    throw new Error("Unexpected search response. Check the local API version and retry.");
  }
  return body;
}
