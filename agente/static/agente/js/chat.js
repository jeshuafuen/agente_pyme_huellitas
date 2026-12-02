/* ==========================================================================
   Widget de chat de Huellitas (JavaScript vanilla, sin dependencias)
   - Habla con la API JSON de Django: GET/POST /api/chat/
   - CSRF: envía la cookie "csrftoken" en el header X-CSRFToken
   - Todo el texto se inserta con textContent (nunca innerHTML) para evitar XSS
   ========================================================================== */
(function () {
  "use strict";

  const raiz = document.getElementById("chat");
  if (!raiz) return;

  const API = raiz.dataset.api;
  const URL_PRIVACIDAD = raiz.dataset.privacidad;
  const burbuja = raiz.querySelector(".chat__burbuja");
  const panel = raiz.querySelector(".chat__panel");
  const cerrar = raiz.querySelector(".chat__cerrar");
  const lista = raiz.querySelector(".chat__mensajes");
  const rapidas = raiz.querySelector(".chat__rapidas");
  const form = raiz.querySelector(".chat__form");
  const input = form.querySelector("input");
  const enviarBtn = form.querySelector("button");

  const BOTONES_INICIALES = [
    { texto: "Ver stock", valor: "Ver stock" },
    { texto: "Reservar", valor: "Quiero reservar" },
    { texto: "Hablar con la tienda", valor: "Hablar con la tienda" },
  ];
  const ICONO_WA =
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2a10 10 0 0 0-8.6 15.1L2 22l5-1.3A10 10 0 1 0 12 2zm5.3 14.2c-.2.6-1.3 1.2-1.8 1.2-.5.1-1 .2-3.3-.7-2.8-1.1-4.6-4-4.7-4.2-.1-.2-1.1-1.5-1.1-2.9s.7-2 1-2.3c.2-.3.5-.3.7-.3h.5c.2 0 .4 0 .6.5l.9 2.1c.1.2.1.4 0 .5l-.4.6-.4.4c-.1.1-.3.3-.1.6.2.3.8 1.3 1.7 2.1 1.2 1 2.1 1.3 2.4 1.5.3.1.5.1.6-.1l.9-1c.2-.3.4-.2.6-.1l2 .9c.3.2.5.2.6.4 0 .1 0 .7-.3 1.3z"/></svg>';

  let iniciado = false;
  let ocupado = false;

  // ---------------------------------------------------------------- utilidades
  function leerCookie(nombre) {
    const par = document.cookie.split("; ").find((c) => c.startsWith(nombre + "="));
    return par ? decodeURIComponent(par.split("=")[1]) : "";
  }

  function horaActual() {
    return new Date().toLocaleTimeString("es-CL", { hour: "2-digit", minute: "2-digit", hour12: false });
  }

  function bajar() {
    lista.scrollTop = lista.scrollHeight;
  }

  function agregarMensaje(emisor, texto, hora, extraClase) {
    const div = document.createElement("div");
    div.className = "msg msg--" + emisor + (extraClase ? " " + extraClase : "");
    const p = document.createElement("span");
    p.textContent = texto;
    const h = document.createElement("time");
    h.className = "msg__hora";
    h.textContent = hora || horaActual();
    div.append(p, h);
    lista.appendChild(div);
    bajar();
    return div;
  }

  /** Mensaje de bienvenida: consentimiento en máximo 2 líneas + enlace a /privacidad. */
  function bienvenida() {
    const div = agregarMensaje("bot", "¡Hola! 👋 Respondo al instante, 24/7. Pregúntame por stock, tallas o reservas.\n", null, "msg--aviso");
    const span = div.querySelector("span");
    span.append("Al escribir aceptas que usemos tus mensajes solo para atenderte. ");
    const a = document.createElement("a");
    a.href = URL_PRIVACIDAD;
    a.target = "_blank";
    a.textContent = "Privacidad";
    span.append(a);
  }

  function mostrarBotones(botones) {
    rapidas.replaceChildren();
    (botones || []).forEach((b) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = b.texto;
      btn.addEventListener("click", () => enviar(b.valor || b.texto));
      rapidas.appendChild(btn);
    });
  }

  function mostrarWhatsapp(wa) {
    // Solo se aceptan enlaces https://wa.me/ (el número y el texto vienen del servidor).
    if (!wa || !/^https:\/\/wa\.me\/\d+\?text=/.test(wa.url)) return;
    const a = document.createElement("a");
    a.className = "wa";
    a.href = wa.url;
    a.target = "_blank";
    a.rel = "noopener";
    a.innerHTML = ICONO_WA; // ícono fijo, no proviene del usuario
    a.append(document.createTextNode(wa.etiqueta));
    lista.appendChild(a);
    bajar();
  }

  function mostrarEscribiendo() {
    const div = document.createElement("div");
    div.className = "msg msg--bot msg--escribiendo";
    div.setAttribute("aria-label", "El asistente está escribiendo");
    div.innerHTML = 'escribiendo<span class="puntos"><span>.</span><span>.</span><span>.</span></span>';
    lista.appendChild(div);
    bajar();
    return div;
  }

  const esperar = (ms) => new Promise((r) => setTimeout(r, ms));

  // ---------------------------------------------------------------- API
  async function enviar(texto) {
    texto = (texto || "").trim();
    if (!texto || ocupado) return;
    ocupado = true;
    enviarBtn.disabled = true;
    input.value = "";
    agregarMensaje("clienta", texto);
    mostrarBotones([]);
    const escribiendo = mostrarEscribiendo();
    const inicio = performance.now();

    try {
      const resp = await fetch(API, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRFToken": leerCookie("csrftoken") },
        body: JSON.stringify({ mensaje: texto }),
      });
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      const datos = await resp.json();
      // Pausa mínima para que el "escribiendo…" se alcance a ver (se siente más natural).
      const transcurrido = performance.now() - inicio;
      if (transcurrido < 450) await esperar(450 - transcurrido);
      escribiendo.remove();
      for (let i = 0; i < datos.respuestas.length; i++) {
        if (i > 0) await esperar(250);
        agregarMensaje("bot", datos.respuestas[i].texto, datos.respuestas[i].hora);
      }
      mostrarWhatsapp(datos.whatsapp);
      mostrarBotones(datos.botones);
    } catch (err) {
      escribiendo.remove();
      agregarMensaje("bot", "Ups, se cortó la conexión 😕 Revisa tu internet e inténtalo de nuevo.");
      mostrarBotones(BOTONES_INICIALES);
    } finally {
      ocupado = false;
      enviarBtn.disabled = false;
      input.focus({ preventScroll: true });
    }
  }

  async function cargarHistorial() {
    bienvenida();
    try {
      const resp = await fetch(API, { credentials: "same-origin" });
      const datos = await resp.json();
      (datos.mensajes || []).forEach((m) => agregarMensaje(m.emisor === "bot" ? "bot" : "clienta", m.texto, m.hora));
    } catch (e) {
      /* sin historial: no pasa nada */
    }
    mostrarBotones(BOTONES_INICIALES);
  }

  // ---------------------------------------------------------------- abrir / cerrar
  function abrir(textoPrecargado) {
    panel.hidden = false;
    raiz.classList.add("chat--abierto", "chat--visto");
    burbuja.setAttribute("aria-expanded", "true");
    burbuja.setAttribute("aria-label", "Cerrar chat");
    if (!iniciado) {
      iniciado = true;
      cargarHistorial();
    }
    if (textoPrecargado) input.value = textoPrecargado;
    setTimeout(() => input.focus(), 50);
  }

  function cerrarPanel() {
    panel.hidden = true;
    raiz.classList.remove("chat--abierto");
    burbuja.setAttribute("aria-expanded", "false");
    burbuja.setAttribute("aria-label", "Abrir chat con el asistente");
    burbuja.focus();
  }

  burbuja.addEventListener("click", () => (panel.hidden ? abrir() : cerrarPanel()));
  cerrar.addEventListener("click", cerrarPanel);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !panel.hidden) cerrarPanel();
  });
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    enviar(input.value);
  });

  // Botones "Consultar / reservar" del catálogo: abren el chat con la consulta precargada.
  document.querySelectorAll("[data-consulta]").forEach((btn) =>
    btn.addEventListener("click", () => abrir(btn.dataset.consulta))
  );
  document.querySelectorAll("[data-abrir-chat]").forEach((btn) => btn.addEventListener("click", () => abrir()));

  window.HuellitasChat = { abrir, enviar };
})();
