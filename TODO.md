# Build plan for vacancies-search

Work through the numbered steps in order. Check off a step when its verification passes. [AGENTS.md](AGENTS.md) defines the shared architecture and data-handling rules.

## MVP — search one site and display 20 vacancies

The user enters one keyword and presses **Search**. The screen shows the first 20 distinct vacancies whose titles contain the keyword, in the site's result order. If the site has fewer matches, show the actual number. This workflow runs without an LLM key, candidate profile, or scheduler.

1. [x] **Choose one job site.** Confirm that the site permits the intended access. Identify how to get a title, listing URL, stable ID or canonical URL, and the next page of results. Prefer a permitted API or feed when available. Document the chosen site, required hosts, rate limits, and a keyword with enough matches for a live check.

   Use Arbeitnow’s free public feed for personal search. Read `https://www.arbeitnow.com/api/job-board-api?page=N` and follow `links.next`. Keep `title`, `company_name`, and the canonical `url` as the vacancy identity. Listing paths are `/jobs/companies/<company>/<vacancy>` on the exact www hosts of arbeitnow.com, arbeitnow.co.uk, arbeitnow.fr, arbeitnow.ch, and arbeitnow.nl, over HTTPS port 443. The live feed advertised a quota of 50 requests without a reset window. Use `vue` for the requested search and `engineer` for the 20-result check (96 distinct matching URLs on the sampled first page). Credit Arbeitnow in the UI. [Public API](https://www.arbeitnow.com/blog/job-board-api) · [API terms](https://www.arbeitnow.com/terms)

2. [x] **Collect one page.** Implement the board-specific client and destination checks from AGENTS.md. Extract the title, canonical link, and company when supplied. Fetch only the data needed for the list. If the site requires Chromium, implement the locked local profile setup here. Test a normal page, a genuine empty page, a rejected redirect, and an access failure.

3. [x] **Filter, deduplicate, then count.** Trim the input, reject a blank keyword, and use a case-insensitive literal substring match on the title. Follow pages in site order until there are 20 unique matches or the results are exhausted. Stop on a repeated cursor or a board-imposed limit and report an incomplete search if fewer than 20 were found. Use a multipage fixture with duplicates and nonmatches to verify that the twentieth match is included and the next page is never requested once the list is full.

4. [x] **Expose keyword search through the API.** Add a loopback FastAPI endpoint at `POST /api/search` that accepts one keyword and calls the collector. Upsert the matched listings in local SQLite using the board identity. Return this search's ordered results, including previously stored matches. Test two different keywords and a repeated search. Verify that results stay scoped to the submitted keyword and the repeat creates no duplicate rows.

5. [x] **Build the MVP frontend.** Replace the React placeholder with a labeled keyword input, a Search button, a result count, and a list of titles linking to the original vacancies. Show company when available. Connect the form to the API with a typed client. Verify keyboard submission, loading, zero matches, partial results, and actionable errors. A new search replaces the old list.

6. [x] **Accept the MVP before adding filters or scoring.** Document how to start the API and frontend locally. Run backend `pytest` and the frontend build. With no LLM key configured, enter the keyword from step 1 in the UI and verify 20 distinct matching titles and working original links on the real site. Run a narrow search and confirm the smaller count or empty state. Record live results separately from fixture tests.

   Live acceptance, 2026-11-28: submitted both searches with Enter in Chrome against the local API and an isolated database, without an LLM key. `engineer` displayed 20 distinct matching listings and all 20 original URLs returned HTTP 200. `vue` replaced those results with five distinct title matches after feed exhaustion.

   Offline verification: backend pytest covers ordered pagination, deduplication, network restrictions, partial searches and SQLite upserts. The production frontend build passed. A separate browser check with controlled API responses verified loading, zero results, partial results, and an actionable error.

## Add filters to keyword search

7. [ ] **Choose and implement the first additional filter.** Use a field the selected site reliably supplies. Document its matching rule and how missing values behave. Add it as an optional API input and apply it together with the keyword before the 20-result cutoff. Test that omitting it reproduces the MVP results.

8. [ ] **Expose the filter in the search form.** Add its labeled control and a way to clear it. Verify that applying it narrows the results and clearing it restores keyword-only search on the same fixture. Add subsequent filters individually using these two steps.

## Add optional scoring and vacancy review

9. [ ] **Prepare scoring inputs.** Add a local candidate profile for résumé, preferences, stop words, and minimum score. Add profile editing in the UI and explain which data goes to the configured provider. Fetch and store cleaned vacancy descriptions for scoring. Verify keyword search still returns results with an empty profile or missing provider key.

10. [ ] **Score a stored vacancy.** Define the score rubric and stop-word rule. Implement structured scoring, validation, persistence, and retry from saved text as specified in AGENTS.md. Test valid output, provider failure, and retry. Verify that scoring leaves the original search results and review status intact.

11. [ ] **Build and verify scored review.** Add scoring and retry actions, score details, Matches and All views, and manual review-status controls. Verify threshold changes update Matches without another provider call. With a configured provider, score a real vacancy, mark it as a favorite, and confirm the result survives a restart.

## Automate saved searches

12. [ ] **Add saved sources and scheduled runs.** Save a source's keyword, filters, and interval. Reuse the manual collector in a separate scheduler process. Implement shared run ownership, progress, busy handling, and interrupted-run recovery under AGENTS.md. Test two due sources and concurrent manual and scheduled runs in separate processes.

13. [ ] **Verify packaged startup and scheduling.** Add macOS/Linux and Windows startup scripts for the API and scheduler, and document frontend startup and recovery. Run the automated checks, inspect tracked files for private data, and observe one real scheduled run in the UI. Confirm existing vacancies retain their review status.
