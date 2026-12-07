# Plan for checking job sites and searching in the browser

Extend step 14 of the [build plan](TODO.md). The user can save a whole job site or a specific page, such as an employer’s vacancies. The saved URL determines where the search starts. When a board requires login or a CAPTCHA, the user completes it on the board and continues the search in that same browser window.

## 1. Save the intended search scope

- [x] In **My job sites**, accept a bare domain, HTTPS homepage, or public HTTPS page URL. Preserve the submitted page path and any query parameters the board documents as defining scope. For example, two employer pages on the same board should remain separate entries. If part of a URL cannot be used safely or its scope cannot be preserved, explain that on save.
- [x] Give each saved entry a stable ID and canonical URL. Migrate existing hostname entries to homepage entries, retaining enabled choices and saved filters. Use the entry ID for selection, removal, and search so choosing one employer page never searches another.
- [x] Extend the existing bounded discovery check to inspect the submitted page even if the homepage does not link to it. Check the robots rules for that exact destination first and resolve relative search or feed links against the page URL. Apply the existing HTTPS, public-address, connection-time and redirect checks to every fetch. Treat login screens, challenges and unrecognized pages as distinct from an empty vacancy list.

## 2. Choose the search method for that entry

| What the check establishes | What the user can do |
| --- | --- |
| A permitted, implemented API or feed covers the saved scope | Search in the app. For an employer page, use the feed only if the collector can reliably select that employer’s vacancies. |
| The board permits browser-assisted search for this scope and has a supported browser collector | Start the local browser search. If login or a CAPTCHA appears, complete it and continue in that window. |
| The board disallows agent search | Choose **Open in browser**. The user completes any login or CAPTCHA and performs the keyword search directly on the site in the same window. Offer the keyword to copy. |
| Permission or page support is unverified | Show the reason, offer the validated page for manual search, and keep the entry ineligible for automatic collection until reviewed. |

Show the method, reason and next action beside the saved URL, including after reload. A login prompt or CAPTCHA signals a need for user interaction. Solving it does not change the board’s access rules. Report a rate limit or outage separately and honor the board’s retry interval.

## 3. Continue an assisted search in the same window

This phase requires a named board that permits and needs browser collection. The current integrations use feeds for Arbeitnow and Remotive and manual search for Wellfound and RVC. The requested RVC jobs page has a search form. Section 4 prohibits scraping, crawling and systematic downloads, so the RVC integration hands search to the user in their browser. [RVC jobs](https://app.rvc.global/jobs) · [RVC terms](https://app.rvc.global/terms)

- [ ] For a board with documented permission, add a local browser command that takes the saved entry and the pending keyword and filters. Keep headed launch outside the web API. Before implementing this path, update the headless collection rule in [AGENTS.md](AGENTS.md) to allow visible collection specifically for a user-initiated, permitted search.
- [ ] Acquire the shared non-blocking lock before opening Chromium with `data/browser_profile/`. Enforce the board’s approved hosts and public destinations on outbound connections, with direct access disabled. Open the saved page and pause automation when user interaction is required. The user enters credentials or solves the CAPTCHA directly on the board.
- [ ] When the user chooses **Continue**, verify that the expected board page and saved scope are available. Submit the original search in the same tab and browser context. If the challenge persists, let the user retry or cancel. On cancellation, timeout or failure, report the outcome and close the context before releasing the lock.
- [ ] Return permitted results through the existing per-site flow. Apply the title keyword and selected filters before counting, preserve board order, deduplicate across selected entries on the same board, and keep the existing limit of 20 per site. Use saved-entry order when combining pages from one board. Other sites can return results while one awaits the user. For manual-only entries, results stay in the board’s browser tab.

## 4. Verify before enabling a browser collector

- [x] **Offline URL and routing checks.** Cover a homepage, a deep page absent from the homepage, two employer pages on one host, migration and reload, a scope the feed cannot express, and a redirect to a disallowed destination. Verify that a manual-only entry opens the intended URL and makes zero collector calls.
- [ ] **Offline browser workflow.** Use a controlled board fixture that requires user interaction. Verify that continuing uses the original tab, session, keyword and page scope. Cover a persistent challenge, genuine zero results, cancellation, a busy profile, and lock release after failure. Run backend `pytest` and frontend `npm run build`.
- [ ] **Live acceptance.** Separately verify an existing feed search and a manual search starting from a saved deep link. Enable the first assisted collector only after documenting the board’s permitted method, required hosts, supported pages, listing identity and pacing, and observing a user complete the login or challenge and finish a search in the same window.
