# Adding job sites to vacancy search

The goal is to add a supported board by writing one board module, registering it, and supplying fixtures. A new board should work through the existing **My job sites** and **Search** screens, authenticated API, and SQLite upsert. Use Arbeitnow and Remotive to establish the contract, then prove it with a third board. This work extends step 14 of the [build plan](TODO.md). The [saved-site check plan](JOB_SITE_CHECK_PLAN.md) covers discovery, manual handoff and conditional browser support.

## Current registrations

| Board | Saved scope and collection method | Identity and destinations |
| --- | --- | --- |
| Arbeitnow and Remotive | Existing public feeds, including their documented employer scopes | The original IDs, listing patterns, quotas and cache behavior are documented in [build steps 1 and 12](TODO.md). |
| Habr Career | Homepage or `/vacancies`. Request the board-advertised `/vacancies/rss?page=1&per_page=25&q=<keyword>` once per search. The observed feed has a 50-item window and no next link. | HTTPS port 443 on `career.habr.com`. Validate the RSS GUID against the numeric ID in `/vacancies/<id>`; store the board-prefixed canonical URL. |
| Hirify | Homepage. Read-only bearer key for personal interactive searches. Request `/api/agent/vacancies` with title search and numbered pages, stopping at the board result cap or four pages. | API host `api.hirify.me` and listing host `hirify.me`, HTTPS port 443. Match the numeric vacancy ID to `/jobs/<id>-<slug>`. Store `hirify:<id>`. Honor the service’s request limit and retry interval. |
| RVC, Wellfound and GeekJob | RVC and Wellfound have manual handoffs. GeekJob’s public vacancy page is available for manual search while automated access remains unverified. | A saved homepage opens the registered human-facing search page. A saved deep link keeps its original scope. |

The typed client receives the approved listing hosts and path template with each ready entry. A registration supplies a collector taking a search request and resolved scopes, its listing-link rule, and any board-specific scope, query, alias and setup rules. Adding the Habr and Hirify adapters required no corresponding board names in the search route or client. See the [registry](backend/app/job_sites.py) and [setup instructions](README.md).

## 1. Define what each board owns

Extend the existing `Board` and `BOARDS` in [job_sites.py](backend/app/job_sites.py). Keep registration explicit in the repository. Saving a domain can discover a search method. Only a reviewed registration with an implemented collector can make an entry ready to search.

| Board module supplies | Shared app supplies |
| --- | --- |
| Stable site ID, display name, exact hosts and aliases, access documentation, attribution, and setup check if needed | Host and ID lookup, readiness, signed-in account checks, saved selections and display of the next action |
| Supported saved paths and query parameters, their canonical form, the scope each represents, and a human-facing link when available | Common HTTPS and input validation, stable saved-entry IDs, preservation of saved order, and rejection of stale selections |
| Approved feed and listing URL patterns, external schema, field mapping, stable listing identity, pagination, request limits and caching | Connection-time destination checks, literal title and optional filter matching, ordered deduplication, per-board limit and persistence |

Use one async collection entry point per implemented board. It takes the existing `SearchRequest` and the ordered, validated scopes for that board and returns `SearchResults`. A homepage represents a whole-board scope. Use the same board scope resolver when describing a saved entry and when dispatching search. An unsupported employer page should show its reason and manual link. It must never expand into a whole-board search.

## 2. Move the two existing boards onto the contract

1. Move the Remotive company query rule, Arbeitnow employer path rule, and applicable alias rules out of the generic parser and `feed_covers` into their registrations. Keep common URL checks ahead of board parsing. Preserve existing canonical URLs and entry IDs so saved selections and explicit clears survive restart.
2. Route whole-board and scoped requests through the same call in [the search endpoint](backend/app/api/search.py). Keep authentication and selection checks before collection. Group entries by board in saved order. Reuse [the shared matcher and accumulator](backend/app/scraper/search.py) so all active filters apply before a listing counts. Order by saved entry and then feed order, with up to 20 distinct results across all selected entries on that board. Previously stored vacancies still count.
3. Keep feed-specific behavior inside each adapter. Arbeitnow follows validated next-page links and uses its canonical URL for identity. Remotive reads a cached feed and uses its numeric job ID under the existing site prefix. Preserve both SQLite identity formats and review status on repeat searches. Reuse the [HTTP transport](backend/app/scraper/network.py) to validate each hop and connect to a validated public address with TLS verification for the approved host.
4. Remove the fixed pair of site IDs from the Python and TypeScript search contracts. Use a typed site ID with a common syntax and check membership against the backend registry at dispatch. Publish the registered listing-link rules as structured host and path constraints that the [typed client](frontend/src/search.ts) can validate with a common matcher. Let the server supply the appropriate manual URL so [My job sites](frontend/src/MyJobSites.tsx) can drop its Remotive API exception. Preserve the existing per-site requests so each board displays results or a failure as soon as it finishes.

