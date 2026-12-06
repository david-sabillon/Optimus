from types import SimpleNamespace
import json
from pathlib import Path

# api_key = Valeria
# api_key_prime = Emily

JSON_DIR = Path(__file__).parent / "json_parameters"

def get_parameters(symbol: str) -> SimpleNamespace:
    """Lee los parámetros del JSON correspondiente al símbolo.

    Cada llamada lee el archivo desde disco, permitiendo cambios en caliente
    sin reiniciar el programa.
    """
    parameter_file = JSON_DIR / f"parameters_{symbol.lower()}.json"
    with parameter_file.open("r", encoding="utf-8") as file:
        parameters = json.load(file)

    return SimpleNamespace(
        symbol=parameters["symbol"],
        asset=parameters["asset"],
        crypto=parameters["crypto"],
        status=parameters["status"],
        direccion=parameters.get("direccion", "alcista"),
        api_key_valeria=parameters["api_key_valeria"],
        api_secret_valeria=parameters["api_secret_valeria"],
        api_key_emily=parameters["api_key_emily"],
        api_secret_emily=parameters["api_secret_emily"],
        api_key_danilo=parameters["api_key_danilo"],
        api_secret_danilo=parameters["api_secret_danilo"],
        software=parameters["software"],
        qty=parameters["qty"],
        url=parameters["url_demo"],
        url_position=parameters["url_position_demo"],
        tg_bot_token=parameters["bot_token"],
        tg_chat_id=parameters["chat_id"]
    )

def get_global_parameters() -> SimpleNamespace:
    """Parametros que definen el comportamiento general en cada iteracion
    """
    parameter_file = JSON_DIR / f"global_parameters.json"
    with parameter_file.open("r", encoding="utf-8") as file:
        parameters = json.load(file)

    return SimpleNamespace(
        trend_market=parameters["trend_market"],
        range_market=parameters["range_market"],
        system_on=parameters["system_on"],
        pnl_nr=parameters["pnl_nr"],
        max_threshold=parameters["max_threshold"]
    )

