"""
Handoff (derivación a una persona) por WhatsApp "click to chat", SIN API.

Se arma un enlace https://wa.me/<telefono>?text=<mensaje URL-encoded> que la clienta
abre con un toque; WhatsApp le muestra el mensaje ya escrito y ella solo lo envía.
"""
from urllib.parse import quote

from django.utils import timezone

from . import horario
from .models import Configuracion, Encargado, Handoff

# Palabras (normalizadas) que indican el motivo del handoff.
MOTIVOS_PALABRAS = {
    "cambio": {"cambio", "cambiar", "cambiarlo", "cambiarla", "cambiarlos", "cambiarlas"},
    "devolucion": {"devolucion", "devolver", "devolverlo", "devolverla", "reembolso", "devuelvan"},
    "reclamo": {"reclamo", "reclamar", "queja", "quejarme"},
    "problema": {"problema", "problemas", "falla", "fallado", "fallada", "roto", "rota", "garantia", "despegado", "despegada"},
}


def detectar_motivo(tokens: list[str]) -> str:
    for motivo, palabras in MOTIVOS_PALABRAS.items():
        if palabras.intersection(tokens):
            return motivo
    return "solicitud"


def elegir_encargado() -> Encargado | None:
    """Encargado/a activo/a de mayor prioridad (1 = primero/a)."""
    return Encargado.objects.filter(activo=True).order_by("prioridad", "id").first()


def construir_mensaje(handoff: Handoff, cfg: Configuracion) -> str:
    """Texto que llega precargado al WhatsApp de la tienda."""
    nombre = handoff.encargado.nombre if handoff.encargado else "equipo"
    lineas = [
        f"Hola {nombre}, te escribo desde la página web de {cfg.nombre_tienda}.",
        f"Caso #{handoff.pk}",
        f"Motivo: {handoff.get_motivo_display()}",
    ]
    if handoff.producto:
        detalle = handoff.producto.nombre
        if handoff.talla:
            detalle += f", talla {handoff.talla}"
        lineas.append(f"Producto consultado: {detalle}")
    if handoff.reserva:
        lineas.append(f"Código de reserva: {handoff.reserva.codigo}")
    if handoff.mensaje_clienta:
        lineas.append(f"Mi consulta: {handoff.mensaje_clienta[:300]}")
    return "\n".join(lineas)


def enlace_whatsapp(telefono: str, mensaje: str) -> str:
    """https://wa.me/<numero>?text=<mensaje>. quote(safe='') codifica también &, ?, # y saltos de línea."""
    numero = "".join(c for c in telefono if c.isdigit())
    return f"https://wa.me/{numero}?text={quote(mensaje, safe='')}"


def crear_handoff(conversacion, motivo: str, *, producto=None, talla="", reserva=None,
                  mensaje_clienta="", ahora=None) -> dict:
    """Registra el caso y devuelve lo necesario para que el chat muestre el botón de WhatsApp."""
    cfg = Configuracion.obtener()
    ahora = ahora or timezone.now()
    abierta = horario.esta_abierta(ahora, cfg)
    encargado = elegir_encargado()
    handoff = Handoff.objects.create(
        conversacion=conversacion,
        motivo=motivo,
        encargado=encargado,
        producto=producto,
        talla=talla or "",
        reserva=reserva,
        mensaje_clienta=mensaje_clienta[:500],
        fuera_horario=not abierta,
        creado=ahora,
    )

    if not encargado:
        return {
            "handoff": handoff,
            "texto": (
                f"Quiero que te atienda una persona 💛, pero ahora no hay nadie disponible en línea. "
                f"Registré tu caso #{handoff.pk}; puedes visitarnos en {cfg.direccion} "
                f"({cfg.horario_texto()})."
            ),
            "whatsapp": None,
        }

    texto = (
        f"Te conecto con {encargado.nombre} de la tienda 💬. Toca el botón para escribirle por "
        f"WhatsApp: tu caso #{handoff.pk} ya va escrito, solo tienes que enviarlo."
    )
    aviso = ""
    if not abierta:
        apertura = horario.proxima_apertura(ahora, cfg)
        aviso = (
            f"Ahora la tienda está cerrada 🌙, así que te responderán {horario.cuando(apertura, ahora)} "
            f"desde las {horario.hora(apertura)}. ¡Tu mensaje queda esperando y no se pierde!"
        )
    return {
        "handoff": handoff,
        "texto": texto,
        "aviso": aviso,
        "whatsapp": {
            "url": enlace_whatsapp(encargado.telefono, construir_mensaje(handoff, cfg)),
            "etiqueta": f"Hablar con {encargado.nombre} por WhatsApp",
            "caso": handoff.pk,
        },
    }
