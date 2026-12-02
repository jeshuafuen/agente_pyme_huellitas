"""
Motor de intenciones liviano y open source (sin APIs externas ni modelos pesados).

Pasos de analizar(texto):
1. Normalizar: minúsculas, sin tildes, sin signos, letras repetidas ("holaaa" → "hola").
2. Reemplazar chilenismos/abreviaturas ("teni" → "tienes", "wena" → "hola") y quitar muletillas ("po", "cachai").
3. Detectar tallas (34–44, S/M/L/XL).
4. Detectar la intención por PALABRAS COMPLETAS (así "necesito" nunca cuenta como "si").
5. Buscar productos/categorías con sus nombres + sinónimos del admin, con coincidencia
   difusa (rapidfuzz) para errores de tipeo ("botaz", "zapatiyas").
6. Si dos candidatos quedan casi empatados, se marca como ambiguo para que el bot PREGUNTE.
"""
import re
import unicodedata
from dataclasses import dataclass, field

from rapidfuzz import fuzz

# --------------------------------------------------------------------------
# Diccionarios (lenguaje coloquial chileno)
# --------------------------------------------------------------------------
CHILENISMOS = {
    "teni": "tienes", "tenei": "tienes", "tenis": "tienes",
    "q": "que", "k": "que", "ke": "que", "xq": "porque", "pq": "porque",
    "wena": "hola", "wenas": "hola", "holi": "hola", "holis": "hola", "alo": "hola",
    "dale": "si", "ya": "si", "oka": "si", "ok": "si", "okey": "si", "okis": "si",
    "sip": "si", "sipo": "si", "sii": "si", "obvio": "si", "bacan": "si",
    "nop": "no", "nopo": "no", "nones": "no",
    "xfa": "por favor", "porfa": "por favor", "porfis": "por favor", "pls": "por favor", "plis": "por favor",
    "tb": "tambien", "tmb": "tambien", "tbn": "tambien",
    "cuanto": "cuanto", "cuantos": "cuanto", "cuanta": "cuanto",
    "nro": "numero", "num": "numero", "n": "numero",
    "d": "de", "x": "por",
}
# Muletillas que no aportan significado: se ignoran.
MULETILLAS = {"po", "oye", "oie", "cachai", "cachay", "oiga", "pucha", "eh", "ehh", "em", "mm", "mmm",
              "jaja", "jajaja", "jeje", "weno", "onda", "porfavor"}

# Intenciones → palabras completas (ya normalizadas) y frases.
INTENCIONES = {
    "handoff": {
        "palabras": {"cambio", "cambiar", "cambiarlo", "cambiarla", "cambiarlos", "cambiarlas",
                     "devolucion", "devolver", "devolverlo", "devolverla", "reembolso", "devuelvan",
                     "reclamo", "reclamar", "queja", "quejarme", "problema", "problemas", "falla",
                     "fallado", "fallada", "roto", "rota", "garantia", "despegado", "despegada",
                     "humano", "humana", "persona", "encargada", "encargado", "vendedora", "duena"},
        "frases": {"hablar con", "con alguien", "atencion humana"},
    },
    "reservar": {
        "palabras": {"reservar", "reserva", "reservame", "reservamela", "reservamelo", "reservala",
                     "reservalo", "reservarla", "reservarlo", "reservelo", "reservela", "reservo",
                     "apartar", "apartame", "apartala", "apartalo", "guardar", "guardame", "guardamela",
                     "guardala", "guardalo", "separar", "separame", "separala", "separalo"},
        "frases": {"lo quiero", "la quiero", "los quiero", "las quiero", "me la llevo", "me lo llevo",
                   "me los llevo", "me las llevo"},
    },
    "precio": {
        "palabras": {"precio", "precios", "cuanto", "cuesta", "cuestan", "vale", "valen", "valor",
                     "costo", "lucas"},
        "frases": set(),
    },
    "consulta_stock": {
        "palabras": {"tienes", "tienen", "tiene", "hay", "stock", "disponible", "disponibles", "talla",
                     "tallas", "numero", "quedan", "queda", "busco", "buscando", "necesito", "ver",
                     "catalogo", "modelos", "colores", "venden", "disponibilidad"},
        "frases": set(),
    },
    "despedida": {
        "palabras": {"chao", "chau", "adios", "gracias", "bye", "chaito"},
        "frases": {"nos vemos", "hasta luego"},
    },
    "negar": {"palabras": {"no", "tampoco", "nada"}, "frases": set()},
    "afirmar": {
        "palabras": {"si", "claro", "bueno", "perfecto", "listo", "sale", "confirmo", "confirmar",
                     "demas", "bueno"},
        "frases": {"de una", "por supuesto"},
    },
    "saludo": {
        "palabras": {"hola", "buenas", "buenos", "saludos", "hey"},
        "frases": {"buenas tardes", "buenas noches", "buenos dias"},
    },
}
# Orden de prioridad cuando un mensaje tiene varias intenciones ("hola, teni botas?" → consulta_stock).
PRIORIDAD = ["handoff", "reservar", "precio", "consulta_stock", "despedida", "negar", "afirmar", "saludo"]

