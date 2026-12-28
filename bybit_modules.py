from urllib.parse import urlencode
from uuid import uuid4
import time
import hashlib
import json
import hmac
import requests
from datetime import datetime


from activity import event


def write_messages(message):
    event("bybit", "WARNING", mensaje=message)


def get_kline_data(symbol, interval, limit, max_retries=5, wait_time=5):
    """Obtiene velas y reintenta con espera incremental ante límites de Bybit."""
    current_time = datetime.now()
    url = "https://api.bybit.com/v5/market/kline"
    params = {
        'category': 'linear',
        'symbol': symbol,
        'interval': interval,       # Especifica la temporalidad
        'limit': limit              # Especifica la cantidad de velas
    }
    error_message = f'No se recibió una respuesta válida de Bybit'

    for attempt in range(max_retries):
        try:
            response = requests.get(url, params=params, timeout=15)
            if response.status_code == 429:
                error_message = f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} HTTP 429: Too Many Requests."
                write_messages(error_message)
                print(error_message)
            else:
                response.raise_for_status()
                payload = response.json()
                ret_code = payload.get("retCode")

                if ret_code == 0:
                    return payload.get("result", {}).get("list", [])

                ret_message = payload.get("retMsg", "error desconocido")
                error_message = f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} {ret_message} (retCode={ret_code})"
                write_messages(error_message)
                print(error_message)
                if ret_code != 10006 and "too many visits" not in ret_message.lower():
                    raise RuntimeError(
                        "Bybit no devolvió velas para "
                        f"{symbol} ({interval}): {ret_message}"
                    )

            if attempt == max_retries - 1:
                break

            delay = wait_time * (attempt + 1)
            message_delay = (
                f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                f"Límite de Bybit al consultar {symbol} ({interval}); "
                f"reintento {attempt + 2}/{max_retries} en {delay} segundos."
            )
            write_messages(message_delay)
            print(message_delay)
            time.sleep(delay)

        except requests.HTTPError as error:
            if error.response is None or error.response.status_code != 429:
                raise
            error_message = f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} HTTP 429: Too Many Requests"
            write_messages(error_message)
            print(error_message)
            if attempt == max_retries - 1:
                break
            delay = wait_time * (attempt + 1)
            message_delay = (
                f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                f"Límite de Bybit al consultar {symbol} ({interval}); "
                f"reintento {attempt + 2}/{max_retries} en {delay} segundos."
            )
            write_messages(message_delay)
            print(message_delay)
            time.sleep(delay)
        except requests.ConnectionError as error:
            error_message = f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} error de conexión: {error}"
            write_messages(error_message)
            print(error_message)
            if attempt == max_retries - 1:
                break
            delay = wait_time * (attempt + 1)
            message_connection = (
                f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                f"Error de conexión al consultar {symbol} ({interval}); "
                f"reintento {attempt + 2}/{max_retries} en {delay} segundos."
            )
            write_messages(message_connection)
            print(message_connection)
            time.sleep(delay)
        except requests.Timeout as error:
            error_message = f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} timeout de conexión: {error}"
            write_messages(error_message)
            print(error_message)
            if attempt == max_retries - 1:
                break
            delay = wait_time * (attempt + 1)
            message_time_out = (
                f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                f"Timeout al consultar {symbol} ({interval}); "
                f"reintento {attempt + 2}/{max_retries} en {delay} segundos."
            )
            write_messages(message_time_out)
            print(message_time_out)
            time.sleep(delay)

    raise RuntimeError(
        f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
        f"Bybit no devolvió velas para {symbol} ({interval}) después de "
        f"{max_retries} intentos: {error_message}"
    )

