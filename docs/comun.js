/* ============================================================
   JJ Genial Labs · utilidades compartidas entre páginas
   ============================================================ */

const ETIQUETAS = { lectura: 'Primera lectura', salmo: 'Salmo', evangelio: 'Evangelio' };
const ORDEN = ['lectura', 'salmo', 'evangelio'];

function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

/* Texto listo para WhatsApp (encabezado + cuerpo + referencia + cierre). */
function textoMensaje(m) {
  return [
    m.encabezado || 'Buenos días familia y amigos',
    '',
    (m.cuerpo || '').trim(),
    '',
    m.referencia ? '📖 ' + m.referencia : '',
    '',
    m.cierre || 'Bendecido día para todos',
    '',
    '— JJ Genial Labs',
  ].join('\n');
}

/* Compartir imagen + texto juntos (en móvil WhatsApp los recibe como
   imagen con su pie de foto). Respaldo: descarga la imagen + wa.me. */
async function compartirWhatsApp(texto, fuenteImagen, nombreArchivo) {
  let file = null;
  const fuentes = [fuenteImagen].filter(Boolean);
  for (const src of fuentes) {
    try {
      const r = await fetch(src);
      if (!r.ok) continue;
      const blob = await r.blob();
      if (blob.size > 0) {
        file = new File([blob], nombreArchivo || 'saludo.jpg', { type: blob.type || 'image/jpeg' });
        break;
      }
    } catch (_) { /* intenta la siguiente fuente */ }
  }

  if (file && navigator.canShare && navigator.canShare({ files: [file] })) {
    try {
      await navigator.share({ title: 'Saludo', text: texto, files: [file] });
      return;
    } catch (e) {
      if (e && e.name === 'AbortError') return;   // cancelado por el usuario
    }
  }

  if (file) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(file);
    a.download = nombreArchivo || 'saludo.jpg';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  }
  window.open('https://wa.me/?text=' + encodeURIComponent(texto), '_blank');
}

/* Monta las pestañas de lecturas dentro de un contenedor con:
     <div class="tabs" data-tabs></div>
     <div class="lectura-ref" data-ref></div>
     <div class="lectura-texto" data-texto></div>
   Opcional: <button data-accion="copiar-lectura"> en el contenedor. */
function montarLecturas(raiz, mensajes) {
  if (!raiz || !mensajes || !mensajes.length) return;
  const tabs = raiz.querySelector('[data-tabs]');
  const ref = raiz.querySelector('[data-ref]');
  const texto = raiz.querySelector('[data-texto]');
  if (!tabs || !ref || !texto) return;

  const ordenados = ORDEN.map(t => mensajes.find(m => m.tipo === t))
    .filter(Boolean)
    .concat(mensajes.filter(m => ORDEN.indexOf(m.tipo) === -1));

  let actual = ordenados[0].tipo;

  function pintar() {
    const m = ordenados.find(x => x.tipo === actual) || ordenados[0];
    ref.textContent = m.referencia || '';
    texto.textContent = (m.fuente || '').trim() || 'Sin texto de la lectura disponible.';
    tabs.querySelectorAll('button').forEach(b =>
      b.classList.toggle('activo', b.dataset.tipo === actual));
    raiz.dataset.tipo = actual;
  }

  tabs.innerHTML = ordenados.map(m =>
    `<button type="button" data-tipo="${esc(m.tipo)}">${esc(ETIQUETAS[m.tipo] || m.tipo)}</button>`
  ).join('');

  tabs.querySelectorAll('button').forEach(b => {
    b.addEventListener('click', () => { actual = b.dataset.tipo; pintar(); });
  });

  const copiar = raiz.querySelector('[data-accion="copiar-lectura"]');
  if (copiar) {
    copiar.addEventListener('click', async () => {
      const m = ordenados.find(x => x.tipo === actual) || ordenados[0];
      const txt = (m.referencia ? m.referencia + '\n\n' : '') + (m.fuente || '');
      try {
        await navigator.clipboard.writeText(txt);
        const t = copiar.textContent;
        copiar.textContent = '¡Copiado!';
        setTimeout(() => { copiar.textContent = t; }, 1600);
      } catch (_) {}
    });
  }

  pintar();
  return { seleccionar: (t) => { if (ordenados.some(x => x.tipo === t)) { actual = t; pintar(); } } };
}

window.JJ = { esc, textoMensaje, compartirWhatsApp, montarLecturas, ETIQUETAS, ORDEN };
