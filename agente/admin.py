"""Panel de la dueña (Django admin en español)."""
from django.contrib import admin, messages
from django.db.models import Sum
from django.shortcuts import redirect, render
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html

from . import importador, indicadores, reservas
from .bot import precio_clp
from .forms import ConfiguracionForm, ImportarInventarioForm, RangoFechasForm
from .models import (AvisoStock, Categoria, Configuracion, Conversacion, Encargado, Handoff,
                     IndicadorTesteo, Mensaje, Producto, Reserva, Sinonimo, StockTalla)


# --------------------------------------------------------------------------
# Configuración (registro único)
# --------------------------------------------------------------------------
@admin.register(Configuracion)
class ConfiguracionAdmin(admin.ModelAdmin):
    form = ConfiguracionForm
    fieldsets = [
        ("Tienda", {"fields": ["nombre_tienda", "direccion", "referencia"]}),
        ("Horario de atención", {"fields": ["hora_apertura", "hora_cierre", "dias"]}),
        ("Reservas", {"fields": ["horas_reserva"]}),
        ("Asistente virtual", {"fields": ["umbral_fuzzy", "margen_ambiguedad"]}),
        ("Privacidad", {"fields": ["dias_borrar_datos"]}),
    ]

    def has_add_permission(self, request):
        return not Configuracion.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        # Va directo a editar el único registro.
        cfg = Configuracion.obtener()
        return redirect(reverse("admin:agente_configuracion_change", args=[cfg.pk]))


# --------------------------------------------------------------------------
# Catálogo
# --------------------------------------------------------------------------
@admin.register(Categoria)
class CategoriaAdmin(admin.ModelAdmin):
    list_display = ["nombre", "emoji", "orden"]
    list_editable = ["emoji", "orden"]


class StockTallaInline(admin.TabularInline):
    model = StockTalla
    extra = 1
    fields = ["talla", "cantidad"]


@admin.register(Producto)
class ProductoAdmin(admin.ModelAdmin):
    list_display = ["nombre", "categoria", "precio_formateado", "impermeable", "tallas_con_stock",
                    "stock_total", "destacado", "activo"]
    list_filter = ["categoria", "impermeable", "destacado", "activo"]
    list_editable = ["destacado", "activo"]
    search_fields = ["nombre", "descripcion"]
    inlines = [StockTallaInline]
    change_list_template = "admin/agente/producto/change_list.html"

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("stock").annotate(total=Sum("stock__cantidad"))

    @admin.display(description="precio", ordering="precio")
    def precio_formateado(self, obj):
        return precio_clp(obj.precio)

    @admin.display(description="tallas con stock")
    def tallas_con_stock(self, obj):
        return ", ".join(f"{s.talla} ({s.cantidad})" for s in obj.stock_ordenado() if s.cantidad > 0) or "Agotado"

    @admin.display(description="stock total", ordering="total")
    def stock_total(self, obj):
        return obj.total or 0

    def get_urls(self):
        return [
            path("importar/", self.admin_site.admin_view(self.importar_view), name="agente_producto_importar"),
        ] + super().get_urls()

    def importar_view(self, request):
        """Sube un Excel/CSV con el inventario e informa filas cargadas y errores."""
        resultado = None
        if request.method == "POST":
            form = ImportarInventarioForm(request.POST, request.FILES)
            if form.is_valid():
                archivo = form.cleaned_data["archivo"]
                try:
                    resultado = importador.importar(archivo, archivo.name)
                except ValueError as exc:
                    form.add_error("archivo", str(exc))
                except Exception as exc:  # archivo corrupto, etc.
                    form.add_error("archivo", f"No se pudo leer el archivo: {exc}")
                else:
                    nivel = messages.SUCCESS if not resultado.errores else messages.WARNING
                    self.message_user(
                        request,
                        f"Se cargaron {resultado.cargadas} de {resultado.total} filas "
                        f"({resultado.productos_nuevos} productos nuevos). "
                        f"Filas con error: {len(resultado.errores)}.",
                        nivel,
                    )
        else:
            form = ImportarInventarioForm()
        contexto = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": "Importar inventario desde Excel o CSV",
            "form": form,
            "resultado": resultado,
        }
        return render(request, "admin/agente/producto/importar.html", contexto)


@admin.register(Sinonimo)
class SinonimoAdmin(admin.ModelAdmin):
    list_display = ["termino", "categoria", "producto"]
    list_filter = ["categoria"]
    search_fields = ["termino"]
    autocomplete_fields = ["producto"]


# --------------------------------------------------------------------------
# Reservas
# --------------------------------------------------------------------------
class VigenciaFilter(admin.SimpleListFilter):
    title = "vigencia"
    parameter_name = "vigencia"

    def lookups(self, request, model_admin):
        return [("activas", "Activas (vigentes)"), ("vencidas", "Vencidas"), ("retiradas", "Retiradas"),
                ("canceladas", "Canceladas")]

    def queryset(self, request, queryset):
        estados = {"activas": Reserva.ACTIVA, "vencidas": Reserva.VENCIDA,
                   "retiradas": Reserva.RETIRADA, "canceladas": Reserva.CANCELADA}
        if self.value() in estados:
            return queryset.filter(estado=estados[self.value()])
        return queryset


