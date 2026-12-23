CREATE INDEX IF NOT EXISTS chat_messages_recent_idx
    ON chat_messages (match_id, created_at DESC, id DESC);
