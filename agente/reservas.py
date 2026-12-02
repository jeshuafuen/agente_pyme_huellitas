"""
Reserva Express: reservar una talla, liberar reservas vencidas y registrar avisos de stock.

La reserva descuenta stock con UNA sola sentencia SQL condicional:
    UPDATE stock SET cantidad = cantidad - 1 WHERE id = X AND cantidad > 0
Si dos clientas reservan la última unidad al mismo tiempo, PostgreSQL serializa
ambos UPDATE sobre la misma fila: uno afecta 1 fila y el otro 0 → no hay doble venta
ni stock negativo (además existe un CHECK cantidad >= 0 en la tabla).
"""
import random

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from . import horario
from .models import AvisoStock, Configuracion, Reserva, StockTalla


def _generar_codigo() -> str:
    """Código corto y fácil de dictar en caja, ej: RES-4821."""
    for digitos in (4, 4, 4, 5, 6):
        codigo = f"RES-{random.randint(10 ** (digitos - 1), 10 ** digitos - 1)}"
        if not Reserva.objects.filter(codigo=codigo).exists():
            return codigo
    return f"RES-{random.randint(10 ** 7, 10 ** 8 - 1)}"


def crear_reserva(stock_talla: StockTalla, conversacion=None, ahora=None) -> Reserva | None:
    """Reserva 1 unidad. Devuelve la Reserva, o None si ya no queda stock."""
    cfg = Configuracion.obtener()
    ahora = ahora or timezone.now()
    for _ in range(3):  # reintento ante el improbable choque de código único
        try:
            with transaction.atomic():
                descontadas = StockTalla.objects.filter(pk=stock_talla.pk, cantidad__gt=0).update(
                    cantidad=F("cantidad") - 1
                )
                if descontadas == 0:
                    return None  # sin stock: nada que revertir
                return Reserva.objects.create(
                    codigo=_generar_codigo(),
                    stock_talla=stock_talla,
                    conversacion=conversacion,
                    creada=ahora,
                    vence=horario.sumar_horas_habiles(ahora, cfg.horas_reserva, cfg),
                )
        except IntegrityError:
            continue  # el atomic revirtió también el descuento; se reintenta
    return None


def _devolver_stock(reserva_id: int, nuevo_estado: str, desde_estado: str = Reserva.ACTIVA) -> bool:
    """Cambia el estado y devuelve 1 unidad, solo si la reserva seguía en 'desde_estado'.
    El UPDATE condicional evita devolver el stock dos veces si dos procesos liberan a la vez."""
    with transaction.atomic():
        reserva = Reserva.objects.filter(pk=reserva_id, estado=desde_estado).only("stock_talla_id").first()
        if not reserva:
            return False
        cambiadas = Reserva.objects.filter(pk=reserva_id, estado=desde_estado).update(
            estado=nuevo_estado, actualizada=timezone.now()
        )
        if cambiadas:
            StockTalla.objects.filter(pk=reserva.stock_talla_id).update(cantidad=F("cantidad") + 1)
        return bool(cambiadas)


def liberar_vencidas(ahora=None) -> int:
    """Marca como vencidas las reservas activas cuyo plazo pasó y devuelve su stock.
    Se llama en cada consulta del bot y al cargar la página (no requiere cron),
    y también desde el comando `python manage.py liberar_reservas`."""
    ahora = ahora or timezone.now()
    ids = list(
        Reserva.objects.filter(estado=Reserva.ACTIVA, vence__lte=ahora).values_list("pk", flat=True)
    )
    return sum(1 for pk in ids if _devolver_stock(pk, Reserva.VENCIDA))


def cancelar_reserva(reserva: Reserva) -> bool:
    return _devolver_stock(reserva.pk, Reserva.CANCELADA)


def marcar_retirada(reserva: Reserva) -> bool:
    """La clienta pagó y se llevó el producto: el stock ya estaba descontado."""
    return bool(
        Reserva.objects.filter(pk=reserva.pk, estado=Reserva.ACTIVA).update(
            estado=Reserva.RETIRADA, actualizada=timezone.now()
        )
    )


def registrar_aviso(producto, talla: str, telefono: str = "", conversacion=None) -> AvisoStock:
    return AvisoStock.objects.create(
        producto=producto, talla=talla or "", telefono=telefono or "", conversacion=conversacion
    )
