"""Per-participant http.log and traces (opt-in).

Only active when the env var PARTICIPANT_LOGS_DIR is set (an absolute folder)
AND the request carries a valid X-Participant-Id header. Then the request's http log lines go to
$PARTICIPANT_LOGS_DIR/p<ID>/backend/http.log and its traces to .../p<ID>/backend/traces/.
Unset (the Docker setup) or no valid header: the shared backend/logs files, as before.
"""

from __future__ import annotations

import contextvars
import logging
import os
import re
import threading
from pathlib import Path

HEADER = "x-participant-id"

current_participant: contextvars.ContextVar[int | None] = contextvars.ContextVar("current_participant", default=None)

_ID_RE = re.compile(r"^[0-9]{1,4}$")
_lock = threading.Lock()
_loggers: dict[tuple[int, str], logging.Logger] = {}


def parse_participant(value: str | None) -> int | None:
    """The participant ID from the header value, or None if missing or not 1..9999 digits."""
    if not value or not _ID_RE.match(value):
        return None
    pid = int(value)
    return pid if pid >= 1 else None


def participant_dir(pid: int | None) -> Path | None:
    """<PARTICIPANT_LOGS_DIR>/p<ID>/backend, or None when the split is off or there is no participant."""
    if pid is None:
        return None
    root = os.environ.get("PARTICIPANT_LOGS_DIR")
    if not root:
        return None
    return Path(root) / f"p{pid}" / "backend"


def http_logger_for(pid: int | None) -> logging.Logger:
    """The shared "http" logger, or a per-participant one writing <dir>/http.log (never reaches the shared one)."""
    d = participant_dir(pid)
    if d is None:
        return logging.getLogger("http")
    key = (pid, str(d))
    with _lock:
        lg = _loggers.get(key)
        if lg is None:
            d.mkdir(parents=True, exist_ok=True)
            lg = logging.getLogger(f"http.p{pid}")
            # No rotation: only http.log is collected, so a rotated-away file would be missed.
            handler = logging.FileHandler(d / "http.log", encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
            for old in lg.handlers:
                old.close()
            lg.handlers = [handler]
            lg.setLevel(logging.DEBUG)
            lg.propagate = False
            _loggers[key] = lg
        return lg
