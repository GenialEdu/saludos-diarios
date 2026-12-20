/* ============================================================
   Botón de compartir reutilizable (JJ Genial Labs).
   Se añade solo, flotante, en cualquier página que cargue este archivo.
   Incluye WhatsApp, Telegram, Facebook, correo y portapapeles.
   ============================================================ */
(function (global) {
  "use strict";
  if (global.__jjCompartirCargado) return;
  global.__jjCompartirCargado = true;

  var FRASES = [
    "Comparte el mensaje del Señor con amor, paz y fe: una palabra tuya puede ser luz para alguien hoy.",
    "Lleva la buena noticia con amor, paz y fe; compartirla es multiplicar la esperanza.",
    "Con amor, paz y fe, comparte lo que Dios hace en tu vida: tu testimonio anima a otros.",
    "Comparte el mensaje del Señor con amor, paz y fe; cada gesto de bondad siembra esperanza.",
  ];

  function frase() {
    var titulo = document.title || "",
      h = 0;
    for (var i = 0; i < titulo.length; i++)
      h = (h * 31 + titulo.charCodeAt(i)) | 0;
    return FRASES[Math.abs(h) % FRASES.length];
  }

  function datos() {
    var titulo = (
      (document.querySelector("h1") || {}).textContent ||
      document.title ||
      "Reflexiones de fe"
    ).trim();
    var url = location.href.split("#")[0];
    return {
      titulo: titulo,
      url: url,
      texto: frase() + "\n\n" + titulo + "\n" + url,
      asunto: titulo + " · Un mensaje de fe",
    };
  }

  var css = [
    ".jj-comp{position:fixed;right:16px;bottom:16px;z-index:9997;font-family:inherit}",
    ".jj-comp-btn{border:0;border-radius:999px;background:#4a2c5a;color:#fff;",
    "padding:.75rem 1.1rem;font-size:1rem;font-weight:700;box-shadow:0 8px 24px rgba(0,0,0,.28);",
    "display:flex;align-items:center;gap:.4rem;cursor:pointer}",
    ".jj-comp-btn:hover{background:#5d3a70}",
    ".jj-comp-panel{position:absolute;right:0;bottom:4.3rem;width:min(312px,calc(100vw - 2rem));",
    "background:#fff;border:1px solid #e5dccd;border-radius:16px;padding:1rem;",
    "box-shadow:0 12px 32px rgba(0,0,0,.24);color:#24211f}",
    ".jj-comp-panel[hidden]{display:none}",
    ".jj-comp-panel p{margin:0 0 .8rem;font-family:Georgia,serif;font-size:.95rem;line-height:1.45;color:#4a2c5a}",
    ".jj-comp-opciones{display:grid;grid-template-columns:1fr 1fr;gap:.5rem}",
    ".jj-comp-opciones a,.jj-comp-opciones button{display:flex;align-items:center;justify-content:center;",
    "gap:.4rem;border:1px solid #e5dccd;border-radius:10px;background:#faf6ef;color:#4a2c5a;",
    "text-decoration:none;padding:.6rem .5rem;font-size:.9rem;font-weight:700;cursor:pointer}",
    ".jj-comp-opciones a:hover,.jj-comp-opciones button:hover{background:#f3ead9;border-color:#c9a227}",
    ".jj-comp-aviso{margin:.7rem 0 0;font-size:.85rem;color:#2f7a4f;font-weight:700;min-height:1.2rem}",
    "@media(max-width:480px){.jj-comp{right:10px;bottom:10px}.jj-comp-panel{bottom:4rem}}",
  ].join("");

  var estilo = document.createElement("style");
  estilo.textContent = css;
  document.head.appendChild(estilo);

  var root = document.createElement("div");
  root.className = "jj-comp";
  root.innerHTML =
    '<div class="jj-comp-panel" hidden>' +
    '<p id="jj-comp-frase"></p>' +
    '<div class="jj-comp-opciones">' +
    '<a data-red="whatsapp" href="#">💬 WhatsApp</a>' +
    '<a data-red="telegram" href="#">✈️ Telegram</a>' +
    '<a data-red="facebook" href="#">📘 Facebook</a>' +
    '<a data-red="correo" href="#">✉️ Correo</a>' +
    '<button type="button" data-red="copiar">🔗 Copiar</button>' +
    '<button type="button" data-red="nativo">📤 Más opciones</button>' +
    "</div>" +
    '<p class="jj-comp-aviso" role="status"></p>' +
    "</div>" +
    '<button class="jj-comp-btn" type="button" aria-expanded="false" aria-label="Compartir esta página">📤 Compartir</button>';
  document.body.appendChild(root);

  var panel = root.querySelector(".jj-comp-panel");
  var boton = root.querySelector(".jj-comp-btn");
  var fraseEl = root.querySelector("#jj-comp-frase");
  var aviso = root.querySelector(".jj-comp-aviso");
  var temporizador;

  function mensaje(texto) {
    aviso.textContent = texto;
    clearTimeout(temporizador);
    temporizador = setTimeout(function () {
      aviso.textContent = "";
    }, 2600);
  }

  function abrir() {
    var d = datos();
    fraseEl.textContent = d.texto.split("\n")[0];
    root.querySelector('[data-red="whatsapp"]').href =
      "https://wa.me/?text=" + encodeURIComponent(d.texto);
    root.querySelector('[data-red="telegram"]').href =
      "https://t.me/share/url?url=" +
      encodeURIComponent(d.url) +
      "&text=" +
      encodeURIComponent(d.texto);
    root.querySelector('[data-red="facebook"]').href =
      "https://www.facebook.com/sharer/sharer.php?u=" +
      encodeURIComponent(d.url) +
      "&quote=" +
      encodeURIComponent(d.texto);
    root.querySelector('[data-red="correo"]').href =
      "mailto:?subject=" +
      encodeURIComponent(d.asunto) +
      "&body=" +
      encodeURIComponent(d.texto);
    panel.hidden = false;
    boton.setAttribute("aria-expanded", "true");
  }

  function cerrar() {
    panel.hidden = true;
    boton.setAttribute("aria-expanded", "false");
  }

  boton.addEventListener("click", function () {
    if (panel.hidden) abrir();
    else cerrar();
  });

  panel.addEventListener("click", function (e) {
    var destino = e.target.closest("[data-red]");
    if (!destino) return;
    var accion = destino.dataset.red,
      d = datos();
    if (accion === "copiar") {
      e.preventDefault();
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard
          .writeText(d.texto)
          .then(function () {
            mensaje("Texto y enlace copiados ✓");
          })
          .catch(function () {
            mensaje("No se pudo copiar");
          });
      } else {
        mensaje("Selecciona y copia el texto: " + d.texto);
      }
    } else if (accion === "nativo") {
      e.preventDefault();
      if (navigator.share) {
        navigator
          .share({ title: d.titulo, text: d.texto, url: d.url })
          .then(function () {
            mensaje("¡Compartido!");
          })
          .catch(function (err) {
            if (!err || err.name !== "AbortError")
              mensaje("Comparte el enlace: " + d.url);
          });
      } else {
        mensaje(
          "Tu navegador no ofrece más opciones; usa WhatsApp, Telegram o correo.",
        );
      }
    } else {
      cerrar();
    }
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") cerrar();
  });
  document.addEventListener("click", function (e) {
    if (!root.contains(e.target)) cerrar();
  });

  global.JJCompartir = { abrir: abrir, datos: datos };
})(window);
