from datetime import datetime
from decimal import DecimalException
import sqlite3
import time

from activity import context, event
import market
import market_store
from bybit_modules import open_usdt_positions, get_kline_data, is_position_open, send_close_to_bybit, get_position_pnl
from calculations import CANDLE_SECONDS, HISTORICAL_CANDLES, heikin_ashi
from miscelaneos import send_telegram_notification
from parameters_file import consume_trade_now, disable_asset, get_parameters, get_global_parameters
from scanner import database, evaluate, monitored_symbols
from symbols import SYMBOLS
from trade_conditions import enter_position


CYCLE_ERRORS = (ValueError, DecimalException, TypeError, IndexError, KeyError, OSError, RuntimeError, sqlite3.Error)


def log(message):
    print(message)
    event("bot.mensaje", "ERROR" if "error" in message.lower() else "INFO", mensaje=message)


def check_exit(symbol, side, closed, params):
    event("salida.comprobacion", simbolo=symbol, lado=side, vela=closed.color, apertura=closed.start)
    pnl = get_position_pnl(symbol, params.api_key_valeria, params.api_secret_valeria, params.url_position)
    opposite = "bajista" if side == "Buy" else "alcista"
    message = f"{datetime.now():%Y-%m-%d %H:%M}: {symbol} Posición {side} (Valeria), pnl: {pnl}."
    if closed.color != opposite:
        log(f"{message} Se mantiene la posición.")
        return
    message += f" Señal de salida por vela HA 4H {opposite} cerrada."
    log(message)
    sent = send_close_to_bybit(symbol, params.api_key_valeria, params.api_secret_valeria,
                        params.url, params.url_position)
    event("salida.resultado", "INFO" if sent else "ERROR", simbolo=symbol, aceptada=sent, pnl=pnl)
    send_telegram_notification(message, params.tg_bot_token, params.tg_chat_id)


def check_symbol(db, symbol, now, settings, full_scan, accepted, *, member=None, data=None):
    params = get_parameters(symbol)
    if data is None:
        data = get_kline_data(symbol, interval="240", limit=HISTORICAL_CANDLES, max_retries=2)
    bars = heikin_ashi(data, now - now % CANDLE_SECONDS)

    # Las salidas son independientes de la detección y del estado de las entradas.
    side = None
    if (full_scan and member is None) or (params.status == 1 and (params.trade_now or full_scan)):
        side = is_position_open(symbol, params.api_key_valeria, params.api_secret_valeria, params.url_position)
        if member is None and full_scan and side in ("Buy", "Sell"):
            check_exit(symbol, side, bars[-2], params)

    # Un símbolo retenido solo por posición o señal no inicia más patrones tras el plazo.
    in_window = member is None or now - member["last_selected"] < settings.market_grace_hours * 3600
    signal = evaluate(db, symbol, bars, now, settings, full_scan=full_scan and in_window)
    eligible = member is None or market_store.entry_allowed(member, now)
    if signal and signal.notify:
        detail = "Disponible en Operar ahora." if eligible else "Entrada suspendida por filtros de mercado."
        message = f"{symbol} · Señal Sprint a,b,c {signal.direction} en HA 4H. {detail}"
        delivered = send_telegram_notification(message, params.tg_bot_token, params.tg_chat_id)
        log(message if delivered else f"{message} Telegram no confirmó el envío.")

    # La vigilancia no requiere encender el activo. Entre cierres solo se consulta
    # la posición si hay una solicitud explícita para una posible entrada.
    if signal or params.trade_now or params.status == 1:
        event("entrada.evaluacion", senal=signal.direction if signal else None,
              direccion=params.direccion, habilitado=params.status, solicitud=params.trade_now,
              posicion=side, mercado_valido=eligible)
    if params.status != 1 or side is not False:
        return
    if params.trade_now:
        params.direccion = consume_trade_now(symbol)
        if params.direccion is None:
            return

    if signal and (params.trade_now or signal.closed) and signal.direction == params.direccion:
        if not eligible:
            log(f"{symbol} Entrada omitida. Sin validación de mercado vigente.")
            return
        if enter_position(symbol, signal.direction, params, settings, accepted):
            if member:
                market_store.set_managed(db, symbol, "Buy" if signal.direction == "alcista" else "Sell")
            disable_asset(symbol)
    elif full_scan:
        disable_asset(symbol)
        log(f"{symbol} Sin señal Sprint en la dirección seleccionada al cierre de 4H. Activo apagado.")


