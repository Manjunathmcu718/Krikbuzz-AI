CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'fan' CHECK (role IN ('fan', 'admin')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS matches (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    team_a TEXT NOT NULL,
    team_b TEXT NOT NULL,
    max_overs INT NOT NULL DEFAULT 5 CHECK (max_overs > 0),
    current_innings INT NOT NULL DEFAULT 1 CHECK (current_innings IN (1, 2)),
    status TEXT NOT NULL DEFAULT 'live',
    cycle_id INT NOT NULL DEFAULT 1 CHECK (cycle_id > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS balls (
    id BIGSERIAL PRIMARY KEY,
    match_id TEXT NOT NULL REFERENCES matches(id),
    seq INT NOT NULL CHECK (seq > 0),
    cycle_id INT NOT NULL CHECK (cycle_id > 0),
    innings INT NOT NULL CHECK (innings IN (1, 2)),
    over_num INT NOT NULL CHECK (over_num >= 0),
    ball_in_over INT NOT NULL,
    is_legal BOOLEAN NOT NULL,
    extra_type TEXT CHECK (extra_type IN ('wide', 'noball')),
    runs_off_bat INT NOT NULL CHECK (runs_off_bat >= 0),
    extra_runs INT NOT NULL CHECK (extra_runs >= 0),
    total_runs INT NOT NULL CHECK (total_runs = runs_off_bat + extra_runs),
    is_wicket BOOLEAN NOT NULL,
    batsman TEXT NOT NULL,
    bowler TEXT NOT NULL,
    commentary TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (match_id, seq),
    CHECK (
        (is_legal AND ball_in_over BETWEEN 1 AND 6 AND extra_type IS NULL)
        OR (NOT is_legal AND ball_in_over = 0 AND extra_type IS NOT NULL)
    )
);

CREATE INDEX IF NOT EXISTS balls_cycle_idx ON balls (match_id, cycle_id, seq);

CREATE TABLE IF NOT EXISTS predictions (
    id BIGSERIAL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id),
    match_id TEXT NOT NULL REFERENCES matches(id),
    innings INT NOT NULL CHECK (innings IN (1, 2)),
    over_num INT NOT NULL CHECK (over_num >= 0),
    bucket TEXT NOT NULL CHECK (bucket IN ('0-5', '6-10', '11+')),
    points INT,
    scored BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, match_id, innings, over_num)
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id BIGSERIAL PRIMARY KEY,
    match_id TEXT NOT NULL REFERENCES matches(id),
    user_id UUID NOT NULL REFERENCES users(id),
    user_name TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
