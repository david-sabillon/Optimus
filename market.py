"""Selección de perpetuos USDT. No envía órdenes ni modifica los activos permanentes."""
import math
from statistics import correlation, covariance, variance

from calculations import CANDLE_SECONDS, HISTORICAL_CANDLES, heikin_ashi
from market_data import MarketFeed, book_quality, catalog, history, returns, spread_pct
from market_store import publish
from symbols import SYMBOLS
from trade_conditions import average_true_range


def intensity(rows, start, settings):
    closed = heikin_ashi(rows[-HISTORICAL_CANDLES:], start)[:-1]
    n, period = settings.sprint_candles, settings.sprint_atr_period
    values = []
    # Incluir el recorrido previo a una posible vela de rechazo ya cerrada.
    for candles in (closed, closed[:-1]):
        atr = average_true_range(candles[-n - period - 1:-n])
        if atr > 0:
            values.append(abs(candles[-1].close - candles[-n].opening) / atr)
    if not values:
        raise ValueError("ATR sin recorrido")
    return max(values)


def indicators(rows, start, settings, btc, turnover):
    changes = returns(rows, settings.correlation_period)
    corr = correlation(changes, btc)
    beta = covariance(changes, btc) / variance(btc)
    # Siete días de rendimientos logarítmicos, descontando el movimiento de BTC.
    residual = sum(changes[-42:]) - beta * sum(btc[-42:])
    amounts = [float(row[6]) for row in rows[-91:-1]]
    baseline = sum(amounts[:-6]) / 14
    if baseline <= 0 or any(v < 0 or not math.isfinite(v) for v in amounts):
        raise ValueError("Volumen histórico no válido")
    return changes, {
        "corr": corr, "residual": residual * 100, "volume": turnover,
        "rvol": sum(amounts[-6:]) / baseline, "intensity": intensity(rows, start, settings),
    }


def rank(metrics):
    """Percentiles empíricos, empatados a igual puntuación. Mayor es mejor."""
    weights = {"intensity": 30, "residual": 25, "rvol": 20, "corr": 15, "volume": 10}
    for values in metrics.values():
        values["score"] = 0
    for name, weight in weights.items():
        factor = {s: abs(values[name]) * (-1 if name == "corr" else 1)
                  for s, values in metrics.items()}
        scale = sorted(set(factor.values()))
        percentile = {value: i / (len(scale) - 1) if len(scale) > 1 else 0.5
                      for i, value in enumerate(scale)}
        for symbol, value in factor.items():
            metrics[symbol]["score"] += weight * percentile[value]
    return sorted(metrics, key=lambda s: (-metrics[s]["score"], s))


def discover(db, feed, now, settings, positions):
    start = now - now % CANDLE_SECONDS
    contracts = catalog(db, feed, now)
    tickers = {row["symbol"]: row for row in feed.get("tickers")["list"]}
    if "BTCUSDT" not in tickers:
        raise ValueError("Lista de precios incompleta")
    period = settings.correlation_period
    if not 42 <= period <= 998:
        raise ValueError("Periodo de correlación no válido")
    btc = returns(history(db, feed, "BTCUSDT", start, period), period)
    if not variance(btc):
        raise ValueError("BTC sin variación")

    reasons, metrics, series, samples = {}, {}, {}, {}
    unknown = set()
    liquid = 0
    for symbol, launch in contracts.items():
        if symbol in SYMBOLS:
            continue
        if now - launch < settings.min_contract_days * 86400:
            reasons[symbol] = "Antigüedad insuficiente"
            continue
        try:
            ticker = tickers[symbol]
            turnover = float(ticker["turnover24h"])
            if not math.isfinite(turnover) or turnover < settings.min_bybit_volume_usdt:
                reasons[symbol] = "Volumen insuficiente"
                continue
            if spread_pct(float(ticker["bid1Price"]), float(ticker["ask1Price"])) > settings.max_spread_pct:
                reasons[symbol] = "Spread elevado"
                continue
            liquid += 1
            rows = history(db, feed, symbol, start, period)
            samples[symbol] = rows[-HISTORICAL_CANDLES:]
            changes, values = indicators(rows, start, settings, btc, turnover)
            if abs(values["corr"]) > settings.max_btc_correlation:
                reasons[symbol] = "Correlación con BTC"
                continue
            metrics[symbol] = values
            series[symbol] = changes
        except (ValueError, KeyError, TypeError, IndexError, ArithmeticError):
            unknown.add(symbol)
            reasons[symbol] = "Datos incompletos"

    selected = {}
    for symbol in rank(metrics):
        if any(abs(correlation(series[symbol], series[other])) > settings.max_pair_correlation
               for other in selected):
            reasons[symbol] = "Correlación con la selección"
            continue
        if len(selected) >= settings.max_dynamic_assets:
            continue
        try:
            quality = book_quality(feed, symbol, settings)
        except (ValueError, KeyError, TypeError, IndexError):
            unknown.add(symbol)
            reasons[symbol] = "Libro no disponible"
            continue
        if not quality:
            reasons[symbol] = "Liquidez del libro"
            continue
        metrics[symbol].update(spread=quality[0], slippage=quality[1])
        selected[symbol] = metrics[symbol]
    publish(db, now, settings, selected, metrics, reasons, unknown, positions, len(contracts), liquid)
    return samples


def refresh(db, now, settings, positions):
    feed = MarketFeed()
    try:
        return discover(db, feed, now, settings, positions)
    finally:
        feed.close()
