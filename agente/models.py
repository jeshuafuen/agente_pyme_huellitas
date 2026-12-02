"""
Modelos del asistente virtual de Huellitas.

Organización:
- Catálogo: Categoria, Producto, StockTalla, Sinonimo
- Operación: Reserva, AvisoStock
- Atención humana: Encargado, Handoff
- Conversación: Conversacion, Mensaje
- Configuración general (registro único): Configuracion
"""
import datetime

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.utils import timezone

# --------------------------------------------------------------------------
# Tallas
# --------------------------------------------------------------------------
TALLAS_NUMERICAS = [str(n) for n in range(34, 45)]  # 34 a 44
TALLAS_LETRAS = ["XS", "S", "M", "L", "XL", "XXL"]
TALLAS_VALIDAS = TALLAS_NUMERICAS + TALLAS_LETRAS


def orden_talla(talla: str) -> int:
    """Devuelve un número para ordenar tallas: primero numéricas, luego letras."""
    talla = (talla or "").upper()
    if talla.isdigit():
        return int(talla)
    if talla in TALLAS_LETRAS:
        return 100 + TALLAS_LETRAS.index(talla)
    return 999


def validar_talla(valor):
    if str(valor).upper() not in TALLAS_VALIDAS:
        raise ValidationError(
            f"Talla «{valor}» no válida. Usa 34 a 44 o {', '.join(TALLAS_LETRAS)}."
        )


DIAS_SEMANA = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


# --------------------------------------------------------------------------
# Configuración general
# --------------------------------------------------------------------------
class Configuracion(models.Model):
    """Parámetros que la dueña puede ajustar desde el admin. Siempre existe un solo registro (pk=1)."""

    nombre_tienda = models.CharField("nombre de la tienda", max_length=80, default="Huellitas")
    direccion = models.CharField(
        "dirección", max_length=200, default="Av. Alemania 0945, local 12, Temuco"
    )
    referencia = models.CharField(
        "referencia", max_length=200, blank=True, default="A pasos del Mall Mirage, frente a la plaza"
    )
    hora_apertura = models.TimeField("hora de apertura", default=datetime.time(10, 0))
    hora_cierre = models.TimeField("hora de cierre", default=datetime.time(19, 0))
    dias_atencion = models.CharField(
        "días de atención",
        max_length=20,
        default="0,1,2,3,4,5",
        help_text="Días que abre la tienda (0 = lunes … 6 = domingo).",
    )
    horas_reserva = models.PositiveSmallIntegerField(
        "horas de reserva",
        default=4,
        validators=[MinValueValidator(1), MaxValueValidator(72)],
        help_text="Horas (dentro del horario de la tienda) que se guarda una talla reservada.",
    )
    umbral_fuzzy = models.PositiveSmallIntegerField(
        "umbral de coincidencia difusa",
        default=80,
        validators=[MinValueValidator(50), MaxValueValidator(100)],
        help_text="0–100. Más alto = el bot exige escribir más parecido (menos errores de tipeo aceptados).",
    )
    margen_ambiguedad = models.PositiveSmallIntegerField(
        "margen de ambigüedad",
        default=5,
        validators=[MaxValueValidator(30)],
        help_text="Si dos productos quedan a menos de estos puntos, el bot pregunta en vez de adivinar.",
    )
    dias_borrar_datos = models.PositiveSmallIntegerField(
        "días para borrar datos",
        default=30,
        validators=[MinValueValidator(1)],
        help_text="Conversaciones y teléfonos más antiguos se eliminan con «borrar_datos_vencidos».",
    )

    class Meta:
        verbose_name = "configuración"
        verbose_name_plural = "configuración"

    def __str__(self):
        return f"Configuración de {self.nombre_tienda}"

    def save(self, *args, **kwargs):
        self.pk = 1  # registro único
        super().save(*args, **kwargs)

    def clean(self):
        if self.hora_apertura >= self.hora_cierre:
            raise ValidationError("La hora de apertura debe ser anterior a la de cierre.")
        if not self.dias_lista():
            raise ValidationError("Debe haber al menos un día de atención.")

    @classmethod
    def obtener(cls) -> "Configuracion":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def dias_lista(self) -> list[int]:
        dias = []
        for parte in (self.dias_atencion or "").split(","):
            parte = parte.strip()
            if parte.isdigit() and 0 <= int(parte) <= 6:
                dias.append(int(parte))
        return sorted(set(dias))

    def horario_texto(self) -> str:
        """Ej: 'Lunes a sábado, 10:00 a 19:00'."""
        dias = self.dias_lista()
        if not dias:
            return "Sin horario definido"
        if dias == list(range(dias[0], dias[-1] + 1)) and len(dias) > 2:
            txt_dias = f"{DIAS_SEMANA[dias[0]].capitalize()} a {DIAS_SEMANA[dias[-1]]}"
        else:
            nombres = [DIAS_SEMANA[d] for d in dias]
            txt_dias = (", ".join(nombres[:-1]) + " y " + nombres[-1]) if len(nombres) > 1 else nombres[0]
            txt_dias = txt_dias.capitalize()
        return f"{txt_dias}, {self.hora_apertura:%H:%M} a {self.hora_cierre:%H:%M}"


