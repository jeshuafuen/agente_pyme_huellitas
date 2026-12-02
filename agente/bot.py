"""
Orquestador del diálogo: recibe el mensaje de la clienta, usa el motor NLP,
mantiene el contexto de la conversación y arma la respuesta (textos + botones + WhatsApp).

Contexto guardado en Conversacion.contexto (JSON):
    producto_id / categoria_id / talla  → último producto, categoría y talla mencionados
    reserva_codigo                      → última reserva creada
    fallos                              → mensajes seguidos no entendidos (2 → Handoff)
    pendiente                           → qué espera el bot: desambiguar, reservar, aviso, telefono_aviso
"""
import time

from django.db.models import Prefetch
from django.utils import timezone

from . import handoff as handoff_mod
from . import horario, nlp, reservas
from .models import Categoria, Configuracion, Mensaje, Producto, Reserva, StockTalla

BOTONES_BASE = [
    {"texto": "Ver stock", "valor": "Ver stock"},
    {"texto": "Reservar", "valor": "Quiero reservar"},
    {"texto": "Hablar con la tienda", "valor": "Hablar con la tienda"},
]
MAX_FALLOS = 2


def precio_clp(valor: int) -> str:
    """55000 → '$55.000'."""
    return f"${valor:,}".replace(",", ".")


