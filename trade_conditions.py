from datetime import datetime
from statistics import mean

from bybit_modules import send_order_to_bybit
from miscelaneos import thresholds, write_messages, send_telegram_notification


def average_true_range(bars):
    """ATR simple de las velas HA. La primera solo aporta el cierre previo."""
    return mean(max(bar.high, previous.close) - min(bar.low, previous.close)
                for previous, bar in zip(bars, bars[1:]))


def sprint_direction(closed, settings):
    """Devuelve la dirección esperada para C tras un sprint y su vela de rechazo B."""
    start = len(closed) - 1 - settings.sprint_candles
    if start < settings.sprint_atr_period + 1:
        return None
    tail = closed[-1]
    sprint = closed[start:-1]
    color = sprint[-1].color
    if not color or any(bar.color != color for bar in sprint):
        return None

    bullish = color == "alcista"
    movement = (sprint[-1].close - sprint[0].opening) * (1 if bullish else -1)
    atr = average_true_range(closed[start - settings.sprint_atr_period - 1:start])
    if atr <= 0 or movement < settings.sprint_atr_multiple * atr:
        return None

    span = tail.high - tail.low
    wick = (tail.high - max(tail.opening, tail.close) if bullish
            else min(tail.opening, tail.close) - tail.low)
    if span <= 0 or wick * 100 < settings.sprint_wick_pct * span:
        return None
    return "bajista" if bullish else "alcista"


def enter_position(symbol, direction, parameters, settings):
    """La señal ya está validada. Se respeta la selección manual del activo y dirección."""
    if parameters.status != 1 or direction != parameters.direccion:
        return False
    high, low = thresholds(symbol, parameters.qty, settings.max_threshold)
    long = direction == "alcista"
    sent = send_order_to_bybit(
        symbol, "Buy" if long else "Sell", parameters.api_key_valeria, parameters.api_secret_valeria,
        qty=parameters.qty, url=parameters.url, stoploss=low if long else high, takeprofit=high if long else low,
    )
    if sent:
        message = f"{datetime.now():%Y-%m-%d %H:%M}: {symbol} Orden {direction} aceptada (Valeria)."
        write_messages(message)
        send_telegram_notification(message, parameters.tg_bot_token, parameters.tg_chat_id)
    return sent
