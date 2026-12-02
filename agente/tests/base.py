"""Utilidades comunes para los tests."""
import datetime
import io

from django.core.management import call_command
from django.utils import timezone

from agente.models import Conversacion, Producto, StockTalla


def cargar_demo():
    call_command("cargar_demo", stdout=io.StringIO())


def momento(anio, mes, dia, hora, minuto=0):
    """Fecha/hora local de Temuco (America/Santiago) con zona horaria."""
    return timezone.make_aware(datetime.datetime(anio, mes, dia, hora, minuto))


# Noviembre 2026: miércoles 25, jueves 26, sábado 28, domingo 29, lunes 30.
MIERCOLES_NOCHE = momento(2026, 11, 25, 23, 0)
JUEVES_MEDIODIA = momento(2026, 11, 26, 12, 0)


def stock(nombre_producto, talla) -> StockTalla:
    return StockTalla.objects.get(producto__nombre=nombre_producto, talla=talla)


def producto(nombre) -> Producto:
    return Producto.objects.get(nombre=nombre)


def nueva_conversacion() -> Conversacion:
    return Conversacion.objects.create(session_key="test")
