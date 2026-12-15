import os
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Request
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")]


class CallEvent(BaseModel):
    event_id: Identifier
    call_id: Identifier
    status: Literal["initiated", "ringing", "in-progress", "completed", "failed"]
    timestamp: AwareDatetime
    metadata: dict = Field(default_factory=dict)

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "event_id": "evt_abc123",
                    "call_id": "call_xyz",
                    "status": "completed",
                    "timestamp": "2024-01-15T10:30:00Z",
                    "metadata": {},
                }
            ]
        },
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    with ConnectionPool(
        os.environ["DATABASE_URL"], min_size=1, max_size=8, kwargs={"row_factory": dict_row}
    ) as pool:
        pool.wait()
        app.state.pool = pool
        yield


app = FastAPI(title="Call Status API", lifespan=lifespan)


@app.post("/webhooks/calls", responses={409: {"description": "Event ID reused with different data"}})
def record_event(event: CallEvent, request: Request) -> dict[str, bool]:
    """Submit a provider event. Retrying the same event is safe."""
    params = event.model_dump()
    params["metadata"] = Jsonb(event.metadata)
    with request.app.state.pool.connection() as conn:
        inserted = conn.execute(
            """
            INSERT INTO events (event_id, call_id, status, occurred_at, metadata)
            VALUES (%(event_id)s, %(call_id)s, %(status)s, %(timestamp)s, %(metadata)s)
            ON CONFLICT (event_id) DO NOTHING
            """,
            params,
        )
        if inserted.rowcount:
            return {"duplicate": False}

        # A separate statement sees the winning concurrent insert at READ COMMITTED.
        identical = conn.execute(
            """
            SELECT 1 FROM events
            WHERE event_id = %(event_id)s AND call_id = %(call_id)s
              AND status = %(status)s AND occurred_at = %(timestamp)s AND metadata = %(metadata)s
            """,
            params,
        ).fetchone()
        if not identical:
            raise HTTPException(409, "Event ID already exists with different data")
        return {"duplicate": True}


@app.get("/calls/{call_id}", responses={404: {"description": "Unknown call"}})
def current_call(call_id: Identifier, request: Request) -> CallEvent:
    """Return the furthest lifecycle stage, breaking ties by event time and ID."""
    with request.app.state.pool.connection() as conn:
        row = conn.execute(
            """
            SELECT event_id, call_id, status, occurred_at AS timestamp, metadata
            FROM events
            WHERE call_id = %s
            ORDER BY CASE status
                WHEN 'initiated' THEN 1
                WHEN 'ringing' THEN 2
                WHEN 'in-progress' THEN 3
                ELSE 4
            END DESC, occurred_at DESC, event_id DESC
            LIMIT 1
            """,
            (call_id,),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Call not found")
    return CallEvent(**row)