VOCABULARIO_INTENCIONES = set().union(*(d["palabras"] for d in INTENCIONES.values()))

# Palabras que no sirven para identificar un producto.
GENERICAS = {
    "de", "del", "la", "el", "los", "las", "un", "una", "unos", "unas", "con", "para", "en", "y", "o",
    "que", "me", "mi", "mis", "te", "tu", "tus", "por", "favor", "a", "al", "lo", "le", "les", "se", "su",
    "es", "son", "esta", "este", "esa", "ese", "estos", "estas", "esos", "esas", "algo", "alguna", "alguno",
    "algun", "otro", "otra", "otros", "otras", "mas", "muy", "impermeable", "impermeables", "mujer",
    "dama", "color", "modelo", "tienda", "quiero", "querria", "gustaria", "seria", "puedo", "puede",
    "como", "cual", "cuales", "donde", "cuando", "tambien", "porque", "pero", "ahi", "aca", "aqui",
    "talla", "tallas", "numero", "par", "pares", "invierno", "usted", "ustedes", "yo", "ella", "hoy",
    "manana", "ahora", "solo", "sobre", "unidad", "unidades", "favor",
}

TALLAS_LETRA = {"xs": "XS", "s": "S", "m": "M", "l": "L", "xl": "XL", "xxl": "XXL"}
RE_TALLA_NUM = re.compile(r"(?<!\d)(3[4-9]|4[0-4])(?!\d)(?!\s*(?:lucas|mil|000))")
ORDINALES = {"primera": 0, "primero": 0, "1": 0, "segunda": 1, "segundo": 1, "2": 1,
             "tercera": 2, "tercero": 2, "3": 2}

BONO_PALABRA_EXTRA = 10  # puntos por cada palabra adicional que coincide
BONO_CATEGORIA_MINIMO = 90  # similitud mínima con la categoría para dar bono a sus productos


