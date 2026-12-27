# Krikbuzz Live architecture

## Components and flow

```text
React/PWA <--> HTTP and WebSocket <--> FastAPI (Railway) <--> PostgreSQL (Supabase)
Simulator -> persisted ball -> in-memory WebSocket hub -> connected fans
Ball -> async commentary task -> configured LLM or template fallback -> commentary update
PWA -> cached scorecard for offline viewing
```

The API serves authentication, scorecard, predictions, chat and grounded match questions. Signup creates a fan. Admin endpoints require the admin role. JWT Bearer tokens protect authenticated operations.

## Data model

`users` stores identity, password hash and role. `matches` holds teams, current innings and cycle. `balls` records each delivery, runs, extras, wicket, players and commentary. `(match_id, seq)` is unique. Legal-ball counts drive overs.

`predictions` relates a user to match, cycle, innings and over. Its unique key is `(user_id, match_id, cycle_id, innings, over_num)`. Picks lock when the over starts. Exact and adjacent buckets score 10 and 3 points. `chat_messages` records match chat. `innings_summaries` stores three highlights per match/cycle/innings. Migrations define the schema.

## Reconnect and grounding

A reconnecting fan supplies its last monotonic `seq` via `since`. The server buffers live events while querying missed balls, replays them and deduplicates overlap before the live tail. See the [live measurements](README.md#live-deployment-and-verification) for the latest replay test.

Match-question context is computed from database statistics and supplied to a grounding prompt and validator. Unsupported answers fall back to refusal. Every watched ball starts an asynchronous commentary job after commit and fan-out. The model only receives the delivery facts and current score. Invalid answers advance to the next provider. The server validates an unused model alternative for the same outcome if available, then falls back to a deterministic sentence. The stored source distinguishes fresh, alternate, fallback and unwatched lines. With no viewers, automatic updates skip the providers.

The simulator uses a two-second monotonic schedule. One database connection is reserved for timer writes, leaving nine for requests and background jobs. The delivery and prediction scores commit together. A separate task refreshes the leaderboard and discards superseded results.

## Trade-offs and scaling

The single-replica, in-memory hub and rate limiter are simple but do not coordinate across instances. At 100,000 fans, hub fan-out, the event loop and database workload would be pressure points. A next step is Redis pub/sub across instances, horizontal WebSocket fan-out, read replicas and a decoupled simulator. These changes are future work. Cached offline scorecards can be stale until reconnection.
