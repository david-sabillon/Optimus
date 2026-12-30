import json
import logging
import sqlite3
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from django import forms
from django.core.paginator import Paginator
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST
from django.views.csrf import csrf_failure as default_csrf_failure

from activity import event
from .security import client_ip
from config_storage import configuration_lock, read_config, write_config
import main
import market_store
import scanner
from parameters_file import JSON_DIR, MARKET_DEFAULTS, RISK_DEFAULTS, SPRINT_DEFAULTS, tradingview_url

DIRECTIONS = [("alcista", "Alcista"), ("bajista", "Bajista")]
logger = logging.getLogger(__name__)


def csrf_failure(request, reason=""):
    event("panel.csrf_rechazado", "WARNING", ip=client_ip(request))
    if request.headers.get("Accept") == "application/json":
        return JsonResponse({"error": f"Django rechazó la comprobación CSRF: {reason}"}, status=403)
    return default_csrf_failure(request, reason=reason)


class StatusForm(forms.Form):
    status = forms.TypedChoiceField(choices=[("0", "Apagado"), ("1", "Encendido")], coerce=int)


class DirectionForm(forms.Form):
    direccion = forms.ChoiceField(choices=DIRECTIONS)


class AssetSettingsForm(forms.Form):
    asset = forms.CharField(label="Activo base")
    crypto = forms.CharField(label="Moneda de cotización")
    software = forms.CharField(label="Software", required=False)
    url_demo = forms.URLField(label="URL de órdenes (demo)")
    url_position_demo = forms.URLField(label="URL de posiciones (demo)")
    url = forms.URLField(label="URL de órdenes")
    url_position = forms.URLField(label="URL de posiciones")
    chat_id = forms.CharField(label="ID del chat", required=False)


class GlobalSettingsForm(forms.Form):
    system_on = forms.BooleanField(label="Procesamiento global", required=False)
    pnl_nr = forms.FloatField(label="Umbral de PnL")
    max_threshold = forms.FloatField(label="Riesgo por operación (USDT)", min_value=0.01)
    risk_atr_period = forms.IntegerField(label="ATR de riesgo · Velas 4H cerradas", min_value=1, max_value=998)
    risk_atr_multiplier = forms.FloatField(label="Distancia del stop en ATR", min_value=0.01)
    max_position_value = forms.FloatField(label="Exposición máxima por posición (USDT)", min_value=0.01)
    risk_reward_ratio = forms.FloatField(label="Beneficio por unidad de riesgo", min_value=0.01)
    max_open_positions = forms.IntegerField(label="Máximo de posiciones abiertas (USDT)", min_value=1)
    sprint_candles = forms.IntegerField(label="Sprint · Velas HA 4H consecutivas", min_value=2, max_value=40)
    sprint_atr_period = forms.IntegerField(label="Sprint · Velas anteriores para el ATR", min_value=1, max_value=50)
    sprint_atr_multiple = forms.FloatField(label="Sprint · Recorrido mínimo en múltiplos del ATR", min_value=0.01)
    sprint_wick_pct = forms.FloatField(label="Sprint · Mecha de rechazo mínima (% del rango)",
                                       min_value=1, max_value=100)


class MarketSettingsForm(forms.Form):
    dynamic_market = forms.BooleanField(label="Explorar criptomonedas de Bybit", required=False)
    max_dynamic_assets = forms.IntegerField(label="Selección máxima por ciclo", min_value=1, max_value=100)
    market_grace_hours = forms.IntegerField(label="Horas de gracia", min_value=1)
    min_contract_days = forms.IntegerField(label="Antigüedad mínima en días", min_value=0)
    min_bybit_volume_usdt = forms.FloatField(label="Volumen mínimo 24 h (USDT)", min_value=1)
    max_spread_pct = forms.FloatField(label="Spread máximo (%)", min_value=0.001, max_value=100)
    max_slippage_pct = forms.FloatField(label="Deslizamiento máximo (%)", min_value=0.001, max_value=100)
    correlation_period = forms.IntegerField(label="Correlación · Velas 4H", min_value=42, max_value=998)
    max_btc_correlation = forms.FloatField(label="Correlación absoluta máxima con BTC", min_value=0, max_value=1)
    max_pair_correlation = forms.FloatField(label="Correlación absoluta máxima entre posiciones y candidatos", min_value=0, max_value=1)


