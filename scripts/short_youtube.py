#!/usr/bin/env python3
"""Short vertical (1080×1920) para YouTube a partir del audio del día.

Dos modos:
  completo (por defecto): fondo vertical de Pixabay rotado por tema+fecha con
    Ken Burns · velo superior/inferior · título, fecha, pie y CTA fijos ·
    cita a pantalla completa · música de fondo · subtítulos tipo créditos.
  tarjeta: diseño anterior con el arte de la tarjeta del día centrado.

Subtítulos: letra constante, 2–4 palabras por cuadro, sincronizados con las
marcas de palabra de edge-tts (estilo 'fijos' o 'creditos').

Uso:
    python scripts/short_youtube.py [--fecha YYYY-MM-DD] [--tipo lectura|salmo|evangelio|santo]
                                    [--modo-fondo completo|tarjeta] [--fondo NOMBRE]
                                    [--musica NOMBRE|ninguna] [--vol-musica 0.10]
                                    [--subtitulos fijos|creditos]
                                    [--subtitulo-tamano 66] [--voz es-MX-JorgeNeural]
                                    [--salida RUTA.mp4]
Salida por defecto: shorts/<fecha>-<tipo>.mp4
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import re
import subprocess
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from generar_audio import VOZ, texto_mensaje

TZ = ZoneInfo("America/Mexico_City")
BASE = Path(__file__).resolve().parent.parent
HIST = BASE / "docs" / "historial"
ASSETS = BASE / "assets"
FUENTE = ASSETS / "fuente.ttf"
FUENTE_BOLD = ASSETS / "fuente-bold.ttf"
FONDOS = ASSETS / "fondos"
MUSICA = ASSETS / "musica"

# Fondos verticales de Pixabay (sin texto integrado; ver docs/musica-licencias.md).
# Se agrupan por tema litúrgico y se rota de forma determinista por fecha.
FONDOS_POR_TEMA: dict[str, tuple[str, ...]] = {
    "evangelio": (
        "pix-evangelio-1.png", "pix-evangelio-2.jpg",
        "pix-evangelio-3.png", "pix-evangelio-4.jpg",
    ),
    "santo": (
        "pix-santo-1.jpg", "pix-santo-2.jpg",
    ),
    "lectura": (
        "pix-lectura-1.jpg", "pix-lectura-2.png", "pix-lectura-3.png",
    ),
    "salmo": (
        "pix-salmo-1.jpg", "pix-salmo-2.jpg", "pix-salmo-3.jpg",
    ),
    "desafio": (
        "pix-lectura-1.jpg", "pix-salmo-1.jpg",
        "pix-evangelio-2.jpg", "pix-santo-1.jpg",
    ),
}

# Pistas de Pixabay (libres de derechos, ver docs/musica-licencias.md).
# Se rota una pista por día, de forma independiente del fondo.
MUSICA_PISTAS: tuple[str, ...] = (
    "arizonaguide-moses-and-the-hebrews-411010.mp3",
    "thykingdomcame-betsabe-549915.mp3",
    "vishiv-the-everlasting-light-the-song-of-jews-376772.mp3",
    "welbornworks-ancientone-460584.mp3",
    "welbornworks-burdens-of-zipporah-461257.mp3",
    "wrenwest25-the-jewish-king-450122.mp3",
)
VOL_MUSICA = 0.10           # música normalizada a -37 LUFS (~18 dB bajo la voz)
FADE_MUSICA_ENTRADA = 1.2
FADE_MUSICA_SALIDA = 1.5

ANCHO, ALTO = 1080, 1920      # vertical 9:16 (Shorts / Reels / TikTok)
DESPLAZA_ARTE = 100           # sube el arte p/ dejar sitio a los subtítulos
AVISO_SEGUNDOS = 58           # Shorts clásico: 60 s
GANCHO_FOTOGRAMAS = 90        # zoom del gancho: 3 s a 30 fps
CTA_SEG = 4                   # aviso final «suscríbete»
CITA_SEG = 5                  # duración de la cita a pantalla completa
SUB_MAX_PALABRAS = 4          # subtítulos de 2–4 palabras por cuadro
SUB_GAP = 0.6                 # pausa (s) que corta un cuadro
SUB_MARGEN_INF = 170          # los subtítulos viven en el tercio inferior
SUB_TAMANO = 66               # tamaño base de los subtítulos (px)

# Voz del video. Vacío = usar el MP3 guardado (misma voz que Telegram).
# Por defecto Jorge Neural para el Short; Telegram conserva su voz actual.
VOZ_VIDEO = os.environ.get("VOZ_VIDEO", "es-MX-JorgeNeural")

# Título de reflexión: una línea para el nombre del vídeo en YouTube y
# dos líneas para el rótulo superior del Short.
TITULOS_VIDEO: dict[str, str] = {
    "lectura": "Reflexión sobre la primera lectura del día",
    "salmo": "Reflexión sobre el salmo del día",
    "evangelio": "Reflexión sobre el evangelio de hoy",
    "santo": "Reflexión sobre el santo del día",
    "desafio": "Desafío del día",
}
TITULOS_LINEAS: dict[str, tuple[str, ...]] = {
    "lectura": ("Reflexión sobre la primera", "lectura del día"),
    "salmo": ("Reflexión sobre", "el salmo del día"),
    "evangelio": ("Reflexión sobre el", "evangelio de hoy"),
    "santo": ("Reflexión sobre", "el santo del día"),
    "desafio": ("El desafío", "del día"),
}

CTA_VIDEO = ("Si este mensaje te bendijo, dale like, suscríbete al canal "
             "y comparte")

LIBROS = {
    # Antiguo Testamento
    "Gn": "Génesis", "Ex": "Éxodo", "Lv": "Levítico", "Nm": "Números",
    "Dt": "Deuteronomio", "Jos": "Josué", "Jue": "Jueces", "Rt": "Rut",
    "1S": "Primer libro de Samuel", "2S": "Segundo libro de Samuel",
    "1R": "Primer libro de Reyes", "2R": "Segundo libro de Reyes",
    "1Cr": "Primera libro de Crónicas", "2Cr": "Segundo libro de Crónicas",
    "Esd": "Esdras", "Neh": "Nehemías", "Ester": "Ester", "Job": "Job",
    "Sal": "Salmo", "Prv": "Proverbios", "Ecl": "Eclesiastés",
    "Cnt": "Cantares", "Is": "Isaías", "Jer": "Jeremías",
    "Lm": "Lamentaciones", "Ez": "Ezequiel", "Dn": "Daniel", "Os": "Oseas",
    "Jl": "Joel", "Am": "Amós", "Abd": "Abdías", "Jon": "Jonás",
    "Mq": "Miqueas", "Na": "Nahúm", "Hab": "Habacuc", "Sof": "Sofonías",
    "Ag": "Hageo", "Zac": "Zacarías", "Ml": "Malaquías",
    # Nuevo Testamento
    "Mt": "Mateo", "Mc": "Marcos", "Lc": "Lucas", "Jn": "Juan",
    "Hch": "Hechos de los Apóstoles", "Rm": "Romanos",
    "1Co": "Primera carta a los Corintios",
    "2Co": "Segunda carta a los Corintios", "Gl": "Gálatas", "Ef": "Efesios",
    "Fl": "Filipenses", "Col": "Colosenses",
    "1Ts": "Primera carta a los Tesalonicenses",
    "2Ts": "Segunda carta a los Tesalonicenses", "1Tm": "Primera carta a Timoteo",
    "2Tm": "Segunda carta a Timoteo", "Tit": "Tito", "Flm": "Filemón",
    "Heb": "Hebreos", "Stg": "Santiago", "1P": "Primera carta de San Pedro",
    "2P": "Segunda carta de San Pedro", "1Jn": "Primera carta de San Juan",
    "2Jn": "Segunda carta de San Juan", "3Jn": "Tercera carta de San Juan",
    "Jud": "Judas", "Ap": "Apocalipsis",
}
EVANGELISTAS = ("Mateo", "Marcos", "Lucas", "Juan")


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _altura_imagen(ruta: Path) -> int:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=height", "-of", "csv=p=0", str(ruta)],
        capture_output=True, text=True)
    try:
        return int(r.stdout.strip())
    except ValueError:
        return 1350


def detectar_arte(ruta: Path) -> int:
    """Altura de la zona de arte de la tarjeta (hasta el panel de texto).

    El video muestra solo el arte: el texto de la tarjeta se descarta para
    que no contradiga lo que dicen los subtítulos.
    """
    try:
        from PIL import Image
        im = Image.open(ruta).convert("L")
    except Exception as e:
        h = _altura_imagen(ruta)
        log(f"[short] no se pudo analizar la tarjeta ({e}); "
            f"arte = 55 % ({int(h * 0.55)} px)")
        return int(h * 0.55)
    w, h = im.size
    px = im.load()
    paso = max(w // 135, 1)
    for y in range(h // 3, h):
        blancos = sum(1 for x in range(0, w, paso) if px[x, y] >= 249)
        if blancos > (len(range(0, w, paso))) * 0.97:
            # confirmar ~30 filas blancas seguidas (panel, no reflejo)
            seg = sum(
                1 for yy in range(y, min(y + 30, h))
                if sum(1 for x in range(0, w, paso) if px[x, yy] >= 249)
                > len(range(0, w, paso)) * 0.97)
            if seg >= 25:
                return y
    log("[short] no se detectó panel de texto; arte = 55 % de la tarjeta")
    return int(h * 0.55)


def velo_png(ruta: Path, ancho: int = ANCHO, alto: int = ALTO) -> None:
    """Velo a pantalla completa: degradado arriba (título) y abajo (subtítulos)."""
    from PIL import Image

    fila = Image.new("RGBA", (1, alto), (0, 0, 0, 0))
    px = fila.load()
    for y in range(alto):
        if y < 520:
            a = int(165 * ((1 - y / 519) ** 1.5))
        elif y > 1100:
            a = int(205 * (((y - 1100) / (alto - 1101)) ** 1.35))
        else:
            a = 0
        px[0, y] = (0, 0, 0, a)
    fila.resize((ancho, alto)).save(ruta)


def fondos_disponibles(tipo: str) -> list[Path]:
    """Fondos genéricos del tipo (pix-<tipo>-*), ordenados; fallback a lista fija."""
    patron = sorted(FONDOS.glob(f"pix-{tipo}-*"))
    patron = [p for p in patron
              if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
              and not p.name.startswith("desc-")]
    if patron:
        return patron
    base = FONDOS_POR_TEMA.get(tipo, FONDOS_POR_TEMA.get("evangelio", ()))
    return [FONDOS / n for n in base if (FONDOS / n).exists()]


def elegir_fondo(fecha: str, tipo: str, fondo: str = "") -> Path:
    """Fondo 9:16 del día. Explícito, o rotación temática determinista."""
    if fondo:
        ruta = Path(fondo)
        if not ruta.exists():
            ruta = FONDOS / fondo
        if not ruta.exists():
            raise FileNotFoundError(f"no existe el fondo {fondo}")
        return ruta
    grupo = fondos_disponibles(tipo)
    if not grupo:
        raise FileNotFoundError(f"no hay fondos para {tipo} en {FONDOS}")
    dia = int(random.Random(f"{fecha}-{tipo}").randrange(len(grupo)))
    return grupo[dia]


def elegir_musica(fecha: str, musica: str = "") -> Path | None:
    """Pista de Pixabay del día (o la indicada; 'ninguna' desactiva)."""
    if musica == "ninguna" or musica == "no":
        return None
    if musica:
        ruta = Path(musica)
        if not ruta.exists():
            ruta = MUSICA / musica
        if not ruta.exists():
            raise FileNotFoundError(f"no existe la música {musica}")
        return ruta
    nombre = MUSICA_PISTAS[int(random.Random(f"musica-{fecha}").randrange(
        len(MUSICA_PISTAS)))]
    ruta = MUSICA / nombre
    return ruta if ruta.exists() else None


def duracion_mp3(archivo: Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(archivo)],
        capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


# ------------------------------------------------------- texto del video
def hablar_referencia(tipo: str, ref: str) -> str:
    """«Mt 10,17-22» → «Evangelio según San Mateo 10,17-22» (según tipo)."""
    segs: list[str] = []
    for p in ref.split(";"):
        p = p.strip()
        if not p:
            continue
        m = re.match(r"(\d?[A-Za-zÁÉÍÓÚáéíóúñ]+)\s+(.*)", p)
        if m and m.group(1) in LIBROS:
            nombre, resto = LIBROS[m.group(1)], m.group(2).strip()
            if tipo == "evangelio":
                if nombre in EVANGELISTAS:
                    segs.append(f"Evangelio según San {nombre} {resto}".strip())
                else:
                    segs.append(f"Evangelio de {nombre} {resto}".strip())
            elif tipo == "salmo" and m.group(1) == "Sal":
                segs.append(f"Salmo {resto}".strip())
            else:
                segs.append(f"{nombre} {resto}".strip())
        else:
            segs.append(p)
    cuerpo = " y ".join(segs)
    if tipo in ("lectura", "santo"):
        return f"Lectura: {cuerpo}"
    return cuerpo


def texto_video(msg: dict) -> str:
    """Texto hablado del Short: como el de Telegram, pero con nombres de
    libros completos y CTA final en lugar de la firma."""
    partes = [
        msg.get("encabezado") or "Buenos días familia y amigos",
        (msg.get("cuerpo") or "").strip(),
    ]
    if msg.get("referencia"):
        partes.append(hablar_referencia(msg.get("tipo", "lectura"),
                                        msg["referencia"]))
    partes.append(msg.get("cierre") or "Bendecido día para todos")
    partes.append(CTA_VIDEO)
    return (". ".join(p.strip().rstrip(".") for p in partes
                      if p and p.strip()) + ".")


def mensaje_desafio(fecha: str) -> dict | None:
    """Mensaje de Short a partir del desafío del día (Adviento, Cuaresma, etc.)."""
    try:
        from desafios_diario import desafios_hoy
        from desafios_imagen import fecha_larga
    except ImportError as e:
        log(f"[short] no se pudo importar el desafío ({e})")
        return None
    try:
        dia = date.fromisoformat(fecha)
    except ValueError:
        log(f"[short] fecha inválida: {fecha}")
        return None
    pendientes = desafios_hoy(dia)
    if not pendientes:
        log(f"[short] no hay desafío para {fecha}")
        return None
    _, ch, _ = pendientes[0]
    titulo = (ch.get("title") or "").strip()
    original = (ch.get("original") or "").strip()
    explicacion = (ch.get("explanation") or "").strip()
    ref = (ch.get("referencia") or "").strip()
    cuerpo = ". ".join(p.rstrip(".") for p in (titulo, original, explicacion)
                       if p)
    return {
        "tipo": "desafio",
        "encabezado": "Buenos días familia y amigos, hoy te propongo un desafío",
        "cuerpo": cuerpo,
        "referencia": ref,
        "frase": original or titulo,
        "cierre": "Que el Señor te acompañe y te bendiga en este desafío",
        "desafio_titulo": titulo,
        "fecha_larga": fecha_larga(fecha),
    }


def sintetizar_desafio(msg: dict, voz: str | None,
                       tmp: Path) -> tuple[list[dict] | None, Path]:
    """Sintetiza audio y marcas de palabra para el desafío (sin MP3 guardado)."""
    ruta = tmp / "desafio.mp3"
    voz_elegida = (VOZ_VIDEO if voz is None else voz).strip() or VOZ
    try:
        eventos = asyncio.run(_sintetizar(texto_video(msg), ruta, voz_elegida))
    except Exception as e:
        log(f"[short] falló la síntesis del desafío con {voz_elegida} ({e})")
        return None, ruta
    if not eventos:
        log("[short] edge-tts no devolvió marcas de palabra; sin subtítulos")
        return None, ruta
    log(f"[short] audio del desafío sintetizado con {voz_elegida} · "
        f"{len(eventos)} marcas")
    return eventos, ruta


def envolver(texto: str, ancho: int = 30) -> list[str]:
    """Parte el versículo en líneas de ~30 caracteres para la cita."""
    lineas, act = [], ""
    for p in texto.split():
        if act and len(act) + len(p) + 1 > ancho:
            lineas.append(act)
            act = p
        else:
            act = f"{act} {p}".strip()
    if act:
        lineas.append(act)
    return lineas


def ancho_texto(texto: str, px: int, bold: bool = True) -> float:
    """Ancho en píxeles de un texto con la fuente Lato del proyecto."""
    from PIL import ImageFont
    fuente = ImageFont.truetype(str(FUENTE_BOLD if bold else FUENTE), px)
    return fuente.getlength(texto)


def ajustar_fontsize(texto: str, px: int, max_ancho: int = ANCHO - 80,
                     px_min: int = 28, bold: bool = True) -> int:
    """Reduce el tamaño hasta que el texto quepa en max_ancho."""
    while px > px_min and ancho_texto(texto, px, bold) > max_ancho:
        px -= 2
    return px


# ------------------------------------------------------------ subtítulos
async def _sintetizar(texto: str, mp3: Path,
                      voz: str) -> list[dict]:
    """Sintetiza el audio y devuelve las marcas de palabra (inicio/dur en s)."""
    import edge_tts

    comm = edge_tts.Communicate(texto, voz, rate="+0%", volume="+0%",
                                boundary="WordBoundary")
    eventos: list[dict] = []
    with open(mp3, "wb") as f:
        async for chunk in comm.stream():
            tipo = str(chunk.get("type", ""))
            if tipo == "audio":
                f.write(chunk["data"])
            elif tipo == "WordBoundary":
                eventos.append({
                    "palabra": chunk.get("text", ""),
                    "inicio": chunk["offset"] / 1e7,
                    "dur": chunk.get("duration", 0) / 1e7,
                })
    return eventos


def obtener_audio_palabras(carpeta: Path, tipo: str, meta: dict,
                           audio_base: Path,
                           voz: str | None = None) -> tuple[list[dict] | None, Path]:
    """Audio + marcas de palabra para el video.

    · voz definida (por defecto VOZ_VIDEO) → re-sintetiza SIEMPRE con esa voz
      (el video tiene voz propia; Telegram sigue usando su MP3 guardado).
    · voz vacía ('') → usa <tipo>.palabras.json + MP3 original, y si no
      existen las marcas, re-sintetiza con la voz de Telegram.
    """
    msg = next((m for m in meta.get("mensajes", [])
                if m.get("tipo") == tipo), None)
    if not msg:
        return None, audio_base

    if voz is None:
        voz = VOZ_VIDEO
    voz_elegida = voz.strip()
    if not voz_elegida:
        ruta = carpeta / f"{tipo}.palabras.json"
        if ruta.exists():
            datos = json.loads(ruta.read_text(encoding="utf-8"))
            if datos:
                return datos, audio_base

    tmp = Path(tempfile.mkdtemp(prefix="short_")) / f"{tipo}.mp3"
    try:
        eventos = asyncio.run(
            _sintetizar(texto_video(msg) if voz_elegida else texto_mensaje(msg),
                        tmp, voz_elegida or VOZ))
    except Exception as e:
        if voz_elegida:
            log(f"[short] falló la síntesis con {voz_elegida} ({e}); "
                f"uso el MP3 guardado")
            return obtener_audio_palabras_sin_voz(carpeta, tipo, audio_base)
        log(f"[short] no se pudieron generar marcas de palabra ({e}); "
            f"sin subtítulos")
        return None, audio_base
    if not eventos:
        log("[short] edge-tts no devolvió marcas de palabra; sin subtítulos")
        return None, audio_base
    log(f"[short] audio sintetizado con {voz_elegida or VOZ} · "
        f"{len(eventos)} marcas")
    return eventos, tmp


def obtener_audio_palabras_sin_voz(carpeta: Path, tipo: str,
                                   audio_base: Path) -> tuple[
                                       list[dict] | None, Path]:
    ruta = carpeta / f"{tipo}.palabras.json"
    if ruta.exists():
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        if datos:
            return datos, audio_base
    return None, audio_base


def cerrar_frase(palabra: str) -> bool:
    return palabra.rstrip("\"'»”").endswith((".", ",", ";", ":", "!", "?",
                                             "…", "¡", "¿"))


def agrupar_cues(eventos: list[dict]) -> list[tuple[float, float, list[str]]]:
    """Agrupa las marcas en cuadros de 2–4 palabras (2–4 por pantalla)."""
    cues: list[tuple[float, float, list[str]]] = []
    act: list[dict] = []
    t0 = t1 = 0.0
    for ev in eventos:
        ini, dur = ev["inicio"], ev["dur"]
        if act:
            llega_4 = len(act) >= SUB_MAX_PALABRAS
            pausa = ini - t1 > SUB_GAP
            punto = cerrar_frase(act[-1]["palabra"]) and len(act) >= 2
            if llega_4 or pausa or punto:
                cues.append((t0, t1, [x["palabra"] for x in act]))
                act = []
        if not act:
            t0 = ini
        act.append(ev)
        t1 = ini + dur
    if act:
        cues.append((t0, t1, [x["palabra"] for x in act]))

    # El cuadro no debe pisar al siguiente: el fin es el inicio del próximo.
    salida = []
    for i, (a, b, txt) in enumerate(cues):
        fin = b + 0.08
        if i + 1 < len(cues):
            fin = min(fin, cues[i + 1][0] - 0.02)
        salida.append((a, max(fin, a + 0.3), txt))
    return salida


def escribir_ass(cues: list[tuple[float, float, list[str]]],
                 ruta: Path, modo: str = "fijos",
                 duracion: float = 0.0, tamano: int = SUB_TAMANO) -> None:
    """Subtítulos con letra constante: Lato, `tamano` px (66 por defecto).

    Si un cuadro no cabe en el ancho del vídeo, se escala en horizontal
    (\\fscx) para ajustarse a la línea sin desbordar nunca el borde.

    modo='fijos'    → anclados en el tercio inferior (estilo actual).
    modo='creditos' → fluyen hacia arriba a velocidad constante (55 px/s),
                      pasando por la zona de lectura justo al pronunciarse.
    """
    tamano = max(40, min(110, int(tamano)))
    max_ancho = ANCHO - 90  # 40 px de margen a cada lado + holgura

    def ts(s: float) -> str:
        s = max(s, 0.0)
        h = int(s // 3600)
        m = int(s % 3600 // 60)
        return f"{h}:{m:02d}:{s % 60:05.2f}"

    lineas = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {ANCHO}",
        f"PlayResY: {ALTO}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        # letra constante: mismo estilo en todo el vídeo (letra blanca,
        # contorno negro, sin tocar el arte de arriba)
        f"Style: Sub,Lato,{tamano},&H00FFFFFF,&H000000FF,&H00000000,&H96000000,"
        f"1,0,0,0,100,100,0,0,1,4,1,2,40,40,{SUB_MARGEN_INF},1",
        # variante créditos: centrada (alignment 5) para desplazarse con \\move
        f"Style: Cred,Lato,{tamano},&H00FFFFFF,&H000000FF,&H00000000,&H96000000,"
        "1,0,0,0,100,100,0,0,1,4,1,5,40,40,0,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text",
    ]

    def escapar(t: str) -> str:
        return t.replace("\\", "/").replace("{", "(").replace("}", ")")

    def ajuste(texto: str) -> str:
        """Prefijo ASS con \\fscx si el texto supera el ancho disponible."""
        w = ancho_texto(texto, tamano)
        if w <= max_ancho:
            return ""
        escala = max(55, int(100 * max_ancho / w))
        return f"\\fscx{escala}"

    if modo == "creditos":
        # movimiento continuo: cada cue atraviesa el punto de lectura
        # (SLOT) en el instante medio de su pronunciación, acotado a una
        # banda [TOPE_SUP, TOPE_INF] para no pisar el pie ni el título
        vel, slot, ventana = 55.0, 1660.0, 1.2
        tope_sup, tope_inf = 1540.0, max(1660.0, 1760.0 - (tamano - 66) * 0.6)

        def banda(y: float) -> float:
            return max(tope_sup, min(tope_inf, y))

        for a, b, txt in cues:
            t0 = max(0.0, a - ventana)
            t1 = min(duracion, b + ventana) if duracion else b + ventana
            if t1 <= t0:
                t1 = t0 + 0.5
            mid = (a + b) / 2
            y0 = banda(slot + vel * (mid - t0))
            y1 = banda(slot + vel * (mid - t1))
            linea = escapar(" ".join(txt))
            tags = (f"{{\\move(540,{y0:.1f},540,{y1:.1f})"
                    f"\\fad(250,250){ajuste(linea)}}}")
            lineas.append(
                f"Dialogue: 0,{ts(t0)},{ts(t1)},Cred,,0,0,0,,{tags}{linea}")
    else:
        for a, b, txt in cues:
            linea = escapar(" ".join(txt))
            esc = ajuste(linea)
            tags = f"{{{esc}}}" if esc else ""
            lineas.append(f"Dialogue: 0,{ts(a)},{ts(b)},Sub,,0,0,0,,{tags}{linea}")
    ruta.write_text("\n".join(lineas) + "\n", encoding="utf-8")


# --------------------------------------------------------------- vídeo
def construir(fecha: str, tipo: str, salida: Path,
              subtitulos: str = "creditos",
              modo_fondo: str = "completo",
              fondo: str = "", musica: str = "",
              vol_musica: float = VOL_MUSICA,
              proveedor_fondo: str = "local", consulta_fondo: str = "",
              estilo_fondo: str = "",
              voz: str | None = None,
              subtitulo_tamano: int = SUB_TAMANO) -> int:
    carpeta = HIST / fecha
    if tipo == "desafio":
        msg = mensaje_desafio(fecha)
        if not msg:
            return 1
        meta = {"fecha_larga": msg["fecha_larga"]}
        audio_base = None
    else:
        meta_path = carpeta / "meta.json"
        if not meta_path.exists():
            log(f"[short] no existe {meta_path}. Los textos del día los genera "
                f"GitHub Actions a las 06:30 (MX) y llegan con `git pull`; "
                f"o genera local con: python scripts/generar.py --fecha {fecha} "
                f"(y luego python scripts/generar_audio.py).")
            return 1

        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        msg = next((m for m in meta.get("mensajes", [])
                    if m.get("tipo") == tipo), None)
        if not msg:
            log(f"[short] no hay mensaje de tipo {tipo} para {fecha}")
            return 1

        audio_base = carpeta / f"{tipo}.mp3"
    if modo_fondo == "tarjeta":
        jpg = carpeta / f"{tipo}.jpg"
        png = carpeta / f"{tipo}.png"
        imagen = jpg if jpg.exists() else (png if png.exists() else None)
        arte = detectar_arte(imagen) if imagen else 0
    else:
        imagen = None
        if proveedor_fondo in ("pixabay", "gemini") and not fondo:
            try:
                from fondo_remoto import obtener_fondo
                prompt_g = (msg.get("frase") or "").strip()
                imagen = obtener_fondo(proveedor_fondo, tipo, fecha,
                                       consulta=consulta_fondo,
                                       estilo=estilo_fondo, prompt=prompt_g)
            except Exception as e:
                log(f"[short] fondo remoto falló ({e}); se usa local")
                imagen = None
        if imagen is None:
            try:
                imagen = elegir_fondo(fecha, tipo, fondo)
            except FileNotFoundError as e:
                log(f"[short] {e}")
                return 1
        arte = 0
    if not imagen or (audio_base is not None and not audio_base.exists()):
        log(f"[short] faltan archivos (imagen={'sí' if imagen else 'no'}, "
            f"audio={'sí' if audio_base and audio_base.exists() else 'no'}) "
            f"en {carpeta}")
        return 1

    try:
        pista = elegir_musica(fecha, musica)
    except FileNotFoundError as e:
        log(f"[short] {e}")
        return 1

    # subtítulos: voz del video o MP3 guardado + marcas
    if tipo == "desafio":
        tmp_voz = tempfile.mkdtemp(prefix="short_desafio_")
        eventos, audio = sintetizar_desafio(msg, voz, Path(tmp_voz))
    else:
        eventos, audio = obtener_audio_palabras(carpeta, tipo, meta, audio_base,
                                                voz=voz)
    if not audio.exists():
        log(f"[short] no se pudo preparar el audio de {tipo}")
        return 1
    cues = agrupar_cues(eventos) if eventos else []
    segs = duracion_mp3(audio)
    if segs >= AVISO_SEGUNDOS:
        log(f"[short] ⚠ el audio dura {segs:.0f}s; para Shorts clásico el máximo "
            f"recomendado es {AVISO_SEGUNDOS}s")

    # cita a pantalla completa: el versículo del día a mitad del vídeo
    cita = (msg.get("frase") or "").strip()
    q0 = q1 = 0.0
    if cita and segs >= 15:
        q0 = round(segs * 0.4, 2)
        q1 = round(min(q0 + CITA_SEG, segs - 1), 2)

    titulo = TITULOS_VIDEO.get(tipo, "Reflexión de hoy")
    tit_px = ajustar_fontsize(titulo, 43)
    lineas_ref = TITULOS_LINEAS.get(tipo, (titulo,))
    if tipo == "desafio" and msg.get("desafio_titulo"):
        lineas_ref = ("Desafío del día", msg["desafio_titulo"])
    ref_px = ajustar_fontsize(max(lineas_ref, key=len), 54, px_min=36)
    pie = "Un paso diario con Jesús · WhatsApp y Telegram"
    cta = "Suscríbete · Vuelve mañana"
    salida.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        t_titulo = Path(tmp) / "titulo.txt"
        t_fecha = Path(tmp) / "fecha.txt"
        t_pie = Path(tmp) / "pie.txt"
        t_cta = Path(tmp) / "cta.txt"
        t_titulo.write_text(titulo, encoding="utf-8")
        t_fecha.write_text(meta.get("fecha_larga", fecha), encoding="utf-8")
        t_pie.write_text(pie, encoding="utf-8")
        t_cta.write_text(cta, encoding="utf-8")

        cta_ini = (max(segs - CTA_SEG, 0.0)
                   if segs and segs >= CTA_SEG + 4 else None)

        if modo_fondo == "tarjeta":
            etapas = [
                # fondo: el ARTE (sin panel de texto) escalado a cubrir
                # 1350×2400, ventana con pan lento (±60 px) y desenfoque
                f"[0:v]crop={ANCHO}:{arte}:0:0,"
                "scale=1350:2400:force_original_aspect_ratio=increase,"
                "crop=" f"{ANCHO}:{ALTO}:"
                "x='(in_w-out_w)/2+60*sin(t/10)':"
                "y='(in_h-out_h)/2+50*cos(t/13)',boxblur=24:4[bg]",
                # arte nítido centrado, con respiración (±6 px)
                f"[0:v]crop={ANCHO}:{arte}:0:0,scale={ANCHO}:-2[fg]",
            ]
            overlay = (f"[bg][fg]overlay=x=(W-w)/2:"
                       f"y='(H-h)/2-{DESPLAZA_ARTE}+6*sin(2*PI*t/6)'")
            if q1 > q0:
                overlay += f":enable='1-between(t,{q0},{q1})'"
            etapas.append(overlay + "[v]")
            origen = "[v]"
            if q1 > q0:
                etapas.append(
                    f"[v]drawbox=x=0:y=0:w=iw:h=ih:color=black@0.62:t=fill:"
                    f"enable='between(t,{q0},{q1})'[bx]")
                origen = "[bx]"
            etapas.append(
                f"{origen}drawtext=fontfile={FUENTE_BOLD}:textfile={t_titulo}:"
                f"fontsize={tit_px}:fontcolor=white:borderw=3:bordercolor=black@0.55:"
                "x=(w-text_w)/2:y=120[t]")
            origen = "[t]"
            y_fecha_cta = 230
            color_cta = "white"
        else:
            # fondo completo + Ken Burns; el velo y los textos van DESPUÉS
            # del zoom → quedan fijos y legibles sobre cualquier imagen
            velo = Path(tmp) / "velo.png"
            velo_png(velo)
            t_cabecera = Path(tmp) / "cabecera.txt"
            t_cabecera.write_text("Un paso diario con Jesús", encoding="utf-8")
            etapas = [
                f"[0:v]scale={ANCHO}:{ALTO}:force_original_aspect_ratio=increase,"
                f"crop={ANCHO}:{ALTO},"
                f"zoompan=z='min(1.1,1+0.05*min(on,{GANCHO_FOTOGRAMAS})/"
                f"{GANCHO_FOTOGRAMAS}+0.05*on/(30*{segs:.2f}))':"
                "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"s={ANCHO}x{ALTO}:fps=30:d=1[base]",
                f"[base][2:v]overlay=0:0[vel]",
            ]
            if q1 > q0:
                etapas.append(
                    f"[vel]drawbox=x=0:y=0:w=iw:h=ih:color=black@0.62:"
                    f"t=fill:enable='between(t,{q0},{q1})'[bx]")
                origen = "[bx]"
            else:
                origen = "[vel]"
            # título de la reflexión en dos líneas, autoajustado al ancho
            salto = ref_px + 12
            for i, linea in enumerate(lineas_ref):
                tf = Path(tmp) / f"ref{i}.txt"
                tf.write_text(linea, encoding="utf-8")
                etapas.append(
                    f"{origen}drawtext=fontfile={FUENTE_BOLD}:textfile={tf}:"
                    f"fontsize={ref_px}:fontcolor=0xF7D774:borderw=3:"
                    "bordercolor=black@0.6:x=(w-text_w)/2:"
                    f"y={95 + i * salto}[ref{i}]")
                origen = f"[ref{i}]"
            etapas.append(
                f"{origen}drawtext=fontfile={FUENTE}:textfile={t_cabecera}:"
                "fontsize=34:fontcolor=white:borderw=3:"
                "bordercolor=black@0.55:x=(w-text_w)/2:y=235[cab]")
            # fecha bajo el título; el CTA la sustituye en los últimos 4 s
            if cta_ini is not None:
                etapas.append(
                    f"[cab]drawtext=fontfile={FUENTE}:textfile={t_fecha}:"
                    "fontsize=32:fontcolor=white:borderw=3:"
                    "bordercolor=black@0.55:x=(w-text_w)/2:y=285:"
                    f"enable='between(t,0,{cta_ini:.2f})'[f1]")
                etapas.append(
                    f"[f1]drawtext=fontfile={FUENTE_BOLD}:textfile={t_cta}:"
                    "fontsize=36:fontcolor=0xF7D774:borderw=3:"
                    "bordercolor=black@0.6:x=(w-text_w)/2:y=282:"
                    f"enable='between(t,{cta_ini:.2f},{segs + 1:.2f})'[f2]")
                origen = "[f2]"
            else:
                etapas.append(
                    f"[cab]drawtext=fontfile={FUENTE}:textfile={t_fecha}:"
                    "fontsize=32:fontcolor=white:borderw=3:"
                    "bordercolor=black@0.55:x=(w-text_w)/2:y=285[f1]")
                origen = "[f1]"
            etapas.append(
                f"{origen}drawtext=fontfile={FUENTE}:textfile={t_pie}:"
                "fontsize=36:fontcolor=white:borderw=3:"
                "bordercolor=black@0.55:x=(w-text_w)/2:y=1790[p]")
            origen = "[p]"

        if q1 > q0:
            # versículo a pantalla completa con entrada/salida en fundido
            alpha = (f"if(lt(t,{q0}),0,if(lt(t,{q0 + 0.6}),"
                     f"(t-{q0})/0.6,if(lt(t,{q1 - 0.6}),1,"
                     f"({q1}-t)/0.6)))")
            lineas_frase = envolver(f"«{cita}»")
            y0 = (ALTO - len(lineas_frase) * 76) // 2 - 30
            for i, linea in enumerate(lineas_frase):
                tf = Path(tmp) / f"frase{i}.txt"
                tf.write_text(linea, encoding="utf-8")
                etapas.append(
                    (origen if i == 0 else f"[fr{i - 1}]") +
                    f"drawtext=fontfile={FUENTE_BOLD}:textfile={tf}:"
                    "fontsize=62:fontcolor=white:borderw=4:"
                    "bordercolor=black@0.7:x=(w-text_w)/2:"
                    f"y={y0 + i * 76}:alpha='{alpha}':"
                    f"enable='between(t,{q0},{q1})'[fr{i}]")
            t_ref = Path(tmp) / "cita-ref.txt"
            t_ref.write_text(msg.get("referencia", ""), encoding="utf-8")
            etapas.append(
                f"[fr{len(lineas_frase) - 1}]drawtext="
                f"fontfile={FUENTE}:textfile={t_ref}:"
                "fontsize=44:fontcolor=white:borderw=3:"
                "bordercolor=black@0.6:x=(w-text_w)/2:"
                f"y={y0 + len(lineas_frase) * 76 + 16}:alpha='{alpha}':"
                f"enable='between(t,{q0},{q1})'[qc]")
            origen = "[qc]"

        # gancho 0–3 s (100→105 %) + Ken Burns continuo hasta 110 %
        # (en modo 'tarjeta' va al final, sobre todo el compositado)
        etapas.append(
            f"{origen}zoompan="
            f"z='min(1.1,1+0.05*min(on,{GANCHO_FOTOGRAMAS})/"
            f"{GANCHO_FOTOGRAMAS}+0.05*on/(30*{segs:.2f}))':"
            "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
            f"s={ANCHO}x{ALTO}:fps=30:d=1[z]")
        origen = "[z]"

        # cierre en bucle: los últimos 4 s invitan a volver (solo tarjeta,
        # en fondo completo ya reemplazó a la fecha antes del zoom)
        if modo_fondo == "tarjeta" and cta_ini is not None:
            etapas.append(
                f"{origen}drawtext=fontfile={FUENTE_BOLD}:textfile={t_cta}:"
                f"fontsize=40:fontcolor={color_cta}:borderw=3:"
                f"bordercolor=black@0.55:x=(w-text_w)/2:y={y_fecha_cta}:"
                f"enable='between(t,{cta_ini:.2f},{segs + 1:.2f})'[pc]")
            origen = "[pc]"

        if cues:
            ruta_ass = Path(tmp) / "subs.ass"
            escribir_ass(cues, ruta_ass, modo=subtitulos, duracion=segs,
                         tamano=subtitulo_tamano)
            etapas.append(f"{origen}subtitles='{ruta_ass}':fontsdir='{ASSETS}'"
                          "[out]")
            log(f"[short] subtítulos {subtitulos}: {len(cues)} cuadros")
        else:
            etapas.append(f"{origen}null[out]")

        entradas = ["-loop", "1", "-framerate", "30", "-i", str(imagen)]
        idx_audio = 1
        entradas += ["-i", str(audio)]
        idx_velo = None
        idx_mus = None
        if modo_fondo != "tarjeta":
            idx_velo = 2
            entradas += ["-loop", "1", "-framerate", "30", "-i", str(velo)]
        if pista:
            idx_mus = 3 if idx_velo is not None else 2
            entradas += ["-stream_loop", "-1", "-i", str(pista)]

        filtros = ";".join(etapas)
        if pista:
            fade_out = max(segs - FADE_MUSICA_SALIDA, 0.0)
            filtro_audio = (
                f"[{idx_mus}:a]loudnorm=I=-37:TP=-9:LRA=7,"
                f"volume={vol_musica / VOL_MUSICA:.3f},"
                f"afade=t=in:st=0:d={FADE_MUSICA_ENTRADA},"
                f"afade=t=out:st={fade_out:.2f}:d={FADE_MUSICA_SALIDA}[mus];"
                "[1:a]alimiter=limit=0.95[voz];"
                "[voz][mus]amix=inputs=2:duration=first:"
                "dropout_transition=0:normalize=0,"
                "loudnorm=I=-16:TP=-1.5:LRA=11[aout]"
            )
        else:
            filtro_audio = "[1:a]loudnorm=I=-16:TP=-1.5:LRA=11[aout]"

        cmd = [
            "ffmpeg", "-y", "-v", "error",
            *entradas,
            "-filter_complex", filtros + ";" + filtro_audio,
            "-map", "[out]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-pix_fmt", "yuv420p", "-r", "30",
            "-c:a", "aac", "-b:a", "160k",
            "-movflags", "+faststart", "-shortest",
            str(salida),
        ]
        r = subprocess.run(cmd)
        if r.returncode != 0:
            log("[short] ffmpeg falló")
            return r.returncode

    mb = salida.stat().st_size / 1e6
    log(f"[short] {salida} listo · {segs:.0f}s · {mb:.1f} MB · "
        f"fondo={imagen.name}" + (f" · música={pista.name}" if pista else ""))
    return 0


def main() -> int:
    p = argparse.ArgumentParser()
    try:
        from version_info import version_corta
        ver = version_corta()
    except Exception:
        ver = "?"
    p.add_argument("--version", action="version", version=f"%(prog)s {ver}")
    p.add_argument("--fecha", default="")
    p.add_argument("--tipo", default="evangelio",
                   choices=["lectura", "salmo", "evangelio", "santo", "desafio"])
    p.add_argument("--salida", default="")
    p.add_argument("--subtitulos", default="creditos",
                   choices=["fijos", "creditos"],
                   help="estilo: créditos en desplazamiento (por defecto) o anclados abajo")
    p.add_argument("--modo-fondo", default="completo",
                   choices=["completo", "tarjeta"],
                   help="completo: fondo Pixabay + velos y título (por defecto); tarjeta: diseño anterior")
    p.add_argument("--fondo", default="", help="imagen concreta (nombre en assets/fondos o ruta)")
    p.add_argument("--proveedor-fondo", default="local",
                   choices=["local", "pixabay", "gemini"],
                   help="origen del fondo: local (assets/fondos), pixabay (API) o gemini (IA). Si falla, usa local")
    p.add_argument("--consulta-fondo", default="",
                   help="consulta para Pixabay o prompt base para Gemini (en inglés funciona mejor)")
    p.add_argument("--estilo-fondo", default="",
                   help="estilo visual para Gemini (ej. 'Disney Pixar cinematic, no text')")
    p.add_argument("--musica", default="",
                   help="pista concreta (nombre en assets/musica, ruta o 'ninguna')")
    p.add_argument("--vol-musica", type=float, default=VOL_MUSICA,
                   help=f"volumen de la música (por defecto {VOL_MUSICA})")
    p.add_argument("--voz", default=None,
                   help=f"voz edge-tts del Short (por defecto {VOZ_VIDEO or VOZ}; "
                        "vacío '' = usar el MP3 guardado)")
    p.add_argument("--subtitulo-tamano", type=int, default=SUB_TAMANO,
                   help=f"tamaño de los subtítulos en px (por defecto {SUB_TAMANO}; "
                        "las líneas largas se encogen en horizontal, nunca se desbordan)")
    a = p.parse_args()

    fecha = a.fecha.strip() or datetime.now(TZ).date().isoformat()
    salida = Path(a.salida) if a.salida else BASE / "shorts" / f"{fecha}-{a.tipo}.mp4"
    return construir(fecha, a.tipo, salida, subtitulos=a.subtitulos,
                     modo_fondo=a.modo_fondo, fondo=a.fondo, musica=a.musica,
                     vol_musica=a.vol_musica,
                     proveedor_fondo=a.proveedor_fondo,
                     consulta_fondo=a.consulta_fondo,
                     estilo_fondo=a.estilo_fondo,
                     voz=a.voz, subtitulo_tamano=a.subtitulo_tamano)


if __name__ == "__main__":
    sys.exit(main())
