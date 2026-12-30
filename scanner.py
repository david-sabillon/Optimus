"""Seguimiento Sprint compartido entre el ciclo de main y el panel."""

import sqlite3
from fcntl import flock, LOCK_EX
from contextlib import closing, contextmanager
from dataclasses import dataclass

from activity import event
from calculations import CANDLE_SECONDS
import market_store
from parameters_file import JSON_DIR
from trade_conditions import sprint_direction

DB_PATH = JSON_DIR / "sprint.sqlite3"


@dataclass(frozen=True)
class Signal:
    direction: str
    closed: bool
    notify: bool


@contextmanager
def database():
    with closing(sqlite3.connect(DB_PATH)) as db:
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE IF NOT EXISTS patterns (
                symbol TEXT NOT NULL,
                tail INTEGER NOT NULL,
                direction TEXT NOT NULL,
                detected INTEGER NOT NULL,
                activated INTEGER,
                phase TEXT NOT NULL,
                checked INTEGER NOT NULL,
                PRIMARY KEY (symbol, tail)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS monitoring
                ON patterns(symbol) WHERE phase != 'done';
        """)
        market_store.initialize(db)
        yield db


def monitored_symbols(db):
    return {row["symbol"] for row in db.execute("SELECT symbol FROM patterns WHERE phase != 'done'")}


@contextmanager
def pattern_transaction(db, symbol):
    """Publicar las transiciones solo tras confirmar la escritura en SQLite."""
    pending = []

    def record(action, **fields):
        pending.append((action, fields))

    with db:
        db.execute("BEGIN IMMEDIATE")
        yield record
    for action, fields in pending:
        event(action, simbolo=symbol, **fields)


@contextmanager
def entry_lock():
    """Serializa las entradas del panel y del bot sin bloquear las consultas del escáner."""
    with DB_PATH.with_suffix(".sqlite3.lock").open("a") as lock:
        flock(lock, LOCK_EX)
        yield


def missed_confirmation(pattern, bars):
    return pattern["checked"] < bars[0].start or any(
        bar.start > pattern["tail"] and bar.color == pattern["direction"]
        for bar in bars[:-2] if bar.start + CANDLE_SECONDS > pattern["checked"]
    )


def confirmation_phase(bars, tail, direction):
    if bars[-2].start > tail and bars[-2].color == direction:
        return "closed"
    if bars[-1].start > tail and bars[-1].color == direction:
        return "live"
    return "watch"


def current_direction(db, symbol, bars, now):
    """Valida la señal al pulsar sin consumir avisos ni adelantar el ciclo del escáner."""
    pattern = db.execute(
        "SELECT * FROM patterns WHERE symbol = ? AND phase != 'done'", (symbol,)
    ).fetchone()
    if not pattern or pattern["checked"] > now:
        return None
    if pattern["phase"] == "closed":
        return pattern["direction"] if pattern["checked"] >= bars[-1].start else None
    if missed_confirmation(pattern, bars):
        return None
    if confirmation_phase(bars, pattern["tail"], pattern["direction"]) != "watch":
        return pattern["direction"]
    return None


def evaluate(db, symbol, bars, now, settings, *, full_scan):
    """Actualiza A,B y C en una transacción. Solo la primera C reserva el aviso."""
    live = bars[-1]
    closed = bars[:-1]
    with pattern_transaction(db, symbol) as record:
        pattern = db.execute(
            "SELECT * FROM patterns WHERE symbol = ? AND phase != 'done'", (symbol,)
        ).fetchone()
        if pattern and pattern["checked"] > now:
            return None

        if pattern and pattern["phase"] == "closed":
            # Una confirmación cerrada se puede seleccionar durante el siguiente bloque 4H.
            if pattern["checked"] >= live.start:
                return Signal(pattern["direction"], closed=True, notify=False)
            finish(db, symbol)
            record("sprint.finalizado", motivo="confirmación vencida")
            pattern = None

        if pattern:
            # Tras una interrupción, no ejecutar una confirmación que ya quedó atrás.
            if missed_confirmation(pattern, bars):
                finish(db, symbol)
                record("sprint.finalizado", motivo="seguimiento interrumpido")
                pattern = None

        if not pattern:
            direction = sprint_direction(closed, settings) if full_scan else None
            if not direction:
                return None
            tail = closed[-1].start
            inserted = db.execute("""
                INSERT OR IGNORE INTO patterns(symbol, tail, direction, detected, phase, checked)
                VALUES (?, ?, ?, ?, 'watch', ?)
            """, (symbol, tail, direction, now, now))
            if not inserted.rowcount:
                return None
            record("sprint.ab", direccion=direction, cola=tail)
        else:
            tail, direction = pattern["tail"], pattern["direction"]

        phase = confirmation_phase(bars, tail, direction)
        active = phase != "watch"
        notify = active and (not pattern or pattern["activated"] is None)
        db.execute("""
            UPDATE patterns SET phase = ?, checked = ?, activated = COALESCE(activated, ?)
            WHERE symbol = ? AND tail = ?
        """, (phase, now, now if active else None, symbol, tail))
        if phase != (pattern["phase"] if pattern else "watch"):
            record("sprint.abc" if active else "sprint.vuelve_a_espera",
                  direccion=direction, cola=tail, fase=phase, primera=notify)
        if active:
            return Signal(direction, closed=phase == "closed", notify=notify)
        return None


def finish(db, symbol):
    db.execute("UPDATE patterns SET phase = 'done' WHERE symbol = ? AND phase != 'done'", (symbol,))


def snapshot(now, page=None):
    if not DB_PATH.exists():
        return {}, [], False
    with closing(sqlite3.connect(f"{DB_PATH.as_uri()}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        start = now - now % CANDLE_SECONDS
        signals = {}
        for row in db.execute("SELECT * FROM patterns WHERE phase != 'done'"):
            phase = row["phase"]
            if row["checked"] < start:
                if phase == "closed":
                    continue
                phase = "watch"
            signals[row["symbol"]] = {"phase": phase, "direction": row["direction"]}
        if page is None:
            return signals, [], False
        page_size = 50
        history = [dict(row) for row in db.execute("""
            SELECT symbol, detected AS event_time, 'a,b' AS kind, direction FROM patterns
            UNION ALL
            SELECT symbol, activated, 'a,b,c', direction FROM patterns WHERE activated IS NOT NULL
            ORDER BY event_time DESC, kind DESC, symbol
            LIMIT ? OFFSET ?
        """, (page_size + 1, (page - 1) * page_size))]
        return signals, history[:page_size], len(history) > page_size
