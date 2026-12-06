"""Helpers OHLC y recorrido relativo. No realiza órdenes ni consultas."""
from dataclasses import dataclass
from math import log, isfinite
from statistics import median

HOUR = 3_600_000
FOUR = 4 * HOUR
DAY = 24 * HOUR
RELATIVE_MIN = 1.0

@dataclass(frozen=True)
class Candle:
    ts: int
    o: float
    h: float
    l: float
    c: float


def candles(rows):
    out = sorted((Candle(int(r[0]), *map(float, r[1:5])) for r in rows), key=lambda r: r.ts)
    if len({r.ts for r in out}) != len(out):
        raise ValueError('Velas duplicadas')
    if any(not all(isfinite(x) and x > 0 for x in (r.o,r.h,r.l,r.c)) or r.h < max(r.o,r.c) or r.l > min(r.o,r.c) for r in out):
        raise ValueError('OHLC inválido')
    return out


def relative_travel(closes):
    """Misma indexación que backtest: 12 retornos, mediana 672 observaciones,
    excluye las 12 ventanas más recientes de la referencia. Mínimo 168 muestras.
    Recibe exclusivamente cierres de velas 1h previas a la frontera."""
    i = len(closes)
    if i < 13 or any(not isfinite(c) or c <= 0 for c in closes):
        return None
    acc = [0.0]
    for a,b in zip(closes, closes[1:]):
        acc.append(acc[-1] + abs(log(b)-log(a)))
    def travel(j):
        return (acc[j-1]-acc[j-13])/12
    base = [travel(j) for j in range(max(13,i-672),i-12)]
    if len(base) < 168 or median(base) <= 0:
        return None
    return travel(i)/median(base)


def thresholds(reference, qty, amount):
    if not all(isfinite(v) and v>0 for v in (reference,qty,amount)):
        raise ValueError('Parámetros de protección inválidos')
    return reference-amount/qty, reference+amount/qty
