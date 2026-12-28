import logging
import sqlite3
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from django import forms
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST
from django.views.csrf import csrf_failure as default_csrf_failure

from config_storage import configuration_lock, read_config, write_config
from parameters_file import JSON_DIR, RISK_DEFAULTS, SPRINT_DEFAULTS, tradingview_url
from scanner import snapshot

DIRECTIONS = [("alcista", "Alcista"), ("bajista", "Bajista")]
logger = logging.getLogger(__name__)


def csrf_failure(request, reason=""):
    if request.headers.get("Accept") == "application/json":
        return JsonResponse({"error": f"Django rechazó la comprobación CSRF: {reason}"}, status=403)
    return default_csrf_failure(request, reason=reason)


class StatusForm(forms.Form):
    status = forms.TypedChoiceField(choices=[("0", "Apagado"), ("1", "Encendido")], coerce=int)


class DirectionForm(forms.Form):
    direccion = forms.ChoiceField(choices=DIRECTIONS)


class TradeNowForm(forms.Form):
    trade_now = forms.TypedChoiceField(
        choices=[("true", "Pendiente"), ("false", "Inactivo")],
        coerce=lambda value: value == "true",
    )


class AssetSettingsForm(forms.Form):
    qty = forms.FloatField(label="Cantidad manual (sin cálculo dinámico)", min_value=0)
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
    trend_market = forms.BooleanField(label="Mercado en tendencia", required=False)
    range_market = forms.BooleanField(label="Mercado en rango", required=False)
    pnl_nr = forms.FloatField(label="Umbral de PnL")
    max_threshold = forms.FloatField(label="Riesgo por operación (USDT)", min_value=0.01)
    dynamic_qty = forms.BooleanField(label="Calcular cantidad por ATR", required=False)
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


def asset_paths():
    return {
        path.stem.removeprefix("parameters_"): path
        for path in sorted(JSON_DIR.glob("parameters_*.json"))
    }


@require_GET
def trade_requests(request):
    states = {}
    for key, path in asset_paths().items():
        config = read_config(path)
        states[key] = {"status": config["status"], "trade_now": config.get("trade_now") is True}
    return JsonResponse(states, headers={"Cache-Control": "no-store"})


def scanner_state(page=None):
    try:
        signals, history, more = snapshot(int(time.time()), page)
    except (OSError, sqlite3.Error):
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
    assets = []
    for key, path in asset_paths().items():
        config = read_config(path)
        assets.append({
            "key": key,
            "symbol": config["symbol"],
            "chart": tradingview_url(config["symbol"], config.get("url_tradingview")),
            "signal": scan["signals"].get(config["symbol"]),
            "status": config["status"],
            "direction": config.get("direccion", "alcista"),
            "trade_now": config.get("trade_now") is True,
            "form": AssetSettingsForm(initial=config, auto_id=f"config_{key}_%s"),
        })
    return render(request, "panel.html", {
        "assets": assets,
        "scanner_message": scan["message"],
        "global_form": GlobalSettingsForm(initial=RISK_DEFAULTS | SPRINT_DEFAULTS | read_config(JSON_DIR / "global_parameters.json")),
    })


def save(request, path, form, *, requires_active=False):
    if not form.is_valid():
        return JsonResponse({"error": " ".join(error for errors in form.errors.values() for error in errors)}, status=400)

    try:
        with configuration_lock(path.parent):
            config = read_config(path)
            if requires_active and config["status"] != 1:
                return JsonResponse({"error": "Enciende el activo antes de cambiar esta opción."}, status=409)
            config.update(form.cleaned_data)
            if form.cleaned_data.get("status") == 0:
                config["trade_now"] = False
            write_config(path, config)
    except PermissionError:
        logger.exception("Permisos insuficientes para actualizar %s", path)
        return JsonResponse({"error": "El servicio no tiene permiso para escribir en json_parameters."}, status=500)
    except OSError:
        logger.exception("Error del sistema al actualizar %s", path)
        return JsonResponse({"error": "No se pudo escribir el JSON. Consulta el registro del servicio."}, status=500)

    if request.headers.get("Accept") == "application/json":
        return JsonResponse({"saved": True})
    return redirect("dashboard")


@require_POST
def update_asset(request, asset, section):
    path = asset_paths().get(asset)
    forms_by_section = {
        "estado": StatusForm, "direccion": DirectionForm,
        "operar": TradeNowForm, "ajustes": AssetSettingsForm,
    }
    form_class = forms_by_section.get(section)
    if path is None or form_class is None:
        raise Http404
    return save(request, path, form_class(request.POST), requires_active=section in {"direccion", "operar"})


@require_POST
def update_global(request):
    return save(request, JSON_DIR / "global_parameters.json", GlobalSettingsForm(request.POST))
