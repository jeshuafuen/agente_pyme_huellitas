"""Cálculo de los indicadores del testeo (vista del admin + exportación CSV)."""
import csv
import datetime

from django.db.models import Avg, Count, Max, Q
from django.http import HttpResponse
from django.utils import timezone

from .models import Conversacion, Handoff, Mensaje, Reserva


def rango(desde: datetime.date | None, hasta: datetime.date | None):
    """Convierte fechas (inclusive) a instantes con zona horaria: [desde 00:00, hasta+1 00:00)."""
    inicio = timezone.make_aware(datetime.datetime.combine(desde, datetime.time.min)) if desde else None
    fin = (timezone.make_aware(datetime.datetime.combine(hasta + datetime.timedelta(days=1), datetime.time.min))
           if hasta else None)
    return inicio, fin


def _filtrar(qs, campo, inicio, fin):
    if inicio:
        qs = qs.filter(**{f"{campo}__gte": inicio})
    if fin:
        qs = qs.filter(**{f"{campo}__lt": fin})
    return qs


def calcular(desde=None, hasta=None) -> dict:
    inicio, fin = rango(desde, hasta)

    mensajes = _filtrar(Mensaje.objects.filter(emisor=Mensaje.CLIENTA), "fecha", inicio, fin)
    total = mensajes.count()
    reconocidos = mensajes.exclude(intencion__in=["", "desconocida"]).count()
    latencia = mensajes.filter(latencia_ms__isnull=False).aggregate(promedio=Avg("latencia_ms"),
                                                                    maxima=Max("latencia_ms"))
    por_intencion = list(mensajes.values("intencion").annotate(n=Count("id")).order_by("-n"))

    reservas = _filtrar(Reserva.objects.all(), "creada", inicio, fin)
    conteo_reservas = reservas.aggregate(
        creadas=Count("id"),
        activas=Count("id", filter=Q(estado=Reserva.ACTIVA)),
        vencidas=Count("id", filter=Q(estado=Reserva.VENCIDA)),
        retiradas=Count("id", filter=Q(estado=Reserva.RETIRADA)),
        canceladas=Count("id", filter=Q(estado=Reserva.CANCELADA)),
    )

    handoffs = _filtrar(Handoff.objects.all(), "creado", inicio, fin)
    nombres_motivo = dict(Handoff.MOTIVOS)
    por_motivo = [
        {"motivo": nombres_motivo.get(h["motivo"], h["motivo"]), "n": h["n"]}
        for h in handoffs.values("motivo").annotate(n=Count("id")).order_by("-n")
    ]
    maximo_motivo = max((m["n"] for m in por_motivo), default=1)
    for m in por_motivo:
        m["porcentaje_barra"] = round(100 * m["n"] / maximo_motivo)

    return {
        "desde": desde,
        "hasta": hasta,
        "conversaciones": _filtrar(Conversacion.objects.all(), "iniciada", inicio, fin).count(),
        "mensajes_clienta": total,
        "reconocidos": reconocidos,
        "porcentaje_reconocidas": round(100 * reconocidos / total, 1) if total else 0.0,
        "latencia_promedio_ms": round(latencia["promedio"] or 0, 1),
        "latencia_maxima_ms": round(latencia["maxima"] or 0, 1),
        "por_intencion": por_intencion,
        "reservas": conteo_reservas,
        "handoffs_total": handoffs.count(),
        "handoffs_pendientes": handoffs.filter(estado=Handoff.PENDIENTE).count(),
        "por_motivo": por_motivo,
    }


def exportar_csv(datos: dict) -> HttpResponse:
    """CSV con ';' y BOM para que Excel en español lo abra con tildes y columnas correctas."""
    nombre = f"indicadores_{datos['desde'] or 'inicio'}_{datos['hasta'] or 'hoy'}.csv"
    respuesta = HttpResponse(content_type="text/csv; charset=utf-8")
    respuesta["Content-Disposition"] = f'attachment; filename="{nombre}"'
    respuesta.write("﻿")
    w = csv.writer(respuesta, delimiter=";")
    w.writerow(["Sección", "Indicador", "Valor"])
    w.writerow(["Período", "Desde", datos["desde"] or "inicio"])
    w.writerow(["Período", "Hasta", datos["hasta"] or "hoy"])
    w.writerow(["Conversación", "Conversaciones", datos["conversaciones"]])
    w.writerow(["Conversación", "Mensajes de clientas", datos["mensajes_clienta"]])
    w.writerow(["Conversación", "Mensajes con intención reconocida", datos["reconocidos"]])
    w.writerow(["Conversación", "% intenciones reconocidas", str(datos["porcentaje_reconocidas"]).replace(".", ",")])
    w.writerow(["Latencia", "Promedio (ms)", str(datos["latencia_promedio_ms"]).replace(".", ",")])
    w.writerow(["Latencia", "Máxima (ms)", str(datos["latencia_maxima_ms"]).replace(".", ",")])
    for i in datos["por_intencion"]:
        w.writerow(["Intención", i["intencion"] or "(sin dato)", i["n"]])
    for clave, valor in datos["reservas"].items():
        w.writerow(["Reservas", clave, valor])
    w.writerow(["Handoffs", "Total", datos["handoffs_total"]])
    w.writerow(["Handoffs", "Pendientes", datos["handoffs_pendientes"]])
    for m in datos["por_motivo"]:
        w.writerow(["Handoffs por motivo", m["motivo"], m["n"]])
    return respuesta