def send_order_to_bybit(symbol, side, api_key, api_secret, qty, url, stoploss, takeprofit, max_retries=5, wait_time=5):
    """Envía una orden de mercado al API de Bybit con reintentos en caso de error."""
    order_id = uuid4().hex  # El mismo identificador en todos los reintentos.
    current_time = datetime.now()

    for attempt in range(max_retries):
        try:
            timestamp = str(int(time.time() * 1000))  # Tiempo en milisegundos
            recv_window = "5000"

            # Crear el cuerpo de la solicitud para una orden de mercado
            order_data = {
                "category": "linear",
                "symbol": symbol,
                "side": side,  # "Buy" o "Sell"
                "orderType": "Market",  # Orden de mercado
                "qty": str(qty),  # Cantidad
                "timeInForce": "IOC",  # Ejecutar inmediatamente
                "reduceOnly": "false",
                "closeOnTrigger": "false",
                "orderLinkId": order_id,
                "stopLoss": str(stoploss),
                "takeProfit": str(takeprofit),
            }

            # Serializar el cuerpo de la solicitud
            body_json = json.dumps(order_data, separators=(',', ':'))

            # Generar firma
            payload = f"{timestamp}{api_key}{recv_window}{body_json}"
            signature = hmac.new(
                bytes(api_secret, 'utf-8'),
                bytes(payload, 'utf-8'),
                hashlib.sha256
            ).hexdigest()

            # Configurar headers
            headers = {
                "Content-Type": "application/json",
                "X-BAPI-API-KEY": api_key,
                "X-BAPI-TIMESTAMP": timestamp,
                "X-BAPI-SIGN": signature,
                "X-BAPI-RECV-WINDOW": recv_window,
            }

            event("bybit.enviar_entrada", simbolo=symbol, orden=order_id, intento=attempt + 1)
            response = requests.post(url, headers=headers, data=body_json, timeout=15)

            # Bybit puede responder HTTP 200 incluso si rechaza la orden.
            if response.status_code == 200 and response.json().get("retCode") == 0:
                sent_order = f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} Orden de mercado enviada exitosamente."
                event("bybit.entrada_aceptada", simbolo=symbol, orden=order_id, lado=side, cantidad=qty)
                print(sent_order)
                return True

            try:
                error_detail = response.json().get("retCode", "sin código")
            except ValueError:
                error_detail = "sin código"
            order_error = (
                f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                f"Error al enviar la orden (Intento {attempt + 1}/{max_retries}): "
                f"HTTP {response.status_code} - {error_detail}"
            )
            write_messages(order_error)
            print(order_error)

        except Exception as e:
            exception_error = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                               f"Error al procesar la orden (Intento {attempt + 1}/{max_retries}): {type(e).__name__}")
            write_messages(exception_error)
            print(exception_error)

        # Esperar antes de reintentar
        time.sleep(wait_time)

    network_error = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                     f"No se pudo enviar la orden después de {max_retries} intentos.")
    write_messages(network_error)
    print(network_error)
    return False

