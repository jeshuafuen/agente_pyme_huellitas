"""Motor de intenciones: chilenismos, typos, desambiguación, palabras completas y contexto."""
from django.test import TestCase

from agente import bot, nlp
from agente.models import Categoria, Reserva, Sinonimo

from .base import JUEVES_MEDIODIA, cargar_demo, nueva_conversacion, stock


class NormalizacionTests(TestCase):
    def test_normaliza_tildes_signos_y_mayusculas(self):
        self.assertEqual(nlp.normalizar("¡Holaaa! ¿Tení BOTÍNES?"), "hola teni botines")

    def test_chilenismos_y_muletillas(self):
        self.assertEqual(nlp.tokenizar("wena, q teni po cachai"), ["hola", "que", "tienes"])
        self.assertEqual(nlp.tokenizar("xfa"), ["por", "favor"])
        self.assertEqual(nlp.tokenizar("oye dale"), ["si"])

    def test_detecta_tallas_numericas_y_letras(self):
        self.assertEqual(nlp.detectar_talla(nlp.tokenizar("tení en 38?")), "38")
        self.assertEqual(nlp.detectar_talla(nlp.tokenizar("chaqueta talla xl")), "XL")
        self.assertEqual(nlp.detectar_talla(nlp.tokenizar("una m porfa")), "M")
        self.assertIsNone(nlp.detectar_talla(nlp.tokenizar("talla 50")))  # fuera de 34–44
        self.assertIsNone(nlp.detectar_talla(nlp.tokenizar("algo de 35 lucas")))  # es precio, no talla

    def test_telefono(self):
        self.assertEqual(nlp.extraer_telefono("+56 9 1234 5678"), "56912345678")
        self.assertEqual(nlp.extraer_telefono("912345678"), "56912345678")
        self.assertIsNone(nlp.extraer_telefono("123"))


class IntencionesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cargar_demo()

    def test_chilenismos_se_entienden(self):
        a = nlp.analizar("wena, tení botines en 38 po?")
        self.assertEqual(a.intencion, "consulta_stock")
        self.assertEqual(a.entidad.nombre, "Botines")
        self.assertEqual(a.talla, "38")
        self.assertEqual(nlp.analizar("dale").intencion, "afirmar")
        self.assertEqual(nlp.analizar("oka").intencion, "afirmar")
        self.assertEqual(nlp.analizar("wena").intencion, "saludo")

    def test_typo_con_coincidencia_difusa(self):
        self.assertEqual(nlp.analizar("botaz de lluvia").entidad.nombre, "Botas de lluvia")
        self.assertEqual(nlp.analizar("tienes zapatiyas?").entidad.nombre, "Zapatillas")
        self.assertEqual(nlp.analizar("quiero reserbar").intencion, "reservar")

    def test_sinonimos_desde_bd(self):
        self.assertEqual(nlp.analizar("teni galochas?").entidad.nombre, "Botas de lluvia")
        self.assertEqual(nlp.analizar("busco una casaca").entidad.nombre, "Parkas")
        # Un sinónimo nuevo creado desde el admin funciona sin tocar código.
        Sinonimo.objects.create(termino="pantuflón", categoria=Categoria.objects.get(nombre="Botines"))
        self.assertEqual(nlp.analizar("tienes pantuflones?").entidad.nombre, "Botines")

    def test_ambiguedad_pregunta_en_vez_de_adivinar(self):
        a = nlp.analizar("teni botas?")
        self.assertIsNone(a.entidad)
        self.assertEqual({e.nombre for e in a.ambiguas}, {"Botas de lluvia", "Botas de cuero"})

    def test_producto_especifico_gana_a_su_categoria(self):
        self.assertEqual(nlp.analizar("botines negros").entidad.nombre, "Botines chelsea negros")
        self.assertEqual(nlp.analizar("botas de cuero").entidad.nombre, "Botas de cuero")

    def test_si_solo_cuenta_como_palabra_completa(self):
        """BUG del prototipo anterior: 'neceSIto' disparaba una reserva."""
        for frase in ["necesito unas botas", "necesito ayuda", "siempre compro aqui", "decision"]:
            a = nlp.analizar(frase)
            self.assertNotIn("afirmar", a.intenciones, frase)
            self.assertNotEqual(a.intencion, "reservar", frase)

    def test_handoff_por_palabras(self):
        for frase in ["quiero cambiar unos botines", "devolución", "tengo un reclamo",
                      "me llegaron con un problema", "quiero hablar con alguien"]:
            self.assertEqual(nlp.analizar(frase).intencion, "handoff", frase)

    def test_mensaje_sin_sentido_es_desconocida(self):
        self.assertEqual(nlp.analizar("asdf qwer").intencion, "desconocida")


class DialogoTests(TestCase):
    """Conversaciones completas a través del bot (con BD)."""

    def setUp(self):
        cargar_demo()
        self.conv = nueva_conversacion()

    def decir(self, texto):
        return bot.responder(self.conv, texto, ahora=JUEVES_MEDIODIA)

    def textos(self, r):
        return " ".join(x["texto"] for x in r["respuestas"])

    def test_desambiguacion_y_eleccion(self):
        r = self.decir("teni botaz?")
        self.assertIn("¿Buscas", self.textos(r))
        self.assertIn("Botas de lluvia", self.textos(r))
        r = self.decir("las de lluvia")
        self.assertIn("Bota de lluvia clásica", self.textos(r))

    def test_contexto_talla_y_precio_usan_ultimo_producto(self):
        self.decir("tienes botines chelsea?")
        r = self.decir("en 37")
        self.assertIn("Botines chelsea negros en talla 37", self.textos(r))
        r = self.decir("y el precio?")
        self.assertEqual(r["intencion"], "precio")
        self.assertIn("$49.990", self.textos(r))

    def test_necesito_no_confirma_una_reserva_pendiente(self):
        self.decir("botines de cuero en 38")  # el bot ofrece reservar
        self.assertEqual(self.conv.contexto["pendiente"]["tipo"], "reservar")
        r = self.decir("necesito ver otra cosa")
        self.assertNotIn(r["intencion"], ("afirmar", "reservar"))
        self.assertFalse(Reserva.objects.exists())

    def test_reserva_completa_por_chat(self):
        antes = stock("Botines de cuero café", "38").cantidad
        self.decir("botines de cuero en 38")
        r = self.decir("dale")
        reserva = Reserva.objects.get()
        self.assertIn(reserva.codigo, self.textos(r))
        self.assertRegex(reserva.codigo, r"^RES-\d{4}$")
        self.assertIn("hoy hasta las 16:00", self.textos(r))
        self.assertEqual(stock("Botines de cuero café", "38").cantidad, antes - 1)

    def test_latencia_e_intencion_se_guardan(self):
        self.decir("hola")
        msg = self.conv.mensajes.filter(emisor="clienta").get()
        self.assertEqual(msg.intencion, "saludo")
        self.assertIsNotNone(msg.latencia_ms)
        self.assertGreaterEqual(msg.latencia_ms, 0)
