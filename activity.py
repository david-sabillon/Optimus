"""Registro común de Optimus. Una línea JSON por evento, compartida entre procesos."""
import json
import os
import re
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fcntl import LOCK_EX, flock

LOG_PATH = Path(os.environ.get("OPTIMUS_LOG_PATH") or Path(__file__).with_name("activity.log")).resolve()
MAX_BYTES = 5 * 1024 * 1024
BACKUPS = 5
MADRID = ZoneInfo("Europe/Madrid")
_context = ContextVar("activity", default={})


@contextmanager
def context(**fields):
    token = _context.set(_context.get() | fields)
    try:
        yield
    finally:
        _context.reset(token)


def _console(line, stream):
    # systemd recoge la salida de ambos servicios incluso sin una terminal interactiva.
    try:
        print(line, file=stream, flush=True)
    except (OSError, ValueError):
        pass


def event(action, level="INFO", **fields):
    """Un fallo de disco no debe provocar que se reintente una orden ya aceptada."""
    try:
        record = {"fecha": datetime.now(MADRID).isoformat(timespec="seconds"),
                  "nivel": level, "evento": action, **_context.get(), **fields}
        line = json.dumps(record, ensure_ascii=False, default=str)
        line = re.sub(r"https?://[^\s\"]+", "[URL omitida]", line)
        _console(line, sys.stdout)
        with open(f"{LOG_PATH}.lock", "a") as lock:
            flock(lock, LOCK_EX)
            if LOG_PATH.exists() and LOG_PATH.stat().st_size >= MAX_BYTES:
                for i in range(BACKUPS, 0, -1):
                    old = Path(f"{LOG_PATH}.{i - 1}") if i > 1 else LOG_PATH
                    if old.exists():
                        old.replace(f"{LOG_PATH}.{i}")
            fd = os.open(LOG_PATH, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as file:
                if os.fstat(fd).st_mode & 0o077:
                    os.fchmod(fd, 0o600)
                file.write(line + "\n")
    except (OSError, ValueError, TypeError) as error:
        _console(f"Registro no disponible ({type(error).__name__}): {action}", sys.stderr)
