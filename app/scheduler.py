"""Daily scan at the time set in Settings, while the app is running.

If the computer was off or asleep at that time, the scan runs as soon as the app is up again the same day.
"""
import threading
import time
from datetime import datetime

from . import cvs, db, scan

CHECK_EVERY_SECONDS = 30
_started = False


def due(now: datetime, settings: dict) -> bool:
    if not settings.get("scan_enabled", True):
        return False
    today = now.date().isoformat()
    return now.strftime("%H:%M") >= settings.get("scan_time", "08:00") and settings.get("last_auto_scan") != today


def _loop():
    while True:
        try:
            now = datetime.now()
            # No CVs yet (a fresh install): nothing to score against, so wait until setup is done
            if due(now, db.get_settings()) and not scan.state["running"] and cvs.all_versions():
                db.set_setting("last_auto_scan", now.date().isoformat())
                scan.run_in_background()
        except Exception as e:          # never let the scheduler thread die
            print(f"[scheduler] {type(e).__name__}: {e}", flush=True)
        time.sleep(CHECK_EVERY_SECONDS)


def start():
    global _started
    if not _started:
        _started = True
        threading.Thread(target=_loop, name="daily-scan", daemon=True).start()
