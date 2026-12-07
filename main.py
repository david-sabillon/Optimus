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
    while True:
        current_time = datetime.now()
        if current_time.minute == 1 and current_time.second == 10:
            for symbol in symbols:
                # Se extraen los parametros globales del sistema
                global_parameters = get_global_parameters()

                # Se extrae los parametros segun que simbolo se itera
                parameters = get_parameters(symbol)

                if not global_parameters.system_on:
                    continue

                # Un activo apagado puede tener una posición que todavía hay que gestionar.
                comprobacion_trend = is_position_open(symbol, parameters.api_key_valeria, parameters.api_secret_valeria, parameters.url_position)
                four_hour_cycle = current_time.hour in (1, 5, 9, 13, 17, 21)
                check_entry = parameters.status == 1 and (parameters.trade_now or four_hour_cycle)
                if comprobacion_trend is None or (comprobacion_trend is False and not check_entry):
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

                # Comprobacion cada hora de posiciones abiertas que vayan contra tendencia antes del cierre de la vela

                # ---------- Comprobacion de la posicion de la instancia primaria trend en 1 hora (Valeria) ----------
                if not four_hour_cycle:
                    if comprobacion_trend == "Buy":
                        pnl = get_position_pnl(symbol, parameters.api_key_valeria, parameters.api_secret_valeria,
                                               parameters.url_position)
                        if last_h == 0:
                            message = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                                       f"Posicion ALCISTA (Valeria): Vela en desarrollo bajista. Se envia orden de salida de la posicion. pnl: {pnl}")
                            print(message)
                            write_messages(message)
                            send_close_to_bybit(symbol, parameters.api_key_valeria, parameters.api_secret_valeria, parameters.url,
                                                parameters.url_position)
                            send_telegram_notification(message, parameters.tg_bot_token, parameters.tg_chat_id)
                            time.sleep(1)

                        else:
                            message = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                                       f"Posicion ALCISTA (Valeria): La posicion continua en tendencia alcista. Se reinicia el ciclo de comprobacion dentro de una hora. pnl: {pnl}")
                            print(message)
                            write_messages(message)
                            time.sleep(1)


                    elif comprobacion_trend == "Sell":
                        pnl = get_position_pnl(symbol, parameters.api_key_valeria, parameters.api_secret_valeria, parameters.url_position)
                        if last_h == 1:
                            message = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                                       f"Posicion BAJISTA (Valeria): Vela en desarrollo alcista. Se envia orden de salida de la posicion. pnl: {pnl}")
                            print(message)
                            write_messages(message)
                            send_close_to_bybit(symbol, parameters.api_key_valeria, parameters.api_secret_valeria, parameters.url,
                                                parameters.url_position)
                            send_telegram_notification(message, parameters.tg_bot_token, parameters.tg_chat_id)
                            time.sleep(1)

                        else:
                            message = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                                       f"Posicion BAJISTA (Valeria): La posicion continua en tendencia bajista. Se reinicia el ciclo de comprobacion dentro de una hora. pnl: {pnl}")
                            print(message)
                            write_messages(message)
                            time.sleep(1)

                else:
                    # -------- Comprobacion para la posicion de la instancia primaria Trend en CUATRO HORAS (Valeria) ---------
                    if comprobacion_trend == "Buy":
                        pnl = get_position_pnl(symbol, parameters.api_key_valeria, parameters.api_secret_valeria,
                                               parameters.url_position)
                        if penultim_h == 0:
                            message = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                                       f"Posicion ALCISTA (Valeria): Se produce señal de salida de la posicion. pnl: {pnl}")
                            print(message)
                            write_messages(message)
                            send_close_to_bybit(symbol, parameters.api_key_valeria, parameters.api_secret_valeria, parameters.url, parameters.url_position)
                            send_telegram_notification(message, parameters.tg_bot_token, parameters.tg_chat_id)
                            time.sleep(1)

                        else:
                            message = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                                       f"Posicion ALCISTA (Valeria): Activa y sin cambios. Se mantiene la posicion. pnl: {pnl} ")
                            print(message)
                            write_messages(message)
                            time.sleep(1)

                    if comprobacion_trend == "Sell":
                        pnl = get_position_pnl(symbol, parameters.api_key_valeria, parameters.api_secret_valeria,
                                               parameters.url_position)
                        if penultim_h == 1:
                            message = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                                       f"Posicion BAJISTA (Valeria): Se produce señal de salida de la posicion. pnl: {pnl}")
                            print(message)
                            write_messages(message)
                            send_close_to_bybit(symbol, parameters.api_key_valeria, parameters.api_secret_valeria, parameters.url, parameters.url_position)
                            send_telegram_notification(message, parameters.tg_bot_token, parameters.tg_chat_id)
                            time.sleep(1)

                        else:
                            message = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                                       f"Posicion BAJISTA (Valeria): Activa y sin cambios. Se mantiene la posicion. pnl: {pnl}")
                            print(message)
                            write_messages(message)
                            time.sleep(1)

                if comprobacion_trend is False and check_entry:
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
