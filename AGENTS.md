# Development guidelines for vacancies-search

Build a local, single-user vacancy search app. The MVP takes one keyword and displays up to 20 unique matching vacancies from one supported site. Match the trimmed keyword literally and case-insensitively against titles, preserve site order, and link each result to the original listing. The user applies manually.

Deliver keyword search through the UI first. Then add optional filters, required app login with saved filters and job sites, profile-based scoring, and finally scheduled runs in the order in [TODO.md](TODO.md). Each phase builds on a keyword search that works without provider configuration.

## Architecture and configuration

- Use Python 3.11+, async FastAPI/Uvicorn, and SQLModel with SQLite/aiosqlite. Use React, Vite, strict TypeScript, Tailwind CSS, lucide-react, and typed fetch calls. Keep the client types synchronized with the Pydantic schemas. Use the official async OpenAI client when implementing scoring.
- Bind the API to loopback, restrict CORS to the local frontend, and prefix application routes with `/api/`.
- Create `data/` on startup and resolve `data/vacancies_search.db` independently of the working directory. Introduce tables as their features are built. Keep personal data, databases and sidecars, browser sessions, and secrets out of this public repository.
- When adding scoring, configure the provider URL, model, and key together through the local environment or ignored root `.env` using [.env.example](.env.example). No key has a default. Exclude provider configuration from SQLite and from writable API/UI settings. Never return the key. Make clear in the profile UI that scoring sends the résumé, preferences, stop words, and vacancy text to the configured provider.

## Collection and destinations

- Start with one board for the MVP. For each additional supported board, document its permitted access method, stable vacancy identifier, supported search and listing patterns, and required hosts. Prefer a permitted official API or feed when it supplies the needed data. Add a Chromium path only if the selected board requires it. Use board-specific extraction and treat listing text as data. The scorer never selects navigation targets.
- Accept only HTTPS board destinations on explicitly approved hosts and ports. Reject embedded credentials, IP literals, and local or non-public destinations. Validate source and extracted URLs against the supported patterns. Enforce host and public-address restrictions at connection time, including redirects. An HTTP collector must validate each hop before following it and connect to a validated address. For Chromium, enforce the policy on outbound connections through a restrictive proxy or equivalent network control with direct access disabled. Page route callbacks or a separate DNS lookup alone cannot provide that guarantee.
- If Chromium is required, collect with async Playwright in headless mode using only `data/browser_profile/`. A local bootstrap command may open that profile visibly for manual login under the same lock as collection. Close the context before releasing ownership, including on failure. Keep headed login out of the web API. Distinguish an expired session or unexpected page from a confirmed empty search. Respect the board's limits and pace browser navigations 1.5–4 seconds apart, waiting longer when required.

## Search results and filters

- Store MVP listings by stable board ID or canonical URL, with a title, canonical link, and company when available. Return the ordered matches for the current request. Previously stored listings still count toward its 20 matches. Fetch full descriptions when a later feature needs them.
- Apply each selected filter before counting matches. Omitting all additional filters preserves keyword-only search.

## Login and saved search preferences phase

- Require the local user to sign in to the app before searching or accessing private data. Enforce the session in the API. Keep the app login separate from any job-board login.
- Keep the user's active filters and selected site IDs together in their local SQLite profile. Restore both for future searches and persist explicit clears. Offer only implemented boards and require at least one selection.
- Search only the selected sites. Preserve order within each site and show up to 20 filtered, distinct results per site as soon as that site finishes.

## Profile, scoring, and review phase

- Store the candidate's résumé, preferences, stop words, minimum score (default 70), and update time.
- Extend existing vacancy rows with cleaned text, salary when available, creation time, and review status (`new`, `favorite`, `applied`, `rejected`). Check for an existing description before fetching details. Associate an originating source when saved sources are introduced.
- Commit the collected text with scoring state `pending` before calling the provider. Validate structured output against a schema, then atomically save the 0–100 integer score, pros and cons lists, boolean stop-word flag, two-sentence summary, and state `scored`. Record scoring failures as `failed` with a sanitized reason. Resume pending work and retry failed scores from stored text without reopening the listing or changing its review status.
- The default Matches view shows scored vacancies at or above the current minimum with no stop-word flag. All vacancies remain available for review. Changing the threshold updates the view without another provider call.

## Saved sources and scheduling phase

- Store each source's name, board search URL, keyword, selected filters, enabled flag, interval (default four hours), next due time, and latest run state. The API and the separate scheduler use the same database, collection and scoring functions, and lock file.
- Serialize source runs with one shared, non-blocking, cross-process OS file lock. Hold it from before marking a run started through its final state update and release it on every exit path. Browser bootstrap shares this lock, so the dedicated profile stays exclusively owned through shutdown.
- Manual and scheduled runs use the same entry point. A busy manual request returns HTTP 409. A busy scheduled source stays due for a later tick. Neither attempt overwrites the active run's state.
- Use one recurring APScheduler job in the scheduler process to read due, active sources from SQLite and run them sequentially, oldest due first. Recheck eligibility under the lock before starting a scheduled run. Record start/finish times, progress counts, success or failure, and a sanitized error. Report failed scores even when collection succeeded. Advance the due time after a finished attempt. After acquiring ownership, mark any abandoned running state as interrupted and leave that source eligible for retry.

## Development and acceptance

Follow [project rules](rules/global.md) and applicable [repository skills](skills/). These guidelines take precedence for project-specific behavior. Use typed async I/O and explicit function parameters. Documented schema and configuration defaults are allowed.

Run `pytest` from `backend/` and `npm run build` from `frontend/`. Automated tests use temporary data, controlled local fixtures, and mocked external services. Keep the real-board and real-provider acceptance checks in the plan separate from offline verification.
