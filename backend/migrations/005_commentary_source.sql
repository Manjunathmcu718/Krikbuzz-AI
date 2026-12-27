-- Historical rows have unknown provenance. Only new commentary writes set this.
ALTER TABLE balls ADD COLUMN IF NOT EXISTS commentary_source TEXT
    CHECK (commentary_source IN ('model', 'fallback', 'no_viewers'));
