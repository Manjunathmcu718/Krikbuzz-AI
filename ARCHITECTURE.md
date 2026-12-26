# Krikbuzz Live architecture

## Components and flow

```text
React/PWA <--> HTTP and WebSocket <--> FastAPI (Railway) <--> PostgreSQL (Supabase)
Simulator -> persisted ball -> in-memory WebSocket hub -> connected fans
Ball -> async commentary task -> configured LLM or template fallback -> commentary update
PWA -> cached scorecard for offline viewing
```

The API serves authentication, scorecard, predictions, chat and grounded match questions. Signup creates a fan; admin endpoints require the admin role. JWT Bearer tokens protect authenticated operations.

## Data model

`users` stores identity, password hash and role. `matches` holds teams, current innings and cycle. `balls` records each delivery, runs, extras, wicket, players and commentary; `(match_id, seq)` is unique. Legal-ball counts drive overs.

`predictions` relates a user to match, cycle, innings and over; its unique key is `(user_id, match_id, cycle_id, innings, over_num)`. Picks lock when the over starts; exact and adjacent buckets score 10 and 3 points. `chat_messages` records match chat; `innings_summaries` stores three highlights per match/cycle/innings. Migrations define the schema.

## Reconnect and grounding

A reconnecting fan supplies its last monotonic `seq` via `since`. The server buffers live events while querying missed balls, replays them and deduplicates overlap before the live tail. The live test replayed 4/4 after 12 seconds offline with no gaps or duplicates; the replay overlap unit test passed.

Match-question context is computed from database statistics and supplied to a grounding prompt and validator. Unsupported answers fall back to refusal. Commentary is asynchronous and throttled to at most one generation per 15 seconds, with a 30-second provider cooldown after 429/503. Template fallback keeps the feed usable; one Gemini-generated line was accepted, persisted and shown in the feed at seq 91333; sustained reliability remains unverified.

## Trade-offs and scaling

The single-replica, in-memory hub and rate limiter are simple but do not coordinate across instances. At 100,000 fans, hub fan-out, the event loop and database workload would be pressure points. A next step is Redis pub/sub across instances, horizontal WebSocket fan-out, read replicas and a decoupled simulator; this is a proposal, not an implemented feature. Cached offline scorecards can be stale until reconnection.
