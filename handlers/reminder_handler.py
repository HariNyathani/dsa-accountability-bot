"""
Reminder handler — per-user scheduled checks.

Uses a single minutely ticker that checks ALL registered users against
their individual reminder schedules (in their own timezone).
Prevents duplicate reminders using daily_status flags.
"""

import logging
import discord

from db import database
from services.discord_service import send_dm
from services.email_service import send_reminder_email_to
from utils.time_utils import now as get_now

logger = logging.getLogger("dsa_bot.reminder_handler")


# One scheduler process. Keep the last attempted local date per user/stage
# even when delivery succeeded but acknowledgement could not be stored.
_attempts: dict[tuple[int, str], str] = {}
CATCH_UP_MINUTES = 5


async def check_all_reminders(bot: discord.Client):
    """
    Called every minute by the scheduler.
    Iterates over all active users and checks if any reminder should fire
    based on their personal schedule and timezone.
    """
    users = await database.get_all_active_users_with_settings()

    tracked = []
    for user in users:
        if not user.get("tracked_channel_id"):
            continue
        try:
            tracked.append((user["user_id"], get_now(user.get("timezone", "")).date().isoformat()))
        except Exception:
            logger.exception("Invalid reminder clock for %s", user["user_id"])
    await database.ensure_tracked_dates(tracked)
    for user in users:
        try:
            await _check_user_reminders(bot, user)
        except Exception as e:
            logger.error(
                f"Error checking reminders for user {user['user_id']}: {e}",
                exc_info=True,
            )


async def _check_user_reminders(bot: discord.Client, user: dict):
    """Check and fire reminders for a single user."""
    user_id = user["user_id"]
    user_tz = user.get("timezone", "")
    channel_id = user.get("tracked_channel_id", 0)

    # Skip users without a tracked channel
    if not channel_id:
        return

    current_time = get_now(user_tz)
    minute = current_time.hour * 60 + current_time.minute
    today = current_time.date().isoformat()

    for kind in ("warn", "final", "email"):
        hour, offset = user.get(kind + "_hour"), user.get(kind + "_minute")
        if hour is None or offset is None:
            continue
        delay = minute - (hour * 60 + offset)
        if not 0 <= delay <= CATCH_UP_MINUTES:
            continue
        key = (user_id, kind)
        if _attempts.get(key) == today:
            continue
        # A failed pre-send read is safe to retry on the next tick.
        streak = await database.get_streak(user_id) if kind == "final" else {}
        # Recheck posting immediately before a due send, including after
        # earlier recipients have taken time. Idle users need no status read.
        status = await database.get_daily_status(user_id, today)
        if status and (status["posted_flag"] or status[kind + "_sent"]):
            continue
        if _attempts.get(key) == today:
            continue
        # No await between the check and reservation. Do not blindly resend
        # an ambiguous Discord/SMTP outcome on every catch-up tick.
        _attempts[key] = today
        if kind == "warn":
            await _send_warn_reminder(bot, user_id, today)
        elif kind == "final":
            await _send_final_reminder(bot, user_id, today, streak.get("current_streak", 0))
        else:
            await _send_email_escalation(bot, user_id, user, today)


async def _send_warn_reminder(bot: discord.Client, user_id: int, today: str):
    """Send warning DM."""
    message = (
        "⏰ **DSA Progress Reminder**\n\n"
        f"Hey! You haven't posted your DSA progress today ({today}).\n"
        "You still have time before the deadline.\n\n"
        "Post your progress in the DSA channel now! 💪\n"
        "Even a short update counts."
    )

    sent = await send_dm(bot, user_id, message)
    if sent:
        await database.mark_reminder_sent(user_id, today, "warn")
        logger.info(f"Warning DM sent to {user_id}")
    else:
        logger.error(f"Failed to send warning DM to {user_id}")


async def _send_final_reminder(bot: discord.Client, user_id: int, today: str, current: int):
    """Send final alert DM."""

    message = (
        "🚨 **FINAL DSA Progress Alert**\n\n"
        f"You STILL haven't posted your progress today ({today}).\n"
        "**The deadline has arrived!**\n\n"
    )

    if current > 0:
        message += (
            f"⚠️ Your **{current}-day streak** is about to break!\n"
            "Don't lose your momentum.\n\n"
        )

    message += (
        "Post ANYTHING in the DSA channel right now:\n"
        "• What you studied\n"
        "• Problems solved\n"
        "• Even \"reviewed notes today\"\n\n"
        "**Next: email escalation if still no post.**"
    )

    sent = await send_dm(bot, user_id, message)
    if sent:
        await database.mark_reminder_sent(user_id, today, "final")
        logger.info(f"Final DM sent to {user_id}")
    else:
        logger.error(f"Failed to send final DM to {user_id}")


async def _send_email_escalation(bot: discord.Client, user_id: int, user: dict, today: str):
    """Send email escalation + DM."""
    email = user.get("email", "")

    # Send email if configured
    email_sent = False
    if email:
        email_sent = send_reminder_email_to(today, email)

    # Also send a DM
    dm_message = (
        "📧🚨 **EMAIL ESCALATION SENT**\n\n"
        f"You missed the deadline for {today}.\n"
    )
    if email_sent:
        dm_message += "An escalation email has been sent to your inbox.\n\n"
    else:
        dm_message += "No email configured — set one with `!setemail <email>`.\n\n"
    dm_message += (
        "Your streak will reset at midnight unless you post NOW.\n"
        "Every day matters. Stay accountable! 🎯"
    )

    dm_sent = await send_dm(bot, user_id, dm_message)

    if email_sent or dm_sent:
        await database.mark_reminder_sent(user_id, today, "email")
        logger.info(f"Email escalation for {user_id}: email={email_sent}, dm={dm_sent}")
    else:
        logger.error(f"All escalation channels failed for {user_id}")


# ── Legacy compat wrappers (no longer used by bot.py, kept for safety) ───────

async def check_10pm(bot: discord.Client):
    """Legacy — now handled by check_all_reminders."""
    await check_all_reminders(bot)

async def check_11pm(bot: discord.Client):
    """Legacy — now handled by check_all_reminders."""
    pass

async def check_1130pm(bot: discord.Client):
    """Legacy — now handled by check_all_reminders."""
    pass
