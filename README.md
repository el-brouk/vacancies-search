# Vacancies Search

Search Arbeitnow job titles from a local, single-user app. Enter a keyword such as `vue` and press Enter. The app displays up to 20 distinct matches in feed order. Select a title to open its original listing and apply manually. A partial-search message means the feed stopped before the app could confirm the final count.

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

Open [Vacancy search](http://127.0.0.1:5173). Keyword search works without an account, an LLM key, or a scheduler. Matched listings are saved locally in `data/vacancies_search.db`.

## Verification

Run `.venv/bin/python -m pytest` from `backend/` and `npm run build` from `frontend/`. The backend suite uses isolated SQLite and controlled feed responses. The [MVP plan](TODO.md) records live board verification separately.
