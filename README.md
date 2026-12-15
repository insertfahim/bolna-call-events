# Call status webhooks

[![Integration tests](https://github.com/insertfahim/bolna-call-events/actions/workflows/test.yml/badge.svg)](https://github.com/insertfahim/bolna-call-events/actions/workflows/test.yml)

A FastAPI service backed by PostgreSQL 17. If a provider sends `completed`, then a delayed `in-progress`, then retries `completed`, the call stays **completed** and the database holds two events.

## Run locally

With Docker and Compose v2 installed, run from the repository root.

```sh
docker compose up --build --wait
```

Open [Swagger UI](http://localhost:8000/docs) or try the sequence below.

```sh
for phase in completed in-progress completed; do
  curl -sS http://localhost:8000/webhooks/calls \
    -H 'Content-Type: application/json' \
    -d "{\"event_id\":\"evt_$phase\",\"call_id\":\"call_xyz\",\"status\":\"$phase\",\"timestamp\":\"2024-01-15T10:30:00Z\",\"metadata\":{}}"
  echo
done
curl -sS http://localhost:8000/calls/call_xyz
```

On a fresh volume, expect `duplicate` to be `false`, `false`, then `true`. The GET returns the entire winning event, including its metadata. Unknown calls return 404. Invalid input returns 422. Use IDs with 1–128 ASCII letters, digits, underscores or hyphens, and timestamps with a UTC offset or Z. Metadata defaults to an empty object.

Run `docker compose run --rm --build tests` for the HTTP integration suite. It writes unique test calls to the running database. Stop with `docker compose down`. Data persists across restarts. PostgreSQL loads `schema.sql` only on first initialization.

## Why one table works

**Retries.** Each provider event has a globally unique, immutable `event_id`. PostgreSQL enforces that assumption with a primary key. Concurrent inserts use `ON CONFLICT DO NOTHING`. A retry compares the stored fields, including JSONB metadata and the timestamp instant. Identical deliveries receive 200. Reusing an ID with different data returns 409 and leaves the original intact.

**Ordering.** Reads select one event using three keys, in descending priority.

1. Furthest stage reached, from `initiated` → `ringing` → `in-progress` → `completed` or `failed`. A skewed clock cannot reopen a finished call.
2. Latest provider timestamp within that stage. Both terminal outcomes have equal rank, so a newer terminal correction can win.
3. Lexicographically greatest event ID under C collation. This makes exact ties reproducible. A provider sequence number would give a more meaningful tie-breaker.

The index on `call_id` keeps reads scoped to one call. With a handful of events per call, sorting on read keeps writes simple and avoids synchronizing a second state table. Storage grows with every unique event.

## Scope

This assumes globally unique call IDs and a single lifecycle per call. The local API has no authentication. Use synthetic data only. With more time, I would verify provider signatures against the raw request body before accepting events so forged updates cannot change a call.
