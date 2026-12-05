from miscelaneos import thresholds, write_messages, send_telegram_notification
from datetime import datetime
from bybit_modules import send_order_to_bybit
import time


def long_trend_condition(symbol, last_d, antepenultim_h,  penultim_h, parameters, global_parameters):
    """Funcion para verificar senales alcistas en dias de tendencia (Valeria)"""
    from calculations import ajustar_qty
    current_time = datetime.now()
    trend_profile = True if ((current_time.weekday() in (0, 1, 2, 3) and global_parameters.trend_market == True) or
                             (current_time.weekday() in (4, 5, 6) and global_parameters.range_market == False)) else False  # 0 = lunes
    if last_d == 1 and (antepenultim_h == 0 and penultim_h == 1) and trend_profile:  # Diario: Alcista, Señal: Alcista
        qty_div = ajustar_qty(parameters.qty)
        high, low = thresholds(symbol, qty_div, global_parameters.max_threshold)
        message = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
            f"Posicion ALCISTA (Valeria): Condiciones de entrada favorables. Se procede con envio de orden.")
        print(message)
        write_messages(message)
        send_order_to_bybit(symbol, "Buy", parameters.api_key_valeria, parameters.api_secret_valeria,
                            qty=qty_div, url=parameters.url, stoploss=low, takeprofit=high)
        send_telegram_notification(message, parameters.tg_bot_token, parameters.tg_chat_id)
        time.sleep(1)
        return True
    elif trend_profile:
        return False
    return None

def short_trend_condition(symbol, last_d, antepenultim_h,  penultim_h, parameters, global_parameters):
    """Funcion para verificar senales bajistas en dias de tendencia (Valeria)"""
    from calculations import ajustar_qty
    current_time = datetime.now()
    trend_profile = True if ((current_time.weekday() in (0, 1, 2, 3) and global_parameters.trend_market == True) or
                             (current_time.weekday() in (4, 5,
                                                         6) and global_parameters.range_market == False)) else False  # 0 = lunes
    if last_d == 0 and (antepenultim_h == 1 and penultim_h == 0) and trend_profile:  # Diario: Alcista, Señal: Alcista
        qty_div = ajustar_qty(parameters.qty)
        high, low = thresholds(symbol, qty_div, global_parameters.max_threshold)
        message = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
            f"Posicion BAJISTA (Valeria): Condiciones de entrada favorables. Se procede con envio de orden.")
        print(message)
        write_messages(message)
        send_order_to_bybit(symbol, "Sell", parameters.api_key_valeria, parameters.api_secret_valeria,
                            qty=qty_div, url=parameters.url, stoploss=high, takeprofit=low)
        send_telegram_notification(message, parameters.tg_bot_token, parameters.tg_chat_id)
        return True
    elif trend_profile:
        return False
    return None



def short_range_condition(symbol, last_d, antepenultim_h,  penultim_h, parameters, global_parameters):
    """Funcion para verificar senales bajistas en dias de rango (Emily)"""
    current_time = datetime.now()
    range_profile = True if ((current_time.weekday() in (4, 5, 6) and global_parameters.range_market == True) or  # 4 = Viernes
                (current_time.weekday() in (0, 1, 2, 3) and global_parameters.trend_market == False)) else False
    if last_d == 0 and (antepenultim_h == 0 and penultim_h == 1) and range_profile:  # Diario: Bajista, Señal: alcista
        high, low = thresholds(symbol, parameters.qty, global_parameters.max_threshold)
        message = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                   f"Posicion BAJISTA (Emily): Condiciones de entrada favorables. Se procede con envio de orden.")
        print(message)
        write_messages(message)
        send_order_to_bybit(symbol, "Sell", parameters.api_key_emily,
                            parameters.api_secret_emily, parameters.qty, parameters.url,
                            stoploss=high, takeprofit=low)  # INSTANCIA SECUNDARIA (Emily)
        send_telegram_notification(message, parameters.tg_bot_token, parameters.tg_chat_id)
        time.sleep(1)
        return True
    elif range_profile:
        return False
    return None