@admin.register(Reserva)
class ReservaAdmin(admin.ModelAdmin):
    list_display = ["codigo", "producto", "talla", "creada", "vence", "estado_coloreado"]
    list_filter = [VigenciaFilter, "creada"]
    search_fields = ["codigo", "stock_talla__producto__nombre"]
    readonly_fields = ["codigo", "stock_talla", "conversacion", "creada", "vence", "estado", "actualizada"]
    actions = ["marcar_retirada", "cancelar_y_devolver"]
    date_hierarchy = "creada"

    def has_add_permission(self, request):
        return False  # las reservas nacen en el chat

    def changelist_view(self, request, extra_context=None):
        reservas.liberar_vencidas()  # la lista siempre refleja el estado real
        return super().changelist_view(request, extra_context)

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("stock_talla__producto")

    @admin.display(description="estado", ordering="estado")
    def estado_coloreado(self, obj):
        colores = {Reserva.ACTIVA: "#2e7d32", Reserva.VENCIDA: "#9e9e9e",
                   Reserva.RETIRADA: "#1565c0", Reserva.CANCELADA: "#c62828"}
        return format_html('<b style="color:{}">{}</b>', colores.get(obj.estado, "#000"), obj.get_estado_display())

    @admin.action(description="Marcar como retirada (la clienta la compró)")
    def marcar_retirada(self, request, queryset):
        n = sum(1 for r in queryset if reservas.marcar_retirada(r))
        self.message_user(request, f"{n} reserva(s) marcadas como retiradas. Solo se cambian las activas.")

    @admin.action(description="Cancelar y devolver el stock")
    def cancelar_y_devolver(self, request, queryset):
        n = sum(1 for r in queryset if reservas.cancelar_reserva(r))
        self.message_user(request, f"{n} reserva(s) canceladas; el stock volvió al inventario.")


@admin.register(AvisoStock)
class AvisoStockAdmin(admin.ModelAdmin):
    list_display = ["producto", "talla", "telefono", "creado", "avisado"]
    list_filter = ["avisado", "producto"]
    list_editable = ["avisado"]


# --------------------------------------------------------------------------
# Atención humana
# --------------------------------------------------------------------------
@admin.register(Encargado)
class EncargadoAdmin(admin.ModelAdmin):
    list_display = ["nombre", "telefono", "rol", "activo", "prioridad"]
    list_editable = ["activo", "prioridad"]


@admin.register(Handoff)
class HandoffAdmin(admin.ModelAdmin):
    list_display = ["caso_numero", "motivo", "encargado", "producto", "talla", "creado", "fuera_horario", "estado"]
    list_filter = ["estado", "motivo", "fuera_horario", "encargado"]
    readonly_fields = ["conversacion", "motivo", "encargado", "producto", "talla", "reserva",
                       "mensaje_clienta", "fuera_horario", "creado", "atendido_en"]
    actions = ["marcar_atendido"]
    date_hierarchy = "creado"

    def has_add_permission(self, request):
        return False

    @admin.display(description="caso", ordering="id")
    def caso_numero(self, obj):
        return f"#{obj.pk}"

    @admin.action(description="Marcar como atendido")
    def marcar_atendido(self, request, queryset):
        n = queryset.filter(estado=Handoff.PENDIENTE).update(estado=Handoff.ATENDIDO, atendido_en=timezone.now())
        self.message_user(request, f"{n} caso(s) marcados como atendidos.")


# --------------------------------------------------------------------------
# Conversaciones (solo lectura)
# --------------------------------------------------------------------------
class MensajeInline(admin.TabularInline):
    model = Mensaje
    fields = ["fecha", "emisor", "texto", "intencion", "confianza", "latencia_ms"]
    readonly_fields = fields
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Conversacion)
class ConversacionAdmin(admin.ModelAdmin):
    list_display = ["__str__", "iniciada", "ultima_actividad", "cantidad_mensajes", "consentimiento"]
    readonly_fields = ["session_key", "iniciada", "ultima_actividad", "consentimiento", "contexto"]
    inlines = [MensajeInline]
    date_hierarchy = "iniciada"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False  # solo lectura

    def has_delete_permission(self, request, obj=None):
        return False  # se borran con el comando borrar_datos_vencidos

    @admin.display(description="mensajes")
    def cantidad_mensajes(self, obj):
        return obj.mensajes.count()


# --------------------------------------------------------------------------
# Indicadores del testeo
# --------------------------------------------------------------------------
@admin.register(IndicadorTesteo)
class IndicadorTesteoAdmin(admin.ModelAdmin):
    """Usa un modelo proxy solo para aparecer en el índice del admin; muestra un tablero propio."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        form = RangoFechasForm(request.GET or None)
        desde = hasta = None
        if form.is_bound and form.is_valid():
            desde, hasta = form.cleaned_data.get("desde"), form.cleaned_data.get("hasta")
        datos = indicadores.calcular(desde, hasta)
        if request.GET.get("formato") == "csv":
            return indicadores.exportar_csv(datos)
        contexto = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": "Indicadores del testeo",
            "form": form,
            "d": datos,
            "query_csv": request.GET.urlencode(),
        }
        return TemplateResponse(request, "admin/agente/indicadores.html", contexto)
