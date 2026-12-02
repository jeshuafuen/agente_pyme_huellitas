"""
Importador de inventario desde Excel (.xlsx) o CSV.

Formato: una fila por producto + talla.
    nombre | categoria | precio | talla | stock | impermeable (opcional) | descripcion (opcional)

- Si el producto ya existe (mismo nombre), se actualiza; si no, se crea.
- El stock de esa talla se REEMPLAZA por el valor del archivo.
- Cada fila se valida por separado: las filas con error se informan y no detienen la carga.
"""
import io
import re
from dataclasses import dataclass, field

import pandas as pd
from django.db import transaction

from .models import TALLAS_VALIDAS, Categoria, Producto, StockTalla
from .nlp import quitar_tildes

COLUMNAS_OBLIGATORIAS = ["nombre", "categoria", "precio", "talla", "stock"]
VERDADERO = {"si", "s", "x", "1", "true", "verdadero", "yes"}


@dataclass
class ResultadoImportacion:
    cargadas: int = 0
    productos_nuevos: int = 0
    errores: list = field(default_factory=list)  # [(n° de fila en el archivo, mensaje)]

    @property
    def total(self):
        return self.cargadas + len(self.errores)


def _columna(nombre: str) -> str:
    return quitar_tildes(str(nombre)).strip().lower().replace(" ", "_")


def leer_archivo(archivo, nombre_archivo: str) -> pd.DataFrame:
    """Lee .xlsx/.xls o .csv (separador , o ; autodetectado) todo como texto."""
    contenido = archivo.read()
    if nombre_archivo.lower().endswith((".xlsx", ".xlsm", ".xls")):
        df = pd.read_excel(io.BytesIO(contenido), dtype=str)
    elif nombre_archivo.lower().endswith(".csv"):
        try:
            texto = contenido.decode("utf-8-sig")
        except UnicodeDecodeError:
            texto = contenido.decode("latin-1")  # CSV exportado desde Excel en Windows
        df = pd.read_csv(io.StringIO(texto), dtype=str, sep=None, engine="python")
    else:
        raise ValueError("Formato no soportado: sube un archivo .xlsx o .csv")
    df = df.fillna("")
    df.columns = [_columna(c) for c in df.columns]
    faltan = [c for c in COLUMNAS_OBLIGATORIAS if c not in df.columns]
    if faltan:
        raise ValueError(f"Faltan columnas obligatorias: {', '.join(faltan)}")
    return df


def _entero(valor: str, campo: str, minimo: int = 0) -> int:
    """Acepta '$55.000', '55000', '55.000,0' → 55000."""
    limpio = re.sub(r"[,]\d*$", "", str(valor).strip())  # quita decimales tipo ',00'
    limpio = re.sub(r"\.0$", "", limpio)  # '3.0' (celda numérica de Excel) → '3'; '55.000' no se toca
    limpio = re.sub(r"[^\d-]", "", limpio)
    if not limpio or limpio == "-":
        raise ValueError(f"{campo} vacío")
    numero = int(limpio)
    if numero < minimo:
        raise ValueError(f"{campo} debe ser mayor o igual a {minimo}")
    return numero


def validar_fila(fila: dict) -> dict:
    nombre = str(fila.get("nombre", "")).strip()
    categoria = str(fila.get("categoria", "")).strip()
    if not nombre:
        raise ValueError("nombre vacío")
    if not categoria:
        raise ValueError("categoría vacía")
    talla = re.sub(r"\.0$", "", str(fila.get("talla", "")).strip().upper())
    if talla not in TALLAS_VALIDAS:
        raise ValueError(f"talla «{fila.get('talla', '')}» no válida (usa 34–44 o XS, S, M, L, XL, XXL)")
    return {
        "nombre": nombre[:120],
        "categoria": categoria[:60],
        "precio": _entero(fila.get("precio", ""), "precio", minimo=1),
        "talla": talla,
        "stock": _entero(fila.get("stock", ""), "stock", minimo=0),
        "impermeable": quitar_tildes(str(fila.get("impermeable", "")).strip().lower()) in VERDADERO,
        "descripcion": str(fila.get("descripcion", "")).strip(),
    }


def importar(archivo, nombre_archivo: str) -> ResultadoImportacion:
    df = leer_archivo(archivo, nombre_archivo)
    resultado = ResultadoImportacion()
    for indice, fila in df.iterrows():
        numero_fila = indice + 2  # +1 por el encabezado, +1 porque Excel parte en 1
        if not any(str(v).strip() for v in fila.values):
            continue  # fila vacía
        try:
            datos = validar_fila(fila.to_dict())
            with transaction.atomic():
                categoria, _ = Categoria.objects.get_or_create(
                    nombre__iexact=datos["categoria"], defaults={"nombre": datos["categoria"]}
                )
                producto = Producto.objects.filter(nombre__iexact=datos["nombre"]).first()
                if producto is None:
                    producto = Producto(nombre=datos["nombre"])
                    resultado.productos_nuevos += 1
                producto.categoria = categoria
                producto.precio = datos["precio"]
                producto.impermeable = datos["impermeable"]
                if datos["descripcion"]:
                    producto.descripcion = datos["descripcion"]
                producto.save()
                StockTalla.objects.update_or_create(
                    producto=producto, talla=datos["talla"], defaults={"cantidad": datos["stock"]}
                )
            resultado.cargadas += 1
        except Exception as exc:  # noqa: BLE001 — se informa la fila y se sigue con las demás
            resultado.errores.append((numero_fila, str(exc)))
    return resultado