# --------------------------------------------------------------------------
# Catálogo
# --------------------------------------------------------------------------
class Categoria(models.Model):
    nombre = models.CharField(max_length=60, unique=True, help_text="Ej: Botines, Parkas")
    emoji = models.CharField(max_length=8, default="👗", help_text="Ilustración de la tarjeta")
    orden = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name = "categoría"
        verbose_name_plural = "categorías"
        ordering = ["orden", "nombre"]

    def __str__(self):
        return self.nombre


class Producto(models.Model):
    nombre = models.CharField(max_length=120, unique=True)
    categoria = models.ForeignKey(
        Categoria, on_delete=models.PROTECT, related_name="productos", verbose_name="categoría"
    )
    descripcion = models.TextField("descripción", blank=True)
    precio = models.PositiveIntegerField("precio (CLP)")
    impermeable = models.BooleanField(default=False)
    destacado = models.BooleanField(default=True, help_text="Aparece en el catálogo de la página")
    activo = models.BooleanField(default=True, help_text="Si se desactiva, el bot no lo ofrece")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "producto"
        verbose_name_plural = "productos"
        ordering = ["categoria__orden", "nombre"]

    def __str__(self):
        return self.nombre

    def stock_ordenado(self):
        # Usa el prefetch si existe; ordena por talla.
        return sorted(self.stock.all(), key=lambda s: s.orden)

    def tallas_disponibles(self) -> list[str]:
        return [s.talla for s in self.stock_ordenado() if s.cantidad > 0]

    def stock_total(self) -> int:
        return sum(s.cantidad for s in self.stock.all())


class StockTalla(models.Model):
    producto = models.ForeignKey(Producto, on_delete=models.CASCADE, related_name="stock")
    talla = models.CharField(max_length=4, validators=[validar_talla])
    # PositiveIntegerField agrega un CHECK (cantidad >= 0) en PostgreSQL: el stock nunca puede quedar negativo.
    cantidad = models.PositiveIntegerField(default=0)
    orden = models.PositiveSmallIntegerField(default=0, editable=False)

    class Meta:
        verbose_name = "stock por talla"
        verbose_name_plural = "stock por talla"
        ordering = ["producto", "orden"]
        constraints = [
            models.UniqueConstraint(fields=["producto", "talla"], name="stock_unico_producto_talla")
        ]

    def __str__(self):
        return f"{self.producto} · talla {self.talla} ({self.cantidad})"

    def save(self, *args, **kwargs):
        self.talla = str(self.talla).upper().strip()
        self.orden = orden_talla(self.talla)
        super().save(*args, **kwargs)


