from datetime import datetime
from decimal import DecimalException
import sqlite3
import time

from bybit_modules import get_kline_data, is_position_open, send_close_to_bybit, get_position_pnl
from calculations import CANDLE_SECONDS, HISTORICAL_CANDLES, heikin_ashi
from miscelaneos import send_telegram_notification, write_messages
from parameters_file import consume_trade_now, disable_asset, get_parameters, get_global_parameters
from scanner import database, evaluate, monitored_symbols
from symbols import SYMBOLS
from trade_conditions import enter_position


def log(message):
    print(message)
    write_messages(message)


def check_exit(symbol, side, closed, params):
    pnl = get_position_pnl(symbol, params.api_key_valeria, params.api_secret_valeria, params.url_position)
    opposite = "bajista" if side == "Buy" else "alcista"
    message = f"{datetime.now():%Y-%m-%d %H:%M}: {symbol} Posición {side} (Valeria), pnl: {pnl}."
    if closed.color != opposite:
        log(f"{message} Se mantiene la posición.")
        return
    message += f" Señal de salida por vela HA 4H {opposite} cerrada."
    log(message)
    send_close_to_bybit(symbol, params.api_key_valeria, params.api_secret_valeria,
                        params.url, params.url_position)
    send_telegram_notification(message, params.tg_bot_token, params.tg_chat_id)


def check_symbol(db, symbol, now, settings, full_scan, accepted):
    params = get_parameters(symbol)
    data = get_kline_data(symbol, interval="240", limit=HISTORICAL_CANDLES, max_retries=2)
    bars = heikin_ashi(data, now - now % CANDLE_SECONDS)

    # Las salidas son independientes de la detección y del estado de las entradas.
    side = None
    if full_scan or (params.status == 1 and params.trade_now):
        side = is_position_open(symbol, params.api_key_valeria, params.api_secret_valeria, params.url_position)
        if full_scan and side in ("Buy", "Sell"):
            check_exit(symbol, side, bars[-2], params)

    signal = evaluate(db, symbol, bars, now, settings, full_scan=full_scan)
    if signal and signal.notify:
        message = (f"{symbol} · Señal Sprint a,b,c {signal.direction} en HA 4H. "
                   "Disponible en Operar ahora.")
        delivered = send_telegram_notification(message, params.tg_bot_token, params.tg_chat_id)
        log(message if delivered else f"{message} Telegram no confirmó el envío.")

    # La vigilancia no requiere encender el activo. Entre cierres solo se consulta
    # la posición si hay una solicitud explícita para una posible entrada.
    if params.status != 1 or side is not False:
        return
    if params.trade_now:
        params.direccion = consume_trade_now(symbol)
        if params.direccion is None:
            return

    if signal and (params.trade_now or signal.closed) and signal.direction == params.direccion:
        if enter_position(symbol, signal.direction, params, settings, accepted):
            disable_asset(symbol)
    elif full_scan:
        disable_asset(symbol)
        log(f"{symbol} Sin señal Sprint en la dirección seleccionada al cierre de 4H. Activo apagado.")


def run_cycle(db, symbols, now):
    # Las velas de Bybit se alinean con UTC, también durante el horario de verano.
    full_scan = (now // 3600) % 4 == 0
    monitored = None if full_scan else monitored_symbols(db)
    accepted = set()  # Órdenes de este ciclo aún no reflejadas en Bybit.
    for symbol in symbols:
        if monitored is not None and symbol not in monitored:
            continue
        try:
            settings = get_global_parameters()
            if settings.system_on:
                check_symbol(db, symbol, now, settings, full_scan, accepted)
        except (ValueError, DecimalException, TypeError, IndexError, KeyError, OSError, RuntimeError,
                sqlite3.Error) as error:
            log(f"{datetime.fromtimestamp(now):%Y-%m-%d %H:%M}: Error al procesar {symbol}: {error}")


def activacion(symbols):
    print("Iniciando sistema de Trading Optimus")
    started = int(time.time())
    last_hour = started // 3600 if started % 3600 >= 120 else None
    with database() as db:
        while True:
            now = int(time.time())
            hour, elapsed = divmod(now, 3600)
            if hour != last_hour and elapsed >= 70:
                last_hour = hour
                run_cycle(db, symbols, now)
            time.sleep(1)


if __name__ == '__main__':
    activacion(SYMBOLS)
