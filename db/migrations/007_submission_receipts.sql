-- Apply as the trusted backend table owner before enabling keyed clients.
-- No history backfill. Keep receipts for the life of the account.
CREATE TABLE IF NOT EXISTS submission_receipts (
    user_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    request_id UUID NOT NULL,
    request_hash BYTEA NOT NULL CHECK (octet_length(request_hash) = 32),
    result JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, request_id)
);
-- Only the trusted owner should see receipts, including on exposed schemas.
ALTER TABLE submission_receipts ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON submission_receipts FROM PUBLIC;