# --------------------------------------------------------------------------
# Normalización
# --------------------------------------------------------------------------
def quitar_tildes(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")


def normalizar(texto: str) -> str:
    """'¡Holaaa! ¿Tení BOTÍNES?' → 'holaa teni botines' (sin tildes ni signos)."""
    texto = quitar_tildes((texto or "").lower())
    texto = re.sub(r"[^a-z0-9\s]", " ", texto)
    texto = re.sub(r"(.)\1{2,}", r"\1", texto)  # 3+ letras iguales → 1
    return re.sub(r"\s+", " ", texto).strip()


def tokenizar(texto: str) -> list[str]:
    """Normaliza, aplica chilenismos y elimina muletillas."""
    tokens = []
    for t in normalizar(texto).split():
        if t in MULETILLAS:
            continue
        tokens.extend(CHILENISMOS.get(t, t).split())
    return tokens


def raiz(palabra: str) -> str:
    """Singular simple: 'botines' → 'botin', 'botas' → 'bota', 'parkas' → 'parka'."""
    if len(palabra) > 4 and palabra.endswith("es") and palabra[-3] not in "aeiou":
        return palabra[:-2]
    if len(palabra) > 3 and palabra.endswith("s"):
        return palabra[:-1]
    return palabra


def similitud(a: str, b: str) -> float:
    """0–100. Palabras cortas (< 4 letras) deben coincidir exacto para evitar falsos positivos."""
    if a == b:
        return 100.0
    if min(len(a), len(b)) < 4:
        return 0.0
    return fuzz.ratio(a, b)


def mejor_similitud(palabra: str, tokens: list[str]) -> float:
    return max((similitud(palabra, t) for t in tokens), default=0.0)


# --------------------------------------------------------------------------
# Tallas e intención
# --------------------------------------------------------------------------
def detectar_talla(tokens: list[str]) -> str | None:
    texto = " ".join(tokens)
    m = RE_TALLA_NUM.search(texto)
    if m:
        return m.group(1)
    for t in tokens:
        if t in TALLAS_LETRA:
            return TALLAS_LETRA[t]
    return None


def detectar_intenciones(tokens: list[str], umbral: int = 80) -> set[str]:
    encontradas = set()
    conjunto = set(tokens)
    texto = f" {' '.join(tokens)} "
    for intencion, datos in INTENCIONES.items():
        if conjunto & datos["palabras"]:  # palabra completa, nunca subcadena
            encontradas.add(intencion)
        elif any(f" {frase} " in texto for frase in datos["frases"]):
            encontradas.add(intencion)
    # Tolerancia a typos SOLO en palabras largas ("reserbar", "devolusion").
    for t in tokens:
        if len(t) < 6 or t in VOCABULARIO_INTENCIONES:
            continue
        for intencion, datos in INTENCIONES.items():
            if any(len(p) >= 6 and fuzz.ratio(t, p) >= max(umbral, 85) for p in datos["palabras"]):
                encontradas.add(intencion)
    return encontradas


# --------------------------------------------------------------------------
# Catálogo: entidades buscables (categorías y productos)
# --------------------------------------------------------------------------
@dataclass
class Entidad:
    tipo: str  # "categoria" | "producto"
    id: int
    nombre: str
    categoria_id: int | None = None
    # Cada clave es una lista de raíces; en las "con cabeza" la primera palabra es obligatoria.
    claves_cabeza: list = field(default_factory=list)
    claves_distintivas: list = field(default_factory=list)

    def como_dict(self):
        return {"tipo": self.tipo, "id": self.id, "nombre": self.nombre}


def palabras_contenido(texto: str) -> list[str]:
    return [raiz(t) for t in tokenizar(texto) if t not in GENERICAS and not t.isdigit()]


def cargar_entidades() -> list[Entidad]:
    """Lee categorías, productos activos y sinónimos desde la BD."""
    from .models import Categoria, Producto, Sinonimo

    entidades = {}
    categorias = {c.id: c for c in Categoria.objects.all()}
    for c in categorias.values():
        e = Entidad("categoria", c.id, c.nombre)
        e.claves_cabeza.append(palabras_contenido(c.nombre))
        entidades[("categoria", c.id)] = e
    for p in Producto.objects.filter(activo=True).select_related("categoria"):
        cat = set(palabras_contenido(p.categoria.nombre))
        distintivas = [t for t in palabras_contenido(p.nombre) if t not in cat]
        e = Entidad("producto", p.id, p.nombre, categoria_id=p.categoria_id)
        e.claves_distintivas.append(distintivas)
        entidades[("producto", p.id)] = e
    for s in Sinonimo.objects.all():
        clave = ("categoria", s.categoria_id) if s.categoria_id else ("producto", s.producto_id)
        if clave in entidades:
            entidades[clave].claves_cabeza.append(palabras_contenido(s.termino))
    return [e for e in entidades.values() if any(e.claves_cabeza) or any(e.claves_distintivas)]


def puntuar(entidad: Entidad, tokens: list[str], umbral: float, cat_coincidentes: set) -> float:
    mejor = 0.0
    # Claves con "cabeza" (nombre de categoría o sinónimo): la 1ª palabra debe coincidir.
    for clave in entidad.claves_cabeza:
        if not clave:
            continue
        cabeza = mejor_similitud(clave[0], tokens)
        if cabeza < umbral:
            continue
        extra = sum(1 for p in clave[1:] if mejor_similitud(p, tokens) >= umbral)
        mejor = max(mejor, cabeza + BONO_PALABRA_EXTRA * extra)
    # Claves distintivas del producto ("chelsea", "floral"): basta una; suma si además nombró la categoría.
    for clave in entidad.claves_distintivas:
        puntajes = [mejor_similitud(p, tokens) for p in clave]
        validos = [s for s in puntajes if s >= umbral]
        if not validos:
            continue
        valor = max(validos) + BONO_PALABRA_EXTRA * (len(validos) - 1)
        if entidad.categoria_id in cat_coincidentes:
            valor += BONO_PALABRA_EXTRA
        mejor = max(mejor, valor)
    return mejor


def _anidadas(a: Entidad, b: Entidad) -> bool:
    """True si una es la categoría de la otra (no compiten entre sí)."""
    if a.tipo == "categoria" and b.tipo == "producto":
        return b.categoria_id == a.id
    if a.tipo == "producto" and b.tipo == "categoria":
        return a.categoria_id == b.id
    return False


def buscar_entidades(tokens: list[str], umbral: float, margen: float, entidades=None):
    """Devuelve (mejor_entidad, lista_ambiguas, puntaje)."""
    entidades = entidades if entidades is not None else cargar_entidades()
    candidatos_tokens = [raiz(t) for t in tokens
                         if t not in GENERICAS and t not in VOCABULARIO_INTENCIONES and not t.isdigit()
                         and t not in TALLAS_LETRA]
    if not candidatos_tokens:
        return None, [], 0.0

    # 1ª pasada: categorías (sirve para dar bono a productos de la categoría nombrada).
    puntajes = []
    cat_coincidentes = set()
    for e in entidades:
        if e.tipo == "categoria":
            s = puntuar(e, candidatos_tokens, umbral, set())
            if s >= umbral:
                puntajes.append((s, e))
            if s >= max(umbral, BONO_CATEGORIA_MINIMO):  # solo si nombró la categoría casi exacto
                cat_coincidentes.add(e.id)
    for e in entidades:
        if e.tipo == "producto":
            s = puntuar(e, candidatos_tokens, umbral, cat_coincidentes)
            if s >= umbral:
                puntajes.append((s, e))
    if not puntajes:
        return None, [], 0.0

    # Más puntaje primero; ante empate, el producto (más específico) antes que la categoría.
    puntajes.sort(key=lambda x: (x[0], x[1].tipo == "producto"), reverse=True)
    top_puntaje, top = puntajes[0]
    rivales = [e for s, e in puntajes[1:] if top_puntaje - s < margen and not _anidadas(top, e)]
    if rivales:
        opciones = [top]
        for r in rivales:
            if not any(_anidadas(r, o) for o in opciones):
                opciones.append(r)
        if len(opciones) > 1:
            return None, opciones[:3], top_puntaje
    return top, [], top_puntaje


# --------------------------------------------------------------------------
# Resultado del análisis
# --------------------------------------------------------------------------
@dataclass
class Analisis:
    texto: str
    tokens: list
    intencion: str
    intenciones: set
    talla: str | None
    entidad: Entidad | None
    ambiguas: list
    confianza: float


def analizar(texto: str, umbral: float = 80, margen: float = 5, entidades=None) -> Analisis:
    tokens = tokenizar(texto)
    intenciones = detectar_intenciones(tokens, int(umbral))
    talla = detectar_talla(tokens)
    entidad, ambiguas, puntaje = buscar_entidades(tokens, umbral, margen, entidades)

    intencion = next((i for i in PRIORIDAD if i in intenciones), None)
    # Si solo saluda/afirma pero nombra un producto o talla, en realidad está consultando stock.
    if (entidad or ambiguas or talla) and intencion in (None, "saludo"):
        intencion = "consulta_stock"
    if intencion is None:
        intencion = "desconocida"

    if intencion == "desconocida":
        confianza = 0.0
    elif entidad or ambiguas:
        confianza = min(puntaje, 100.0) / 100
    else:
        confianza = 1.0
    return Analisis(texto, tokens, intencion, intenciones, talla, entidad, ambiguas, round(confianza, 2))


def elegir_opcion(texto: str, opciones: list[dict], umbral: float = 80) -> dict | None:
    """Respuesta a '¿Buscas A o B?': acepta 'la primera', '2' o palabras del nombre ('las de lluvia')."""
    tokens = tokenizar(texto)
    for t in tokens:
        if t in ORDINALES and ORDINALES[t] < len(opciones):
            return opciones[ORDINALES[t]]
    utiles = [raiz(t) for t in tokens if t not in GENERICAS and t not in VOCABULARIO_INTENCIONES]
    puntajes = []
    for op in opciones:
        similitudes = (mejor_similitud(p, utiles) for p in palabras_contenido(op["nombre"]))
        puntajes.append(sum(s for s in similitudes if s >= umbral))
    mejor = max(puntajes, default=0)
    # Sin coincidencias o empate (ej: 'botas' ante 'botas de lluvia' / 'botas de cuero') → no elegir.
    if mejor == 0 or puntajes.count(mejor) > 1:
        return None
    return opciones[puntajes.index(mejor)]


def extraer_telefono(texto: str) -> str | None:
    """'+56 9 1234 5678', '912345678' o '12345678' → '56912345678'."""
    digitos = re.sub(r"\D", "", texto or "")
    if len(digitos) == 11 and digitos.startswith("569"):
        return digitos
    if len(digitos) == 9 and digitos.startswith("9"):
        return "56" + digitos
    if len(digitos) == 8:
        return "569" + digitos
    return None
