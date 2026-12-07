# Vacancies Search

Create your local profile with a username and a four-character password. Sign in with both. Usernames are case-insensitive. Three failed sign-ins per local calendar day lock password entry until midnight, including after an app restart. Successful sign-ins do not use or reset the allowance. Registration closes once a named profile exists. Password-only installations start at registration. Creating the profile replaces the old account and its saved search preferences. Signing out revokes the session, and sessions expire after 12 hours.

In **My job sites**, save a domain, HTTPS homepage, or specific public page. Each URL has its own selection and can be removed independently. Arbeitnow and Remotive use their public feeds. An Arbeitnow employer page such as `https://www.arbeitnow.com/jobs/companies/esser-office-gmbh` limits matches to that employer. Remotive’s API accepts a saved `company_name` query, such as `https://remotive.com/api/remote-jobs?company_name=acme`. Other query parameters are rejected with an explanation. [Arbeitnow employer page](https://www.arbeitnow.com/jobs/companies/esser-office-gmbh) · [Remotive API filters](https://github.com/remotive-com/remote-jobs-api#optional-querystring-parameters)

In **My job sites**, **Integration needed** means the app needs support for the site or saved page. **Search access needs review** means discovery found a vacancy search page and the app still needs to confirm how it can read the listings. **Method discovered** identifies an advertised feed or API for review. Only enabled, ready sites participate in a search. Saving an unregistered URL again refreshes its check.

Habr Career supports its homepage and `/vacancies` through the public keyword RSS feed. The app searches titles within the returned feed window. Posted uses the RSS publication date, Remote only uses the feed’s explicit remote-work marker, and Description keywords uses the RSS summary. [Habr Career vacancies](https://career.habr.com/vacancies)

For personal searches on Hirify, create a read-capable agent key in your Hirify Plus account, set `VACANCIES_HIRIFY_API_KEY` in the local environment or ignored root `.env`, and restart the API. Enable the saved homepage in **My job sites**. Interactive searches read up to four pages of 50 compact cards and stop after 20 matches. Remote only uses the work format. Clear Posted and Description keywords for Hirify because the cards omit those fields. [Hirify API and setup](https://hirify.me/mcp-api) · [API reference](https://api.hirify.me/api/agent/openapi.json)

GeekJob offers a manual link to its vacancy search while automated access is under review. Wellfound and RVC support manual search. [GeekJob vacancies](https://geekjob.ru/vacancies) · [Wellfound terms](https://wellfound.com/terms)

Save `https://app.rvc.global/jobs` to search RVC manually. Open the saved page, complete any board prompts, and paste the title keyword into RVC’s search field. Section 4 of RVC’s terms prohibits scraping, crawling and systematic downloads. [RVC terms](https://app.rvc.global/terms)

Each board shows up to 20 distinct listings across its selected entries, in saved-entry order and then feed order. Sites search concurrently, and each site's results appear as soon as they are ready. Select a title to open the original listing and apply manually. A partial-search message identifies a feed that could not finish.

Use **Posted** for a rolling window of 24 hours, 7 days, or 14 days. **Remote only** requires a remote listing. **Description keywords** accepts comma-separated words or phrases. Every term must appear in the readable description. Title and description matching use case-insensitive literal substrings. A listing missing a field needed by a selected filter is skipped. **Clear filters** immediately saves Any time, Remote only off, and an empty description filter while keeping the keyword and site choices.

## Run locally

Use Python 3.11+, Node.js 18+, and Yarn Classic. From the repository root, start the API in one terminal:

```sh
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
backend/.venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Start the frontend in a second terminal:

```sh
cd frontend
yarn install --frozen-lockfile
yarn dev --host 127.0.0.1 --port 5173 --strictPort
```

Open [Vacancy search](http://127.0.0.1:5173). Keyword search requires only the local app account. Matched listings are saved locally in `data/vacancies_search.db`.

## Verification

Run `.venv/bin/python -m pytest` from `backend/` and `npm run build` from `frontend/`. The backend suite uses isolated SQLite and controlled feed responses. The [MVP plan](TODO.md) records live board verification separately.
