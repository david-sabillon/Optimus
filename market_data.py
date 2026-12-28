"""Datos públicos de Bybit. Sin acceso a órdenes ni a credenciales."""
import json
import math
import re
import time
from statistics import correlation

import requests

from activity import event
from calculations import CANDLE_SECONDS, HISTORICAL_CANDLES, heikin_ashi
from symbols import SYMBOLS


class MarketFeed:
    """Una sesión por barrido, con ritmo limitado y plazo antes del próximo ciclo."""

    def __init__(self):
        self.session = requests.Session()
        self.next_request = 0
        self.deadline = time.monotonic() + 600

    def close(self):
        self.session.close()

    def get(self, endpoint, **params):
        for attempt in range(3):
            if time.monotonic() >= self.deadline:
                raise TimeoutError("Se agotó el tiempo del barrido de mercado")
            time.sleep(max(0, self.next_request - time.monotonic()))
            self.next_request = time.monotonic() + 0.25
            response = self.session.get(f"https://api.bybit.com/v5/market/{endpoint}",
                                        params={"category": "linear", **params}, timeout=8)
            if response.status_code != 429:
                response.raise_for_status()
                payload = response.json()
                if payload["retCode"] == 0:
                    return payload["result"]
                if payload["retCode"] != 10006:
                    raise ValueError(f"Bybit {endpoint}: {payload['retCode']}")
            event("bybit.limite", "WARNING", consulta=endpoint, simbolo=params.get("symbol"), intento=attempt + 1)
            self.next_request = time.monotonic() + 5 * (attempt + 1)
        raise RuntimeError("Bybit ha limitado el barrido de mercado")


def catalog(db, feed, now):
    cached = db.execute("SELECT * FROM market_catalog").fetchone()
    if cached and 0 <= now - cached["updated"] < 86400:
        return json.loads(cached["data"])

    contracts = {}
    cursor = ""
    seen = set()
    while True:
        params = {"limit": 1000, "status": "Trading"}
        if cursor:
            params["cursor"] = cursor
        result = feed.get("instruments-info", **params)
        for item in result["list"]:
            symbol = item["symbol"]
            if (item["contractType"] == "LinearPerpetual" and item["status"] == "Trading"
                    and item["settleCoin"] == item["quoteCoin"] == "USDT"
                    and item.get("symbolType", "") in ("", "innovation")
                    and re.fullmatch(r"[A-Z0-9]+USDT", symbol)
                    and item["baseCoin"] not in {"USDC", "USDE", "USDD", "DAI", "FDUSD", "USD1"}):
                contracts[symbol] = int(item["launchTime"]) // 1000
        cursor = result["nextPageCursor"]
        if not cursor:
            break
        if cursor in seen:
            raise ValueError("Cursor repetido en el catálogo de Bybit")
        seen.add(cursor)
    if "BTCUSDT" not in contracts or len(contracts) < 2:
        raise ValueError("Catálogo de Bybit incompleto")
    with db:
        db.execute("INSERT OR REPLACE INTO market_catalog VALUES (1, ?, ?)", (now, json.dumps(contracts)))
    return contracts


def history(db, feed, symbol, start, period):
    """Conservar solo velas cerradas. Descarga el tramo que falta y la vela viva."""
    count = max(HISTORICAL_CANDLES, period + 2)
    last = db.execute("SELECT data FROM market_candles WHERE symbol=?", (symbol,)).fetchone()
    saved = json.loads(last[0]) if last else []
    first = start - (count - 1) * CANDLE_SECONDS
    if saved and int(saved[0][0]) <= first * 1000:
        saved = [row for row in saved if first * 1000 <= int(row[0]) < start * 1000]
    else:
        saved = []
    limit = count - len(saved)
    result = feed.get("kline", symbol=symbol, interval="240", limit=limit)
    rows = saved + sorted(result["list"], key=lambda row: int(row[0]))
    if len(rows) != count:
        raise ValueError("Histórico 4H insuficiente")
    heikin_ashi(rows, start)  # Comprueba continuidad y OHLC antes de guardar.
    with db:
        db.execute("INSERT OR REPLACE INTO market_candles VALUES (?, ?)", (symbol, json.dumps(rows[:-1])))
    return rows


def spread_pct(bid, ask):
    if not (0 < bid <= ask < math.inf):
        raise ValueError("Precios de libro no válidos")
    return 200 * (ask - bid) / (ask + bid)


def slippage(levels, notional):
    """Desviación del precio medio frente al mejor precio para un importe en USDT."""
    best = float(levels[0][0])
    remaining = notional
    units = 0
    for level in levels:
        price, size = map(float, level[:2])
        if not (0 < price < math.inf and 0 < size < math.inf):
            raise ValueError("Nivel de libro no válido")
        value = min(remaining, price * size)
        units += value / price
        remaining -= value
        if remaining <= 0:
            return abs(notional / units / best - 1) * 100
    return math.inf


def book_quality(feed, symbol, settings):
    book = feed.get("orderbook", symbol=symbol, limit=200)
    bids, asks = book["b"], book["a"]
    if not bids or not asks:
        return None
    spread = spread_pct(float(bids[0][0]), float(asks[0][0]))
    slip = max(slippage(levels, settings.max_position_value) for levels in (bids, asks))
    if spread > settings.max_spread_pct or slip > settings.max_slippage_pct:
        return None
    return spread, slip


def returns(rows, period):
    # Última fila en desarrollo, excluida de todas las medidas estadísticas.
    prices = [float(row[4]) for row in rows[-period - 2:-1]]
    return [math.log(b / a) for a, b in zip(prices, prices[1:])]


def entry_market_valid(symbol, settings, positions):
    """Liquidez y riesgo conjunto para ambos grupos. Solo los dinámicos pasan el filtro de selección."""
    feed = MarketFeed()
    try:
        dynamic = symbol not in SYMBOLS
        if dynamic:
            ticker = feed.get("tickers", symbol=symbol)["list"][0]
            if not float(ticker["turnover24h"]) >= settings.min_bybit_volume_usdt:
                event("entrada.volumen_insuficiente", simbolo=symbol, volumen=ticker["turnover24h"])
                return False
        period = settings.correlation_period
        now = int(time.time())
        start = now - now % CANDLE_SECONDS

        def changes(name):
            rows = feed.get("kline", symbol=name, interval="240", limit=period + 2)["list"]
            if len(rows) != period + 2:
                raise ValueError(f"Histórico insuficiente de {name}")
            heikin_ashi(rows, start)
            return returns(sorted(rows, key=lambda row: int(row[0])), period)

        limits = {name: settings.max_pair_correlation for name, _ in positions}
        if dynamic:
            limits["BTCUSDT"] = min(settings.max_btc_correlation, limits.get("BTCUSDT", 1))
        if symbol in limits:
            return False
        if limits:
            candidate = changes(symbol)
            for other, limit in limits.items():
                value = correlation(candidate, changes(other))
                if abs(value) > limit:
                    event("entrada.correlacion_excesiva", simbolo=symbol, otro=other, valor=value, limite=limit)
                    return False
        valid = book_quality(feed, symbol, settings) is not None
        if not valid:
            event("entrada.libro_insuficiente", simbolo=symbol)
        return valid
    finally:
        feed.close()
