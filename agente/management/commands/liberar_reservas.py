"""Libera reservas vencidas y devuelve su stock. Uso: python manage.py liberar_reservas
(El bot también lo hace solo en cada consulta; este comando sirve para programarlo con cron.)"""
from django.core.management.base import BaseCommand

from agente.reservas import liberar_vencidas


class Command(BaseCommand):
    help = "Marca como vencidas las reservas cuyo plazo terminó y devuelve el stock."

    def handle(self, *args, **opciones):
        n = liberar_vencidas()
        self.stdout.write(self.style.SUCCESS(f"Reservas liberadas: {n}"))
