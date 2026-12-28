from types import SimpleNamespace
import json
from pathlib import Path

from config_storage import configuration_lock, read_config, write_config

# api_key = Valeria
# api_key_prime = Emily

JSON_DIR = Path(__file__).parent / "json_parameters"


RISK_DEFAULTS = {
    "max_threshold": 150,
    "dynamic_qty": True,
    "risk_atr_period": 14,
    "risk_atr_multiplier": 2.0,
    "max_position_value": 15000,
    "risk_reward_ratio": 1.0,
    "max_open_positions": 3,
}

MARKET_DEFAULTS = {
    "dynamic_market": True,
    "max_dynamic_assets": 30,
    "market_grace_hours": 72,
    "min_contract_days": 30,
    "min_bybit_volume_usdt": 10_000_000,
    "max_spread_pct": 0.10,
    "max_slippage_pct": 0.20,
    "correlation_period": 84,
    "max_btc_correlation": 0.70,
    "max_pair_correlation": 0.80,
}

SPRINT_DEFAULTS = {
    "sprint_candles": 4,
    "sprint_atr_period": 14,
    "sprint_atr_multiple": 2.0,
    "sprint_wick_pct": 50.0,
}


def tradingview_url(symbol, configured=None):
    if isinstance(configured, str) and configured.startswith("https://es.tradingview.com/chart/"):
        return configured
    return f"https://es.tradingview.com/chart/E2jFEIh7/?symbol=BYBIT%3A{symbol}.P"


def asset_path(symbol):
    filename = f"parameters_{symbol.lower()}.json"
    fixed = JSON_DIR / filename
    return fixed if fixed.exists() else JSON_DIR / "dynamic" / filename


def create_dynamic_config(symbol):
    """Guarda solo preferencias locales. Las credenciales se leen de BTC en memoria."""
    directory = JSON_DIR / "dynamic"
    directory.mkdir(exist_ok=True)
    with configuration_lock(directory):
        path = asset_path(symbol)
        if path.parent != directory:
            raise ValueError(f"{symbol} ya tiene una configuración permanente")
        previous = read_config(path) if path.exists() else {}
        write_config(path, {
            "symbol": symbol, "asset": symbol[:-4], "crypto": "USDT",
            "url_tradingview": tradingview_url(symbol), "qty": previous.get("qty", 0),
            "status": 0, "trade_now": False, "direccion": previous.get("direccion", "alcista"),
        }, create_mode=0o600)


def get_parameters(symbol: str) -> SimpleNamespace:
    """Lee los parámetros del JSON correspondiente al símbolo.

    Cada llamada lee el archivo desde disco, permitiendo cambios en caliente
    sin reiniciar el programa.
    """
    parameter_file = asset_path(symbol)
    parameters = read_config(parameter_file)
    dynamic = parameter_file.parent != JSON_DIR
    if dynamic:
        account = read_config(JSON_DIR / "parameters_btcusdt.json")
        parameters = account | {key: parameters[key] for key in (
            "symbol", "asset", "crypto", "url_tradingview", "status", "trade_now", "qty", "direccion"
        )}

    return SimpleNamespace(
        symbol=parameters["symbol"],
        dynamic=dynamic,
        url_tradingview=tradingview_url(parameters["symbol"], parameters.get("url_tradingview")),
        asset=parameters["asset"],
        crypto=parameters["crypto"],
        status=parameters["status"],
        direccion=parameters.get("direccion", "alcista"),
        trade_now=parameters.get("trade_now") is True,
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

def consume_trade_now(symbol):
    """Reserva la solicitud y devuelve su dirección actual, una sola vez."""
    path = asset_path(symbol)
    with configuration_lock(path.parent):
        config = read_config(path)
        if config["status"] != 1 or config.get("trade_now") is not True:
            return None
        config["trade_now"] = False
        write_config(path, config)
        return config.get("direccion", "alcista")


def disable_asset(symbol):
    """Desactiva nuevas entradas y cancela cualquier solicitud pendiente."""
    path = asset_path(symbol)
    with configuration_lock(path.parent):
        config = read_config(path)
        config.update(status=0, trade_now=False)
        write_config(path, config)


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
        **{key: parameters.get(key, default) for key, default in MARKET_DEFAULTS.items()},
        **{key: parameters.get(key, default) for key, default in RISK_DEFAULTS.items()},
        **{key: parameters.get(key, default) for key, default in SPRINT_DEFAULTS.items()},
    )

