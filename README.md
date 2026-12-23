# Krikbuzz Live

The backend runs a simulated India vs Australia match. Fans can follow the
live score, replay deliveries, predict over totals, chat and compete on a leaderboard.
An admin can bowl an extra delivery on demand. The React app is a placeholder.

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
| `GET /api/matches` | Array of matches with a nested `scoreboard`, `over_index_base`, `next_predictable_innings` and `next_predictable_over`. |
| `GET /api/matches/demo/balls?since=42` | All deliveries after 42 in order, including previous cycles. Omit `since` to start at 0. |
| `POST /api/matches/demo/simulate` | Returns the newly stored delivery. Requires an admin bearer token. Missing or invalid tokens return 401, fans receive 403. |
| `POST /api/matches/demo/predictions` | Requires a bearer token. Returns the saved pick with its server-assigned `cycle_id`. |
| `GET /api/matches/demo/predictions/me` | Requires a bearer token. Returns `{"predictions": [...]}` for the signed-in user, newest cycle first. |
| `GET /api/matches/demo/leaderboard` | Public array of `user_id`, `name`, `points`, `exact_hits` and `predictions_count`, ranked by points, then exact hits. |
| `GET /api/matches/demo/chat?limit=50` | Returns `{"messages": [...]}` with the most recent messages, oldest first. The limit defaults to 50 and is clamped to 1–100. |
| `POST /api/matches/demo/chat` | Requires a bearer token. Send `{"text":"What a classic cover drive!"}`. Returns the saved message with HTTP 201. |
| `WS /ws?matchId=demo&since=42` | Replays missed deliveries, then streams live events with `type: "ball"` and top-level `seq`. |

To see the score change, run the following twice in PowerShell.

```powershell
$matches = Invoke-RestMethod 'http://127.0.0.1:8000/api/matches'
$matches[0].scoreboard | Select-Object innings, runs, wickets, overs, run_rate_display, last_seq
```

## Predictions

**Overs are zero-based.** A five-over innings uses `0` through `4`. Innings are
`1` and `2`. Read both target fields from the same match in `GET /api/matches`.
For example, the second over of the first innings appears as follows.

```json
{"over_index_base": 0, "next_predictable_innings": 1, "next_predictable_over": 1}
```

Send the following body to `POST /api/matches/demo/predictions` with
`Authorization: Bearer <token>` to predict 6 to 10 runs in that over.

```json
{"innings": 1, "over": 1, "bucket": "6-10"}
```

The target is the earliest unstarted over in the current cycle. Later overs
in the cycle are also eligible. During the last over of innings one the target
advances to innings two, over zero. Both fields are `null` when the current
cycle has no open overs left.

The first delivery locks an over, even a wide or no-ball. Predictions and
deliveries take the same match-row lock. A duplicate or locked pick returns
409. Invalid innings, overs or buckets return 422. PostgreSQL enforces one pick
per user, match, cycle, innings and over.

On legal ball six, `predictions.py` sums bat runs and extras. The buckets in
order are `0-5`, `6-10` and `11+`. An exact pick earns 10 points, a neighboring
bucket earns 3 and the opposite end earns 0. The delivery and scores commit
together. The leaderboard totals points across all cycles. `predictions_count`
includes pending picks. Overs that end early or are never played stay unscored.

## Moderated fan chat

Chat messages must contain 1–300 characters after trimming. Both chat routes
return 404 for an unknown match. Posting without a valid bearer token returns 401.

1. Each signed-in user gets five attempts per match in a sliding 10-second
   window. A valid submission takes a slot before moderation, even if blocked.
   Further attempts return 429 with `Retry-After` in seconds and skip the model.
   The limiter uses the single worker's memory and resets on restart.
2. A local word-boundary filter checks for slurs, harassment and threats.
   Messages passing that check go to the first available model for a
   temperature-zero `ALLOW` or `BLOCK` decision. A block returns HTTP 422 with
   `error`, `reason` and `detail`. Blocked text is neither stored nor broadcast.
3. PostgreSQL saves approved messages before the hub publishes a `chat` event.
   The event contains `matchId` and `message`, with the same `id`, `user_id`,
   `user_name`, `text` and `created_at` returned by POST. Chat events leave
   the ball cursor unchanged. After reconnecting, fetch recent messages and
   deduplicate by message ID.

### Optional model configuration

Use the root `.env` or server environment variables. Set both entries for each
provider you want to enable. Use an active model ID from its dashboard and
restart FastAPI after changing the settings. Keep keys out of Vite and Git.

| Order | Provider API | Server key | Model ID |
| --- | --- | --- | --- |
| 1 | [Gemini](https://ai.google.dev/api/generate-content) | `GEMINI_API_KEY` | `GEMINI_MODEL` |
| 2 | [Mistral](https://docs.mistral.ai/api/endpoint/chat) | `MISTRAL_API_KEY` | `MISTRAL_MODEL` |
| 3 | [OpenRouter](https://openrouter.ai/docs/api-reference/overview) | `OPENROUTER_API_KEY` | `OPENROUTER_MODEL` |

`backend/app/llm.py` reuses one asynchronous HTTP client. Each configured
provider gets up to four seconds. A timeout, HTTP error (including 429) or
invalid answer advances to the next provider. For chat, configured providers
receive the trimmed message and classification instructions. Logs omit chat
text, credentials and provider response bodies.

If no provider answers, the caller's deterministic fallback runs. Chat allows
messages that passed the local filter. This keeps chat available during
outages, though the local rules can miss contextual abuse. No database
connection or ball writer lock is held while waiting for a model.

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
5. `live.py` registers a queue before reading replay history in batches of
   250. It sends the history in order, drains buffered events and keeps using
   the same queue for live delivery. Only balls advance `last_sent_seq`.
   Reconnect using the last received ball's `seq` as `since`.

Each live event is encoded once. A separate writer for each viewer limits a
send to one second. A full 512-event queue or send timeout closes that socket
with code 1013. Uvicorn's native ping/pong heartbeat detects silent connections.
Disconnect cleanup updates `live.active_viewer_count(match_id)`.

On WebSocket connections, the sixth legal `ball` is followed by `over_scored`
(match, cycle, innings, over, runs and bucket) and `leaderboard` (matchId and
the ranked array). A `match_reset` with `cycle_id` and `first_seq` precedes the
first ball of a new cycle. These notifications are live only. After reconnecting,
refresh the leaderboard and personal picks over REST.

The simulator and live notifications currently run in one process. Multiple
workers would each start a simulator and have separate subscribers. Scaling
requires one designated writer and shared event distribution.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

The unit tests run without PostgreSQL. To include API and migration tests,
set `TEST_DATABASE_URL` to a test database where the account can
create schemas. With the Docker setup above, run these commands once the
database is ready.

```powershell
docker exec krikbuzz-db createdb -U krikbuzz krikbuzz_test
$env:TEST_DATABASE_URL = 'postgresql://krikbuzz:krikbuzz@127.0.0.1:5432/krikbuzz_test'
.\.venv\Scripts\python.exe -m pytest -q
```

Database tests create and remove isolated schemas. They cover permissions,
concurrent deliveries and picks, locks, scoring with extras, migration of
existing scores, cycle resets and chat history. WebSocket tests cover an
overlapping replay, deduplication, serialization, slow socket cleanup and chat
delivery. Chat tests include concurrent attempts and blocked messages. Provider
tests use mocked HTTP responses and require no API keys or credits.

## Remaining challenge work

AI commentary, match Q&A and the full mobile interface are still ahead.
