import { ArrowUpRight, Building2, CalendarDays, ChevronDown, LoaderCircle, RotateCcw, Search, SlidersHorizontal } from "lucide-react";
import { useState, type FormEvent } from "react";
import MyJobSites from "./MyJobSites";
import { ApiError, loadSites, logout, savePreferences, searchVacancies, type Preferences, type SavedSite, type SiteId, type SearchResults } from "./search";

type SiteProgress = { site: SiteId } & (
  { state: "pending" } | { state: "ready"; matches: SearchResults } | { state: "failed"; message: string }
);

export default function SearchForm({ preferences, sites: initialSites, signedOut }: {
  preferences: Preferences; sites: SavedSite[]; signedOut: () => void;
}) {
  const [keyword, setKeyword] = useState("vue");
  const [period, setPeriod] = useState(preferences.period_days);
  const [remoteOnly, setRemoteOnly] = useState(preferences.remote_only);
  const [descriptionKeywords, setDescriptionKeywords] = useState(preferences.description_keywords.join(", "));
  const [loading, setLoading] = useState(false);
  const [progress, setProgress] = useState<SiteProgress[]>([]);
  const [error, setError] = useState("");

  const [sites, setSites] = useState(initialSites);
  const selectedEntries = new Map<SiteId, SavedSite[]>();
  for (const site of sites) {
    if (site.enabled && site.status === "Ready to search" && site.site_id) {
      const entries = selectedEntries.get(site.site_id) ?? [];
      entries.push(site);
      selectedEntries.set(site.site_id, entries);
    }
  }
  const selected = [...selectedEntries.keys()];
  const names = new Map(sites.map(site => [site.site_id, site.name]));

  function report(cause: unknown) {
    if (cause instanceof ApiError && cause.status === 401) signedOut();
    else setError(cause instanceof Error ? cause.message : "Request failed. Please retry.");
  }

  async function clear() {
    setLoading(true);
    setError("");
    try {
      await savePreferences({ period_days: null, remote_only: false, description_keywords: [] });
      setPeriod(null);
      setRemoteOnly(false);
      setDescriptionKeywords("");
      setProgress([]);
    } catch (cause) { report(cause); }
    finally { setLoading(false); }
  }

  async function signOut() {
    setLoading(true);
    try { await logout(); signedOut(); }
    catch (cause) { report(cause); }
    finally { setLoading(false); }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!keyword.trim() || !selected.length || loading) return;
    setLoading(true);
    setProgress(selected.map(site => ({ site, state: "pending" })));
    setError("");
    const applied = {
      period_days: period,
      remote_only: remoteOnly,
      description_keywords: descriptionKeywords.split(",").map(term => term.trim()).filter(Boolean),
    };
    const payload = { ...applied, keyword: keyword.trim() };
    function update(result: SiteProgress) {
      setProgress(current => [
        ...current.filter(item => item.state !== "pending"), result,
        ...current.filter(item => item.state === "pending" && item.site !== result.site),
      ]);
    }
    try {
      await savePreferences(applied);
      const completed = await Promise.all([...selectedEntries].map(async ([site, entries]) => {
        try {
          const matches = await searchVacancies(site, entries, payload);
          update({ site, state: "ready", matches });
          return true;
        } catch (cause) {
          if (cause instanceof ApiError && cause.status === 401) signedOut();
          else update({ site, state: "failed", message: cause instanceof Error ? cause.message : "Search failed. Please retry." });
          return false;
        }
      }));
      if (completed.includes(false)) {
        try { setSites(await loadSites()); }
        catch (cause) { report(cause); }
      }
    } catch (cause) {
      setProgress([]);
      report(cause);
    } finally {
      setLoading(false);
    }
  }

  return (
    <>
      <div className="search-panel">
        <MyJobSites sites={sites} keyword={keyword} busy={loading} setBusy={setLoading} report={report}
          onChange={updated => { setSites(updated); setProgress([]); setError(""); }} />
        <form onSubmit={submit}>
          <label className="field-label" htmlFor="keyword">Title keyword</label>
          <div className="search-line">
            <div className="keyword-box">
              <Search size={20} aria-hidden="true" />
              <input id="keyword" required value={keyword} onChange={e => setKeyword(e.target.value)} />
            </div>
            <button id="search" disabled={loading || !keyword.trim() || !selected.length}>
              {loading && progress.some(item => item.state === "pending") && <LoaderCircle size={18} className="animate-spin" />} Search
            </button>
          </div>

          <fieldset disabled={loading} className="filters">
            <legend><SlidersHorizontal size={16} aria-hidden="true" /> Optional filters</legend>
            <div className="filter-grid">
              <div>
                <label className="field-label" htmlFor="period">Posted</label>
                <div className="period-box">
                  <CalendarDays size={17} aria-hidden="true" />
                  <select id="period" value={period ?? ""} onChange={e => {
                    const days = Number(e.target.value);
                    setPeriod(days === 1 || days === 7 || days === 14 ? days : null);
                  }}>
                    <option value="">Any time</option>
                    <option value="1">Last 24 hours</option>
                    <option value="7">Last 7 days</option>
                    <option value="14">Last 14 days</option>
                  </select>
                  <ChevronDown size={16} aria-hidden="true" />
                </div>
              </div>
              <div>
                <label className="field-label" htmlFor="description-keywords">Description keywords</label>
                <input id="description-keywords" value={descriptionKeywords} aria-describedby="keywords-help"
                  onChange={e => setDescriptionKeywords(e.target.value)} placeholder="TypeScript, English" />
                <p id="keywords-help">Separate terms with commas. Every term must appear in the description.</p>
              </div>
            </div>
            <div className="filter-actions">
              <label className="remote-control" htmlFor="remote-only">
                <input type="checkbox" id="remote-only" checked={remoteOnly}
                  onChange={e => setRemoteOnly(e.target.checked)} />
                <span className="switch-track" aria-hidden="true" /> Remote only
              </label>
              <button type="button" id="clear-filters"
                onClick={clear}>
                <RotateCcw size={14} aria-hidden="true" /> Clear filters
              </button>
            </div>
          </fieldset>
          <button id="logout" type="button" disabled={loading} onClick={signOut}>Sign out</button>
        </form>
      </div>

      {error && <p role="alert" className="notice error">{error}</p>}
      <div id="results">
        {progress.map(item => <section key={item.site} id={`results-${item.site}`} aria-labelledby={`heading-${item.site}`}>
          <h2 id={`heading-${item.site}`}>{names.get(item.site) ?? item.site}</h2>
          <div role="status">
            {item.state === "pending" && <p>Searching…</p>}
            {item.state === "failed" && <p className="notice error">{item.message}</p>}
            {item.state === "ready" && <>
              {item.matches.results.length > 0 && <p>{item.matches.results.length} {item.matches.results.length === 1 ? "match" : "matches"}</p>}
              {item.matches.incomplete_reason && <p className="notice">Partial search. {item.matches.incomplete_reason}</p>}
              {!item.matches.results.length && !item.matches.incomplete_reason && <p>No matching vacancies on {names.get(item.site) ?? item.site}.</p>}
            </>}
          </div>
          {item.state === "ready" && <ol>
            {item.matches.results.map(row => <li key={row.url}>
              <a href={row.url} target="_blank" rel="noreferrer">
                <span>{row.title}</span><ArrowUpRight className="listing-arrow" size={20} aria-hidden="true" />
              </a>
              {row.company && <p><Building2 size={14} aria-hidden="true" />{row.company}</p>}
            </li>)}
          </ol>}
        </section>)}
      </div>
    </>
  );
}
