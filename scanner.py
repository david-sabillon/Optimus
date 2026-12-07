"""Escáner independiente de giros provisionales Heikin Ashi de cuatro horas."""

import argparse
import logging
from datetime import datetime, timezone

import requests

from bybit_modules import get_kline_data
from calculations import HISTORICAL_CANDLES, heikin_ashi_bodies
from config_storage import configuration_lock, read_config, write_config
from parameters_file import JSON_DIR
from symbols import SYMBOLS

CANDLE_SECONDS = 4 * 60 * 60
SCAN_LEAD_SECONDS = 30 * 60
SCAN_PATH = JSON_DIR / "scanner.json"
logger = logging.getLogger(__name__)


def current_timestamp():
    return int(datetime.now(timezone.utc).timestamp())


def candle_start(timestamp):
    return timestamp - timestamp % CANDLE_SECONDS


def read_scan():
    try:
        return read_config(SCAN_PATH)
    except FileNotFoundError:
        return None


def current_scan():
    scan = read_scan()
    if scan and scan["candle_start"] == candle_start(current_timestamp()):
        return scan
    return None


def detect_change(candles, start):
    starts = sorted(int(candle[0]) for candle in candles)
    if len(starts) < 3 or starts[-2:] != [(start - CANDLE_SECONDS) * 1000, start * 1000]:
        raise ValueError("Faltan velas consecutivas correspondientes al ciclo de cuatro horas.")

    (closed_open, closed_close), (live_open, live_close) = heikin_ashi_bodies(candles)[-2:]
    if closed_close < closed_open and live_close > live_open:
        return "alcista"
    if closed_close > closed_open and live_close < live_open:
        return "bajista"
    return None


def scan_market(*, scheduled=False):
    started_at = current_timestamp()
    start = candle_start(started_at)
    close_at = start + CANDLE_SECONDS
    if scheduled and not 0 <= started_at - (close_at - SCAN_LEAD_SECONDS) < 60:
        return 0

    changes = {}
    failed = []
    for symbol in SYMBOLS:
        if current_timestamp() >= close_at:
            break
        try:
            candles = get_kline_data(symbol, interval="240", limit=HISTORICAL_CANDLES,
                                     max_retries=2)
            direction = detect_change(candles, start)
        except (ValueError, RuntimeError, requests.RequestException) as error:
            logger.warning("%s: %s", symbol, error)
            failed.append(symbol)
            continue
        if direction:
            changes[symbol] = direction

    with configuration_lock(SCAN_PATH.parent):
        completed_at = current_timestamp()
        if completed_at >= close_at:
            logger.error("La vela cerró durante el escaneo.")
            return 1
        previous = read_scan()
        if previous and previous["started_at"] > started_at:
            return 0
        write_config(SCAN_PATH, {
            "started_at": started_at,
            "completed_at": completed_at,
            "candle_start": start,
            "candle_close": close_at,
            "changes": changes,
            "failed": failed,
            "total": len(SYMBOLS),
        }, create_mode=0o644)

    logger.info("%d cambios Heikin Ashi 4H · %d de %d símbolos analizados.",
                len(changes), len(SYMBOLS) - len(failed), len(SYMBOLS))
    return int(bool(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scheduled", action="store_true",
                        help="Ejecutar solo en el minuto que comienza 30 minutos antes del cierre 4H.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    raise SystemExit(scan_market(scheduled=args.scheduled))
