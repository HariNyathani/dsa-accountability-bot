import json
from statistics import median
from time import perf_counter

import pytest

from db import database as db
from tests.test_account_boundaries import sign_in
from tests.test_atomic_submissions import UID


@pytest.mark.usefixtures("separate_accounts")
async def test_weighted_history(client):
    await db.register_user(UID, "fixture")
    sign_in(client, "cookie", UID)
    with db.db_manager.get_connection() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO progress_logs
            (user_id, channel_id, posted_at, log_date, topics, message_content, message_type,
             is_review, parsed_fields)
            SELECT %s, 1, now()+i*interval '1 second', CURRENT_DATE - (i/5), 'Arrays', repeat('x',500),
                   CASE i%%5 WHEN 0 THEN 'rest' WHEN 1 THEN 'plan' ELSE 'done' END,
                   i%%5=2, CASE WHEN i%%5=3 THEN NULL ELSE
                   '{"log":[{"question_count":2,"leetcode_topics":"Arrays, Arrays, Trees",
                               "leetcode_difficulty":"Medium"}]}'::jsonb END
            FROM generate_series(1,5000) i""", (UID,))
    times = []
    for _ in range(5):
        start = perf_counter()
        response = await client.get(f"/users/{UID}/dashboard-aggregate")
        times.append(1000 * (perf_counter() - start))
        assert response.status_code == 200
        data = response.json()["data"]
    print("median_ms", round(median(times), 1), json.dumps(data, sort_keys=True))
    assert data["difficulty"]["medium"] == 4000
    assert data["difficulty"]["unknown"] == 1000
    assert data["topics"]["total_mentions"] == 9000
    assert data["stats"]["total_messages"] == 5000
