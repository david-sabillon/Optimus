"""Velas Heikin Ashi de cuatro horas. Tiempos de apertura en segundos UTC."""

from dataclasses import dataclass
from math import isfinite

CANDLE_SECONDS = 4 * 60 * 60
HISTORICAL_CANDLES = 100


@dataclass(frozen=True)
class Candle:
    start: int
    opening: float
    high: float
    low: float
    close: float

    @property
    def color(self):
        if self.close == self.opening:
            return None
        return "alcista" if self.close > self.opening else "bajista"


def heikin_ashi(candles, current_start):
    """Exige la vela en curso y la cerrada anterior para evitar operar con datos atrasados."""
    bars = []
    for row in sorted(candles, key=lambda row: int(row[0])):
        timestamp = int(row[0])
        opening, high, low, close = map(float, row[1:5])
        if (timestamp % (1000 * CANDLE_SECONDS)
                or not all(isfinite(x) and x > 0 for x in (opening, high, low, close))
                or low > min(opening, close) or high < max(opening, close)):
            raise ValueError("Vela 4H no válida.")
        start = timestamp // 1000
        if bars:
            previous = bars[-1]
            if start != previous.start + CANDLE_SECONDS:
                raise ValueError("Velas 4H no consecutivas.")
            ha_open = (previous.opening + previous.close) / 2
        else:
            ha_open = (opening + close) / 2
        ha_close = (opening + high + low + close) / 4
        bars.append(Candle(start, ha_open, max(high, ha_open), min(low, ha_open), ha_close))
    if len(bars) < 3 or bars[-1].start != current_start:
        raise ValueError("Faltan velas 4H del ciclo actual.")
    return bars
