"""Background worker.

Responsibilities:
  - Run the daily briefing at the configured time (default 07:30 Europe/Helsinki).
  - Poll the inbox every 5 minutes (cheap safety net even when push is set up).
"""
from __future__ import annotations

import logging
import signal
import time
from zoneinfo import ZoneInfo

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.briefing.generator import generate_and_send_briefing
from app.config import configure_logging, get_settings
from app.db import SessionLocal, init_db
from app.pipeline.router import process_inbox_for_user

log = logging.getLogger("app.worker")


def _run_briefing() -> None:
    settings = get_settings()
    db = SessionLocal()
    try:
        log.info("Scheduled briefing run for %s", settings.owner_email)
        result = generate_and_send_briefing(db, settings.owner_email)
        log.info("Briefing result: %s", result)
    except Exception:  # noqa: BLE001
        log.exception("Scheduled briefing failed")
    finally:
        db.close()


def _run_inbox_poll() -> None:
    settings = get_settings()
    db = SessionLocal()
    try:
        result = process_inbox_for_user(db, settings.owner_email)
        if result.get("processed"):
            log.info("Inbox poll processed %d items", result["processed"])
    except Exception:  # noqa: BLE001
        log.exception("Inbox poll failed")
    finally:
        db.close()


def main() -> None:
    configure_logging()
    init_db()
    settings = get_settings()
    tz = ZoneInfo(settings.timezone)

    scheduler = BlockingScheduler(timezone=tz)
    scheduler.add_job(
        _run_briefing,
        CronTrigger(hour=settings.briefing_hour, minute=settings.briefing_minute, timezone=tz),
        id="daily_briefing",
        replace_existing=True,
    )
    scheduler.add_job(
        _run_inbox_poll,
        IntervalTrigger(minutes=5),
        id="inbox_poll",
        replace_existing=True,
        next_run_time=None,  # don't run immediately on boot
    )

    def _graceful_shutdown(signum, _frame) -> None:  # noqa: ANN001
        log.info("Worker received signal %s — shutting down.", signum)
        scheduler.shutdown(wait=False)

    signal.signal(signal.SIGTERM, _graceful_shutdown)
    signal.signal(signal.SIGINT, _graceful_shutdown)

    log.info(
        "Worker started. Briefing daily at %02d:%02d %s; inbox poll every 5 min.",
        settings.briefing_hour,
        settings.briefing_minute,
        settings.timezone,
    )
    scheduler.start()


if __name__ == "__main__":
    main()
