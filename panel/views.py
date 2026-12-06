import json
import logging
import os
from contextlib import contextmanager
from fcntl import LOCK_EX, flock
from pathlib import Path
from tempfile import NamedTemporaryFile

from django import forms
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST
from django.views.csrf import csrf_failure as default_csrf_failure

from parameters_file import JSON_DIR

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


def read_config(path):
    return json.loads(path.read_bytes())


def asset_paths():
    return {
        path.stem.removeprefix("parameters_"): path
        for path in sorted(JSON_DIR.glob("parameters_*.json"))
    }


@contextmanager
def configuration_lock():
    # Keep concurrent read-modify-write requests serialized across server processes.
    descriptor = os.open(JSON_DIR, os.O_RDONLY | os.O_DIRECTORY)
    try:
        flock(descriptor, LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def write_config(path, config):
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            json.dump(config, file, ensure_ascii=False, indent=4, allow_nan=False)
            file.write("\n")
        os.chmod(temporary, path.stat().st_mode & 0o777)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


@require_GET
def dashboard(request):
    assets = []
    for key, path in asset_paths().items():
        config = read_config(path)
        assets.append({
            "key": key,
            "symbol": config["symbol"],
            "status": config["status"],
            "direction": config.get("direccion", "alcista"),
            "form": AssetSettingsForm(initial=config, auto_id=f"config_{key}_%s"),
        })
    return render(request, "panel.html", {
        "assets": assets,
        "global_form": GlobalSettingsForm(initial=read_config(JSON_DIR / "global_parameters.json")),
    })


def save(request, path, form, *, direction=False):
    if not form.is_valid():
        return JsonResponse({"error": " ".join(error for errors in form.errors.values() for error in errors)}, status=400)

    try:
        with configuration_lock():
            config = read_config(path)
            if direction and config["status"] != 1:
                return JsonResponse({"error": "Enciende el activo antes de cambiar la dirección."}, status=409)
            config.update(form.cleaned_data)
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
    forms_by_section = {"estado": StatusForm, "direccion": DirectionForm, "ajustes": AssetSettingsForm}
    form_class = forms_by_section.get(section)
    if path is None or form_class is None:
        raise Http404
    return save(request, path, form_class(request.POST), direction=section == "direccion")


@require_POST
def update_global(request):
    return save(request, JSON_DIR / "global_parameters.json", GlobalSettingsForm(request.POST))
