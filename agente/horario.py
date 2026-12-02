"""
Cálculos de horario de la tienda (zona horaria America/Santiago).

- esta_abierta(): ¿la tienda atiende en este momento?
- proxima_apertura(): siguiente apertura después de un instante.
- sumar_horas_habiles(): suma horas contando SOLO el horario de atención
  (una reserva hecha a las 23:00 con 4 horas vence al día siguiente a las 14:00).
- cuando(): describe un instante para la clienta: 'hoy', 'mañana', 'el lunes 1'.
"""
import datetime

from django.utils import timezone

from .models import DIAS_SEMANA, Configuracion


def _local(dt: datetime.datetime) -> datetime.datetime:
    return timezone.localtime(dt)


def _combinar(fecha: datetime.date, hora: datetime.time) -> datetime.datetime:
    """Fecha + hora local → datetime con zona horaria."""
    return timezone.make_aware(datetime.datetime.combine(fecha, hora))


def esta_abierta(dt: datetime.datetime, cfg: Configuracion) -> bool:
    local = _local(dt)
    return (
        local.weekday() in cfg.dias_lista()
        and cfg.hora_apertura <= local.time() < cfg.hora_cierre
    )


def proxima_apertura(dt: datetime.datetime, cfg: Configuracion) -> datetime.datetime:
    """Primera apertura estrictamente posterior a dt (o dt mismo si justo abre)."""
    local = _local(dt)
    dias = cfg.dias_lista() or list(range(7))  # protección: nunca un bucle infinito
    for i in range(8):
        fecha = local.date() + datetime.timedelta(days=i)
        if fecha.weekday() in dias:
            apertura = _combinar(fecha, cfg.hora_apertura)
            if apertura >= local:
                return apertura
    return local  # no debería ocurrir


def sumar_horas_habiles(inicio: datetime.datetime, horas: float, cfg: Configuracion) -> datetime.datetime:
    """Suma 'horas' contando solo el tiempo en que la tienda está abierta."""
    restante = datetime.timedelta(hours=horas)
    actual = _local(inicio)
    for _ in range(60):  # tope de seguridad
        if not esta_abierta(actual, cfg):
            actual = proxima_apertura(actual, cfg)
        cierre = _combinar(actual.date(), cfg.hora_cierre)
        disponible = cierre - actual
        if restante <= disponible:
            return actual + restante
        restante -= disponible
        actual = cierre
    return actual


def cuando(dt: datetime.datetime, ahora: datetime.datetime | None = None) -> str:
    """'hoy', 'mañana' o 'el lunes 1' según la fecha local."""
    ahora = _local(ahora or timezone.now())
    local = _local(dt)
    dias = (local.date() - ahora.date()).days
    if dias == 0:
        return "hoy"
    if dias == 1:
        return "mañana"
    return f"el {DIAS_SEMANA[local.weekday()]} {local.day}"


def hora(dt: datetime.datetime) -> str:
    return _local(dt).strftime("%H:%M")
