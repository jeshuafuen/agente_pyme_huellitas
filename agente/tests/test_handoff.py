"""Handoff a una persona por WhatsApp click-to-chat (sin API)."""
from urllib.parse import parse_qs, unquote, urlparse

from django.test import TestCase

from agente import bot, handoff
from agente.models import Encargado, Handoff

from .base import JUEVES_MEDIODIA, MIERCOLES_NOCHE, cargar_demo, nueva_conversacion


class EnlaceWhatsappTests(TestCase):
    def test_enlace_bien_formado_y_codificado(self):
        mensaje = "Hola Carolina & equipo\nCaso #12: ¿tienen 38? 100% café"
        url = handoff.enlace_whatsapp("56912345678", mensaje)
        partes = urlparse(url)
        self.assertEqual(partes.scheme, "https")
        self.assertEqual(partes.netloc, "wa.me")
        self.assertEqual(partes.path, "/56912345678")
        # Caracteres especiales codificados: no rompen la URL.
        for crudo in [" ", "&", "#", "?", "\n", "é", "¿"]:
            self.assertNotIn(crudo, url.split("?", 1)[1])
        self.assertIn("%0A", url)  # salto de línea
        self.assertIn("%23", url)  # '#'
        self.assertIn("100%25", url)  # '%' literal
        # Al decodificar vuelve exactamente al mensaje original.
        self.assertEqual(parse_qs(partes.query)["text"][0], mensaje)
        self.assertEqual(unquote(url.split("text=", 1)[1]), mensaje)

    def test_telefono_solo_digitos(self):
        self.assertTrue(handoff.enlace_whatsapp("+56 9 1234-5678", "hola").startswith("https://wa.me/56912345678?text="))


class HandoffTests(TestCase):
    def setUp(self):
        cargar_demo()
        self.conv = nueva_conversacion()

    def test_elige_encargado_activo_de_mayor_prioridad(self):
        self.assertEqual(handoff.elegir_encargado().nombre, "Carolina")
        Encargado.objects.filter(nombre="Carolina").update(activo=False)
        self.assertEqual(handoff.elegir_encargado().nombre, "Javiera")

    def test_mensaje_precargado_incluye_caso_motivo_producto_y_reserva(self):
        bot.responder(self.conv, "botines de cuero en 38", ahora=JUEVES_MEDIODIA)
        bot.responder(self.conv, "si", ahora=JUEVES_MEDIODIA)
        r = bot.responder(self.conv, "quiero cambiar la talla", ahora=JUEVES_MEDIODIA)
        h = Handoff.objects.get()
        self.assertEqual(h.motivo, "cambio")
        self.assertEqual(h.encargado.nombre, "Carolina")
        self.assertEqual(h.estado, Handoff.PENDIENTE)
        texto = parse_qs(urlparse(r["whatsapp"]["url"]).query)["text"][0]
        self.assertIn(f"Caso #{h.pk}", texto)
        self.assertIn("Motivo: Cambio de producto", texto)
        self.assertIn("Botines de cuero café, talla 38", texto)
        self.assertIn(h.reserva.codigo, texto)
        self.assertEqual(r["whatsapp"]["etiqueta"], "Hablar con Carolina por WhatsApp")

    def test_dos_mensajes_no_entendidos_derivan(self):
        r1 = bot.responder(self.conv, "asdf qwer", ahora=JUEVES_MEDIODIA)
        self.assertIsNone(r1["whatsapp"])
        r2 = bot.responder(self.conv, "zxcv bnm", ahora=JUEVES_MEDIODIA)
        self.assertIsNotNone(r2["whatsapp"])
        self.assertEqual(Handoff.objects.get().motivo, "no_entendido")

    def test_boton_hablar_con_la_tienda(self):
        r = bot.responder(self.conv, "Hablar con la tienda", ahora=JUEVES_MEDIODIA)
        self.assertEqual(Handoff.objects.get().motivo, "solicitud")
        self.assertTrue(r["whatsapp"]["url"].startswith("https://wa.me/56900000001?text="))

    def test_fuera_de_horario_avisa_cuando_responden(self):
        r = bot.responder(self.conv, "tengo un reclamo", ahora=MIERCOLES_NOCHE)
        textos = " ".join(x["texto"] for x in r["respuestas"])
        self.assertIn("mañana desde las 10:00", textos)
        self.assertIsNotNone(r["whatsapp"])  # igual entrega el botón
        self.assertTrue(Handoff.objects.get().fuera_horario)

    def test_sin_encargados_activos(self):
        Encargado.objects.update(activo=False)
        r = bot.responder(self.conv, "hablar con alguien", ahora=JUEVES_MEDIODIA)
        self.assertIsNone(r["whatsapp"])
        self.assertEqual(Handoff.objects.count(), 1)
