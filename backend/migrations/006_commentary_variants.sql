-- A fresh model answer and an unused alternate from an earlier answer are distinct.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'balls'::regclass AND conname = 'balls_commentary_source_with_variants'
    ) THEN
        ALTER TABLE balls DROP CONSTRAINT IF EXISTS balls_commentary_source_check;
        ALTER TABLE balls ADD CONSTRAINT balls_commentary_source_with_variants
            CHECK (commentary_source IN ('model', 'variant', 'fallback', 'no_viewers'));
    END IF;
END $$;
