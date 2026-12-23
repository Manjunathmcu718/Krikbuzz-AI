# Krikbuzz Live

Step 1 runs a simulated India vs Australia match. Fans can register, log in,
read the score, replay deliveries and follow the live WebSocket feed. An admin
can bowl an extra delivery on demand. The React app is a placeholder.

## Setup from a fresh clone

Use Python 3.11+, Node.js 22.12+ and PostgreSQL 13+. Run these PowerShell
commands from the repository root.

1. Install the Python dependencies.

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
   ```

2. Use an existing PostgreSQL database or start a local development database
   with Docker. The example URL in `.env.example` matches this container.

   ```powershell
   docker run --name krikbuzz-db -d -p 127.0.0.1:5432:5432 -e POSTGRES_USER=krikbuzz -e POSTGRES_PASSWORD=krikbuzz -e POSTGRES_DB=krikbuzz -v krikbuzz-data:/var/lib/postgresql/data postgres:17
   ```

3. Create a root `.env` once. Set `DATABASE_URL` if using your own database.
   Fill in `JWT_SECRET` and `ADMIN_PASSWORD` with separate random values. The
   Python command below prints two values you can use locally.

   ```powershell
   Copy-Item .env.example .env
   .\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32)); print(secrets.token_urlsafe(24))"
   notepad.exe .env
   ```

   System environment variables override the file. The AI keys can stay blank.
   The simulator defaults to 2.5 seconds per delivery. Positive intervals above
   3 seconds are capped at 3. Changing the admin password in the file after
   initial seeding leaves the existing user's password intact.

4. Start the API with **one worker**. Startup creates the tables, seeds the
   admin and `demo`, and starts the simulator.

   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --reload-dir backend
   ```

5. In a second PowerShell window, start Vite.

   ```powershell
   Set-Location frontend
   npm.cmd ci
   npm.cmd run dev
   ```

Open [the placeholder](http://localhost:5173) or [the API docs](http://127.0.0.1:8000/docs).
Vite proxies `/api` and `/ws` to FastAPI during development. Running
`npm.cmd run build` inside `frontend` produces `frontend/dist`. Serving that
directory from FastAPI is a later step.

## Try the API

| Request | Result |
| --- | --- |
| `GET /api/health` | `{"status":"ok"}` |
| `POST /api/auth/signup` | Send `email`, `password`, `name`. Returns a fan and token. Duplicate email returns 409. |
| `POST /api/auth/login` | Send `email`, `password`. Returns the user and a 24-hour JWT. Invalid credentials return 401. |
| `GET /api/matches` | Array of matches, each with a nested `scoreboard`. |
| `GET /api/matches/demo/balls?since=42` | All deliveries after 42 in order, including previous cycles. Omit `since` to start at 0. |
| `POST /api/matches/demo/simulate` | Returns the newly stored delivery. Requires an admin bearer token. Missing or invalid tokens return 401, fans receive 403. |
| `WS /ws?matchId=demo&since=42` | Replays missed deliveries, then streams live events with `type: "ball"` and top-level `seq`. |

To see the score change, run the following twice in PowerShell.

```powershell
$matches = Invoke-RestMethod 'http://127.0.0.1:8000/api/matches'
$matches[0].scoreboard | Select-Object innings, runs, wickets, overs, run_rate_display, last_seq
```

## How a delivery reaches a fan

1. `backend/app/main.py` owns the connection pool and simulator task.
   `config.py` validates settings. `database.py` runs the ordered, idempotent
   SQL in `backend/migrations` inside a transaction.
2. `auth.py` stores Argon2 password hashes. Signup inserts a literal fan role.
   The JWT identifies a user, and protected routes read their role from PostgreSQL.
3. `simulator.py` locks the match row before reading the score and selecting
   the next `seq`. Both the timer and admin route take this lock. Each innings
   lasts up to five overs and can end on ten wickets or a successful chase.
   The next delivery starts the new innings or cycle. Old balls stay available.
4. `scoreboard.py` counts only the selected cycle and innings. Five legal balls,
   a wide and a no-ball still read `0.5`. The next legal ball makes it `1.0`.
   Run rate uses legal deliveries, with a numeric `run_rate` and a two-decimal
   `run_rate_display`. The score resets each innings while `last_seq` advances.
5. `live.py` wakes subscribers after commit. Each socket keeps its last sent
   sequence. If a client falls behind, it reads the gap from PostgreSQL in
   batches of 250 before returning to live delivery. A reconnecting client
   supplies its last received `seq` as `since`.

The simulator and live notifications currently run in one process. Multiple
workers would each start a simulator and have separate subscribers. Scaling
requires one designated writer and shared event distribution.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

The scoreboard and simulator tests run without PostgreSQL. To also run the API
contract test, set `TEST_DATABASE_URL` to a test database where the account can
create schemas. With the Docker setup above, run these commands once the
database is ready.

```powershell
docker exec krikbuzz-db createdb -U krikbuzz krikbuzz_test
$env:TEST_DATABASE_URL = 'postgresql://krikbuzz:krikbuzz@127.0.0.1:5432/krikbuzz_test'
.\.venv\Scripts\python.exe -m pytest -q
```

The API test creates and removes its own schema. It checks signup, login,
permissions, 61 concurrent deliveries, replay across a restart of the demo,
and a second application startup.

## Remaining challenge work

Predictions and chat have tables only. The prediction uniqueness key currently
uses user, match, innings and over as specified. Before enabling predictions
on repeated demos, include the cycle in that key so a fan can predict the
same over in a later cycle. Leaderboards, AI commentary, moderation, match
Q&A and the full mobile interface are still ahead.
