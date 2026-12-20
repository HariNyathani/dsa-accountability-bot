"""Replay successful client saves under the same per-user lock as the writes."""
from functools import wraps
from hashlib import sha256
import json
from uuid import UUID

from fastapi import Header, HTTPException

from db import database


def request_id(idempotency_key: UUID | None = Header(default=None)) -> UUID | None:
    return idempotency_key


def receipted(kind):
    def decorate(handler):
        @wraps(handler)
        async def submit(*args, **kwargs):
            key = kwargs.get("submission_id")
            if key is None:  # Legacy clients do not have a reliable action identity.
                return await handler(*args, **kwargs)
            uid = kwargs["user_id"]  # require_auth, never a body field
            body = kwargs.get("request")
            payload = body.model_dump(mode="json") if body is not None else {}
            digest = sha256(json.dumps([kind, payload], sort_keys=True,
                                      separators=(",", ":")).encode()).digest()

            async def save():
                with database.db_manager.get_connection() as conn, conn.cursor() as cur:
                    cur.execute(
                        "SELECT request_hash, result FROM submission_receipts "
                        "WHERE user_id = %s AND request_id = %s", (uid, str(key)),
                    )
                    receipt = cur.fetchone()
                    if receipt:
                        if bytes(receipt[0]) != digest:
                            raise HTTPException(409, "Request ID already used for a different submission.")
                        return receipt[1]

                    result = await handler(*args, **kwargs)
                    # Persist only the response contract, never raw input, notes or credentials.
                    cur.execute(
                        "INSERT INTO submission_receipts (user_id, request_id, request_hash, result) "
                        "VALUES (%s, %s, %s, %s::jsonb)",
                        (uid, str(key), digest, result.model_dump_json()),
                    )
                    return result

            return await database.run_submission(uid, save)

        return submit
    return decorate
