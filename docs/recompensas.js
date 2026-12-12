/* Recompensas para los checklists litúrgicos (Adviento, Cuaresma, Semana Santa).
   - ⭐ 1 estrella por cada desafío marcado como completado.
   - 🏅 Insignias automáticas en hitos (1, 5, 10, 15, 20, 25, 30, 40).
   - 🎊 Confeti neón al marcar; aviso breve con el logro.
   Todo se deriva de las casillas ya marcadas: sin estado extra que perder. */
(function () {
  "use strict";

  var MILLAS = [
    [1, "Primer paso"],
    [5, "Fiel"],
    [10, "Constante"],
    [15, "Devoto"],
    [20, "Perseverante"],
    [25, "Testigo"],
    [30, "Discípulo"],
    [40, "Corona de santidad"]
  ];
  var COLORES = ["#00bfff", "#ff00c8", "#465aff", "#e5c33f", "#35766b", "#6d4c9b"];

  function insigniaDe(n) {
    var actual = null;
    for (var i = 0; i < MILLAS.length; i++) {
      if (n >= MILLAS[i][0]) actual = MILLAS[i];
    }
    return actual;
  }

  function inyectarEstilos() {
    if (document.getElementById("recompensas-css")) return;
    var css = document.createElement("style");
    css.id = "recompensas-css";
    css.textContent =
      ".recompensas{display:flex;flex-wrap:wrap;gap:.35rem .9rem;align-items:center;" +
      "margin-top:.6rem;padding:.5rem .75rem;border:1px dashed #d9c98a;border-radius:10px;" +
      "background:#fffbea;color:#5b4a12;font-size:.92rem;font-weight:700}" +
      ".recompensas #insignia{font-weight:700}" +
      ".aviso-recompensa{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);" +
      "z-index:9999;max-width:min(92vw,480px);padding:.8rem 1.1rem;border-radius:14px;" +
      "background:#24182b;color:#fff;font:600 15px/1.4 system-ui,-apple-system,sans-serif;" +
      "box-shadow:0 10px 30px rgba(0,0,0,.35);opacity:0;transition:opacity .25s ease;" +
      "text-align:center;pointer-events:none}" +
      ".aviso-recompensa.visible{opacity:1}" +
      "@media print{.recompensas{display:none}}";
    document.head.appendChild(css);
  }

  function montar() {
    inyectarEstilos();
    if (document.getElementById("estrellas")) return;
    var progreso = document.querySelector(".progress-area progress") ||
      document.getElementById("progressBar");
    if (!progreso || !progreso.parentNode) return;
    var caja = document.createElement("div");
    caja.className = "recompensas";
    caja.setAttribute("aria-live", "polite");
    caja.innerHTML =
      '⭐ <b id="estrellas">0</b> estrellas · 🏅 <span id="insignia">aún sin insignia</span>';
    progreso.parentNode.appendChild(caja);
    actualizar();
  }

  function cuenta() {
    return document.querySelectorAll("#days input[type=checkbox]:checked").length;
  }

  function actualizar() {
    var n = cuenta();
    var est = document.getElementById("estrellas");
    var ins = document.getElementById("insignia");
    if (est) est.textContent = String(n);
    var hito = insigniaDe(n);
    if (ins) ins.textContent = hito ? hito[1] : "aún sin insignia";
  }

  // Las páginas con selector de fecha llaman a esto al cambiar de día.
  window.actualizarRecompensas = actualizar;

  var avisoTimer = null;
  function aviso(html, ms) {
    var el = document.querySelector(".aviso-recompensa");
    if (!el) {
      el = document.createElement("div");
      el.className = "aviso-recompensa";
      document.body.appendChild(el);
    }
    el.innerHTML = html;
    requestAnimationFrame(function () { el.classList.add("visible"); });
    clearTimeout(avisoTimer);
    avisoTimer = setTimeout(function () {
      el.classList.remove("visible");
    }, ms || 2600);
  }

  function confeti() {
    if (typeof requestAnimationFrame !== "function") return;
    var lienzo = document.createElement("canvas");
    lienzo.width = window.innerWidth;
    lienzo.height = window.innerHeight;
    lienzo.style.cssText =
      "position:fixed;inset:0;pointer-events:none;z-index:9998";
    document.body.appendChild(lienzo);
    var ctx = lienzo.getContext && lienzo.getContext("2d");
    if (!ctx) { lienzo.remove(); return; }

    var piezas = [];
    var cx = lienzo.width / 2, cy = lienzo.height * 0.42;
    for (var i = 0; i < 90; i++) {
      var ang = (-Math.PI / 2) + (Math.random() - 0.5) * 2.2;
      var vel = 5 + Math.random() * 9;
      piezas.push({
        x: cx + (Math.random() - 0.5) * 120,
        y: cy + (Math.random() - 0.5) * 40,
        vx: Math.cos(ang) * vel,
        vy: Math.sin(ang) * vel,
        g: 0.22 + Math.random() * 0.12,
        lado: 5 + Math.random() * 7,
        rot: Math.random() * Math.PI,
        vr: (Math.random() - 0.5) * 0.3,
        color: COLORES[i % COLORES.length],
        vida: 1
      });
    }

    var inicio = null;
    function paso(t) {
      if (inicio === null) inicio = t;
      var dt = t - inicio;
      ctx.clearRect(0, 0, lienzo.width, lienzo.height);
      for (var j = 0; j < piezas.length; j++) {
        var p = piezas[j];
        p.vy += p.g;
        p.x += p.vx;
        p.y += p.vy;
        p.rot += p.vr;
        p.vida = Math.max(0, 1 - dt / 1900);
        ctx.save();
        ctx.globalAlpha = p.vida;
        ctx.translate(p.x, p.y);
        ctx.rotate(p.rot);
        ctx.fillStyle = p.color;
        ctx.fillRect(-p.lado / 2, -p.lado / 2, p.lado, p.lado * 0.62);
        ctx.restore();
      }
      if (dt < 2000) {
        requestAnimationFrame(paso);
      } else {
        lienzo.remove();
      }
    }
    requestAnimationFrame(paso);
  }

  document.addEventListener("change", function (ev) {
    var t = ev.target;
    if (!t || !t.matches || !t.matches("#days input[type=checkbox]")) return;
    var marcado = t.checked;
    setTimeout(function () {
      actualizar();
      if (!marcado) return;
      var n = cuenta();
      var hito = insigniaDe(n);
      confeti();
      if (hito && n === hito[0]) {
        aviso(
          "🏅 <b>¡Insignia «" + hito[1] + "» desbloqueada!</b><br>" +
          n + " desafío" + (n === 1 ? "" : "s") + " completado" + (n === 1 ? "" : "s") +
          " · ¡que así crezca tu fe!",
          4500
        );
      } else {
        aviso("⭐ +1 estrella · <b>" + n + "</b> completado" + (n === 1 ? "" : "s") +
          " — ¡gracias a Dios!", 2400);
      }
    }, 20);
  });

  function iniciar() { setTimeout(montar, 300); }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", iniciar);
  } else {
    iniciar();
  }
})();