def market_state(history=False):
    try:
        return market_store.overview(scanner.DB_PATH, history)
    except (OSError, sqlite3.Error):
        event("panel.error_mercado", "ERROR")
        logger.exception("No se pudo leer el mercado dinámico")
        return {}, None, []


def asset_paths(current=None):
    if current is None:
        current, _, _ = market_state()
    paths = {
        path.stem.removeprefix("parameters_"): path
        for path in sorted(JSON_DIR.glob("parameters_*.json"))
    }
    for symbol in current:
        key = symbol.lower()
        path = JSON_DIR / "dynamic" / f"parameters_{key}.json"
        if path.is_file():
            paths.setdefault(key, path)
    return paths


@require_GET
def trade_requests(request):
    states = {}
    current, run, _ = market_state()
    for key, path in asset_paths(current).items():
        config = read_config(path)
        states[key] = {"status": config["status"]}
    return JsonResponse(states, headers={"Cache-Control": "no-store",
                                         "X-Market-Run": str(run["checked"] if run else 0)})


def scanner_state(page=None):
    try:
        signals, history, more = scanner.snapshot(int(time.time()), page)
    except (OSError, sqlite3.Error):
        event("panel.error_sprint", "ERROR")
        logger.exception("No se pudo leer el seguimiento Sprint.")
        return {"signals": {}, "history": [], "more": False, "message": "Seguimiento Sprint no disponible."}

    for event in history:
        when = datetime.fromtimestamp(event["event_time"], ZoneInfo("Europe/Madrid"))
        event["date"] = when.strftime("%d/%m/%Y %H:%M:%S")

    for signal in signals.values():
        phase = {"watch": "Esperando", "live": "En formación", "closed": "Cerrada"}[signal["phase"]]
        signal["label"] = f'{phase} · {signal["direction"]}'
    ready = sum(signal["phase"] != "watch" for signal in signals.values())
    return {
        "signals": signals, "history": history, "more": more,
        "message": f"HA 4H · {len(signals) - ready} en espera · {ready} en Operar ahora",
    }


@require_GET
def scanner_results(request):
    page = None
    if "page" in request.GET:
        try:
            page = min(1_000_000, max(1, int(request.GET["page"])))
        except ValueError:
            return JsonResponse({"error": "Página no válida."}, status=400)
    return JsonResponse(scanner_state(page), headers={"Cache-Control": "no-store"})


@never_cache
@require_GET
def dashboard(request):
    scan = scanner_state()
    current, run, events = market_state(history=True)
    config_global = MARKET_DEFAULTS | RISK_DEFAULTS | SPRINT_DEFAULTS | read_config(JSON_DIR / "global_parameters.json")
    now = int(time.time())
    for item in current.values():
        item["eligible"] = config_global["dynamic_market"] and market_store.entry_allowed(item, now)
    assets = []
    for key, path in asset_paths(current).items():
        config = read_config(path)
        assets.append({
            "key": key,
            "symbol": config["symbol"],
            "chart": tradingview_url(config["symbol"], config.get("url_tradingview")),
            "signal": scan["signals"].get(config["symbol"]),
            "status": config["status"],
            "direction": config.get("direccion", "alcista"),
            "dynamic": path.parent != JSON_DIR,
            "suspended": path.parent != JSON_DIR and not current[config["symbol"]]["eligible"],
            "form": None if path.parent != JSON_DIR else AssetSettingsForm(
                initial=config, auto_id=f"config_{key}_%s"),
        })

    def local_date(stamp):
        return datetime.fromtimestamp(stamp, ZoneInfo("Europe/Madrid")).strftime("%d/%m/%Y %H:%M")

    for item in current.values():
        item["values"] = json.loads(item["metrics"])
        item["last_date"] = local_date(item["last_selected"])
        item["chart"] = tradingview_url(item["symbol"])
        if item["last_selected"] == item["checked"]:
            item["state"] = "Seleccionado"
        elif now - item["last_selected"] < config_global["market_grace_hours"] * 3600:
            item["state"] = "En gracia"
        else:
            item["state"] = "Retenido"
    page = Paginator(events, 50).get_page(request.GET.get("market_page"))
    for event in page:
        event["chart"] = tradingview_url(event["symbol"])
        event["duration"] = ((event["retired"] or now) - event["joined"]) // 3600
        event["start_date"] = local_date(event["joined"])
        event["end_date"] = local_date(event["retired"]) if event["retired"] else "En seguimiento"
    if run:
        run["date"] = local_date(run["checked"])
    return render(request, "panel.html", {
        "market_form": MarketSettingsForm(initial=config_global),
        "market_enabled": config_global["dynamic_market"],
        "market_run": run,
        "market_rows": sorted(current.values(), key=lambda row: (-row["last_selected"], -row["values"]["score"])),
        "market_events": page,
        "assets": assets,
        "scanner_message": scan["message"],
        "global_form": GlobalSettingsForm(initial=config_global),
    })


