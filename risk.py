"""Dimensionamiento de nuevas órdenes lineales USDT."""
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR
import time

from bybit_modules import get_kline_data, get_linear_instrument
from calculations import CANDLE_SECONDS


def positive(value):
    try:
        number = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError("Valor de riesgo o mercado no válido") from error
    if not number.is_finite() or number <= 0:
        raise ValueError("Los parámetros y precios deben ser positivos")
    return number


def price_and_atr(rows, period, now):
    """La vela abierta solo aporta el precio actual. La primera aporta el cierre previo."""
    rows = sorted(rows, key=lambda row: int(row[0]))
    start = now - now % CANDLE_SECONDS
    if len(rows) != period + 2:
        raise ValueError("Histórico insuficiente para el ATR de riesgo")
    for offset, row in enumerate(reversed(rows)):
        if int(row[0]) != (start - offset * CANDLE_SECONDS) * 1000:
            raise ValueError("Datos de riesgo 4H incompletos o atrasados")
    previous = positive(rows[0][4])
    total = Decimal(0)
    for row in rows[1:-1]:
        opening, high, low, close = map(positive, row[1:5])
        if low > min(opening, close) or high < max(opening, close):
            raise ValueError("Vela de riesgo no válida")
        total += max(high, previous) - min(low, previous)
        previous = close
    return positive(rows[-1][4]), positive(total / period)


def entry_prices(symbol, long, manual_qty, settings):
    instrument = get_linear_instrument(symbol)
    lot = instrument["lotSizeFilter"]
    step = positive(lot["qtyStep"])
    tick = positive(instrument["priceFilter"]["tickSize"])
    cap = positive(settings.max_position_value)
    budget = positive(settings.max_threshold)
    ratio = positive(settings.risk_reward_ratio)
    max_qty = positive(lot["maxMktOrderQty"])

    if settings.dynamic_qty is True:
        period = settings.risk_atr_period
        if type(period) is not int or not 1 <= period <= 998:
            raise ValueError("Periodo ATR fuera de rango")
        rows = get_kline_data(symbol, interval="240", limit=period + 2)
        price, atr = price_and_atr(rows, period, int(time.time()))
        distance = atr * positive(settings.risk_atr_multiplier)
        size = min(budget / distance, cap / price, max_qty)
        qty = (size // step) * step
    elif settings.dynamic_qty is False:
        price = positive(get_kline_data(symbol, interval="240", limit=1)[0][4])
        qty = positive(manual_qty)
        if qty % step or qty > max_qty or qty * price > cap:
            raise ValueError("Cantidad manual incompatible con el contrato o la exposición máxima")
        distance = budget / qty
    else:
        raise ValueError("dynamic_qty debe ser booleano")

    if qty < positive(lot["minOrderQty"]) or qty * price < positive(lot["minNotionalValue"]):
        raise ValueError("La posición no alcanza el mínimo permitido por Bybit")

    # Acercar el stop al precio y redondear el objetivo hacia fuera.
    sign = 1 if long else -1
    rounding = ROUND_CEILING if long else ROUND_FLOOR
    stop = ((price - sign * distance) / tick).to_integral_value(rounding=rounding) * tick
    risk = sign * (price - stop)
    target = ((price + sign * risk * ratio) / tick).to_integral_value(rounding=rounding) * tick
    if risk <= 0 or risk * qty > budget or min(stop, target) <= 0 or sign * (target - price) <= 0:
        raise ValueError("Stop u objetivo incompatible con el precio y el riesgo")
    return tuple(format(x, "f") for x in (qty, stop, target))
