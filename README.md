# Krikbuzz Live

The backend runs a simulated India vs Australia match. Fans can follow the
live score and commentary, ask about match statistics, read innings highlights,
predict over totals, chat and compete on a leaderboard.
An admin can bowl an extra delivery on demand. The React match centre works
on phones and desktops and keeps the latest scorecard available offline.

[Open the live match](https://krikbuzz-ai-production.up.railway.app) · [Architecture](ARCHITECTURE.md) · [Run locally](#setup-from-a-fresh-clone)

## Live deployment and verification

The screenshots show the same Railway delivery in desktop and mobile Chrome.

| Desktop | Mobile |
| --- | --- |
| [![Desktop feed and scorecard](docs/screenshots/desktop.png)](docs/screenshots/desktop.png) | [![Mobile feed](docs/screenshots/mobile.png)](docs/screenshots/mobile.png) |

### Results on 27 December 2026

| Check | Observed result |
| --- | --- |
| Local PostgreSQL and API tests | **77/77 passed**, no skips. The earlier 62/62 run preceded the new coverage. |
| Frontend | **5/5 passed** |
| Local HTTP contract | **20/20 passed**, including admin login and simulation |
| Railway HTTP contract | **18 passed, 2 failed**. The runner lacked production admin credentials. Admin login and authorized simulation remain unverified. Anonymous and fan simulation returned 401 and 403. |
| Railway simulator | Sequences 125197–125297, **0/100** stored intervals over 3 seconds. Median 2.000030 s, maximum 2.794401 s. |
| Railway commentary | **101/101** had text. 38 fresh model responses, 38 unused model alternatives, 25 deterministic fallbacks. All 101 had viewers. |
| Offline PWA | In a 390 × 844 Chrome viewport, an [offline reload](docs/screenshots/offline.png) restored 17/2 and 13 deliveries. Reconnect resumed from 125142 and reached 125146 with no page errors. |
| Voice Ask | Simulated speech, permission denial and unsupported browsers passed. The deployed API answered a submitted transcript. Physical phone microphone testing remains open. |

The Railway measurements above and below cover build `e64fe72`. The subsequent
wording change prefers less recently used alternatives. The WebSocket test
measures arrival spread from the first viewer receiving each ball.

| Ball seq | Clients | Min ms | p50 ms | p95 ms | Max ms | Result |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| 125165 | 50/50 | 0.00 | 11.79 | 20.71 | 20.77 | PASS |
| 125166 | 50/50 | 0.00 | 10.87 | 573.82 | 576.36 | PASS |
| 125167 | 50/50 | 0.00 | 8.88 | 14.86 | 15.54 | PASS |
| 125176 | 50/50 | 0.00 | 6.50 | 13.27 | 15.14 | PASS |

After 12 seconds offline, the viewer resumed from 125167 and replayed
**6/6** deliveries (125168–125173) in order with zero gaps or duplicates.
All four measured live deliveries met the 1,000 ms spread target.

### How AI helped build and verify this project

Codex helped implement the simulator, replay queue, AI validation and tests.
The verification scripts exercise the HTTP contract and 50 simultaneous
viewers. A browser test checked the saved offline score against the displayed
score and confirmed that reconnect resumed at the saved sequence.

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
   The simulator defaults to 2 seconds per delivery. Larger values are capped
   at 2 seconds to leave headroom for database latency. Changing the admin password in the file after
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

Open [the development app](http://localhost:5173) or [the API docs](http://127.0.0.1:8000/docs).
Vite proxies `/api` and `/ws` to FastAPI. Development skips service worker registration.

## Serve the production build locally

After steps 1–3, run the following from the repository root. If FastAPI is
already running, skip the final command.

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run build
Set-Location ..
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Open [Krikbuzz Live](http://127.0.0.1:8000/). FastAPI serves `frontend/dist`,
client routes, the API, docs and WebSocket on one origin. The browser chooses
`ws` or `wss` from the page protocol. If necessary, set `VITE_WS_URL` to an
absolute WebSocket URL ending in `/ws` before building. Keep all secrets on
the server.

## Deployment

Build from the repository root with `docker build -t krikbuzz-ai .`. Deploy
**one always-on replica** with WebSocket support and a health probe at
`/api/health`. Keep `--workers 1` and avoid overlapping replicas during
rollouts. Each process starts a simulator and owns its WebSocket hub and rate
limits. Additional processes would bowl extra deliveries and split fan updates.

Set secrets in the host's runtime environment. The image builds the frontend
for the same origin and excludes local environment files.

| Runtime variables | Configuration |
| --- | --- |
| `DATABASE_URL` | Required. Use a reachable PostgreSQL database with migration permissions. For [Supabase Session mode](https://supabase.com/docs/guides/database/connecting-to-postgres#shared-pooler-session-mode), use port `5432`, URL-encode the password and append `?sslmode=require`. |
| `JWT_SECRET` | Required. Keep a strong random value stable across restarts. |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | Required. Startup seeds the admin only when the email is absent. |
| `PORT`, `DEMO_BALL_INTERVAL_SEC` | Optional. Default port `8000`. Delivery interval defaults to `2` seconds and is capped at `2`. |
| `GEMINI_API_KEY`, `GEMINI_MODEL`, `MISTRAL_API_KEY`, `MISTRAL_MODEL`, `OPENROUTER_API_KEY`, `OPENROUTER_MODEL`, `GROQ_API_KEY`, `GROQ_MODEL` | Optional. Incomplete pairs are skipped. Deterministic fallbacks work without credentials. |

**Proxy trust matters.** The container uses `--proxy-headers` and
`--forwarded-allow-ips="*"`. Restrict inbound traffic to a [trusted reverse
proxy](https://uvicorn.dev/deployment/#trust-everything) that replaces incoming
`X-Forwarded-For` and `X-Forwarded-Proto` headers. Ask AI uses
`request.client.host` for its IP limit. Chat limits each user per match.
Reassess proxy trust if adding services that can reach the container over
Railway's internal network.

After deployment, set `ADMIN_EMAIL` and `ADMIN_PASSWORD` in your local shell
and replace the example host below. The [contract check](#end-to-end-checks-against-a-running-server)
creates persistent demo data. Record live performance metrics only from the
deployed HTTPS/WSS checks.

```powershell
.\.venv\Scripts\python.exe tests\contract_test.py --base-url https://your-host.example
.\.venv\Scripts\python.exe tests\load_test_ws.py --url wss://your-host.example
.\.venv\Scripts\python.exe tests\audit_demo.py --base-url https://your-host.example --intervals 300
```

The read-only audit checks stored delivery timestamps and counts commentary
sources. It excludes the newest 20 seconds to let background tasks finish.
It exits nonzero for a missing line, broken sequence or gap above three seconds.

## Try the match centre

- **Feed** shows the newest balls first. Expand Scorecard on a phone to view
  batting, bowling and runs per over. Use the arrow keys, Home or End on the
  tab bar to switch views.
- **Predict** labels overs 1 through 5 and sends the zero-based index from
  the server. Log in to make a pick or send a message in **Chat**. The
  session is saved in local storage. Log out on shared devices.
- **Ask AI** works without login. In a browser with speech recognition, click
  the microphone on localhost or HTTPS, allow access, and speak a question.
  Check the transcript and press Enter or the arrow to submit. Recognition
  may require internet access. Typing and quick questions work without a mic.
- **Offline scorecard** works on the production build. Visit once online and
  wait for a delivery. In Chrome DevTools, check Application → Service workers,
  set Network → Offline and reload normally. Look for “Offline — showing last
  saved score” and the saved deliveries and summaries. Return to Online to
  resume live updates. Use the browser's install option to add the app when
  offered.

The worker caches only the shell, icons, fonts and built assets. The browser
stores the current cycle's scorecard, balls and highlights separately in
local storage. It resumes at the latest `seq` and refreshes history and
summaries to cover missed events. Chat, predictions and questions require a
connection and are never queued offline.

## Try the API

| Request | Result |
| --- | --- |
| `GET /api/health` | `{"status":"ok"}` |
| `POST /api/auth/signup` | Send `email`, `password`, `name`. Returns a fan and token. Duplicate email returns 409. |
| `POST /api/auth/login` | Send `email`, `password`. Returns the user and a 24-hour JWT. Invalid credentials return 401. |
| `GET /api/matches` | Array of matches with a nested `scoreboard`, the current cycle's `first_seq` (null before play), `over_index_base`, `next_predictable_innings` and `next_predictable_over`. |
| `GET /api/matches/demo/balls?since=42` | All deliveries after 42 in order, including previous cycles. Omit `since` to start at 0. |
| `POST /api/matches/demo/simulate` | Returns the newly stored delivery. Requires an admin bearer token. Missing or invalid tokens return 401, fans receive 403. |
| `POST /api/matches/demo/predictions` | Requires a bearer token. Returns the saved pick with its server-assigned `cycle_id`. |
| `GET /api/matches/demo/predictions/me` | Requires a bearer token. Returns `{"predictions": [...]}` for the signed-in user, newest cycle first. |
| `GET /api/matches/demo/leaderboard` | Public array of `user_id`, `name`, `points`, `exact_hits` and `predictions_count`, ranked by points, then exact hits. |
| `GET /api/matches/demo/chat?limit=50` | Returns `{"messages": [...]}` with the most recent messages, oldest first. The limit defaults to 50 and is clamped to 1–100. |
| `POST /api/matches/demo/chat` | Requires a bearer token. Send `{"text":"What a classic cover drive!"}`. Returns the saved message with HTTP 201. |
| `POST /api/matches/demo/ask` | Public. Send `{"question":"Who is the top scorer?"}` and receive `{"answer":"..."}`. |
| `GET /api/matches/demo/summaries` | Public. Returns `{"summaries":[...]}` for the current cycle in innings order. Each entry has `cycle_id`, `innings`, `highlights` and `created_at`. |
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
| 4 | [Groq](https://console.groq.com/docs/openai) | `GROQ_API_KEY` | `GROQ_MODEL` |

`backend/app/llm.py` reuses one asynchronous HTTP client. Each configured
provider gets four seconds and up to three simultaneous requests. Busy
providers are skipped. For 429 and server errors, the client uses Retry-After,
a structured retry delay or a 30-second default. Transport errors pause a
provider for five seconds. HTTP 401, 403 and 404 pause it for five minutes. A timeout, HTTP error (including 429) or
invalid answer advances to the next provider. For chat, configured providers
receive the trimmed message and classification instructions. Logs omit chat
text, credentials and provider response bodies.

If no provider answers, the caller's deterministic fallback runs. Chat allows
messages that passed the local filter. This keeps chat available during
outages, though the local rules can miss contextual abuse. No database
connection or ball writer lock is held while waiting for a model.

## M6 commentary and G2 innings highlights

The simulator commits and broadcasts the ball first. It then schedules
background work with the exact deliveries through that ball. The task uses
the original cycle and sequence even if another delivery arrives or the demo
restarts before the model responds. FastAPI keeps task references and drains
them before closing the shared HTTP client and PostgreSQL pool.

- The commentary model receives only the two players, runs, extras, wicket
  flag and post-delivery score, wickets and overs. Every watched ball tries
  the provider chain. The app validates names, numbers, outcomes and length
  (25 words maximum) and publishes one line. It prefers less recent wording.
- The history endpoint exposes `commentary_source`. A fresh answer is
  `model`. If providers fail, `variant` uses an unused alternative for the
  same outcome with current names inserted and validated again. Each
  outcome keeps at most 12 spares. A deterministic line is `fallback` or
  `no_viewers`. Pending and historical rows can have a null source.
- A completed innings triggers three highlights covering the final score,
  top batting performance and bowling or run rate. The same rule handles
  the over limit, ten wickets and a successful chase. PostgreSQL stores one
  JSON array per match, cycle and innings. The summaries endpoint returns
  an empty array until the first summary is ready.
- With no connected viewers both automatic updates use deterministic text
  and save it without spending provider credits. A fan can still use
  `/ask` without a WebSocket connection.

The WebSocket sends `commentary` with `matchId`, `seq` and `text`. Update the
existing ball by sequence. A delayed line can arrive after the next delivery,
so only `ball` events advance the reconnect cursor. Replayed balls include
their stored `commentary`, which can be null while generation is pending.
The `innings_summary` event contains `matchId`, `cycle_id`, `innings` and exactly
three strings in `highlights`. Use the cycle ID to ignore late notifications
from a previous loop. Refresh `/summaries` on reconnect.

## Ask the Match

```powershell
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8000/api/matches/demo/ask' -ContentType 'application/json' -Body '{"question":"What is the current run rate?"}'
```

The endpoint accepts requests with or without a bearer token. Blank questions
and questions longer than 300 characters return 422. An unknown match returns
404. Each IP gets 15 uncached questions per 60 seconds. A 429 response includes
`Retry-After` in seconds.

1. PostgreSQL supplies a consistent view of the match and its current cycle.
   `match_stats.py` computes innings totals, batting and bowling figures, over
   breakdowns, recent wickets, the last ball, target and result. Match leaders
   include ties across both innings. Ask for the first, second or current
   innings to narrow the scope.
2. `ask.py` resolves a supported question to a verified fact. Try “Who took the
   most wickets?”, “What happened in the last over?” or “What is the score?”.
   Unsupported subjects such as weather, player biographies, past tournaments
   and future winners receive “I don't have that information in the current
   match record.” The English question patterns are deliberately conservative.
3. A configured model can rephrase the fact at temperature zero using the
   question and computed snapshot. Python handles the arithmetic. The numeric
   check compares decimal values, so `6.50` matches `6.5`. The answer must
   also preserve the relevant names and numbers in order. A value found
   elsewhere in the snapshot cannot replace the requested run total.
   If the response fails validation, the API returns the verified fact.
4. The in-memory cache holds 256 answers keyed by match, cycle, last ball
   sequence and the trimmed, lowercased question. Concurrent identical
   questions share one lookup. A new ball changes the cache key.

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

The simulator uses monotonic deadlines and reserves one of ten database
connections for timer writes. A slow leaderboard refresh runs independently
after scoring commits. PostgreSQL outages can still cause longer intervals.

The simulator and live notifications currently run in one process. Multiple
workers would each start a simulator and have separate subscribers. Scaling
requires one designated writer and shared event distribution.

## Tests

Build the frontend first to include the FastAPI static serving smoke test.
Run the JavaScript tests from the repository root with `npm.cmd --prefix frontend test`.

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
tests use mocked HTTP responses and require no API keys or credits. AI tests
exercise delayed commentary, zero viewers, unsupported questions, numerical
errors, ties, answer caching, innings endings and cycle isolation.

The frontend tests cover legal-ball counts, scoring, duplicate replays,
out-of-order commentary, offline snapshots and stale events after resets.

### End-to-end checks against a running server

From the repository root, use Python 3.11+ and the development requirements.
Both scripts print Markdown tables and exit nonzero on failure.

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
.\.venv\Scripts\python.exe tests\contract_test.py --base-url http://127.0.0.1:8000 --env-file .env
.\.venv\Scripts\python.exe tests\load_test_ws.py --url ws://127.0.0.1:8000
```

For HTTPS/WSS commands, see [Deployment](#deployment). The contract script also accepts
`--admin-email` and `--admin-password`. Prefer the environment so credentials
stay out of shell history. Explicit flags take precedence, followed by the
environment, then the optional `--env-file`.

The contract run changes the selected demo. It creates two unique fans, bowls
one admin delivery when authorized, submits a prediction and attempts six
clean public chat posts. These records remain after the run. Fan B sends five
concurrent clean messages, then checks that a sixth abusive attempt returns
429 before moderation.
If the final over is locked, the script waits for the next simulator cycle.

The WebSocket run requires no credentials. It measures three live deliveries
after all 50 viewers connect, then another after reconnect. Each latency is
relative to the first viewer receiving that ball. The 1000 ms limit applies
to the largest offset. The script disconnects one viewer for 12 seconds and
compares its replay with the server cursor and an uninterrupted viewer.
