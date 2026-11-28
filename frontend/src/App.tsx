import { ArrowUpRight, LoaderCircle, Search } from "lucide-react";
import { useState, type FormEvent } from "react";
import { searchVacancies, type SearchResults } from "./search";
import "./style.css";

export default function App() {
  const [keyword, setKeyword] = useState("vue");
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
      setMatches(await searchVacancies(keyword.trim()));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Search failed. Please retry.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="mx-auto max-w-3xl px-5 py-12 sm:py-20">
      <header className="mb-9 border-b border-stone-300 pb-6">
        <h1 className="text-4xl font-semibold tracking-tight">Vacancy search</h1>
        <p className="mt-3 text-stone-600">Search job titles on <a href="https://www.arbeitnow.com/" className="underline">Arbeitnow</a>.</p>
      </header>
      <form onSubmit={submit}>
        <label className="mb-2 block font-medium" htmlFor="keyword">Title keyword</label>
        <div className="flex flex-wrap gap-2">
          <input id="keyword" required value={keyword} onChange={e => setKeyword(e.target.value)}
            className="min-w-0 flex-1 rounded border border-stone-400 bg-white px-3 py-2" />
          <button id="search" disabled={loading || !keyword.trim()}
            className="flex items-center gap-2 rounded bg-teal-800 px-5 py-2 font-medium text-white disabled:opacity-60">
            {loading ? <LoaderCircle size={18} className="animate-spin" /> : <Search size={18} />} Search
          </button>
        </div>
      </form>
      <div role="status" id="status" className="my-5">
        {loading && "Searching Arbeitnow…"}
        {matches && <p>{matches.results.length} {matches.results.length === 1 ? "match" : "matches"}</p>}
        {matches?.incomplete_reason && <p className="text-amber-900">Partial search. {matches.incomplete_reason}</p>}
        {matches?.results.length === 0 && !matches.incomplete_reason && <p>Try another title keyword.</p>}
      </div>
      {error && <p role="alert" className="text-red-800">{error}</p>}
      <ol id="results" className="divide-y divide-stone-300">
        {matches?.results.map(row => (
          <li key={row.url} className="py-4">
            <a href={row.url} target="_blank" rel="noreferrer" className="inline-flex items-baseline gap-2 font-semibold text-teal-900 hover:underline">
              {row.title}<ArrowUpRight size={15} aria-hidden />
            </a>
            {row.company && <p className="mt-1 text-stone-600">{row.company}</p>}
          </li>
        ))}
      </ol>
    </main>
  );
}
