"""Filtros de plantilla para la tienda."""
from django import template

from agente.bot import precio_clp

register = template.Library()


@register.filter
def clp(valor):
    """{{ 55000|clp }} → $55.000 (formato chileno)."""
    try:
        return precio_clp(int(valor))
    except (TypeError, ValueError):
        return valor