def dynamic_exits(db, current, now):
    """Solo cerrar posiciones abiertas por Optimus, nunca por descubrir un símbolo."""
    for symbol, row in current.items():
        if not row["managed_side"]:
            continue
        try:
            params = get_parameters(symbol)
            side = is_position_open(symbol, params.api_key_valeria, params.api_secret_valeria, params.url_position)
            if side is False:
                market_store.set_managed(db, symbol, None)
            elif side == row["managed_side"]:
                rows = get_kline_data(symbol, interval="240", limit=HISTORICAL_CANDLES, max_retries=2)
                bars = heikin_ashi(rows, now - now % CANDLE_SECONDS)
                check_exit(symbol, side, bars[-2], params)
        except CYCLE_ERRORS as error:
            log(f"{symbol} Error al comprobar salida dinámica: {error}")


def run_dynamic(db, now, full_scan, accepted):
    settings = get_global_parameters()
    if not settings.system_on:
        return
    current = market_store.members(db)
    if full_scan:
        dynamic_exits(db, current, now)
    if not getattr(settings, "dynamic_market", False):
        return

    samples = {}
    if full_scan:
        positions = None
        if current:
            try:
                positions = {symbol for symbol, _ in open_usdt_positions(get_parameters("BTCUSDT"))}
            except CYCLE_ERRORS as error:
                log(f"No se retirarán activos sin confirmar posiciones: {error}")
        try:
            samples = market.refresh(db, now, settings, positions)
            current = market_store.members(db)
        except CYCLE_ERRORS as error:
            market_store.record_failure(db, now, error)
            current = market_store.members(db)
            log(f"Se mantiene la selección anterior: {error}")
    monitored = monitored_symbols(db)
    for symbol, member in current.items():
        if not full_scan and symbol not in monitored:
            continue
        try:
            settings = get_global_parameters()
            if not settings.system_on or not settings.dynamic_market:
                return
            with context(simbolo=symbol, grupo="dinámico"):
                check_symbol(db, symbol, now, settings, full_scan, accepted,
                             member=member, data=samples.get(symbol))
        except CYCLE_ERRORS as error:
            log(f"{symbol} Error de seguimiento dinámico: {error}")


def run_cycle(db, symbols, now):
    started = time.monotonic()
    with context(ciclo=now, frecuencia="4H" if now // 3600 % 4 == 0 else "1H"):
        event("ciclo.inicio")
        try:
            _run_cycle(db, symbols, now)
        except Exception as error:
            event("ciclo.interrumpido", "ERROR", tipo=type(error).__name__)
            raise
        event("ciclo.fin", segundos=round(time.monotonic() - started, 2))


def _run_cycle(db, symbols, now):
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
                with context(simbolo=symbol, grupo="permanente"):
                    check_symbol(db, symbol, now, settings, full_scan, accepted)
        except CYCLE_ERRORS as error:
            log(f"{datetime.fromtimestamp(now):%Y-%m-%d %H:%M}: Error al procesar {symbol}: {error}")

    try:
        run_dynamic(db, now, full_scan, accepted)
    except CYCLE_ERRORS as error:
        log(f"Error en el mercado dinámico: {error}")
    event("ciclo.resumen", entradas_aceptadas=sorted(accepted))


def activacion(symbols):
    event("bot.inicio", permanentes=len(symbols))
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
