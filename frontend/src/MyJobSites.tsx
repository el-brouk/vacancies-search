import { useState, type FormEvent } from "react";
import { addSite, enableSite, removeSite, type SavedSite } from "./search";

export default function MyJobSites({ sites, keyword, busy, setBusy, onChange, report }: {
  sites: SavedSite[]; keyword: string; busy: boolean; setBusy: (busy: boolean) => void;
  onChange: (sites: SavedSite[]) => void; report: (cause: unknown) => void;
}) {
  const [checking, setChecking] = useState(false);
  const [entry, setEntry] = useState("");

  const [copied, setCopied] = useState("");

  async function copyKeyword() {
    try {
      await navigator.clipboard.writeText(keyword.trim());
      setCopied(keyword.trim());
    } catch {
      report(new Error("Clipboard unavailable. Select and copy the title keyword from the search field."));
    }
  }

  async function edit(operation: () => Promise<SavedSite[]>) {
    setBusy(true);
    try {
      onChange(await operation());
    } catch (cause) { report(cause); }
    finally { setBusy(false); }
  }

  function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!entry.trim() || busy) return;
    setChecking(true);
    void edit(async () => {
      const updated = await addSite(entry.trim());
      setEntry("");
      return updated;
    }).finally(() => setChecking(false));
  }

  return <fieldset className="my-sites" disabled={busy}>
    <legend>My job sites</legend>
    <form onSubmit={add}>
      <label className="field-label" htmlFor="site-entry">Job site or page URL</label>
      <p className="site-check-help">Save a site or vacancy page to check whether the app can search it.</p>
      <div className="site-entry-line">
        <input id="site-entry" value={entry} maxLength={2048} placeholder="remotive.com"
          autoCapitalize="none" spellCheck={false} onChange={e => setEntry(e.target.value)} />
        <button id="save-site" disabled={!entry.trim()}>{checking ? "Checking site…" : "Save site"}</button>
      </div>
    </form>
    <ul aria-live="polite">
      {sites.map(site => <li key={site.entry_id} data-site={site.entry_id}>
        <div className="site-heading"><strong>{site.name}</strong>
          <small>{site.url}</small>
          <button type="button" data-action="remove" aria-label={`Remove ${site.url}`}
            onClick={() => void edit(() => removeSite(site))}>Remove</button>
        </div>
        <p><span data-field="method">{site.method}</span> · <b data-field="status">{site.status}</b></p>
        <p data-field="guidance">{site.reason} {site.action}</p>
        {site.manual_url && <div className="manual-search">
          <a data-action="open" href={site.manual_url} target="_blank" rel="noreferrer">{site.status === "Search manually" ? "Open in browser" : "View site"}</a>
          {site.status === "Search manually" && <button type="button" data-action="copy" disabled={!keyword.trim()} onClick={copyKeyword}>Copy keyword</button>}
        </div>}
        {site.checked_at !== null && <small>Checked {new Date(site.checked_at * 1000).toLocaleString()}</small>}
        {(site.status === "Ready to search" || site.enabled) && <label>
          <input type="checkbox" data-action="enable" checked={site.enabled}
            onChange={() => void edit(() => enableSite(site))} /> Include in search
        </label>}
      </li>)}
    </ul>
    {copied && copied === keyword.trim() && <p role="status">Keyword copied.</p>}
    {!sites.some(site => site.enabled && site.status === "Ready to search") &&
      <p id="empty-selection">{sites.some(site => site.status === "Ready to search")
        ? "Select Include in search on a ready site to run your keyword search."
        : "Save a supported job site to include it in your search."}</p>}
  </fieldset>;
}
