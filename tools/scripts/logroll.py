"""Roll a log file by day: the first run on a new day moves yesterday's log to <name>.YYYY-MM-DD.

Used by daily_sync.py (daily_sync.log, daily_sync_sub.log) and health_pass.py (health_history.log). The scripts are
short-lived processes started by Task Scheduler, so the roll happens when a run starts instead of at midnight.
Fails soft: if another run has the file open (Windows will not rename it) or anything else goes wrong, the log is left
alone and the run carries on; the next run tries again.
"""
import datetime
import glob
import os
import re
import time

_DATED = re.compile(r"\.(\d{4}-\d{2}-\d{2})$")


def roll_daily(path, keep_days=90, today=None):
    """Move `path` to `path.<date of its last write>` when that date is before today; delete dated copies older than
    keep_days. Returns the new name, or None when nothing was rolled."""
    today = today or datetime.date.today()
    rolled = None
    try:
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            day = datetime.date.fromtimestamp(os.path.getmtime(path))
            if day < today:
                dest = "%s.%s" % (path, day.isoformat())
                n = 1
                while os.path.exists(dest):                 # a rolled copy for that day already exists: never overwrite it
                    n += 1
                    dest = "%s.%s.%d" % (path, day.isoformat(), n)
                os.replace(path, dest)
                rolled = dest
    except OSError:
        pass
    try:
        cutoff = time.time() - keep_days * 86400
        for old in glob.glob(glob.escape(path) + ".*"):
            base = re.sub(r"\.\d+$", "", old[len(path):].lstrip("."))     # "2026-12-25" or "2026-12-25.2" -> date part
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", base) and os.path.getmtime(old) < cutoff:
                os.remove(old)
    except OSError:
        pass
    return rolled
