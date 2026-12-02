# Huellitas · Asistente virtual para PYMEs de vestuario y calzado (Temuco)

Proyecto de Innovación y Emprendimiento III (Ingeniería en Informática, INACAP).
Prototipo de **landing page + asistente virtual** para la tienda piloto **Huellitas**: responde de noche
("Vitrineo Nocturno"), muestra stock y tallas reales, reserva la talla y, cuando no puede resolver,
deriva a una persona por WhatsApp **sin usar ninguna API** (enlace *click to chat* `wa.me`).

Stack: Django 6.1 · PostgreSQL 17 · HTML/CSS/JS propios (sin frameworks ni CDNs) · `rapidfuzz` · `pandas` + `openpyxl` · Docker.

---

## 1. Cómo levantarlo

Requisitos: Docker Desktop. Hay que tener un archivo `.env` en la raíz con las variables
`POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST=db`, `POSTGRES_PORT=5432`,
`DJANGO_SECRET_KEY`, `DJANGO_DEBUG=1` y `DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1`.

```bash
docker compose up -d --build                         # construye y levanta db + web (aplica migraciones solo)
docker compose exec web python manage.py cargar_demo # 12 productos, 2 encargadas, sinónimos, configuración
docker compose exec web python manage.py createsuperuser   # usuario para el panel de la dueña
```

- Tienda: <http://localhost:8000/>
- Panel de la dueña: <http://localhost:8000/admin/>
- Política de privacidad: <http://localhost:8000/privacidad/>

`cargar_demo` se puede ejecutar varias veces: actualiza los datos sin duplicarlos.
**Los teléfonos de las encargadas demo (`56900000001`, `56900000002`) son ficticios.** Cámbialos en
*Admin → Encargados/as* por números reales con formato `569XXXXXXXX`.

## 2. Comandos útiles

| Comando | Para qué |
|---|---|
| `docker compose exec web python manage.py test agente` | Corre los 48 tests |
| `docker compose exec web python manage.py cargar_demo` | Carga o actualiza los datos de demostración |
| `docker compose exec web python manage.py liberar_reservas` | Vence las reservas fuera de plazo y devuelve su stock |
| `docker compose exec web python manage.py borrar_datos_vencidos [--dry-run]` | Aplica la política de privacidad (ver §5) |
| `docker compose logs -f web` | Ver los logs del servidor |

> `liberar_reservas` es opcional: el sistema también libera las reservas vencidas **cada vez que alguien
> consulta stock** (en el chat, en la portada y en el admin de Reservas), así que el prototipo funciona sin cron.
> En producción se puede programar cada 15 minutos, igual que `borrar_datos_vencidos` una vez al día.

## 3. Importar el inventario desde Excel

1. Entra a *Admin → Productos* y presiona **"Importar inventario (Excel/CSV)"**.
2. Sube un `.xlsx` o `.csv` (separado por `,` o `;`) con **una fila por producto y talla**:

| nombre | categoria | precio | talla | stock | impermeable | descripcion |
|---|---|---|---|---|---|---|
| Botines de cuero café | Botines | 55000 | 38 | 3 | si | (opcional) |

3. El sistema valida cada fila y te informa cuántas filas cargó y en qué fila hubo un error (por ejemplo, precio vacío o talla inválida).
   Si el producto ya existe (mismo nombre) se actualizan su precio y el stock de esa talla. Si la categoría no existe, se crea.

El precio acepta `55000`, `55.000` o `$55.000`. Las tallas válidas son 34–44 y XS, S, M, L, XL, XXL.
Hay archivos de ejemplo listos en `docs/inventario_ejemplo.xlsx` y `docs/inventario_ejemplo.csv`.

## 4. Panel de la dueña (admin en español)