class Sinonimo(models.Model):
    """Palabra que usan las clientas y a qué categoría o producto se refiere (ej: galocha → Botas de lluvia)."""

    termino = models.CharField(
        "término", max_length=60, unique=True, help_text="Como lo escribe la clienta. Ej: casaca, galocha"
    )
    categoria = models.ForeignKey(
        Categoria, on_delete=models.CASCADE, null=True, blank=True, related_name="sinonimos",
        verbose_name="categoría",
    )
    producto = models.ForeignKey(
        Producto, on_delete=models.CASCADE, null=True, blank=True, related_name="sinonimos"
    )

    class Meta:
        verbose_name = "sinónimo"
        verbose_name_plural = "sinónimos"
        ordering = ["termino"]

    def __str__(self):
        return f"{self.termino} → {self.categoria or self.producto}"

    def clean(self):
        if bool(self.categoria_id) == bool(self.producto_id):
            raise ValidationError("Elige una categoría O un producto (solo uno).")


# --------------------------------------------------------------------------
# Conversación
# --------------------------------------------------------------------------
class Conversacion(models.Model):
    session_key = models.CharField("sesión", max_length=40, db_index=True)
    iniciada = models.DateTimeField(default=timezone.now)
    ultima_actividad = models.DateTimeField("última actividad", default=timezone.now)
    consentimiento = models.BooleanField(default=False)
    # Contexto del diálogo: último producto, talla, acción pendiente, mensajes no entendidos seguidos…
    contexto = models.JSONField(default=dict, blank=True)

    class Meta:
        verbose_name = "conversación"
        verbose_name_plural = "conversaciones"
        ordering = ["-ultima_actividad"]

    def __str__(self):
        return f"Conversación #{self.pk}"


class Mensaje(models.Model):
    CLIENTA, BOT = "clienta", "bot"
    EMISORES = [(CLIENTA, "Clienta"), (BOT, "Asistente")]

    conversacion = models.ForeignKey(Conversacion, on_delete=models.CASCADE, related_name="mensajes")
    emisor = models.CharField(max_length=10, choices=EMISORES)
    texto = models.TextField()
    # Solo en mensajes de la clienta: lo que entendió el bot y cuánto tardó en responder.
    intencion = models.CharField("intención", max_length=30, blank=True, db_index=True)
    confianza = models.FloatField(null=True, blank=True)
    latencia_ms = models.FloatField("latencia (ms)", null=True, blank=True)
    fecha = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        verbose_name = "mensaje"
        verbose_name_plural = "mensajes"
        ordering = ["fecha", "id"]

    def __str__(self):
        return f"{self.get_emisor_display()}: {self.texto[:40]}"


class IndicadorTesteo(Mensaje):
    """Modelo proxy (sin tabla) que solo sirve para colgar la vista 'Indicadores del testeo' en el admin."""

    class Meta:
        proxy = True
        verbose_name = "indicador del testeo"
        verbose_name_plural = "indicadores del testeo"


# --------------------------------------------------------------------------
# Reservas y avisos
# --------------------------------------------------------------------------
class Reserva(models.Model):
    ACTIVA, VENCIDA, RETIRADA, CANCELADA = "activa", "vencida", "retirada", "cancelada"
    ESTADOS = [
        (ACTIVA, "Activa"),
        (VENCIDA, "Vencida (stock devuelto)"),
        (RETIRADA, "Retirada / vendida"),
        (CANCELADA, "Cancelada (stock devuelto)"),
    ]

    codigo = models.CharField("código", max_length=12, unique=True)
    stock_talla = models.ForeignKey(
        StockTalla, on_delete=models.PROTECT, related_name="reservas", verbose_name="producto y talla"
    )
    conversacion = models.ForeignKey(
        Conversacion, on_delete=models.SET_NULL, null=True, blank=True, related_name="reservas"
    )
    creada = models.DateTimeField(default=timezone.now, db_index=True)
    vence = models.DateTimeField()
    estado = models.CharField(max_length=10, choices=ESTADOS, default=ACTIVA, db_index=True)
    actualizada = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "reserva"
        verbose_name_plural = "reservas"
        ordering = ["-creada"]

    def __str__(self):
        return f"{self.codigo} · {self.stock_talla.producto} talla {self.stock_talla.talla}"

    @property
    def producto(self):
        return self.stock_talla.producto

    @property
    def talla(self):
        return self.stock_talla.talla