def save(request, path, form, *, requires_active=False):
    actor = dict(usuario=request.user.get_username(), ip=client_ip(request), archivo=path.name,
                 formulario=type(form).__name__)
    if not form.is_valid():
        event("panel.datos_invalidos", "WARNING", campos=list(form.errors), **actor)
        return JsonResponse({"error": " ".join(error for errors in form.errors.values() for error in errors)}, status=400)

    try:
        with configuration_lock(path.parent):
            config = read_config(path)
            previous = config.copy()
            if requires_active and config["status"] != 1:
                event("panel.activo_apagado", "WARNING", **actor)
                return JsonResponse({"error": "Enciende el activo antes de cambiar esta opción."}, status=409)
            config.update(form.cleaned_data)
            if form.cleaned_data.get("status") == 0:
                config["trade_now"] = False
            write_config(path, config)
    except PermissionError:
        event("panel.sin_permiso", "ERROR", **actor)
        logger.exception("Permisos insuficientes para actualizar %s", path)
        return JsonResponse({"error": "El servicio no tiene permiso para escribir en json_parameters."}, status=500)
    except OSError:
        event("panel.error_escritura", "ERROR", **actor)
        logger.exception("Error del sistema al actualizar %s", path)
        return JsonResponse({"error": "No se pudo escribir el JSON. Consulta el registro del servicio."}, status=500)

    changes = {}
    for key in form.cleaned_data.keys() | {"trade_now"}:
        old, new = previous.get(key), config.get(key)
        if old != new:
            visible = key == "direccion" or (key != "chat_id" and isinstance(new, (int, float)))
            changes[key] = [old, new] if visible else "modificado"
    event("panel.guardado", cambios=changes, **actor)
    if request.headers.get("Accept") == "application/json":
        return JsonResponse({"saved": True})
    return redirect("dashboard")


@require_POST
def update_asset(request, asset, section):
    path = asset_paths().get(asset)
    forms_by_section = {
        "estado": StatusForm, "direccion": DirectionForm,
        "ajustes": AssetSettingsForm,
    }
    if path is None:
        raise Http404
    if section == "operar":
        if request.POST.get("trade_now") != "true":
            return JsonResponse({"error": "Solicitud de entrada no válida."}, status=400)
        symbol = asset.upper()
        event("panel.operar", simbolo=symbol, usuario=request.user.get_username(), ip=client_ip(request))
        try:
            error = main.trade_now(symbol, request.POST.get("direccion"))
        except main.CYCLE_ERRORS as exc:
            event("panel.error_entrada", "ERROR", simbolo=symbol, tipo=type(exc).__name__)
            return JsonResponse({"error": "Entrada sin confirmar. Comprueba Bybit antes de repetir."}, status=502)
        if error:
            event("panel.entrada_no_confirmada", "WARNING", simbolo=symbol, motivo=error)
            return JsonResponse({"error": error}, status=409)
        if request.headers.get("Accept") == "application/json":
            return JsonResponse({"accepted": True})
        return redirect("dashboard")
    if path.parent != JSON_DIR:
        forms_by_section.pop("ajustes")
    form_class = forms_by_section.get(section)
    if form_class is None:
        raise Http404
    return save(request, path, form_class(request.POST), requires_active=section == "direccion")


@require_POST
def update_global(request):
    return save(request, JSON_DIR / "global_parameters.json", GlobalSettingsForm(request.POST))


@require_POST
def update_market(request):
    return save(request, JSON_DIR / "global_parameters.json", MarketSettingsForm(request.POST))
