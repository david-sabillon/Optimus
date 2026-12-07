from miscelaneos import thresholds, write_messages, send_telegram_notification
from datetime import datetime
from bybit_modules import send_order_to_bybit
import time


def long_trend_condition(symbol, last_d, antepenultim_h,  penultim_h, parameters, global_parameters):
    """Devuelve True si Bybit acepta la compra, False sin señal y None si falla el envío."""
    from calculations import ajustar_qty
    if antepenultim_h == 0 and penultim_h == 1 and parameters.status == 1 and parameters.direccion == "alcista":
        current_time = datetime.now()
        qty_div = ajustar_qty(parameters.qty)
        high, low = thresholds(symbol, qty_div, global_parameters.max_threshold)
        message = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
            f"Posicion ALCISTA (Valeria): Condiciones de entrada favorables. Se procede con envio de orden.")
        print(message)
        write_messages(message)
        sent = send_order_to_bybit(
            symbol, "Buy", parameters.api_key_valeria, parameters.api_secret_valeria,
            qty=qty_div, url=parameters.url, stoploss=low, takeprofit=high,
        )
        if not sent:
            return None
        send_telegram_notification(message, parameters.tg_bot_token, parameters.tg_chat_id)
        time.sleep(1)
        return True
    return False

def short_trend_condition(symbol, last_d, antepenultim_h,  penultim_h, parameters, global_parameters):
    """Devuelve True si Bybit acepta la venta, False sin señal y None si falla el envío."""
    from calculations import ajustar_qty
    if antepenultim_h == 1 and penultim_h == 0 and parameters.status == 1 and parameters.direccion == "bajista":
        current_time = datetime.now()
        qty_div = ajustar_qty(parameters.qty)
        high, low = thresholds(symbol, qty_div, global_parameters.max_threshold)
        message = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
            f"Posicion BAJISTA (Valeria): Condiciones de entrada favorables. Se procede con envio de orden.")
        print(message)
        write_messages(message)
        sent = send_order_to_bybit(
            symbol, "Sell", parameters.api_key_valeria, parameters.api_secret_valeria,
            qty=qty_div, url=parameters.url, stoploss=high, takeprofit=low,
        )
        if not sent:
            return None
        send_telegram_notification(message, parameters.tg_bot_token, parameters.tg_chat_id)
        return True
    return False
