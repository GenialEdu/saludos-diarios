/* ============================================================
   JJ Genial Labs · utilidades compartidas entre páginas
   Todo va dentro de un IIFE para no colisionar con los scripts
   de cada página (evita "Identifier already declared").
   ============================================================ */
(function (global) {
  "use strict";

  var ETIQUETAS = {
    lectura: "Primera lectura",
    salmo: "Salmo",
    evangelio: "Evangelio",
    santo: "Santo del día",
  };
  var ORDEN = ["lectura", "salmo", "evangelio", "santo"];

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  /* Fecha local (México), no UTC, para que el selector muestre el día real. */
  function hoyISO() {
    var d = new Date();
    var m = String(d.getMonth() + 1).padStart(2, "0");
    var day = String(d.getDate()).padStart(2, "0");
    return d.getFullYear() + "-" + m + "-" + day;
  }

  /* Contador del proyecto (ver scripts/contador.py): 1 = primer saludo. */
  function diaN(fechaISO) {
    var f = (fechaISO || hoyISO()).split("-");
    var d = new Date(+f[0], +f[1] - 1, +f[2]);
    var inicio = new Date(2026, 11, 6); // 06-dic-2026, primer saludo
    return Math.max(1, Math.round((d - inicio) / 86400000) + 1);
  }

  /* Texto listo para WhatsApp (encabezado + cuerpo + referencia + cierre). */
  function textoMensaje(m) {
    return [
      m.encabezado || "Buenos días familia y amigos",
      "",
      (m.cuerpo || "").trim(),
      "",
      m.referencia ? "📖 " + m.referencia : "",
      "",
      m.cierre || "Bendecido día para todos",
      "",
      "— JJ Genial Labs · Día " + diaN(m.fecha),
    ].join("\n");
  }

  /* Compartir imagen + texto juntos (en móvil WhatsApp los recibe como
     imagen con su pie de foto). Respaldo: descarga la imagen + wa.me. */
  async function compartirWhatsApp(texto, fuenteImagen, nombreArchivo) {
    var file = null;
    var fuentes = [fuenteImagen].filter(Boolean);
    for (var i = 0; i < fuentes.length; i++) {
      try {
        var r = await fetch(fuentes[i]);
        if (!r.ok) continue;
        var blob = await r.blob();
        if (blob.size > 0) {
          file = new File([blob], nombreArchivo || "saludo.jpg", {
            type: blob.type || "image/jpeg",
          });
          break;
        }
      } catch (_) {
        /* intenta la siguiente fuente */
      }
    }

    if (file && navigator.canShare && navigator.canShare({ files: [file] })) {
      try {
        await navigator.share({ title: "Saludo", text: texto, files: [file] });
        return;
      } catch (e) {
        if (e && e.name === "AbortError") return; // cancelado por el usuario
      }
    }

    if (file) {
      var a = document.createElement("a");
      a.href = URL.createObjectURL(file);
      a.download = nombreArchivo || "saludo.jpg";
      a.click();
      setTimeout(function () {
        URL.revokeObjectURL(a.href);
      }, 5000);
    }
    global.open("https://wa.me/?text=" + encodeURIComponent(texto), "_blank");
  }

  /* Compartir audio + texto juntos. Si el navegador no puede compartir el
     archivo, cae a descarga + wa.me. */
  async function compartirAudio(texto, fuenteAudio, nombreArchivo) {
    var file = null;
    if (fuenteAudio) {
      try {
        var r = await fetch(fuenteAudio);
        if (r.ok) {
          var blob = await r.blob();
          if (blob.size > 0) {
            file = new File([blob], nombreArchivo || "saludo.mp3", {
              type: blob.type || "audio/mpeg",
            });
          }
        }
      } catch (_) {
        /* sigue con el respaldo */
      }
    }
    if (file && navigator.canShare && navigator.canShare({ files: [file] })) {
      try {
        await navigator.share({
          title: "Reflexión en audio",
          text: texto,
          files: [file],
        });
        return;
      } catch (e) {
        if (e && e.name === "AbortError") return;
      }
    }
    if (file) {
      var a = document.createElement("a");
      a.href = URL.createObjectURL(file);
      a.download = nombreArchivo || "saludo.mp3";
      a.click();
      setTimeout(function () {
        URL.revokeObjectURL(a.href);
      }, 5000);
    }
    global.open("https://wa.me/?text=" + encodeURIComponent(texto), "_blank");
  }

  /* Monta las pestañas de lecturas dentro de un contenedor con:
       <div class="tabs" data-tabs></div>
       <div class="lectura-ref" data-ref></div>
       <div class="lectura-texto" data-texto></div>
     Opcional: <button data-accion="copiar-lectura"> en el contenedor. */
  function montarLecturas(raiz, mensajes) {
    if (!raiz || !mensajes || !mensajes.length) return null;
    var tabs = raiz.querySelector("[data-tabs]");
    var ref = raiz.querySelector("[data-ref]");
    var texto = raiz.querySelector("[data-texto]");
    if (!tabs || !ref || !texto) return null;

    var ordenados = ORDEN.map(function (t) {
      return mensajes.find(function (m) {
        return m.tipo === t;
      });
    })
      .filter(Boolean)
      .concat(
        mensajes.filter(function (m) {
          return ORDEN.indexOf(m.tipo) === -1;
        }),
      );

    var actual = ordenados[0].tipo;

    function pintar() {
      var m =
        ordenados.find(function (x) {
          return x.tipo === actual;
        }) || ordenados[0];
      ref.textContent = m.referencia || "";
      texto.textContent =
        (m.fuente || "").trim() || "Sin texto de la lectura disponible.";
      tabs.querySelectorAll("button").forEach(function (b) {
        b.classList.toggle("activo", b.dataset.tipo === actual);
      });
      raiz.dataset.tipo = actual;
    }

    tabs.innerHTML = ordenados
      .map(function (m) {
        return (
          '<button type="button" data-tipo="' +
          esc(m.tipo) +
          '">' +
          esc(ETIQUETAS[m.tipo] || m.tipo) +
          "</button>"
        );
      })
      .join("");

    tabs.querySelectorAll("button").forEach(function (b) {
      b.addEventListener("click", function () {
        actual = b.dataset.tipo;
        pintar();
      });
    });

    var copiar = raiz.querySelector('[data-accion="copiar-lectura"]');
    if (copiar) {
      copiar.addEventListener("click", async function () {
        var m =
          ordenados.find(function (x) {
            return x.tipo === actual;
          }) || ordenados[0];
        var txt =
          (m.referencia ? m.referencia + "\n\n" : "") + (m.fuente || "");
        try {
          await navigator.clipboard.writeText(txt);
          var t = copiar.textContent;
          copiar.textContent = "¡Copiado!";
          setTimeout(function () {
            copiar.textContent = t;
          }, 1600);
        } catch (_) {}
      });
    }

    pintar();
    return {
      seleccionar: function (t) {
        if (
          ordenados.some(function (x) {
            return x.tipo === t;
          })
        ) {
          actual = t;
          pintar();
        }
      },
    };
  }

  /* Compartir en Telegram / correo / portapapeles. */
  function compartirTelegram(texto, imagen) {
    const url = imagen || location.href;
    global.open(
      "https://t.me/share/url?url=" +
        encodeURIComponent(url) +
        "&text=" +
        encodeURIComponent(texto),
      "_blank",
    );
  }

  function compartirCorreo(texto, asunto) {
    global.location.href =
      "mailto:?subject=" +
      encodeURIComponent(asunto || "Saludo de fe") +
      "&body=" +
      encodeURIComponent(texto);
  }

  async function copiarTodo(texto) {
    try {
      await navigator.clipboard.writeText(texto);
      return true;
    } catch (_) {
      return false;
    }
  }

  /* PWA: registra el service worker y añade el manifest/inconos si faltan. */
  function instalarPWA() {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("./sw.js").catch(function () {});
    }
    if (!document.querySelector('link[rel="manifest"]')) {
      var link = document.createElement("link");
      link.rel = "manifest";
      link.href = "./manifest.webmanifest";
      document.head.appendChild(link);
    }
    if (!document.querySelector('link[rel="apple-touch-icon"]')) {
      var icon = document.createElement("link");
      icon.rel = "apple-touch-icon";
      icon.href = "./icon-192.png";
      document.head.appendChild(icon);
    }
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", instalarPWA);
  } else {
    instalarPWA();
  }

  global.JJ = {
    esc: esc,
    textoMensaje: textoMensaje,
    compartirWhatsApp: compartirWhatsApp,
    compartirAudio: compartirAudio,
    compartirTelegram: compartirTelegram,
    compartirCorreo: compartirCorreo,
    copiarTodo: copiarTodo,
    montarLecturas: montarLecturas,
    ETIQUETAS: ETIQUETAS,
    ORDEN: ORDEN,
    hoyISO: hoyISO,
  };
})(window);
