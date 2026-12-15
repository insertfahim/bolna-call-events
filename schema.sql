CREATE TABLE events (
    event_id text COLLATE "C" PRIMARY KEY,
    call_id text NOT NULL,
    status text NOT NULL CHECK (status IN ('initiated', 'ringing', 'in-progress', 'completed', 'failed')),
    occurred_at timestamptz NOT NULL,
    metadata jsonb NOT NULL
);

CREATE INDEX events_call_id_idx ON events (call_id);
