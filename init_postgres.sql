CREATE TABLE IF NOT EXISTS users (
    user_id           BIGINT PRIMARY KEY,
    discord_username  TEXT,
    email             TEXT,
    timezone          TEXT DEFAULT 'Asia/Kolkata',
    is_active         INTEGER DEFAULT 1,
    created_at        TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS user_settings (
    user_id           BIGINT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    tracked_channel_id BIGINT DEFAULT 0,
    deadline_hour     INTEGER DEFAULT 23,
    deadline_minute   INTEGER DEFAULT 0,
    warn_hour         INTEGER DEFAULT 22,
    warn_minute       INTEGER DEFAULT 0,
    final_hour        INTEGER DEFAULT 22,
    final_minute      INTEGER DEFAULT 30,
    email_hour        INTEGER DEFAULT 23,
    email_minute      INTEGER DEFAULT 0,
    srs_enrolled      BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS progress_logs (
    id            SERIAL PRIMARY KEY,
    user_id       BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    channel_id    BIGINT NOT NULL,
    message_content TEXT,
    topics        TEXT,
    parsed_fields JSONB,
    posted_at     TIMESTAMP NOT NULL,
    log_date      DATE NOT NULL,
    message_type  TEXT DEFAULT 'progress',
    is_review     BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE INDEX IF NOT EXISTS idx_progress_logs_user_date ON progress_logs(user_id, log_date);

-- Security: one rest day per user per calendar date (P3-02 / Module 1)
CREATE UNIQUE INDEX IF NOT EXISTS idx_progress_one_rest_per_day
    ON progress_logs (user_id, log_date)
    WHERE message_type = 'rest';

CREATE TABLE IF NOT EXISTS daily_status (
    id                SERIAL PRIMARY KEY,
    user_id           BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    date              DATE NOT NULL,
    posted_flag       INTEGER DEFAULT 0,
    warn_sent         INTEGER DEFAULT 0,
    final_sent        INTEGER DEFAULT 0,
    email_sent        INTEGER DEFAULT 0,
    UNIQUE(user_id, date)
);

CREATE INDEX IF NOT EXISTS idx_daily_status_user_date ON daily_status(user_id, date);

CREATE TABLE IF NOT EXISTS streaks (
    user_id        BIGINT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    current_streak INTEGER DEFAULT 0,
    longest_streak INTEGER DEFAULT 0,
    last_post_date DATE
);

CREATE TABLE IF NOT EXISTS weekly_summaries (
    id                    SERIAL PRIMARY KEY,
    user_id               BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    week_start            DATE NOT NULL,
    week_end              DATE NOT NULL,
    days_posted           INTEGER DEFAULT 0,
    days_missed           INTEGER DEFAULT 0,
    consistency_percentage NUMERIC DEFAULT 0.0,
    total_messages        INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS leetcode_problems (
    question_id   BIGINT PRIMARY KEY,
    title         TEXT,
    title_slug    TEXT,
    difficulty    TEXT,
    topics        JSONB
);

-- ── Multi-Platform Support ──────────────────────────────────────────────────

-- Add platform column to progress_logs (backward-compatible)
ALTER TABLE progress_logs ADD COLUMN IF NOT EXISTS platform TEXT NOT NULL DEFAULT 'leetcode';
ALTER TABLE progress_logs ADD COLUMN IF NOT EXISTS is_review BOOLEAN NOT NULL DEFAULT FALSE;
CREATE INDEX IF NOT EXISTS idx_progress_logs_platform ON progress_logs(platform);
CREATE INDEX IF NOT EXISTS idx_progress_logs_user_date_new_solves
    ON progress_logs (user_id, log_date)
    WHERE is_review = FALSE;

-- Codeforces problem dataset
CREATE TABLE IF NOT EXISTS codeforces_problems (
    contest_id    INTEGER NOT NULL,
    problem_index TEXT NOT NULL,
    title         TEXT,
    rating        INTEGER,
    tags          JSONB,
    PRIMARY KEY (contest_id, problem_index)
);

-- ── Spaced-repetition revision bank (also defined in migration 002) ──────────
CREATE TABLE IF NOT EXISTS revision_bank (
    user_id         BIGINT      NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    problem_id      BIGINT      NOT NULL REFERENCES leetcode_problems(question_id) ON DELETE CASCADE,
    confidence_last INTEGER     NOT NULL DEFAULT 3 CHECK (confidence_last BETWEEN 1 AND 5),
    next_review_at  TIMESTAMPTZ NOT NULL,
    first_solved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_reviewed_at TIMESTAMPTZ,
    review_count    INTEGER     NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, problem_id)
);
CREATE INDEX IF NOT EXISTS idx_revision_bank_user_due
    ON revision_bank (user_id, next_review_at ASC);

-- ── Vanity Usernames (V4.0) ─────────────────────────────────────────────────

-- Nullable so existing users aren't affected.  Unique partial index allows
-- multiple NULLs (users who haven't claimed a handle yet) while preventing
-- duplicate non-null usernames.
ALTER TABLE users ADD COLUMN IF NOT EXISTS username TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username
    ON users(username) WHERE username IS NOT NULL;
