CREATE TABLE IF NOT EXISTS innings_summaries (
    match_id TEXT NOT NULL REFERENCES matches(id),
    cycle_id INT NOT NULL CHECK (cycle_id > 0),
    innings INT NOT NULL CHECK (innings IN (1, 2)),
    highlights JSONB NOT NULL CHECK (
        jsonb_typeof(highlights) = 'array' AND jsonb_array_length(highlights) = 3
    ),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (match_id, cycle_id, innings)
);
