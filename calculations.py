import time

from bybit_modules import get_kline_data

HISTORICAL_CANDLES = 20


def heikin_ashi_bodies(kline_data):
    """Calcula aperturas y cierres Heikin Ashi en orden cronológico."""
    candles = sorted(kline_data, key=lambda candle: int(candle[0]))
    bodies = []
    for candle in candles:
        open_price, high_price, low_price, close_price = map(float, candle[1:5])
        ha_close = (open_price + high_price + low_price + close_price) / 4
        if bodies:
            previous_open, previous_close = bodies[-1]
            ha_open = (previous_open + previous_close) / 2
        else:
            ha_open = (open_price + close_price) / 2
        bodies.append((ha_open, ha_close))
    return bodies


def _heikin_ashi_direction(kline_data, temporalidad):
    """Devuelve las direcciones de las tres últimas velas, de reciente a antigua."""
    if len(kline_data) < 3:
        raise ValueError(
            f"Bybit devolvió {len(kline_data)} velas {temporalidad}; "
            "se necesitan al menos tres para calcular Heikin-Ashi."
        )
    bodies = heikin_ashi_bodies(kline_data)
    return tuple(int(close > opening) for opening, close in reversed(bodies[-3:]))


def hanking_ashi_bars(symbol):
    """Clasifica las velas Heikin-Ashi semanal, diaria y horaria.

    Cada valor devuelto es 1 para una vela alcista y 0 para una bajista o doji.
    """
    # La importación local evita la dependencia circular con main.py.

    heikin_ashi_diaria = get_kline_data(symbol, interval="D", limit=HISTORICAL_CANDLES)
    time.sleep(2)
    heikin_ashi_hora = get_kline_data(symbol, interval="240", limit=HISTORICAL_CANDLES)
    time.sleep(2)

    last_ashi_diaria, penultim_ashi_diaria, antepenultim_ashi_diaria = _heikin_ashi_direction(heikin_ashi_diaria, "diaria")
    last_ashi_hora, penultim_ashi_hora, antepenultim_ashi_hora = _heikin_ashi_direction(heikin_ashi_hora, "horaria")

    return (
        last_ashi_diaria,
        last_ashi_hora,
        penultim_ashi_diaria,
        penultim_ashi_hora,
        antepenultim_ashi_diaria,
        antepenultim_ashi_hora,
    )

def ajustar_qty(qty):
    """Divide qty entre 2.5 y ajusta decimales o entero según su tamaño."""
    resultado = qty / 2.5
    if resultado < 1:
        return round(resultado, 3)
    else:
        return int(resultado)
