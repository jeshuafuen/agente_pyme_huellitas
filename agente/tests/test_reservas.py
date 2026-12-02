"""Reserva Express: atomicidad, vencimiento en horario hábil y liberación automática."""
import io
import threading

from django.core.management import call_command
from django.db import connection
from django.test import TestCase, TransactionTestCase

from agente import horario, reservas
from agente.models import Configuracion, Reserva

from .base import JUEVES_MEDIODIA, MIERCOLES_NOCHE, cargar_demo, momento, nueva_conversacion, stock


class ReservaAtomicaTests(TestCase):
    def setUp(self):
        cargar_demo()

    def test_no_permite_stock_negativo(self):
        st = stock("Botines de cuero café", "39")  # stock demo = 1
        self.assertEqual(st.cantidad, 1)
        primera = reservas.crear_reserva(st, ahora=JUEVES_MEDIODIA)
        segunda = reservas.crear_reserva(st, ahora=JUEVES_MEDIODIA)
        self.assertIsNotNone(primera)
        self.assertIsNone(segunda)
        st.refresh_from_db()
        self.assertEqual(st.cantidad, 0)
        self.assertEqual(Reserva.objects.count(), 1)

    def test_talla_agotada_no_reserva(self):
        st = stock("Botines de cuero café", "40")  # stock demo = 0
        self.assertIsNone(reservas.crear_reserva(st))
        st.refresh_from_db()
        self.assertEqual(st.cantidad, 0)

    def test_codigo_con_formato(self):
        r = reservas.crear_reserva(stock("Bota de lluvia clásica", "37"), ahora=JUEVES_MEDIODIA)
        self.assertRegex(r.codigo, r"^RES-\d{4}$")


class ReservaConcurrenteTests(TransactionTestCase):
    """Varias clientas reservan la misma talla AL MISMO TIEMPO (hilos con conexiones distintas)."""

    def setUp(self):
        cargar_demo()

    def test_concurrencia_sin_doble_venta(self):
        st = stock("Bota de lluvia floral", "37")  # stock demo = 2
        barrera = threading.Barrier(6)
        resultados = []

        def intentar():
            try:
                barrera.wait()
                resultados.append(reservas.crear_reserva(st, ahora=JUEVES_MEDIODIA))
            finally:
                connection.close()

        hilos = [threading.Thread(target=intentar) for _ in range(6)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()

        st.refresh_from_db()
        exitosas = [r for r in resultados if r]
        self.assertEqual(len(exitosas), 2)
        self.assertEqual(st.cantidad, 0)
        self.assertEqual(Reserva.objects.count(), 2)


class VencimientoTests(TestCase):
    def setUp(self):
        self.cfg = Configuracion.obtener()  # lunes a sábado 10:00–19:00, 4 horas

    def test_dentro_del_horario(self):
        vence = horario.sumar_horas_habiles(JUEVES_MEDIODIA, 4, self.cfg)
        self.assertEqual(vence, momento(2026, 11, 26, 16, 0))

    def test_fuera_de_horario_cuenta_desde_la_apertura(self):
        vence = horario.sumar_horas_habiles(MIERCOLES_NOCHE, 4, self.cfg)
        self.assertEqual(vence, momento(2026, 11, 26, 14, 0))  # jueves 10:00 + 4 h
        self.assertEqual(horario.cuando(vence, MIERCOLES_NOCHE), "mañana")

    def test_cruza_el_cierre_y_el_domingo(self):
        sabado_17 = momento(2026, 11, 28, 17, 0)
        vence = horario.sumar_horas_habiles(sabado_17, 4, self.cfg)
        self.assertEqual(vence, momento(2026, 11, 30, 12, 0))  # 2 h el sábado + 2 h el lunes

    def test_horas_configurables(self):
        self.cfg.horas_reserva = 2
        self.cfg.save()
        cargar_demo()
        r = reservas.crear_reserva(stock("Bota de lluvia clásica", "37"), ahora=JUEVES_MEDIODIA)
        self.assertEqual(r.vence, momento(2026, 11, 26, 14, 0))


class LiberacionTests(TestCase):
    def setUp(self):
        cargar_demo()
        self.st = stock("Bota de lluvia clásica", "38")
        self.inicial = self.st.cantidad

    def test_liberar_vencidas_devuelve_stock(self):
        r = reservas.crear_reserva(self.st, ahora=JUEVES_MEDIODIA)
        self.st.refresh_from_db()
        self.assertEqual(self.st.cantidad, self.inicial - 1)

        # Antes del vencimiento no se libera nada.
        self.assertEqual(reservas.liberar_vencidas(momento(2026, 11, 26, 15, 59)), 0)
        # Después sí, y solo una vez.
        self.assertEqual(reservas.liberar_vencidas(momento(2026, 11, 26, 16, 1)), 1)
        self.assertEqual(reservas.liberar_vencidas(momento(2026, 11, 26, 17, 0)), 0)

        r.refresh_from_db()
        self.st.refresh_from_db()
        self.assertEqual(r.estado, Reserva.VENCIDA)
        self.assertEqual(self.st.cantidad, self.inicial)

    def test_retirada_no_devuelve_stock(self):
        r = reservas.crear_reserva(self.st, ahora=JUEVES_MEDIODIA)
        self.assertTrue(reservas.marcar_retirada(r))
        reservas.liberar_vencidas(momento(2026, 12, 31, 12, 0))
        self.st.refresh_from_db()
        r.refresh_from_db()
        self.assertEqual(r.estado, Reserva.RETIRADA)
        self.assertEqual(self.st.cantidad, self.inicial - 1)

    def test_comando_liberar_reservas(self):
        r = reservas.crear_reserva(self.st, ahora=momento(2026, 1, 5, 11, 0))  # ya vencida hoy
        salida = io.StringIO()
        call_command("liberar_reservas", stdout=salida)
        self.assertIn("Reservas liberadas: 1", salida.getvalue())
        r.refresh_from_db()
        self.assertEqual(r.estado, Reserva.VENCIDA)

    def test_consultar_stock_libera_sin_cron(self):
        from agente import bot
        reservas.crear_reserva(self.st, ahora=momento(2026, 1, 5, 11, 0))
        bot.responder(nueva_conversacion(), "tienes bota de lluvia clasica en 38?", ahora=JUEVES_MEDIODIA)
        self.st.refresh_from_db()
        self.assertEqual(self.st.cantidad, self.inicial)
        self.assertEqual(Reserva.objects.get().estado, Reserva.VENCIDA)
