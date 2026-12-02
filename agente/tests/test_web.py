"""Landing, API JSON con CSRF, importador, indicadores y borrado por privacidad."""
import datetime
import io
import json

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, TestCase
from django.utils import timezone

from agente import importador
from agente.models import AvisoStock, Conversacion, Handoff, Mensaje, Producto

from .base import cargar_demo, nueva_conversacion, stock


class PaginasTests(TestCase):
    def setUp(self):
        cargar_demo()

    def test_landing_muestra_catalogo_con_precio_chileno(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Calzado y vestuario para el invierno de Temuco")
        self.assertContains(r, "$55.000")
        self.assertContains(r, "Impermeable")
        self.assertContains(r, 'data-consulta="Hola, ¿tienen Botines de cuero café?')
        self.assertIn("csrftoken", r.cookies)

    def test_privacidad(self):
        r = self.client.get("/privacidad/")
        self.assertContains(r, "21.719")
        self.assertContains(r, "30 días")


class ApiChatTests(TestCase):
    def setUp(self):
        cargar_demo()
        self.client = Client(enforce_csrf_checks=True)
        self.client.get("/")
        self.token = self.client.cookies["csrftoken"].value

    def post(self, texto, token=True):
        extra = {"HTTP_X_CSRFTOKEN": self.token} if token else {}
        return self.client.post("/api/chat/", json.dumps({"mensaje": texto}),
                                content_type="application/json", **extra)

    def test_rechaza_sin_csrf(self):
        self.assertEqual(self.post("hola", token=False).status_code, 403)

    def test_responde_y_guarda_conversacion(self):
        r = self.post("wena, teni botines en 38?")
        self.assertEqual(r.status_code, 200)
        datos = r.json()
        self.assertEqual(datos["intencion"], "consulta_stock")
        self.assertTrue(datos["respuestas"][0]["hora"])
        self.assertIn("Ver stock", [b["texto"] for b in datos["botones"]])
        conv = Conversacion.objects.get()
        self.assertEqual(conv.mensajes.count(), 1 + len(datos["respuestas"]))
        # El historial se recupera con GET en la misma sesión.
        historial = self.client.get("/api/chat/").json()["mensajes"]
        self.assertEqual(historial[0]["texto"], "wena, teni botines en 38?")

    def test_mensaje_vacio(self):
        self.assertEqual(self.post("   ").status_code, 400)


class ImportadorTests(TestCase):
    CSV = (
        "nombre;categoria;precio;talla;stock;impermeable\n"
        "Botines de cuero café;Botines;$56.000;38;7;si\n"
        "Pantufla polar;Pantuflas;15990;37;4;no\n"
        "Pantufla polar;Pantuflas;15990;38.0;2;no\n"
        ";Botines;1000;38;1;no\n"
        "Bota rara;Botas;abc;38;1;no\n"
        "Bota rara;Botas;1000;50;1;no\n"
        "Bota rara;Botas;1000;38;-3;no\n"
    ).encode("utf-8")

    def setUp(self):
        cargar_demo()

    def test_importa_valida_e_informa_errores(self):
        res = importador.importar(io.BytesIO(self.CSV), "inventario.csv")
        self.assertEqual(res.cargadas, 3)
        self.assertEqual(res.productos_nuevos, 1)
        self.assertEqual([fila for fila, _ in res.errores], [5, 6, 7, 8])
        self.assertEqual(stock("Botines de cuero café", "38").cantidad, 7)
        self.assertEqual(Producto.objects.get(nombre="Botines de cuero café").precio, 56000)
        self.assertEqual(stock("Pantufla polar", "38").cantidad, 2)

    def test_excel_de_ejemplo_del_repositorio(self):
        with open("docs/inventario_ejemplo.xlsx", "rb") as f:
            res = importador.importar(f, "inventario_ejemplo.xlsx")
        self.assertGreater(res.cargadas, 0)
        self.assertEqual(res.errores, [])

    def test_vista_admin_de_importacion(self):
        User.objects.create_superuser("duena", "d@example.com", "clave-segura-123")
        self.client.login(username="duena", password="clave-segura-123")
        archivo = SimpleUploadedFile("inv.csv", self.CSV, content_type="text/csv")
        r = self.client.post("/admin/agente/producto/importar/", {"archivo": archivo})
        self.assertContains(r, "Se cargaron 3 de 7 filas")


class IndicadoresTests(TestCase):
    def setUp(self):
        cargar_demo()
        User.objects.create_superuser("duena", "d@example.com", "clave-segura-123")
        self.client.login(username="duena", password="clave-segura-123")
        conv = nueva_conversacion()
        Mensaje.objects.create(conversacion=conv, emisor="clienta", texto="hola", intencion="saludo", latencia_ms=10)
        Mensaje.objects.create(conversacion=conv, emisor="clienta", texto="xx", intencion="desconocida", latencia_ms=30)
        Handoff.objects.create(conversacion=conv, motivo="cambio")

    def test_vista_indicadores(self):
        r = self.client.get("/admin/agente/indicadortesteo/")
        self.assertContains(r, "50,0%")  # formato chileno
        self.assertContains(r, "20,0 ms")
        self.assertContains(r, "30,0 ms")
        self.assertContains(r, "Cambio de producto")

    def test_filtro_por_fecha_y_csv(self):
        manana = (timezone.localdate() + datetime.timedelta(days=1)).isoformat()
        r = self.client.get(f"/admin/agente/indicadortesteo/?desde={manana}&hasta={manana}")
        self.assertContains(r, "0,0%")
        r = self.client.get("/admin/agente/indicadortesteo/?formato=csv")
        self.assertEqual(r["Content-Type"], "text/csv; charset=utf-8")
        contenido = r.content.decode("utf-8-sig")
        self.assertIn("% intenciones reconocidas;50,0", contenido)
        self.assertIn("Handoffs por motivo;Cambio de producto;1", contenido)


class BorrarDatosTests(TestCase):
    def test_borra_conversaciones_y_telefonos_antiguos(self):
        cargar_demo()
        hace_40 = timezone.now() - datetime.timedelta(days=40)
        vieja = Conversacion.objects.create(session_key="vieja", ultima_actividad=hace_40)
        Mensaje.objects.create(conversacion=vieja, emisor="clienta", texto="hola", fecha=hace_40)
        nueva = nueva_conversacion()
        Mensaje.objects.create(conversacion=nueva, emisor="clienta", texto="hola")
        prod = Producto.objects.first()
        aviso_viejo = AvisoStock.objects.create(producto=prod, talla="38", telefono="56912345678", creado=hace_40)
        aviso_nuevo = AvisoStock.objects.create(producto=prod, talla="38", telefono="56987654321")

        call_command("borrar_datos_vencidos", "--dry-run", stdout=io.StringIO())
        self.assertTrue(Conversacion.objects.filter(pk=vieja.pk).exists())  # dry-run no borra

        call_command("borrar_datos_vencidos", stdout=io.StringIO())
        self.assertFalse(Conversacion.objects.filter(pk=vieja.pk).exists())
        self.assertEqual(Mensaje.objects.count(), 1)
        aviso_viejo.refresh_from_db()
        aviso_nuevo.refresh_from_db()
        self.assertEqual(aviso_viejo.telefono, "")
        self.assertEqual(aviso_nuevo.telefono, "56987654321")