- **Productos**: con su stock por talla (editable en la misma ficha), su precio en formato chileno y el importador de Excel.
- **Reservas**: filtro por vigencia (activas, vencidas, retiradas o canceladas) y dos acciones: *marcar como retirada* y *cancelar y devolver stock*.
- **Handoffs**: los casos derivados a una persona, con su motivo, encargada, producto, código de reserva y si llegaron fuera de horario. Acción *marcar como atendido*.
- **Encargados/as**: nombre, WhatsApp, rol, activo y prioridad (1 = recibe primero).
- **Sinónimos**: palabras de las clientas → categoría o producto (ej. *galocha → Botas de lluvia*). Funcionan al instante, sin tocar código.
- **Conversaciones**: solo lectura, con la intención detectada, la confianza y la latencia de cada mensaje.
- **Avisos de stock**: clientas que pidieron aviso por una talla agotada.
- **Configuración**: horario y días de atención, horas de reserva, umbral de coincidencia difusa, margen de ambigüedad y días para borrar datos.
- **Indicadores del testeo**: % de intenciones reconocidas, latencia promedio y máxima, reservas creadas, vencidas y retiradas, y handoffs por motivo. Se pueden filtrar por fechas y **exportar a CSV** (abre directo en Excel).

## 5. Privacidad (Ley N° 21.719)

El chat pide los datos mínimos: los mensajes, el código de reserva y el teléfono solo si la clienta decide dejarlo.
El aviso de consentimiento aparece en el primer mensaje del chat, en 2 líneas, con un enlace a `/privacidad`.

`python manage.py borrar_datos_vencidos` borra lo que tenga más días que los configurados en
*Configuración → días para borrar datos* (30 por defecto):

- **Conversaciones** sin actividad desde la fecha límite, junto con **todos sus mensajes**.
- **Mensajes** antiguos que hayan quedado en conversaciones que siguen activas.
- **Teléfonos** de *Avisos de stock*: se dejan en blanco y solo queda el interés anónimo por la talla.
- **Texto de la clienta** en los *Handoffs*: se conservan el número de caso, el motivo y la fecha para los indicadores.

Con `--dry-run` muestra cuánto borraría sin borrar nada. Se recomienda programarlo una vez al día (cron o Programador de tareas):
```bash
docker compose exec -T web python manage.py borrar_datos_vencidos
```

## 6. Cómo funciona el asistente

**Motor de intenciones (`agente/nlp.py`).**
1. Normaliza el texto: minúsculas, sin tildes ni signos, y reduce letras repetidas ("holaaa").
2. Traduce chilenismos y abreviaturas ("teni/tení" → tienes, "q/k" → que, "wena" → hola, "dale/ya/oka" → sí, "xfa/porfa" → por favor) e ignora muletillas ("po", "oye", "cachai").
3. Detecta una de 9 intenciones: saludo, consulta_stock, precio, reservar, afirmar, negar, handoff, despedida o desconocida. Siempre compara **palabras completas**, así que "neceSIto" ya no cuenta como "sí", que era el bug del prototipo anterior.
4. Busca el producto o la categoría usando su nombre y los **sinónimos de la BD**, con `rapidfuzz` para los errores de tipeo ("botaz", "zapatiyas"). El umbral se configura en el admin.
5. Si dos candidatos quedan casi empatados (margen configurable), **pregunta** ("¿Buscas Botas de lluvia o Botas de cuero?") en vez de adivinar.
6. Detecta las tallas 34–44 y S/M/L/XL. No confunde "35 lucas" con una talla.

**Contexto (`agente/bot.py`).** El bot recuerda el último producto, la talla, la reserva y lo que está esperando como respuesta. Por eso entiende un "en 38" o un "¿y el precio?" que viene después.
Cada mensaje guarda la intención detectada, la confianza y la latencia en milisegundos.

**Reserva Express (`agente/reservas.py`).** Descuenta el stock con un único `UPDATE … SET cantidad = cantidad - 1 WHERE cantidad > 0`.
Si dos clientas piden la última unidad al mismo tiempo, solo una la obtiene. Lo comprueba un test con 6 hilos en paralelo, y además la BD tiene un `CHECK cantidad >= 0`.
El código de reserva tiene la forma `RES-4821`. El plazo (4 h por defecto) cuenta **solo las horas en que la tienda está abierta**:
si se reserva a las 23:00, el bot responde "te la guardamos mañana hasta las 14:00".

