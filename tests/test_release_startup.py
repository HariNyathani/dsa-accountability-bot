from unittest.mock import AsyncMock

from db import database


async def test_release_only_verifies_existing_schema(app, monkeypatch):
    provision = AsyncMock(side_effect=AssertionError("unexpected startup DDL"))
    monkeypatch.setattr(database, "init_db", provision)
    async with app.router.lifespan_context(app):
        await database.verify_existing_schema()
    provision.assert_not_awaited()