def long_range_condition(symbol, last_d, antepenultim_h,  penultim_h, parameters, global_parameters):
    """Funcion para verificar senales alcistas en dias de rango (Emily)"""
    current_time = datetime.now()
    range_profile = True if (
                (current_time.weekday() in (4, 5, 6) and global_parameters.range_market == True) or  # 4 = Viernes
                (current_time.weekday() in (0, 1, 2, 3) and global_parameters.trend_market == False)) else False
    if last_d == 1 and (antepenultim_h == 1 and penultim_h == 0) and range_profile:  # Diario: Bajista, Señal: alcista
        high, low = thresholds(symbol, parameters.qty, global_parameters.max_threshold)
        message = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
            f"Posicion ALCISTA (Emily): Condiciones de entrada favorables. Se procede con envio de orden.")
        print(message)
        write_messages(message)
        send_order_to_bybit(symbol, "Buy", parameters.api_key_emily,
                            parameters.api_secret_emily, parameters.qty, parameters.url,
                            stoploss=low, takeprofit=high)  # INSTANCIA SECUNDARIA (Emily)
        send_telegram_notification(message, parameters.tg_bot_token, parameters.tg_chat_id)
        return True
    elif range_profile:
        return False
    return None



def short_partial_condition(symbol, last_d, antepenultim_h,  penultim_h, parameters, global_parameters):
    """Funcion para verificar senales bajistas en todos los dias pero en horario de baja volatilidad (Danilo)"""
    current_time = datetime.now()
    partial_profile = True if ((current_time.weekday() in (0, 1, 2, 3) and global_parameters.range_market == True
                                and current_time.hour in (1, 5, 21)) or (current_time.weekday() in (4, 5,
                                                                                                    6)) and global_parameters.range_market == True
                               and current_time.hour in (1, 5, 9, 13, 17, 21)) else False  # 4 = Viernes
    if last_d == 0 and (antepenultim_h == 0 and penultim_h == 1) and partial_profile:  # Diario: Bajista, Señal: alcista
        high, low = thresholds(symbol, parameters.qty, global_parameters.max_threshold)
        message = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                   f"Posicion BAJISTA (Danilo): Condiciones de entrada favorables. Se procede con envio de orden.")
        print(message)
        write_messages(message)
        send_order_to_bybit(symbol, "Sell", parameters.api_key_danilo,
                            parameters.api_secret_danilo, parameters.qty, parameters.url,
                            stoploss=high, takeprofit=low)  # INSTANCIA TERCIARIA (Danilo)
        send_telegram_notification(message, parameters.tg_bot_token, parameters.tg_chat_id)
        return True
    elif partial_profile:
        return False
    return None


def long_partial_condition(symbol, last_d, antepenultim_h,  penultim_h, parameters, global_parameters):
    """Funcion para verificar senales alcistas en todos los dias pero en horario de baja volatilidad (Danilo)"""
    current_time = datetime.now()
    partial_profile = True if ((current_time.weekday() in (0, 1, 2, 3) and global_parameters.range_market == True
                                and current_time.hour in (1, 5, 9)) or (current_time.weekday() in (4, 5,
                                                                                                   6)) and global_parameters.range_market == True
                               and current_time.hour in (1, 5, 9, 13, 17, 21)) else False  # 4 = Viernes
    if last_d == 1 and (antepenultim_h == 1 and penultim_h == 0) and partial_profile:  # Diario: Bajista, Señal: alcista
        high, low = thresholds(symbol, parameters.qty, global_parameters.max_threshold)
        message = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
            f"Posicion ALCISTA (Danilo): Condiciones de entrada favorables. Se procede con envio de orden.")
        print(message)
        write_messages(message)
        send_order_to_bybit(symbol, "Buy", parameters.api_key_danilo,
                            parameters.api_secret_danilo, parameters.qty, parameters.url,
                            stoploss=low, takeprofit=high)  # INSTANCIA TERCIARIA (Danilo)
        send_telegram_notification(message, parameters.tg_bot_token, parameters.tg_chat_id)
        return True
    elif partial_profile:
        return False
    return None