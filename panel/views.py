import logging
from datetime import datetime, timezone

from django import forms
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST
from django.views.csrf import csrf_failure as default_csrf_failure

from config_storage import configuration_lock, read_config, write_config
from parameters_file import JSON_DIR
from scanner import current_scan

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
    qty = forms.FloatField(label="Cantidad", min_value=0)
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
    max_threshold = forms.FloatField(label="Umbral máximo", min_value=0)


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


def scanner_state():
    try:
        scan = current_scan()
    except (OSError, ValueError, KeyError, TypeError):
        logger.exception("No se pudo leer el escaneo Heikin Ashi.")
        return {"changes": {}, "message": "Escáner HA 4H no disponible."}
    if scan is None:
        return {"changes": {}, "message": "Pendiente del escaneo HA 4H de esta vela."}

    scanned = scan["total"] - len(scan["failed"])
    start = datetime.fromtimestamp(scan["started_at"], timezone.utc)
    end = datetime.fromtimestamp(scan["candle_close"], timezone.utc)
    return {
        "changes": scan["changes"],
        "message": (f"Escaneo HA 4H del {start:%d/%m/%Y a las %H:%M} UTC · "
                    f"{scanned}/{scan['total']} símbolos analizados · Cierre {end:%H:%M} UTC"),
    }


@require_GET
def scanner_results(request):
    return JsonResponse(scanner_state(), headers={"Cache-Control": "no-store"})


@require_GET
def dashboard(request):
    scan = scanner_state()
    assets = []
    for key, path in asset_paths().items():
        config = read_config(path)
        assets.append({
            "key": key,
            "symbol": config["symbol"],
            "ha_change": scan["changes"].get(config["symbol"], ""),
            "status": config["status"],
            "direction": config.get("direccion", "alcista"),
            "trade_now": config.get("trade_now") is True,
            "form": AssetSettingsForm(initial=config, auto_id=f"config_{key}_%s"),
        })
    return render(request, "panel.html", {
        "assets": assets,
        "scanner_message": scan["message"],
        "global_form": GlobalSettingsForm(initial=read_config(JSON_DIR / "global_parameters.json")),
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
