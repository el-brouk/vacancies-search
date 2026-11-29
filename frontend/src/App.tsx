import { ArrowUpRight, Building2, CalendarDays, ChevronDown, LoaderCircle, RotateCcw, Search, SlidersHorizontal } from "lucide-react";
import { useState, type FormEvent } from "react";
import { searchVacancies, type SearchRequest, type SearchResults } from "./search";
import "./style.css";

export default function App() {
  const [keyword, setKeyword] = useState("vue");
  const [period, setPeriod] = useState<SearchRequest["period_days"]>(null);
  const [remoteOnly, setRemoteOnly] = useState(false);
  const [descriptionKeywords, setDescriptionKeywords] = useState("");
  const [loading, setLoading] = useState(false);
  const [matches, setMatches] = useState<SearchResults | null>(null);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!keyword.trim() || loading) return;
    setLoading(true);
    setMatches(null);
    setError("");
    try {
      setMatches(await searchVacancies({
        keyword: keyword.trim(),
        period_days: period,
        remote_only: remoteOnly,
        description_keywords: descriptionKeywords.split(",").map(term => term.trim()).filter(Boolean),
      }));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Search failed. Please retry.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="workspace">
      <header className="masthead">
        <div className="orbit-art" aria-hidden="true"><i /><i /><i /><i /></div>
        <h1>Vacancy <em>search</em></h1>
        <a className="source" href="https://www.arbeitnow.com/">Jobs from Arbeitnow <ArrowUpRight size={15} /></a>
      </header>

      <form onSubmit={submit} className="search-panel">
        <label className="field-label" htmlFor="keyword">Title keyword</label>
        <div className="search-line">
          <div className="keyword-box">
            <Search size={20} aria-hidden="true" />
            <input id="keyword" required value={keyword} onChange={e => setKeyword(e.target.value)} />
          </div>
          <button id="search" disabled={loading || !keyword.trim()}>
            {loading && <LoaderCircle size={18} className="animate-spin" />} Search
          </button>
        </div>

        <fieldset className="filters">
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
              onClick={() => { setPeriod(null); setRemoteOnly(false); setDescriptionKeywords(""); }}>
              <RotateCcw size={14} aria-hidden="true" /> Clear filters
            </button>
          </div>
        </fieldset>
      </form>

      <div role="status" id="status">
        {loading && <p>Searching Arbeitnow…</p>}
        {matches && <h2>{matches.results.length} {matches.results.length === 1 ? "match" : "matches"}</h2>}
        {matches?.incomplete_reason && <p className="notice">Partial search. {matches.incomplete_reason}</p>}
        {matches?.results.length === 0 && !matches.incomplete_reason && <p>Try another title keyword or clear your filters.</p>}
      </div>
      {error && <p role="alert" className="notice error">{error}</p>}
      <ol id="results">
        {matches?.results.map(row => (
          <li key={row.url}>
            <a href={row.url} target="_blank" rel="noreferrer">
              <span>{row.title}</span><ArrowUpRight className="listing-arrow" size={20} aria-hidden="true" />
            </a>
            {row.company && <p><Building2 size={14} aria-hidden="true" />{row.company}</p>}
          </li>
        ))}
      </ol>
    </main>
  );
}
