"""Vistas públicas: landing, política de privacidad y API JSON del chat."""
import json

from django.db.models import Prefetch
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods

from . import bot, horario, reservas
from .models import Configuracion, Conversacion, Mensaje, Producto, StockTalla

LARGO_MAXIMO = 500  # caracteres por mensaje de la clienta


@ensure_csrf_cookie  # deja la cookie csrftoken para que el chat pueda hacer POST
def landing(request):
    reservas.liberar_vencidas()  # el catálogo siempre muestra el stock real
    productos = (
        Producto.objects.filter(activo=True, destacado=True)
        .select_related("categoria")
        .prefetch_related(Prefetch("stock", queryset=StockTalla.objects.order_by("orden")))
    )
    cfg = Configuracion.obtener()
    return render(request, "agente/landing.html", {
        "cfg": cfg,
        "productos": productos,
        "abierta": horario.esta_abierta(timezone.now(), cfg),
    })


def privacidad(request):
    return render(request, "agente/privacidad.html", {"cfg": Configuracion.obtener()})


def _conversacion(request, crear: bool) -> Conversacion | None:
    """Una conversación por sesión del navegador (cookie de sesión de Django)."""
    conv_id = request.session.get("conversacion_id")
    conv = Conversacion.objects.filter(pk=conv_id).first() if conv_id else None
    if conv or not crear:
        return conv
    if not request.session.session_key:
        request.session.save()
    conv = Conversacion.objects.create(session_key=request.session.session_key)
    request.session["conversacion_id"] = conv.pk
    return conv


@require_http_methods(["GET", "POST"])
def api_chat(request):
    """
    GET  → historial de la conversación actual (para no perderla al recargar).
    POST → {"mensaje": "..."} → {"respuestas": [...], "botones": [...], "whatsapp": {...} | null}
    Protegido con CSRF: el JS envía la cookie csrftoken en el header X-CSRFToken.
    """
    if request.method == "GET":
        conv = _conversacion(request, crear=False)
        mensajes = conv.mensajes.all() if conv else Mensaje.objects.none()
        return JsonResponse({"mensajes": [
            {"emisor": m.emisor, "texto": m.texto, "hora": horario.hora(m.fecha)} for m in mensajes
        ]})

    try:
        datos = json.loads(request.body or b"{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "JSON inválido"}, status=400)
    texto = str(datos.get("mensaje", "")).strip()[:LARGO_MAXIMO]
    if not texto:
        return JsonResponse({"error": "Mensaje vacío"}, status=400)

    conv = _conversacion(request, crear=True)
    return JsonResponse(bot.responder(conv, texto))
