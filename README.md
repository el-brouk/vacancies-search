# Vacancies Search

Create your local profile with a username and a four-character password. Sign in with both. Usernames are case-insensitive. Three failed sign-ins per local calendar day lock password entry until midnight, including after an app restart. Successful sign-ins do not use or reset the allowance. Registration closes once a named profile exists. Password-only installations start at registration. Creating the profile replaces the old account and its saved search preferences. Enter a title keyword and choose Arbeitnow, Remotive, or both. Search saves the selected sites and filters in your local SQLite profile. New accounts start with Arbeitnow. Signing out revokes the session, and sessions expire after 12 hours.

Each selected site shows up to 20 distinct listings in feed order. Sites search concurrently, and each site's results appear as soon as they are ready. Select a title to open the original listing and apply manually. A partial-search message identifies a feed that could not finish.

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
