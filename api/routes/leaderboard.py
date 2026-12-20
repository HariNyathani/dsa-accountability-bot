"""
Leaderboard API endpoints.

GET /leaderboard               — default (streak-sorted) leaderboard
GET /leaderboard/streaks       — sorted by current streak
GET /leaderboard/consistency   — sorted by consistency %
"""

import asyncio
import logging
from typing import Optional

from fastapi import APIRouter, Depends, Query

from api.middleware.cache import cached_route
from api.middleware.cache_headers import PublicCache, public_cache
from api.schemas.common import APIResponse
from api.schemas.leaderboard import LeaderboardEntry, LeaderboardResponse
from db import database

logger = logging.getLogger("dsa_bot.api.leaderboard")

router = APIRouter(prefix="/leaderboard", tags=["Leaderboard"])

# Valid sort keys matching existing leaderboard_handler.SORT_KEYS
_VALID_SORTS = {"streak", "longest", "consistency", "posts", "days"}
_SORT_KEY_MAP = {
    "streak": "current_streak",
    "longest": "longest_streak",
    "consistency": "consistency",
    "posts": "total_messages",
    "days": "days_posted",
}


async def public_rankings(context: PublicCache | None) -> dict:
    """Share only overlapping anonymous reads. Route caches own freshness."""
    if context is None:
        return await database.get_leaderboard_data()
    state = context.state
    task = getattr(state, "pending_rankings", None)
    if task is None or task.done():
        task = asyncio.create_task(database.get_leaderboard_data())
        state.pending_rankings = task

        def release(done):
            if state.pending_rankings is done:
                state.pending_rankings = None
            if not done.cancelled():
                done.exception()  # The last waiter might have disconnected.

        task.add_done_callback(release)
    return await asyncio.shield(task)


async def _build_leaderboard(sort_by: str, limit: int, context: PublicCache | None) -> LeaderboardResponse:
    """Shared leaderboard builder reusing database.get_leaderboard_data()."""
    result = await public_rankings(context)
    total_registered = result["total_registered_users"]
    data = result["rankings"]

    sort_key = _SORT_KEY_MAP.get(sort_by, "current_streak")
    data = sorted(data, key=lambda x: x.get(sort_key, 0), reverse=True)

    active_streaks = len(data)  # every row already has streak >= 1
    entries = []

    for rank, entry in enumerate(data[:limit], start=1):
        entries.append(
            LeaderboardEntry(
                rank=rank,
                user_id=str(entry["user_id"]),
                discord_username=entry.get("discord_username"),
                username=entry.get("username"),
                current_streak=entry.get("current_streak", 0),
                longest_streak=entry.get("longest_streak", 0),
                consistency_pct=entry.get("consistency", 0.0),
                total_messages=entry.get("total_messages", 0),
                days_posted=entry.get("days_posted", 0),
            )
        )

    return LeaderboardResponse(
        sort_by=sort_by,
        total_users=total_registered,
        active_streaks=active_streaks,
        entries=entries,
    )


# ── Default ──────────────────────────────────────────────────────────────────

@router.get("", response_model=APIResponse[LeaderboardResponse])
@router.get(
    "/",
    response_model=APIResponse[LeaderboardResponse],
    summary="Get leaderboard",
    description="Returns the leaderboard sorted by the specified criterion. "
                "Valid sort values: streak, longest, consistency, posts, days.",
)
@cached_route()
async def get_leaderboard(
    sort_by: str = Query("streak", description="Sort criterion"),
    limit: int = Query(25, ge=1, le=100, description="Max entries to return"),
    _cache: PublicCache | None = Depends(public_cache),
):
    if sort_by not in _VALID_SORTS:
        sort_by = "streak"
    result = await _build_leaderboard(sort_by, limit, _cache)
    return APIResponse(data=result)


# ── Convenience Aliases ──────────────────────────────────────────────────────

@router.get(
    "/streaks",
    response_model=APIResponse[LeaderboardResponse],
    summary="Leaderboard by streaks",
    description="Shortcut for leaderboard sorted by current streak.",
)
@cached_route()
async def leaderboard_streaks(
    limit: int = Query(25, ge=1, le=100),
    _cache: PublicCache | None = Depends(public_cache),
):
    return APIResponse(data=await _build_leaderboard("streak", limit, _cache))


@router.get(
    "/consistency",
    response_model=APIResponse[LeaderboardResponse],
    summary="Leaderboard by consistency",
    description="Shortcut for leaderboard sorted by consistency percentage.",
)
@cached_route()
async def leaderboard_consistency(
    limit: int = Query(25, ge=1, le=100),
    _cache: PublicCache | None = Depends(public_cache),
):
    return APIResponse(data=await _build_leaderboard("consistency", limit, _cache))
