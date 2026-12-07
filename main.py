from datetime import datetime
import time
import requests

# Modulos locales
from calculations import hanking_ashi_bars
from bybit_modules import is_position_open, send_close_to_bybit, get_position_pnl
from miscelaneos import send_telegram_notification, write_messages
from parameters_file import consume_trade_now, disable_asset, get_parameters, get_global_parameters
from trade_conditions import long_trend_condition, short_trend_condition


def activacion(symbols):
    print(f"Iniciando sistema de Trading Optimus")
    started_at = datetime.now()
    # Al arrancar fuera del minuto de comprobación, esperamos al próximo ciclo.
    last_cycle = started_at.replace(minute=0, second=0, microsecond=0) if started_at.minute > 1 else None
    while True:
        current_time = datetime.now()
        hour = current_time.replace(minute=0, second=0, microsecond=0)
        if hour != last_cycle and current_time >= hour.replace(minute=1, second=10):
            last_cycle = hour
            for symbol in symbols:
                # Se extraen los parametros globales del sistema
                global_parameters = get_global_parameters()

                # Se extrae los parametros segun que simbolo se itera
                parameters = get_parameters(symbol)

                if not global_parameters.system_on:
                    continue

                # Un activo apagado puede tener una posición que todavía hay que gestionar.
                comprobacion_trend = is_position_open(symbol, parameters.api_key_valeria, parameters.api_secret_valeria, parameters.url_position)
                position_open = comprobacion_trend in ("Buy", "Sell")
                four_hour_cycle = current_time.hour in (1, 5, 9, 13, 17, 21)
                check_entry = (comprobacion_trend is False and parameters.status == 1
                               and (parameters.trade_now or four_hour_cycle))
                if not position_open and not check_entry:
                    continue

                try:
                    last_d, last_h, _, penultim_h, _, antepenultim_h = hanking_ashi_bars(symbol)
                except (ValueError, RuntimeError, requests.RequestException) as error:
                    message = (f"{current_time:%Y-%m-%d %H:%M}: no se evaluarán señales de "
                               f"{symbol} en este ciclo: {error}")
                    print(message)
                    write_messages(message)
                    time.sleep(1)
                    continue

                if position_open:
                    # La salida usa la última vela cerrada al completar el bloque de cuatro horas.
                    exit_candle = penultim_h if four_hour_cycle else last_h
                    is_long = comprobacion_trend == "Buy"
                    position_direction = "ALCISTA" if is_long else "BAJISTA"
                    pnl = get_position_pnl(symbol, parameters.api_key_valeria, parameters.api_secret_valeria,
                                           parameters.url_position)
                    message = f"{current_time:%Y-%m-%d %H:%M}: {symbol} Posición {position_direction} (Valeria): "
                    if exit_candle != int(is_long):
                        message += f"Señal de salida. Se envía orden de cierre. pnl: {pnl}"
                        print(message)
                        write_messages(message)
                        send_close_to_bybit(symbol, parameters.api_key_valeria, parameters.api_secret_valeria,
                                            parameters.url, parameters.url_position)
                        send_telegram_notification(message, parameters.tg_bot_token, parameters.tg_chat_id)
                    else:
                        message += f"Se mantiene la posición. pnl: {pnl}"
                        print(message)
                        write_messages(message)
                    time.sleep(1)
                    continue

                if check_entry:
                    direction = parameters.direccion
                    previous, latest = antepenultim_h, penultim_h
                    if parameters.trade_now:
                        try:
                            direction = consume_trade_now(symbol)
                        except OSError as error:
                            message = f"{current_time:%Y-%m-%d %H:%M}: no se pudo consumir trade_now de {symbol}: {error}"
                            print(message)
                            write_messages(message)
                            continue
                        parameters.direccion = direction
                        previous, latest = penultim_h, last_h

                    if direction == "alcista":
                        entry_condition = long_trend_condition
                    elif direction == "bajista":
                        entry_condition = short_trend_condition
                    else:
                        continue

                    entered = entry_condition(symbol, last_d, previous, latest, parameters, global_parameters)
                    if four_hour_cycle and parameters.trade_now and entered is False:
                        entered = entry_condition(symbol, last_d, antepenultim_h, penultim_h, parameters, global_parameters)

                    if entered is True or (four_hour_cycle and entered is False):
                        try:
                            disable_asset(symbol)
                        except OSError as error:
                            message = (f"{current_time:%Y-%m-%d %H:%M}: {symbol} "
                                       f"No se pudo apagar el activo: {error}")
                            print(message)
                            write_messages(message)
                        else:
                            if entered is False:
                                message = (f"{current_time:%Y-%m-%d %H:%M}: {symbol} "
                                           "Sin señal de entrada en cuatro horas (Valeria). Activo apagado.")
                                print(message)
                                write_messages(message)
                    else:
                        message = f"{current_time:%Y-%m-%d %H:%M}: {symbol} Sin orden de entrada aceptada (Valeria)."
                        print(message)
                        write_messages(message)

        time.sleep(1)

# Press the green button in the gutter to run the script..
if __name__ == '__main__':
    activacion(['BTCUSDT', 'TSLAUSDT', 'TSMUSDT', 'INTCUSDT', 'HOODUSDT', 'METAUSDT', 'GOOGLUSDT', 'AMZNUSDT', 'SNDKUSDT',
                'AAPLUSDT', 'PLTRUSDT', 'MSTRUSDT', 'COINUSDT', 'NVDAUSDT', 'CSCOUSDT', 'ORCLUSDT', 'EWYUSDT',
                'BABAUSDT', 'SPYUSDT', 'SOXLUSDT', 'SPCXUSDT', 'NOKIAUSDT', 'HYUNDAIUSDT', 'XAUUSDT', 'CLUSDT', 'NFLXUSDT', 'ANTUSDT'])