class AvisoStock(models.Model):
    """Interés de una clienta por una talla agotada ('avísame cuando llegue')."""

    producto = models.ForeignKey(Producto, on_delete=models.CASCADE, related_name="avisos")
    talla = models.CharField(max_length=4, blank=True)
    telefono = models.CharField("teléfono", max_length=15, blank=True)
    conversacion = models.ForeignKey(
        Conversacion, on_delete=models.SET_NULL, null=True, blank=True, related_name="avisos"
    )
    creado = models.DateTimeField(default=timezone.now)
    avisado = models.BooleanField(default=False)

    class Meta:
        verbose_name = "aviso de stock"
        verbose_name_plural = "avisos de stock"
        ordering = ["-creado"]

    def __str__(self):
        return f"{self.producto} talla {self.talla or '?'}"


# --------------------------------------------------------------------------
# Atención humana (Handoff por WhatsApp click-to-chat, sin API)
# --------------------------------------------------------------------------
telefono_validator = RegexValidator(
    r"^569\d{8}$", "Formato internacional sin '+' ni espacios: 569XXXXXXXX"
)


class Encargado(models.Model):
    DUENA, TRABAJADOR = "duena", "trabajador"
    ROLES = [(DUENA, "Dueña"), (TRABAJADOR, "Trabajador/a")]

    nombre = models.CharField(max_length=60)
    telefono = models.CharField("teléfono WhatsApp", max_length=11, validators=[telefono_validator])
    rol = models.CharField(max_length=12, choices=ROLES, default=TRABAJADOR)
    activo = models.BooleanField(default=True)
    prioridad = models.PositiveSmallIntegerField(
        default=1, help_text="1 = primera en recibir los casos"
    )

    class Meta:
        verbose_name = "encargado/a"
        verbose_name_plural = "encargados/as"
        ordering = ["prioridad", "id"]

    def __str__(self):
        return f"{self.nombre} ({self.get_rol_display()})"


class Handoff(models.Model):
    MOTIVOS = [
        ("cambio", "Cambio de producto"),
        ("devolucion", "Devolución"),
        ("reclamo", "Reclamo"),
        ("problema", "Problema con un producto"),
        ("no_entendido", "El bot no entendió"),
        ("solicitud", "Pidió hablar con la tienda"),
    ]
    PENDIENTE, ATENDIDO = "pendiente", "atendido"
    ESTADOS = [(PENDIENTE, "Pendiente"), (ATENDIDO, "Atendido")]

    conversacion = models.ForeignKey(
        Conversacion, on_delete=models.SET_NULL, null=True, blank=True, related_name="handoffs"
    )
    motivo = models.CharField(max_length=20, choices=MOTIVOS)
    encargado = models.ForeignKey(
        Encargado, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="encargado/a asignado/a"
    )
    producto = models.ForeignKey(Producto, on_delete=models.SET_NULL, null=True, blank=True)
    talla = models.CharField(max_length=4, blank=True)
    reserva = models.ForeignKey(Reserva, on_delete=models.SET_NULL, null=True, blank=True)
    mensaje_clienta = models.TextField("mensaje de la clienta", blank=True)
    fuera_horario = models.BooleanField("fuera de horario", default=False)
    creado = models.DateTimeField("fecha", default=timezone.now, db_index=True)
    estado = models.CharField(max_length=10, choices=ESTADOS, default=PENDIENTE, db_index=True)
    atendido_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "handoff (derivación a persona)"
        verbose_name_plural = "handoffs (derivaciones a persona)"
        ordering = ["-creado"]

    def __str__(self):
        return f"Caso #{self.pk} · {self.get_motivo_display()}"

    @property
    def caso(self) -> str:
        return f"#{self.pk}"
