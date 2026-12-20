from datetime import datetime, timedelta, timezone

import pytest

from db import database as db
from tests.test_account_boundaries import sign_in
from tests.test_atomic_submissions import UID
from utils import time_utils


@pytest.mark.usefixtures("separate_accounts")
@pytest.mark.parametrize("zone,end", [("Pacific/Kiritimati", "2024-03-01"),
                                      ("America/Los_Angeles", "2024-02-29")])
async def test_365_owner_dates_including_leap_day(client, monkeypatch, zone, end):
    await db.register_user(UID, "fixture", timezone=zone)
    instant = datetime(2024, 2, 29, 10, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(time_utils, "now", lambda tz: instant.astimezone(time_utils.get_tz(tz)))
    sign_in(client, "cookie", UID)
    with db.db_manager.get_connection() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO progress_logs (user_id, channel_id, posted_at, log_date, topics, message_type)
                       SELECT %s, 0, now(), %s::date + i, 'Arrays',
                              CASE WHEN i IN (-365,-364,1) THEN 'rest' ELSE 'done' END
                       FROM generate_series(-366,2) i""", (UID, end))
    data = (await client.get(f"/users/{UID}/heatmap")).json()["data"]
    days = [(datetime.fromisoformat(end) - timedelta(days=i)).date().isoformat() for i in range(365)]
    assert data["window_end"] == end and data["active_days"] == 365
    assert data["rest_dates"] == [days[-1]]
    assert data["dates"] == dict.fromkeys(days[:-1], 1)
