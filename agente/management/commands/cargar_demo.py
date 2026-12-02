"""
Carga datos de demostración para el piloto de Huellitas.
Se puede ejecutar varias veces: actualiza sin duplicar.

Uso: python manage.py cargar_demo
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from agente.models import Categoria, Configuracion, Encargado, Producto, Sinonimo, StockTalla

CATEGORIAS = [
    # nombre, emoji, orden
    ("Parkas", "🧥", 1),
    ("Botines", "👢", 2),
    ("Botas de lluvia", "🌧️", 3),
    ("Botas de cuero", "👢", 4),
    ("Zapatillas", "👟", 5),
    ("Chalecos", "🧶", 6),
]

CALZADO = ["35", "36", "37", "38", "39", "40"]
ROPA = ["S", "M", "L", "XL"]

PRODUCTOS = [
    # nombre, categoría, precio, impermeable, descripción, {talla: stock}
    ("Parka acolchada negra", "Parkas", 54990, True,
     "Relleno térmico y capucha desmontable. Ideal para la lluvia de Temuco.",
     {"S": 2, "M": 4, "L": 3, "XL": 1}),
    ("Parka larga con capucha", "Parkas", 69990, True,
     "Largo bajo la cadera, forro de chiporro y cierre doble.",
     {"S": 1, "M": 2, "L": 0, "XL": 2}),
    ("Botines de cuero café", "Botines", 55000, True,
     "Cuero tratado resistente al agua, suela antideslizante.",
     {"35": 1, "36": 2, "37": 3, "38": 2, "39": 1, "40": 0}),
    ("Botines chelsea negros", "Botines", 49990, False,
     "Elásticos laterales, fáciles de poner. Taco bajo de 3 cm.",
     {"35": 0, "36": 2, "37": 2, "38": 0, "39": 3, "40": 1}),
    ("Bota de lluvia clásica", "Botas de lluvia", 24990, True,
     "Caucho natural, caña alta. Para charcos y barro.",
     {"35": 3, "36": 4, "37": 5, "38": 4, "39": 2, "40": 1}),
    ("Bota de lluvia floral", "Botas de lluvia", 27990, True,
     "Estampado floral, plantilla acolchada.",
     {"35": 1, "36": 1, "37": 2, "38": 1, "39": 0, "40": 0}),
    ("Bota alta de cuero", "Botas de cuero", 79990, True,
     "Caña sobre la rodilla, cierre interior.",
     {"36": 1, "37": 1, "38": 2, "39": 1}),
    ("Bota caña media con chiporro", "Botas de cuero", 64990, False,
     "Forro interior de chiporro, muy abrigada.",
     {"36": 2, "37": 2, "38": 1, "39": 0, "40": 1}),
    ("Zapatillas urbanas impermeables", "Zapatillas", 44990, True,
     "Membrana impermeable y suela de goma.",
     {"35": 2, "36": 3, "37": 3, "38": 2, "39": 2, "40": 1}),
    ("Zapatillas trekking outdoor", "Zapatillas", 52990, True,
     "Para senderos del sur: agarre firme y tobillo reforzado.",
     {"36": 1, "37": 2, "38": 2, "39": 1, "40": 1, "41": 1}),
    ("Chaleco de lana chilota", "Chalecos", 34990, False,
     "Tejido a mano en lana natural de Chiloé.",
     {"S": 1, "M": 3, "L": 2, "XL": 0}),
    ("Chaleco cuello alto trenzado", "Chalecos", 29990, False,
     "Punto trenzado, cuello alto, muy suave.",
     {"S": 2, "M": 2, "L": 1, "XL": 1}),
]

SINONIMOS = {
    "Parkas": ["chaqueta", "casaca", "campera", "abrigo", "parka", "chamarra", "anorak"],
    "Botines": ["botin", "botita", "botitas", "botinas", "botineta"],
    "Botas de lluvia": ["galocha", "galochas", "bota de agua", "bota de goma", "botas de goma", "botas de agua"],
    "Botas de cuero": ["botas altas", "botas largas", "bota larga"],
    "Zapatillas": ["zapas", "zapatilla deportiva", "sneakers"],
    "Chalecos": ["sweater", "sueter", "chomba", "jersey", "chaleco"],
}

ENCARGADOS = [
    # nombre, teléfono FICTICIO (cámbialo en el admin), rol, prioridad
    ("Carolina", "56900000001", Encargado.DUENA, 1),
    ("Javiera", "56900000002", Encargado.TRABAJADOR, 2),
]


class Command(BaseCommand):
    help = "Carga ~12 productos de invierno, encargados de ejemplo, sinónimos y la configuración."

    @transaction.atomic
    def handle(self, *args, **opciones):
        Configuracion.obtener()

        categorias = {}
        for nombre, emoji, orden in CATEGORIAS:
            categorias[nombre], _ = Categoria.objects.update_or_create(
                nombre=nombre, defaults={"emoji": emoji, "orden": orden}
            )

        for nombre, cat, precio, impermeable, descripcion, stock in PRODUCTOS:
            producto, _ = Producto.objects.update_or_create(
                nombre=nombre,
                defaults={"categoria": categorias[cat], "precio": precio, "impermeable": impermeable,
                          "descripcion": descripcion, "destacado": True, "activo": True},
            )
            for talla, cantidad in stock.items():
                StockTalla.objects.update_or_create(producto=producto, talla=talla,
                                                    defaults={"cantidad": cantidad})

        for cat, terminos in SINONIMOS.items():
            for termino in terminos:
                Sinonimo.objects.update_or_create(
                    termino=termino, defaults={"categoria": categorias[cat], "producto": None}
                )

        for nombre, telefono, rol, prioridad in ENCARGADOS:
            Encargado.objects.update_or_create(
                nombre=nombre, defaults={"telefono": telefono, "rol": rol, "prioridad": prioridad, "activo": True}
            )

        self.stdout.write(self.style.SUCCESS(
            f"Demo cargada: {len(CATEGORIAS)} categorías, {len(PRODUCTOS)} productos, "
            f"{sum(len(t) for t in SINONIMOS.values())} sinónimos y {len(ENCARGADOS)} encargadas.\n"
            "Recuerda cambiar los teléfonos ficticios de las encargadas en /admin/."
        ))