def send_close_to_bybit(symbol, api_key, api_secret, url, url_position, max_retries=5, wait_time=5):
    """
    Cierra una posición abierta en Bybit enviando una orden de mercado en la dirección opuesta.
    Si la API no responde correctamente, reintenta hasta `max_retries` veces con `wait_time` segundos de espera.
    """
    url_position = url_position
    url_order = url
    current_time = datetime.now()

    for attempt in range(max_retries):
        try:
            timestamp = str(int(time.time() * 1000))  # Tiempo en milisegundos
            recv_window = "5000"

            # Obtener información de la posición abierta
            params = {"category": "linear", "symbol": symbol}
            params_query = "&".join(f"{key}={value}" for key, value in params.items())

            payload = f"{timestamp}{api_key}{recv_window}{params_query}"
            signature = hmac.new(
                bytes(api_secret, 'utf-8'),
                bytes(payload, 'utf-8'),
                hashlib.sha256
            ).hexdigest()

            headers = {
                "Content-Type": "application/json",
                "X-BAPI-API-KEY": api_key,
                "X-BAPI-TIMESTAMP": timestamp,
                "X-BAPI-SIGN": signature,
                "X-BAPI-RECV-WINDOW": recv_window,
            }

            response = requests.get(url_position, headers=headers, params=params, timeout=15)

            if response.status_code != 200:
                error_message = f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} Error al obtener posición: HTTP {response.status_code}"
                write_messages(error_message)
                print(error_message)
                time.sleep(wait_time)
                continue

            data = response.json()
            if data.get("retCode") != 0:
                error_api = f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} Error en la API: {data.get('retCode')}"
                write_messages(error_api)
                print(error_api)
                time.sleep(wait_time)
                continue

            position = data.get("result", {}).get("list", [])[0]  # Obtener la primera posición
            size = float(position.get("size", 0))
            side = position.get("side")

            if size == 0:
                no_open_position = f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} No hay posiciones abiertas para cerrar."
                write_messages(no_open_position)
                print(no_open_position)
                return False

            # Definir la orden opuesta
            close_side = "Sell" if side == "Buy" else "Buy"

            order_data = {
                "category": "linear",
                "symbol": symbol,
                "side": close_side,
                "orderType": "Market",  # Orden de mercado
                "qty": str(size),
                "timeInForce": "IOC"
            }

            body_json = json.dumps(order_data, separators=(',', ':'))

            payload_order = f"{timestamp}{api_key}{recv_window}{body_json}"
            signature_order = hmac.new(
                bytes(api_secret, 'utf-8'),
                bytes(payload_order, 'utf-8'),
                hashlib.sha256
            ).hexdigest()

            headers["X-BAPI-SIGN"] = signature_order  # Actualizar firma

            event("bybit.enviar_cierre", simbolo=symbol, intento=attempt + 1, lado=close_side, cantidad=size)
            response_order = requests.post(url_order, headers=headers, data=body_json, timeout=15)

            if response_order.status_code == 200:
                data_order = response_order.json()
                if data_order.get("retCode") == 0:
                    closed_position = f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} Posición cerrada exitosamente."
                    event("bybit.cierre_aceptado", simbolo=symbol, lado=close_side, cantidad=size)
                    print(closed_position)
                    return True
                else:
                    error_api = f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} Error en la API: {data_order.get('retCode')}"
                    write_messages(error_api)
                    print(error_api)

            else:
                close_error = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                               f"Error al cerrar la posición (Intento {attempt + 1}/{max_retries}): HTTP {response_order.status_code}")
                write_messages(close_error)
                print(close_error)

        except Exception as e:
            request_error = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                             f"Error al procesar la solicitud (Intento {attempt + 1}/{max_retries}): {type(e).__name__}")
            write_messages(request_error)
            print(request_error)

        time.sleep(wait_time)

    close_error = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                   f"No se pudo cerrar la posición después de {max_retries} intentos.")
    write_messages(close_error)
    print(close_error)
    return False

def is_position_open(symbol, api_key, api_secret, url_position, max_retries=5, wait_time=3):
    """
    Consulta en Bybit si hay una posición abierta para el símbolo dado.
    Devuelve "Buy" o "Sell" si hay posición abierta (size > 0),
    False si no hay posición y None si falla la comprobación.
    """
    current_time = datetime.now()

    for attempt in range(max_retries):
        try:
            timestamp = str(int(time.time() * 1000))
            recv_window = "5000"

            params = {"category": "linear", "symbol": symbol}
            params_query = "&".join(f"{key}={value}" for key, value in params.items())

            payload = f"{timestamp}{api_key}{recv_window}{params_query}"
            signature = hmac.new(
                bytes(api_secret, 'utf-8'),
                bytes(payload, 'utf-8'),
                hashlib.sha256
            ).hexdigest()

            headers = {
                "Content-Type": "application/json",
                "X-BAPI-API-KEY": api_key,
                "X-BAPI-TIMESTAMP": timestamp,
                "X-BAPI-SIGN": signature,
                "X-BAPI-RECV-WINDOW": recv_window,
            }

            response = requests.get(url_position, headers=headers, params=params, timeout=15)

            if response.status_code != 200:
                error_message = f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} Error al obtener posición: HTTP {response.status_code}"
                write_messages(error_message)
                print(error_message)
                time.sleep(wait_time)
                continue

            data = response.json()
            if data.get("retCode") != 0:
                error_api = f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} Error en la API: {data.get('retCode')}"
                write_messages(error_api)
                print(error_api)
                time.sleep(wait_time)
                continue

            positions = data.get("result", {}).get("list", [])

            if not positions:
                # No hay posiciones en la lista
                return False

            position = positions[0]
            size = float(position.get("size", 0))

            if size > 0:
                return position.get("side")
            else:
                return False

        except Exception as e:
            position_error = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                              f"Error al consultar la posición (Intento {attempt + 1}/{max_retries}): {type(e).__name__}")
            write_messages(position_error)
            print(position_error)
            time.sleep(wait_time)

    position_error = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                      "No se pudo verificar la posición después de varios intentos.")
    write_messages(position_error)
    print(position_error)
    return None

