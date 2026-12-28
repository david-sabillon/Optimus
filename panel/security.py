import logging
from ipaddress import ip_address
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone

from activity import event
from config_storage import read_config
from miscelaneos import send_telegram_notification
from parameters_file import JSON_DIR
from symbols import SYMBOLS

logger = logging.getLogger(__name__)


def client_ip(request):
    peer = request.META.get("REMOTE_ADDR")
    # Solo Caddy en loopback puede aportar la última IP de la cadena.
    if settings.SECURE_PROXY_SSL_HEADER and peer in ("127.0.0.1", "::1"):
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "").rsplit(",", 1)[-1].strip()
        try:
            address = ip_address(forwarded)
        except ValueError:
            return peer
        return str(getattr(address, "ipv4_mapped", None) or address)
    return peer


def notify_lockout(sender, request, username, ip_address, **kwargs):
    # Axes también emite la señal cuando deniega intentos durante el bloqueo.
    if request.axes_failures_since_start != settings.AXES_FAILURE_LIMIT:
        return
    event("acceso.bloqueado", "WARNING", ip=ip_address)
    when = timezone.now().astimezone(ZoneInfo("Europe/Madrid"))
    name = "".join(c for c in (username or "")[:80] if c.isprintable())
    message = (
        f"Optimus · Bloqueo de acceso\nIP: {ip_address}\nUsuario indicado: {name}\n"
        f"{settings.AXES_FAILURE_LIMIT} intentos fallidos · Bloqueo de 30 minutos\n"
        f"{when:%d/%m/%Y %H:%M %Z}"
    )
    for symbol in SYMBOLS:
        try:
            config = read_config(JSON_DIR / f"parameters_{symbol.lower()}.json")
        except (ValueError, OSError):
            continue
        if config.get("bot_token") and config.get("chat_id"):
            if not send_telegram_notification(message, config["bot_token"], config["chat_id"]):
                logger.warning("Telegram no confirmó el aviso de bloqueo de %s", ip_address)
            return
    logger.warning("Bloqueo de %s sin Telegram configurado", ip_address)


def login_ok(sender, request, user, **kwargs):
    event("acceso.inicio", usuario=user.get_username(), ip=client_ip(request) if request else None)


def logout(sender, request, user, **kwargs):
    if user:
        event("acceso.fin", usuario=user.get_username(), ip=client_ip(request) if request else None)


def login_failed(sender, request, **kwargs):
    event("acceso.fallido", "WARNING", ip=client_ip(request) if request else None)
