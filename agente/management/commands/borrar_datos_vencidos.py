"""
Cumple la política de privacidad (Ley N° 21.719): elimina los datos personales más antiguos
que "días para borrar datos" (Configuración, por defecto 30).

- Borra conversaciones sin actividad desde la fecha límite (y sus mensajes, en cascada).
- Borra mensajes antiguos que hayan quedado en conversaciones todavía activas.
- Deja en blanco los teléfonos de AvisoStock (se conserva el interés anónimo por la talla).
- Deja en blanco el texto de la clienta en los Handoffs (se conserva caso, motivo y fecha para indicadores).

Uso: python manage.py borrar_datos_vencidos [--dry-run]
"""
import datetime

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from agente.models import AvisoStock, Configuracion, Conversacion, Handoff, Mensaje


class Command(BaseCommand):
    help = "Elimina conversaciones, mensajes y teléfonos más antiguos que el plazo de la política de datos."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Solo muestra qué se borraría.")

    def handle(self, *args, dry_run=False, **opciones):
        dias = Configuracion.obtener().dias_borrar_datos
        limite = timezone.now() - datetime.timedelta(days=dias)

        conversaciones = Conversacion.objects.filter(ultima_actividad__lt=limite)
        mensajes_sueltos = Mensaje.objects.filter(fecha__lt=limite).exclude(conversacion__in=conversaciones)
        avisos = AvisoStock.objects.filter(creado__lt=limite).exclude(telefono="")
        handoffs = Handoff.objects.filter(creado__lt=limite).exclude(mensaje_clienta="")

        resumen = {
            "conversaciones": conversaciones.count(),
            "mensajes en esas conversaciones": Mensaje.objects.filter(conversacion__in=conversaciones).count(),
            "mensajes antiguos sueltos": mensajes_sueltos.count(),
            "teléfonos de avisos": avisos.count(),
            "textos de handoffs": handoffs.count(),
        }
        titulo = "Se borrarían" if dry_run else "Borrado"
        self.stdout.write(f"{titulo} (datos anteriores a {timezone.localtime(limite):%d-%m-%Y %H:%M}, {dias} días):")
        for clave, valor in resumen.items():
            self.stdout.write(f"  - {clave}: {valor}")
        if dry_run:
            return

        with transaction.atomic():
            mensajes_sueltos.delete()
            conversaciones.delete()  # mensajes en cascada; reservas/handoffs quedan sin conversación
            avisos.update(telefono="")
            handoffs.update(mensaje_clienta="")
        self.stdout.write(self.style.SUCCESS("Listo."))