**Migration check.** Run the existing saved-site and signed-search fixtures against an account with both boards, a saved employer scope and an existing favorite. Verify the same selections, listing identities, result order and review status before and after the refactor.

## 3. Onboard each additional board

| Step | Evidence to record or deliver |
| --- | --- |
| Review access | Link the board's official access documentation and applicable terms. Record the permitted method, setup, attribution, quotas and retry or cache interval. Prefer a permitted official API or feed. If access remains unverified or manual-only, keep collection disabled and show the appropriate next action. |
| Define scope and identity | Record the exact HTTPS hosts and ports for collection and listing links, supported search and listing patterns, permitted query parameters, and one supported and one unsupported saved URL. Choose a stable board ID and a board-prefixed vacancy ID or canonical URL. Document pagination and what positively identifies an exhausted search. |
| Map the data | Map title, canonical listing URL and company when available. Specify the remote flag, posted time and timezone, and readable description for the current filters. A missing value needed by a selected filter excludes that listing. Keyword-only search must work independently of scoring or provider configuration. |
| Implement and register | Add the board module under `backend/app/scraper/`, register its metadata and collector, and supply sanitized fixtures. Use bounded requests, honor retry intervals and distinguish complete, partial and failed searches. Preserve existing accounts' selections when registering a new board. |
| Verify and enable | Pass the offline suite and the separate live check below. Record the accepted scopes, date and observed outcome alongside the board's build-plan entry. |

Only pursue Chromium for a named board that permits and requires browser collection. Follow the [project collection rules](AGENTS.md) for headless collection, locked local profile, local manual login, pacing and connection-time outbound enforcement. A challenge or expired session requires a distinct outcome from a confirmed empty search.

## 4. Prove that adding a site is repeatable

- **Offline contract check.** Register a third fixture board in the test registry and exercise save, enable, search, render and disable through the normal API and UI. Its result links must validate and open on the approved board. A disabled or stale entry must produce zero collector calls. The acceptance criterion is that this board requires no board-name branch in the search route, storage or React components.
- **Collector fixtures.** Cover overlapping scopes, duplicates, missing filter fields, a literal keyword containing punctuation, a confirmed empty feed and the twentieth distinct match. Verify an invalid listing link, disallowed redirect, non-public resolution, rate limit and malformed response. With one board failing and another succeeding, verify the successful results and the failed board's reason both appear. Run `pytest` from `backend/` and `npm run build` from `frontend/`.
- **Live board acceptance.** Once a real board and its permitted method have been reviewed, save a supported URL in **My job sites**, sign back in and search from the UI. Confirm title matches, original links, attribution and saved scope against the board, then repeat the search and check for duplicate rows. Run it alongside an existing board and verify independent completion. Record the live result separately from fixture results.

## Verification recorded on 2026-12-07

**Offline.** The 46 backend tests passed and the production frontend built successfully. Fixtures cover saving a newly registered board, authenticated search, stable upserts, stale or disabled entries, invalid listing destinations, Habr RSS parsing, and Hirify pagination, missing credentials and revoked access.

**Live.** Chrome used a temporary account and SQLite database. After saving the sites and reloading, a `python` search displayed 20 distinct Habr Career titles and 18 distinct Arbeitnow titles with original listing links. The same UI displayed a test-only board alongside both live feeds. Disabling the test board removed it from the next search. Authenticated live acceptance for Hirify is pending a personal key.