def get_position_pnl(symbol, api_key, api_secret, url_position, max_retries=5, wait_time=3):
    """Consulta el P/L no realizado de una posición y lo devuelve como entero."""
    current_time = datetime.now()

    for attempt in range(max_retries):
        try:
            timestamp = str(int(time.time() * 1000))
            recv_window = "5000"

            params = {"category": "linear", "symbol": symbol}
            params_query = "&".join(f"{key}={value}" for key, value in params.items())

            payload = f"{timestamp}{api_key}{recv_window}{params_query}"
            signature = hmac.new(
                bytes(api_secret, 'utf-8'),
                bytes(payload, 'utf-8'),
                hashlib.sha256
            ).hexdigest()

            headers = {
                "Content-Type": "application/json",
                "X-BAPI-API-KEY": api_key,
                "X-BAPI-TIMESTAMP": timestamp,
                "X-BAPI-SIGN": signature,
                "X-BAPI-RECV-WINDOW": recv_window,
            }

            response = requests.get(url_position, headers=headers, params=params, timeout=15)

            if response.status_code != 200:
                error_message = f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} Error al obtener P/L: HTTP {response.status_code}"
                write_messages(error_message)
                print(error_message)
                time.sleep(wait_time)
                continue

            data = response.json()
            if data.get("retCode") != 0:
                error_api = f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} Error en la API: {data.get('retCode')}"
                write_messages(error_api)
                print(error_api)
                time.sleep(wait_time)
                continue

            positions = data.get("result", {}).get("list", [])
            if not positions:
                return 0

            return int(float(positions[0].get("unrealisedPnl", 0)))

        except Exception as e:
            pnl_error = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                         f"Error al consultar el P/L (Intento {attempt + 1}/{max_retries}): {type(e).__name__}")
            write_messages(pnl_error)
            print(pnl_error)
            time.sleep(wait_time)

    pnl_error = (f"{current_time.date()} {current_time.hour}:0{current_time.minute}: {symbol} "
                 "No se pudo consultar el P/L después de varios intentos.")
    write_messages(pnl_error)
    print(pnl_error)
    return 0


def get_linear_instrument(symbol):
    response = requests.get("https://api.bybit.com/v5/market/instruments-info",
                            params={"category": "linear", "symbol": symbol}, timeout=15)
    response.raise_for_status()
    payload = response.json()
    if payload["retCode"] == 0:
        for item in payload["result"]["list"]:
            if item["symbol"] == symbol and item["status"] == "Trading" and item["settleCoin"] == "USDT":
                return item
    raise RuntimeError(f"No se pudo validar el contrato lineal USDT de {symbol}")


def open_usdt_positions(parameters):
    """Incluye operaciones manuales y ambos lados de una posición en modo cobertura."""
    key = parameters.api_key_valeria
    params = {"category": "linear", "settleCoin": "USDT", "limit": 200}
    positions = set()
    seen = set()
    while True:
        timestamp = str(int(time.time() * 1000))
        query = urlencode(params)
        payload = f"{timestamp}{key}5000{query}"
        signature = hmac.new(parameters.api_secret_valeria.encode(), payload.encode(), hashlib.sha256).hexdigest()
        headers = {"X-BAPI-API-KEY": key, "X-BAPI-TIMESTAMP": timestamp,
                   "X-BAPI-SIGN": signature, "X-BAPI-RECV-WINDOW": "5000"}
        response = requests.get(parameters.url_position, params=query, headers=headers, timeout=15)
        response.raise_for_status()
        data = response.json()
        if data["retCode"] != 0:
            raise RuntimeError(f"No se pudo verificar el límite de posiciones ({data['retCode']})")
        result = data["result"]
        for row in result["list"]:
            if float(row["size"]) > 0:
                positions.add((row["symbol"], row["side"]))
        cursor = result["nextPageCursor"]
        if not cursor:
            return positions
        if cursor in seen:
            raise RuntimeError("Paginación repetida al consultar las posiciones")
        seen.add(cursor)
        params["cursor"] = cursor
