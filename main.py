from datetime import datetime
import time
import requests

# Modulos locales
from calculations import hanking_ashi_bars
from bybit_modules import is_position_open, send_close_to_bybit, get_position_pnl
from miscelaneos import send_telegram_notification, write_messages
from parameters_file import get_parameters, get_global_parameters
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

                # Se realiza comprobacion si el simbolo esta marcado como activo en el json
                if parameters.status == 1 and global_parameters.system_on == True:
                    pass
                else:
                    continue

            # Se comprueba si hay una orden abierta
                comprobacion_trend = is_position_open(symbol, parameters.api_key_valeria, parameters.api_secret_valeria, parameters.url_position)

                # Solo se Descargara datos si hay posicion abierta (en ciclo de hora) o esta en el ciclo de cuatro horas
                if (comprobacion_trend in ("Buy", "Sell")
                        or current_time.hour in (1, 5, 9, 13, 17, 21)):

                    # Descarga los datos historicos en las tres temporalidades
                    try:
                        (
                            last_d, last_h,
                            penultim_d, penultim_h,
                            antepenultim_d, antepenultim_h,
                        ) = hanking_ashi_bars(symbol)
                    except (ValueError, RuntimeError, requests.RequestException) as error:
                        message = (f"{current_time:%Y-%m-%d %H:%M}: no se evaluarán señales de "
                        f"{symbol} en este ciclo: {error}")
                        print(message)
                        write_messages(message)
                        time.sleep(1)
                        continue

                # Comprobacion cada hora de posiciones abiertas que vayan contra tendencia antes del cierre de la vela

                # ---------- Comprobacion de la posicion de la instancia primaria trend en 1 hora (Valeria) ----------
                if current_time.hour in (0, 2, 3, 4, 6, 7, 8, 10, 11, 12, 14, 15, 16, 18, 19, 20, 22, 23):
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
                    # Comienza la logica condicional para comprobar direccion de posicion abierta o señal de entrada en #### CUATRO HORAS ####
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

                # SI NO HAY ORDEN ABIERTA, SE COMPRUEBAN LAS CONDICIONES DE ENTRADA EN CUATRO HORAS
                if current_time.hour in (1, 5, 9, 13, 17, 21):
                    if comprobacion_trend not in ("Buy", "Sell"):
                        _long_trend_condition = long_trend_condition(symbol, last_d, antepenultim_h, penultim_h, parameters, global_parameters)
                        _short_trend_condition = short_trend_condition(symbol, last_d, antepenultim_h, penultim_h, parameters, global_parameters)
                        if _long_trend_condition == False and _short_trend_condition == False:
                            message = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                                       f"Sin señales de activacion (Valeria). Se reinicia el ciclo de comprobacion dentro de cuatro horas.")
                            if parameters.status == 1:
                                print(message)
                            write_messages(message)

        time.sleep(1)

# Press the green button in the gutter to run the script..
if __name__ == '__main__':
    activacion(['BTCUSDT', 'TSLAUSDT', 'TSMUSDT', 'INTCUSDT', 'HOODUSDT', 'METAUSDT', 'GOOGLUSDT', 'AMZNUSDT', 'SNDKUSDT',
                'AAPLUSDT', 'PLTRUSDT', 'MSTRUSDT', 'COINUSDT', 'NVDAUSDT', 'CSCOUSDT', 'ORCLUSDT', 'EWYUSDT',
                'BABAUSDT', 'SPYUSDT', 'SOXLUSDT', 'SPCXUSDT', 'NOKIAUSDT', 'HYUNDAIUSDT', 'XAUUSDT', 'CLUSDT', 'NFLXUSDT', 'ANTUSDT'])
