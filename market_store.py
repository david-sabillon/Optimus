"""Persistencia del universo dinámico en la misma base que los patrones."""
import json
import sqlite3
from contextlib import closing

from activity import event
from calculations import CANDLE_SECONDS
from config_storage import configuration_lock, read_config
from parameters_file import asset_path, create_dynamic_config


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS market_catalog (
            id INTEGER PRIMARY KEY, updated INTEGER NOT NULL, data TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS market_candles (
            symbol TEXT PRIMARY KEY, data TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS market_runs (
            checked INTEGER PRIMARY KEY, contracts INTEGER, liquid INTEGER,
            selected INTEGER, errors INTEGER, message TEXT
        );
        CREATE TABLE IF NOT EXISTS market_membership (
            symbol TEXT NOT NULL, joined INTEGER NOT NULL, last_selected INTEGER NOT NULL,
            retired INTEGER, checked INTEGER NOT NULL, eligible INTEGER NOT NULL,
            reason TEXT NOT NULL, metrics TEXT NOT NULL, managed_side TEXT,
            PRIMARY KEY(symbol, joined)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS current_membership
            ON market_membership(symbol) WHERE retired IS NULL;
    """)


def members(db):
    return {row["symbol"]: dict(row) for row in db.execute(
        "SELECT * FROM market_membership WHERE retired IS NULL ORDER BY last_selected DESC, symbol"
    )}


def entry_allowed(row, now):
    return bool(row["eligible"]) and row["checked"] // CANDLE_SECONDS == now // CANDLE_SECONDS


def set_managed(db, symbol, side):
    with db:
        db.execute("UPDATE market_membership SET managed_side=? WHERE symbol=? AND retired IS NULL",
                   (side, symbol))
    event("mercado.posicion_gestionada", simbolo=symbol, lado=side)


def publish(db, now, settings, selected, metrics, reasons, unknown, positions, total, liquid):
    """Una ausencia de datos no equivale a una baja. Publicar todo el ciclo de una vez."""
    current = members(db)
    for symbol in selected.keys() - current.keys():
        create_dynamic_config(symbol)

    changes = []
    watching = {r[0] for r in db.execute("SELECT symbol FROM patterns WHERE phase != 'done'")}
    with db:
        for symbol, values in selected.items():
            db.execute("""
                INSERT INTO market_membership
                    (symbol, joined, last_selected, checked, eligible, reason, metrics)
                VALUES (?, ?, ?, ?, 1, 'Seleccionado', ?)
                ON CONFLICT(symbol) WHERE retired IS NULL DO UPDATE SET
                    last_selected=excluded.last_selected, checked=excluded.checked,
                    eligible=1, reason='Seleccionado', metrics=excluded.metrics
            """, (symbol, now, now, now, json.dumps(values, allow_nan=False)))

        for symbol in current.keys() - selected.keys():
            row = current[symbol]
            expired = now - row["last_selected"] >= settings.market_grace_hours * 3600
            reason = reasons.get(symbol, "Fuera de la selección")
            keep = (not expired or symbol in watching or symbol in unknown or row["managed_side"]
                    or positions is None or symbol in positions)
            path = asset_path(symbol)
            with configuration_lock(path.parent):
                config = read_config(path)
                keep = keep or config["status"] == 1 or config.get("trade_now")
                if not keep or row["reason"] != reason:
                    changes.append((symbol, keep, reason))
                db.execute("""
                    UPDATE market_membership SET checked=?, retired=?, eligible=?, reason=?, metrics=?
                    WHERE symbol=? AND retired IS NULL
                """, (now, None if keep else now, int(symbol in metrics and symbol not in reasons),
                      reason, json.dumps(metrics[symbol]) if symbol in metrics else row["metrics"], symbol))
        db.execute("INSERT OR REPLACE INTO market_runs VALUES (?, ?, ?, ?, ?, NULL)",
                   (now, total, liquid, len(selected), len(unknown)))
    event("mercado.seleccion", total=total, liquidos=liquid, seleccionados=len(selected),
          sin_datos=len(unknown), altas=sorted(selected.keys() - current.keys()))
    for symbol, keep, reason in changes:
        event("mercado.retenido" if keep else "mercado.baja", simbolo=symbol, motivo=reason)


def record_failure(db, now, error):
    event("mercado.fallo", "ERROR", tipo=type(error).__name__)
    with db:
        db.execute("UPDATE market_membership SET eligible=0 WHERE retired IS NULL")
        db.execute("INSERT OR REPLACE INTO market_runs(checked, message) VALUES (?, ?)",
                   (now, str(error)[:250]))


def overview(path, history=False):
    if not path.exists():
        return {}, None, []
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='market_membership'").fetchone():
            return {}, None, []
        latest = db.execute("SELECT * FROM market_runs ORDER BY checked DESC LIMIT 1").fetchone()
        events = []
        if history:
            events = [dict(r) for r in db.execute("""
                SELECT m.symbol, m.joined, m.retired, m.last_selected,
                       count(p.activated) AS signals, count(p.tail) AS patterns
                FROM market_membership m LEFT JOIN patterns p ON p.symbol=m.symbol
                    AND p.detected >= m.joined AND (m.retired IS NULL OR p.detected < m.retired)
                GROUP BY m.symbol, m.joined ORDER BY coalesce(m.retired, m.joined) DESC, m.symbol
            """)]
        return members(db), dict(latest) if latest else None, events