**Handoff (`agente/handoff.py`).** Se activa de tres formas:
- por palabras como cambio, devolución, reclamo, problema o "hablar con alguien";
- por 2 mensajes seguidos que el bot no entiende;
- por el botón "Hablar con la tienda".

El bot elige a la encargada activa de mayor prioridad y muestra el botón
"Hablar con [Nombre] por WhatsApp", que abre `https://wa.me/<número>?text=<mensaje URL-encoded>`.
El mensaje ya viene escrito con el número de caso, el motivo, el producto y la talla, y el código de reserva si lo hay.
Fuera de horario, el bot igual entrega el botón, pero avisa cuándo responderán ("te responderán mañana desde las 10:00").
Cada caso queda registrado en el admin.

## 7. Cómo cada función materializa la propuesta de valor

**Inmediato.** El asistente atiende 24/7 desde la misma página. Responde en milisegundos porque el NLP corre localmente,
y la latencia de cada respuesta queda medida en *Indicadores del testeo*. Entiende el lenguaje coloquial chileno
(chilenismos, muletillas, errores de tipeo y sinónimos que la dueña agrega sin programar), así que la clienta que vitrinea
de noche recibe respuesta en el momento en vez de perder la venta.

**Transparente.** El catálogo y el chat leen el stock **real** de la BD: precio en formato chileno, tallas disponibles,
unidades que quedan y badge de impermeable. La clienta puede **reservar su talla** con un código y una hora de término exacta,
y la reserva vencida devuelve el stock sola, así que nadie va a la tienda a buscar una talla que ya no existe.

**Empático.** Cuando el bot no puede resolver (cambios, devoluciones, reclamos, dudas complejas o cuando no entiende dos veces),
no insiste: deriva a una persona por WhatsApp con el caso ya escrito, para que la clienta no tenga que repetir su historia.
Fuera de horario dice con honestidad cuándo le responderán. Pregunta en vez de adivinar cuando hay dos productos parecidos,
y el aviso de privacidad es breve y claro.

**Sostenible.** Todo es código abierto y gratuito (Django, PostgreSQL, rapidfuzz, pandas): **sin licencias ni APIs pagadas**,
ni siquiera la de WhatsApp. El frontend es HTML, CSS y JS propios, liviano y sin CDNs. Corre con un solo `docker compose up`
en cualquier equipo, y la dueña lo administra sola desde el panel, incluida la carga de su Excel de inventario.

## 8. Estructura

```
config/                 settings y URLs del proyecto
agente/
  models.py             Categoria, Producto, StockTalla, Sinonimo, Reserva, AvisoStock,
                        Encargado, Handoff, Conversacion, Mensaje, Configuracion
  nlp.py                motor de intenciones (normalización, chilenismos, fuzzy, ambigüedad)
  bot.py                diálogo y contexto
  reservas.py           reserva atómica, liberación, avisos
  horario.py            horario de la tienda y horas hábiles
  handoff.py            derivación por WhatsApp wa.me (sin API)
  importador.py         carga de inventario Excel/CSV
  indicadores.py        indicadores del testeo + CSV
  admin.py, forms.py    panel de la dueña
  views.py, urls.py     landing, /privacidad, /api/chat/
  management/commands/  cargar_demo, liberar_reservas, borrar_datos_vencidos
  templates/, static/   landing, widget de chat, CSS y JS
  tests/                48 tests
docs/                   inventario_ejemplo.xlsx / .csv
```

## 9. Pendiente para producción

El prototipo usa `runserver` con `DEBUG=1`, que sirve los estáticos automáticamente. Para publicarlo se necesita:
`DEBUG=0`, un servidor WSGI (gunicorn), `collectstatic` (ya está configurado `STATIC_ROOT`) más un servidor de estáticos
(whitenoise o nginx), HTTPS, y programar `liberar_reservas` y `borrar_datos_vencidos` con cron.