def _lista(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " y " + items[-1]


class Respuesta:
    def __init__(self):
        self.textos: list[str] = []
        self.botones: list[dict] = []
        self.whatsapp: dict | None = None

    def decir(self, texto: str):
        if texto:
            self.textos.append(texto)

    def boton(self, texto: str, valor: str | None = None):
        self.botones.append({"texto": texto, "valor": valor or texto})


class Bot:
    def __init__(self, conversacion, ahora=None):
        self.conv = conversacion
        self.ahora = ahora or timezone.now()
        self.cfg = Configuracion.obtener()
        self.ctx = dict(conversacion.contexto or {})
        self.r = Respuesta()

    # ------------------------------------------------------------------ utilidades
    def producto(self) -> Producto | None:
        pid = self.ctx.get("producto_id")
        if not pid:
            return None
        return (Producto.objects.filter(pk=pid, activo=True)
                .prefetch_related("stock").select_related("categoria").first())

    def categoria(self) -> Categoria | None:
        cid = self.ctx.get("categoria_id")
        return Categoria.objects.filter(pk=cid).first() if cid else None

    def pendiente(self, tipo=None, **datos):
        self.ctx["pendiente"] = {"tipo": tipo, **datos} if tipo else None

    def botones_categorias(self):
        for c in Categoria.objects.filter(productos__activo=True).distinct():
            self.r.boton(f"{c.emoji} {c.nombre}", c.nombre)

    @staticmethod
    def texto_tallas(stock: list[StockTalla]) -> str:
        return _lista([f"{s.talla} (quedan {s.cantidad})" if s.cantidad <= 2 else s.talla for s in stock])

    # ------------------------------------------------------------------ turno principal
    def responder(self, texto: str) -> dict:
        inicio = time.perf_counter()
        # Verificar reservas vencidas en cada consulta: funciona sin cron en el prototipo.
        reservas.liberar_vencidas(self.ahora)

        a = nlp.analizar(texto, self.cfg.umbral_fuzzy, self.cfg.margen_ambiguedad)
        self._procesar(texto, a)

        latencia_ms = round((time.perf_counter() - inicio) * 1000, 2)
        self._guardar(texto, a, latencia_ms)
        botones = self.r.botones + [b for b in BOTONES_BASE
                                    if b["valor"] not in {x["valor"] for x in self.r.botones}]
        return {
            "respuestas": [{"texto": t, "hora": horario.hora(self.ahora)} for t in self.r.textos],
            "botones": botones,
            "whatsapp": self.r.whatsapp,
            "intencion": a.intencion,
            "latencia_ms": latencia_ms,
        }

    def _guardar(self, texto, a, latencia_ms):
        Mensaje.objects.create(conversacion=self.conv, emisor=Mensaje.CLIENTA, texto=texto[:1000],
                               intencion=a.intencion, confianza=a.confianza,
                               latencia_ms=latencia_ms, fecha=self.ahora)
        for t in self.r.textos:
            Mensaje.objects.create(conversacion=self.conv, emisor=Mensaje.BOT, texto=t, fecha=self.ahora)
        self.conv.contexto = self.ctx
        self.conv.ultima_actividad = self.ahora
        self.conv.consentimiento = True  # siguió chateando tras el aviso de privacidad
        self.conv.save(update_fields=["contexto", "ultima_actividad", "consentimiento"])

    def _procesar(self, texto: str, a: nlp.Analisis):
        pend = self.ctx.get("pendiente") or {}

        # 1) Pidió una persona (cambio, devolución, reclamo, botón "Hablar con la tienda")
        if a.intencion == "handoff":
            return self.handoff(handoff_mod.detectar_motivo(a.tokens), texto)

        # 2) Responde a "¿Buscas A o B?"
        if pend.get("tipo") == "desambiguar":
            elegida = nlp.elegir_opcion(texto, pend["opciones"], self.cfg.umbral_fuzzy)
            if elegida:
                a.entidad = nlp.Entidad(elegida["tipo"], elegida["id"], elegida["nombre"],
                                        categoria_id=elegida.get("categoria_id"))
                a.ambiguas = []
                if a.intencion in ("desconocida", "afirmar", "saludo"):
                    a.intencion = pend.get("intencion") or "consulta_stock"
            self.pendiente(None)

        # 3) Esperábamos el teléfono para avisar cuando llegue la talla
        if pend.get("tipo") == "telefono_aviso":
            telefono = nlp.extraer_telefono(texto)
            if telefono or a.intencion in ("negar", "desconocida"):
                # Dar el teléfono (o rechazar darlo) es una respuesta entendida, no "desconocida".
                a.intencion = "afirmar" if telefono else "negar"
                return self.registrar_aviso(pend, telefono or "")
            self.pendiente(None)

        # 4) No se entendió nada
        if a.intencion == "desconocida" and not (a.entidad or a.ambiguas or a.talla):
            self.ctx["fallos"] = self.ctx.get("fallos", 0) + 1
            if self.ctx["fallos"] >= MAX_FALLOS:
                return self.handoff("no_entendido", texto)
            self.r.decir("Perdona, no te entendí bien 🙈 ¿Me lo dices de otra forma? "
                         "Puedo mostrarte stock, precios o reservar tu talla.")
            return
        self.ctx["fallos"] = 0

        # 5) Dos productos muy parecidos → preguntar, no adivinar
        if a.ambiguas:
            opciones = [{**e.como_dict(), "categoria_id": e.categoria_id} for e in a.ambiguas]
            nombres = [e.nombre for e in a.ambiguas]
            pregunta = " o ".join([", ".join(nombres[:-1]), nombres[-1]]) if len(nombres) > 2 else " o ".join(nombres)
            self.r.decir(f"¿Buscas {pregunta}? 🤔")
            for n in nombres:
                self.r.boton(n)
            self.pendiente("desambiguar", opciones=opciones,
                           intencion=a.intencion if a.intencion != "desconocida" else "consulta_stock")
            if a.talla:
                self.ctx["talla"] = a.talla
            return

        # 6) Actualizar contexto con lo nuevo que dijo. Lo pendiente se descarta salvo que se vuelva a pedir.
        self._actualizar_contexto(a)
        self.pendiente(None)

        # 7) Responder según la intención
        intencion = a.intencion
        esperando = pend.get("esperando") if pend.get("tipo") == "reservar" else None
        continua_reserva = esperando and (
            intencion == "afirmar"
            or (esperando == "talla" and a.talla and not a.entidad)
            or (esperando == "producto" and a.entidad and a.entidad.tipo == "producto")
        )
        if intencion == "reservar" or continua_reserva:
            return self.reservar()
        if intencion == "afirmar":
            if pend.get("tipo") == "aviso":
                self.pendiente("telefono_aviso", producto_id=pend.get("producto_id"), talla=pend.get("talla"))
                return self.r.decir("¡Genial! Déjame tu celular (ej: 9 1234 5678) y te avisamos apenas llegue 📲. "
                                    "Si prefieres no dejarlo, escribe «no».")
            self.r.decir("¡Perfecto! ¿En qué te ayudo? Puedo mostrarte stock, precios o reservar tu talla 😊")
            return
        if intencion == "negar":
            self.pendiente(None)
            return self.r.decir("Dale, no hay problema 😊 ¿Te ayudo con algo más?")
        if intencion == "saludo":
            self.r.decir(f"¡Hola! 👋 Bienvenida a {self.cfg.nombre_tienda}. ¿Qué estás buscando para este invierno?")
            return self.botones_categorias()
        if intencion == "despedida":
            self.pendiente(None)
            codigo = self.ctx.get("reserva_codigo")
            extra = f" Recuerda tu código {codigo} al llegar a la tienda." if codigo else ""
            return self.r.decir(f"¡Gracias por escribirnos! 💛{extra} Aquí estaré 24/7 si necesitas algo.")
        # precio / consulta_stock
        return self.consultar(intencion)

    def _actualizar_contexto(self, a: nlp.Analisis):
        e = a.entidad
        if e and e.tipo == "producto":
            if self.ctx.get("producto_id") != e.id:
                self.ctx["producto_id"] = e.id
                prod = self.producto()
                self.ctx["categoria_id"] = prod.categoria_id if prod else None
                # La talla anterior solo se conserva si ese producto la trabaja.
                if prod and self.ctx.get("talla") not in {s.talla for s in prod.stock.all()}:
                    self.ctx["talla"] = None
        elif e and e.tipo == "categoria":
            self.ctx["categoria_id"] = e.id
            self.ctx["producto_id"] = None
        if a.talla:
            self.ctx["talla"] = a.talla

    # ------------------------------------------------------------------ acciones
    def consultar(self, intencion: str):
        prod = self.producto()
        talla = self.ctx.get("talla")
        if prod:
            return self._consultar_producto(prod, talla, intencion)
        cat = self.categoria()
        if cat:
            return self._consultar_categoria(cat, talla)
        self.r.decir("¿Qué estás buscando? Tenemos " +
                     _lista([c.nombre.lower() for c in Categoria.objects.filter(productos__activo=True).distinct()]) +
                     ". También puedes escribirme algo como «¿tienen botines en 38?» 👢")
        self.botones_categorias()

    def _consultar_producto(self, prod: Producto, talla: str | None, intencion: str):
        stock = prod.stock_ordenado()
        disponibles = [s for s in stock if s.cantidad > 0]
        impermeable = " (impermeable 💧)" if prod.impermeable else ""
        precio = precio_clp(prod.precio)

        if not disponibles:
            self.r.decir(f"Uy, {prod.nombre} está agotado por ahora 😔. ¿Quieres que te avisemos cuando llegue?")
            self.pendiente("aviso", producto_id=prod.id, talla=talla or "")
            return self._botones_si_no("Sí, avísame", "No, gracias")

        if intencion == "precio":
            self.r.decir(f"{prod.nombre} cuesta {precio}{impermeable}. "
                         f"Tallas disponibles: {self.texto_tallas(disponibles)}.")
            if talla and talla in {s.talla for s in disponibles}:
                self.r.decir(f"Y sí tenemos tu talla {talla} ✅ ¿Te la reservo?")
                self.pendiente("reservar", esperando="confirmacion")
                return self._botones_si_no("Sí, resérvala", "No, gracias")
            return self._botones_tallas(disponibles)

        if talla:
            st = next((s for s in stock if s.talla == talla), None)
            if st and st.cantidad > 0:
                quedan = f" (quedan {st.cantidad})" if st.cantidad <= 3 else ""
                self.r.decir(f"¡Sí! Tenemos {prod.nombre} en talla {talla}{quedan} a {precio}{impermeable}. "
                             f"¿Te la reservo por {self.cfg.horas_reserva} horas? Así no te la quitan 😉")
                self.pendiente("reservar", esperando="confirmacion")
                return self._botones_si_no("Sí, resérvala", "No, gracias")
            if st:
                self.r.decir(f"Uy, la talla {talla} de {prod.nombre} está agotada 😔. "
                             f"Tenemos {self.texto_tallas(disponibles)}. "
                             f"¿Quieres que te avisemos cuando llegue la {talla}?")
                self.pendiente("aviso", producto_id=prod.id, talla=talla)
                return self._botones_si_no("Sí, avísame", "No, gracias")
            self.r.decir(f"{prod.nombre} no viene en talla {talla} 🙈. "
                         f"Lo tenemos en {self.texto_tallas(disponibles)} a {precio}.")
            self.ctx["talla"] = None
            return self._botones_tallas(disponibles)

        self.r.decir(f"Tenemos {prod.nombre} a {precio}{impermeable}. "
                     f"Tallas disponibles: {self.texto_tallas(disponibles)}. ¿Qué talla buscas?")
        self._botones_tallas(disponibles)

    def _consultar_categoria(self, cat: Categoria, talla: str | None):
        productos = list(Producto.objects.filter(categoria=cat, activo=True).prefetch_related(
            Prefetch("stock", queryset=StockTalla.objects.order_by("orden"))))
        if not productos:
            return self.r.decir(f"Por ahora no tenemos {cat.nombre.lower()} 😔. ¿Te muestro otra cosa?")
        lineas = []
        for p in productos[:5]:
            disp = p.tallas_disponibles()
            if talla:
                estado = f"talla {talla} ✅" if talla in disp else f"sin talla {talla}"
            else:
                estado = f"tallas {_lista(disp)}" if disp else "agotado"
            lineas.append(f"• {p.nombre} – {precio_clp(p.precio)} – {estado}")
        intro = f"Esto tenemos en {cat.nombre.lower()}" + (f" (talla {talla})" if talla else "") + ":"
        self.r.decir(intro + "\n" + "\n".join(lineas) + "\n¿Cuál te interesa?")
        for p in productos[:5]:
            self.r.boton(p.nombre)

    def reservar(self):
        prod = self.producto()
        if not prod:
            cat = self.categoria()
            self.pendiente("reservar", esperando="producto")
            if cat:
                self.r.decir(f"¡Te ayudo a reservar! ¿Cuál modelo de {cat.nombre.lower()} quieres?")
                for p in Producto.objects.filter(categoria=cat, activo=True)[:5]:
                    self.r.boton(p.nombre)
            else:
                self.r.decir("¡Te ayudo a reservar! ¿Qué producto quieres? Elige una categoría o escríbeme el modelo 😊")
                self.botones_categorias()
            return

        stock = prod.stock_ordenado()
        disponibles = [s for s in stock if s.cantidad > 0]
        talla = self.ctx.get("talla")
        st = next((s for s in stock if s.talla == talla), None) if talla else None
        if not st:
            if not disponibles:
                return self._consultar_producto(prod, None, "consulta_stock")
            self.pendiente("reservar", esperando="talla")
            self.r.decir(f"¿En qué talla quieres {prod.nombre}? Tenemos {self.texto_tallas(disponibles)}.")
            return self._botones_tallas(disponibles)

        reserva = reservas.crear_reserva(st, self.conv, self.ahora)
        if not reserva:  # se agotó (o ya estaba en 0)
            return self._consultar_producto(prod, talla, "consulta_stock")

        self.pendiente(None)
        self.ctx["reserva_codigo"] = reserva.codigo
        abierta = horario.esta_abierta(self.ahora, self.cfg)
        nota = "" if abierta else " (la tienda está cerrada ahora, así que el plazo corre desde la apertura)"
        self.r.decir(
            f"¡Listo! 🎉 Reservé {prod.nombre} talla {st.talla} a {precio_clp(prod.precio)}.\n"
            f"Tu código es {reserva.codigo}. Te la guardamos {horario.cuando(reserva.vence, self.ahora)} "
            f"hasta las {horario.hora(reserva.vence)}{nota}.\n"
            f"Muéstralo en caja en {self.cfg.direccion}."
        )

    def registrar_aviso(self, pend: dict, telefono: str):
        prod = Producto.objects.filter(pk=pend.get("producto_id")).first()
        self.pendiente(None)
        if not prod:
            return self.r.decir("Ups, no encontré el producto. ¿Me cuentas de nuevo qué buscabas?")
        reservas.registrar_aviso(prod, pend.get("talla") or "", telefono, self.conv)
        talla = f" talla {pend['talla']}" if pend.get("talla") else ""
        if telefono:
            self.r.decir(f"¡Anotado! 📝 Te escribiremos al +{telefono} cuando llegue {prod.nombre}{talla}. "
                         f"Solo lo usaremos para eso.")
        else:
            self.r.decir(f"¡Anotado! 📝 Registramos tu interés en {prod.nombre}{talla}. "
                         f"Revisa nuestro stock aquí cuando quieras 💛")

    def handoff(self, motivo: str, texto: str):
        prod = self.producto()
        codigo = self.ctx.get("reserva_codigo")
        reserva = Reserva.objects.filter(codigo=codigo).first() if codigo else None
        datos = handoff_mod.crear_handoff(
            self.conv, motivo, producto=prod, talla=self.ctx.get("talla") or "",
            reserva=reserva, mensaje_clienta=texto, ahora=self.ahora,
        )
        self.ctx["fallos"] = 0
        self.pendiente(None)
        if motivo == "no_entendido":
            self.r.decir("Creo que no te estoy entendiendo bien 🙏 Mejor te paso con una persona de la tienda.")
        self.r.decir(datos["texto"])
        self.r.decir(datos.get("aviso", ""))
        self.r.whatsapp = datos["whatsapp"]

    # ------------------------------------------------------------------ botones
    def _botones_si_no(self, si: str, no: str):
        self.r.boton(si, "Sí")
        self.r.boton(no, "No")

    def _botones_tallas(self, disponibles: list[StockTalla]):
        for s in disponibles[:8]:
            self.r.boton(f"Talla {s.talla}", f"talla {s.talla}")


def responder(conversacion, texto: str, ahora=None) -> dict:
    return Bot(conversacion, ahora).responder(texto)
